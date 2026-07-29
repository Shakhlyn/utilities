#!/usr/bin/env python3
"""
video_to_audio.py

Convert one or more video/media files to audio using FFmpeg.

Features:
- Files, directories, recursive discovery, manifests, and stdin
- MP3, M4A, AAC, Opus, FLAC, and WAV output
- Explicit audio-stream validation with ffprobe
- Atomic output via temporary files
- Collision protection and optional overwrite
- Metadata/chapter preservation where supported
- Parallel processing
- Dry-run mode
- Clear per-file results and process exit codes
"""

from __future__ import annotations

import argparse
import concurrent.futures
import dataclasses
import os
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Iterable, Sequence


SUPPORTED_FORMATS = ("mp3", "m4a", "aac", "opus", "flac", "wav")
DEFAULT_BITRATES = {
    "m4a": "192k",
    "aac": "192k",
    "opus": "128k",
}


@dataclasses.dataclass(frozen=True)
class Config:
    output_format: str
    output_dir: Path | None
    recursive: bool
    include_hidden: bool
    overwrite: bool
    preserve_timestamps: bool
    dry_run: bool
    quiet: bool
    bitrate: str | None
    quality: str | None
    sample_rate: int | None
    channels: int | None


@dataclasses.dataclass(frozen=True)
class Result:
    input_path: Path
    output_path: Path | None
    status: str  # converted | skipped | failed
    message: str


class ConversionError(RuntimeError):
    pass


def eprint(*args: object) -> None:
    print(*args, file=sys.stderr)


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Convert video/media files to audio using FFmpeg.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )

    parser.add_argument(
        "inputs",
        nargs="*",
        type=Path,
        help="Input files or directories.",
    )
    parser.add_argument(
        "-f",
        "--format",
        dest="output_format",
        choices=SUPPORTED_FORMATS,
        default="mp3",
        help="Output audio format.",
    )
    parser.add_argument(
        "-o",
        "--output-dir",
        type=Path,
        help="Write all output files to this directory.",
    )
    parser.add_argument(
        "-r",
        "--recursive",
        action="store_true",
        help="Recursively scan input directories.",
    )
    parser.add_argument(
        "--include-hidden",
        action="store_true",
        help="Include hidden files and files inside hidden directories.",
    )
    parser.add_argument(
        "-l",
        "--list",
        dest="manifest",
        type=Path,
        help="Read newline-delimited input paths from a file. Use '-' for stdin.",
    )
    parser.add_argument(
        "--stdin",
        action="store_true",
        help="Read newline-delimited input paths from stdin.",
    )
    parser.add_argument(
        "--stdin0",
        action="store_true",
        help="Read NUL-delimited input paths from stdin.",
    )
    parser.add_argument(
        "-b",
        "--bitrate",
        help="Target bitrate, such as 128k, 192k, or 320k.",
    )
    parser.add_argument(
        "-q",
        "--quality",
        help="Codec-specific quality. MP3 accepts 0-9; Opus accepts a bitrate.",
    )
    parser.add_argument(
        "--sample-rate",
        type=int,
        help="Output sample rate in Hz, such as 44100 or 48000.",
    )
    parser.add_argument(
        "--channels",
        type=int,
        help="Output channel count, commonly 1 or 2.",
    )
    parser.add_argument(
        "-j",
        "--jobs",
        type=int,
        default=1,
        help="Number of concurrent FFmpeg processes.",
    )
    parser.add_argument(
        "-y",
        "--overwrite",
        action="store_true",
        help="Replace existing output files.",
    )
    parser.add_argument(
        "--preserve-time",
        action="store_true",
        help="Copy input access and modification timestamps to output.",
    )
    parser.add_argument(
        "-n",
        "--dry-run",
        action="store_true",
        help="Print FFmpeg commands without executing them.",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Suppress informational messages.",
    )

    args = parser.parse_args(argv)
    validate_args(parser, args)
    return args


def validate_args(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    input_modes = sum(
        [
            bool(args.manifest),
            bool(args.stdin),
            bool(args.stdin0),
        ]
    )

    if input_modes > 1:
        parser.error("--list, --stdin, and --stdin0 are mutually exclusive")

    if input_modes and args.inputs:
        parser.error("manifest/stdin input cannot be combined with positional inputs")

    if not input_modes and not args.inputs:
        parser.error("at least one input is required")

    if args.jobs < 1:
        parser.error("--jobs must be at least 1")

    if args.quality and args.bitrate:
        parser.error("--quality and --bitrate cannot be used together")

    if args.sample_rate is not None and not 8_000 <= args.sample_rate <= 384_000:
        parser.error("--sample-rate must be between 8000 and 384000")

    if args.channels is not None and not 1 <= args.channels <= 32:
        parser.error("--channels must be between 1 and 32")

    if args.bitrate and not valid_bitrate(args.bitrate):
        parser.error("invalid bitrate; examples: 128k, 192k, 320k")

    if args.output_format in {"flac", "wav"} and args.bitrate:
        parser.error(f"--bitrate is not applicable to {args.output_format}")

    if args.quality:
        if args.output_format == "mp3":
            try:
                quality = int(args.quality)
            except ValueError:
                parser.error("MP3 quality must be an integer from 0 through 9")
            if not 0 <= quality <= 9:
                parser.error("MP3 quality must be an integer from 0 through 9")
        elif args.output_format == "opus":
            if not valid_bitrate(args.quality):
                parser.error("Opus quality must be a bitrate such as 96k or 128k")
        else:
            parser.error("--quality is supported only for mp3 and opus")


def valid_bitrate(value: str) -> bool:
    if not value:
        return False

    suffix = value[-1].lower()
    number = value[:-1] if suffix in {"k", "m"} else value
    return number.isdigit() and int(number) > 0


def require_command(name: str) -> str:
    path = shutil.which(name)
    if not path:
        raise ConversionError(f"required command not found in PATH: {name}")
    return path


def read_manifest(path: Path) -> list[Path]:
    if str(path) == "-":
        stream = sys.stdin
        close_stream = False
    else:
        try:
            stream = path.open("r", encoding="utf-8-sig", newline=None)
        except OSError as exc:
            raise ConversionError(f"cannot read manifest {path}: {exc}") from exc
        close_stream = True

    result: list[Path] = []
    try:
        for raw_line in stream:
            line = raw_line.rstrip("\r\n")
            if not line or line.startswith("#"):
                continue
            result.append(Path(line))
    finally:
        if close_stream:
            stream.close()

    return result


def load_raw_inputs(args: argparse.Namespace) -> list[Path]:
    if args.manifest:
        return read_manifest(args.manifest)

    if args.stdin:
        return [
            Path(line.rstrip("\r\n"))
            for line in sys.stdin
            if line.rstrip("\r\n")
        ]

    if args.stdin0:
        data = sys.stdin.buffer.read()
        return [Path(os.fsdecode(item)) for item in data.split(b"\0") if item]

    return list(args.inputs)


def is_hidden(path: Path, root: Path) -> bool:
    try:
        relative = path.relative_to(root)
    except ValueError:
        relative = path
    return any(part.startswith(".") and part not in {".", ".."} for part in relative.parts)


def expand_inputs(
    raw_inputs: Iterable[Path],
    *,
    recursive: bool,
    include_hidden: bool,
) -> tuple[list[Path], list[Result]]:
    files: list[Path] = []
    early_results: list[Result] = []

    for input_path in raw_inputs:
        try:
            path = input_path.expanduser()
        except RuntimeError as exc:
            early_results.append(
                Result(input_path, None, "failed", f"cannot expand path: {exc}")
            )
            continue

        if not path.exists():
            early_results.append(
                Result(path, None, "failed", "input does not exist")
            )
            continue

        if path.is_file():
            files.append(path)
            continue

        if not path.is_dir():
            early_results.append(
                Result(path, None, "skipped", "unsupported filesystem object")
            )
            continue

        try:
            iterator = path.rglob("*") if recursive else path.iterdir()
            for candidate in iterator:
                try:
                    if not candidate.is_file():
                        continue
                    if not include_hidden and is_hidden(candidate, path):
                        continue
                    files.append(candidate)
                except OSError as exc:
                    early_results.append(
                        Result(candidate, None, "failed", f"cannot inspect file: {exc}")
                    )
        except OSError as exc:
            early_results.append(
                Result(path, None, "failed", f"cannot scan directory: {exc}")
            )

    # Stable de-duplication without resolving symlinks.
    deduplicated = list(dict.fromkeys(files))
    return deduplicated, early_results


def has_audio_stream(ffprobe: str, input_path: Path) -> tuple[bool, str | None]:
    command = [
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=index",
        "-of",
        "csv=p=0",
        "--",
        str(input_path),
    ]

    try:
        completed = subprocess.run(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            check=False,
        )
    except OSError as exc:
        return False, str(exc)

    if completed.returncode != 0:
        detail = completed.stderr.strip() or "ffprobe failed"
        return False, detail

    return bool(completed.stdout.strip()), None


def codec_args(config: Config) -> list[str]:
    fmt = config.output_format
    args: list[str]

    if fmt == "mp3":
        args = ["-c:a", "libmp3lame"]
        if config.quality:
            args += ["-q:a", config.quality]
        elif config.bitrate:
            args += ["-b:a", config.bitrate]
        else:
            args += ["-q:a", "2"]
        args += ["-id3v2_version", "3"]

    elif fmt == "m4a":
        args = [
            "-c:a",
            "aac",
            "-b:a",
            config.bitrate or DEFAULT_BITRATES["m4a"],
            "-movflags",
            "+faststart",
        ]

    elif fmt == "aac":
        args = [
            "-c:a",
            "aac",
            "-b:a",
            config.bitrate or DEFAULT_BITRATES["aac"],
            "-f",
            "adts",
        ]

    elif fmt == "opus":
        args = [
            "-c:a",
            "libopus",
            "-b:a",
            config.quality or config.bitrate or DEFAULT_BITRATES["opus"],
            "-vbr",
            "on",
            "-compression_level",
            "10",
        ]

    elif fmt == "flac":
        args = ["-c:a", "flac", "-compression_level", "8"]

    elif fmt == "wav":
        args = ["-c:a", "pcm_s16le"]

    else:
        raise AssertionError(f"unsupported format: {fmt}")

    if config.sample_rate:
        args += ["-ar", str(config.sample_rate)]

    if config.channels:
        args += ["-ac", str(config.channels)]

    return args


def output_path_for(input_path: Path, config: Config) -> Path:
    directory = config.output_dir or input_path.parent
    return directory / f"{input_path.stem}.{config.output_format}"


def render_command(command: Sequence[str]) -> str:
    return shlex.join(command)


def convert_one(
    ffmpeg: str,
    ffprobe: str,
    input_path: Path,
    config: Config,
) -> Result:
    try:
        if not input_path.is_file():
            return Result(input_path, None, "failed", "input is not a regular file")

        audio_exists, probe_error = has_audio_stream(ffprobe, input_path)
        if probe_error:
            return Result(
                input_path,
                None,
                "failed",
                f"cannot inspect media: {probe_error}",
            )
        if not audio_exists:
            return Result(input_path, None, "failed", "no audio stream found")

        output_path = output_path_for(input_path, config)

        try:
            same_path = input_path.resolve(strict=False) == output_path.resolve(strict=False)
        except OSError:
            same_path = input_path.absolute() == output_path.absolute()

        if same_path:
            return Result(
                input_path,
                output_path,
                "failed",
                "input and output paths are identical",
            )

        if output_path.exists() and not config.overwrite:
            return Result(
                input_path,
                output_path,
                "skipped",
                "output already exists",
            )

        if config.dry_run:
            temporary_path = output_path.with_name(
                f".{output_path.stem}.partial.{os.getpid()}{output_path.suffix}"
            )
        else:
            try:
                output_path.parent.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                return Result(
                    input_path,
                    output_path,
                    "failed",
                    f"cannot create output directory: {exc}",
                )

            if not os.access(output_path.parent, os.W_OK):
                return Result(
                    input_path,
                    output_path,
                    "failed",
                    "output directory is not writable",
                )

            fd, temporary_name = tempfile.mkstemp(
                prefix=f".{output_path.stem}.partial.",
                suffix=output_path.suffix,
                dir=output_path.parent,
            )
            os.close(fd)
            temporary_path = Path(temporary_name)
            temporary_path.unlink(missing_ok=True)

        command = [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(input_path),
            "-map",
            "0:a:0?",
            "-vn",
            "-sn",
            "-dn",
            "-map_metadata",
            "0",
            "-map_chapters",
            "0",
            *codec_args(config),
            str(temporary_path),
        ]

        if config.dry_run:
            return Result(
                input_path,
                output_path,
                "converted",
                f"dry run: {render_command(command)}",
            )

        try:
            completed = subprocess.run(
                command,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                check=False,
            )

            if completed.returncode != 0:
                temporary_path.unlink(missing_ok=True)
                detail = completed.stderr.strip() or f"ffmpeg exited with {completed.returncode}"
                return Result(input_path, output_path, "failed", detail)

            if output_path.exists() and not config.overwrite:
                temporary_path.unlink(missing_ok=True)
                return Result(
                    input_path,
                    output_path,
                    "failed",
                    "output appeared during conversion; refusing to replace it",
                )

            os.replace(temporary_path, output_path)

            if config.preserve_timestamps:
                stat = input_path.stat()
                os.utime(output_path, ns=(stat.st_atime_ns, stat.st_mtime_ns))

            return Result(input_path, output_path, "converted", "conversion completed")

        except OSError as exc:
            temporary_path.unlink(missing_ok=True)
            return Result(input_path, output_path, "failed", str(exc))

    except Exception as exc:  # Defensive boundary per input.
        return Result(
            input_path,
            None,
            "failed",
            f"unexpected error: {type(exc).__name__}: {exc}",
        )


def print_result(result: Result, *, quiet: bool) -> None:
    label = result.status.upper()
    destination = f" -> {result.output_path}" if result.output_path else ""
    line = f"[{label}] {result.input_path}{destination}: {result.message}"

    if result.status == "converted" and quiet:
        return

    stream = sys.stderr if result.status == "failed" else sys.stdout
    print(line, file=stream)


def build_config(args: argparse.Namespace) -> Config:
    return Config(
        output_format=args.output_format,
        output_dir=args.output_dir.expanduser() if args.output_dir else None,
        recursive=args.recursive,
        include_hidden=args.include_hidden,
        overwrite=args.overwrite,
        preserve_timestamps=args.preserve_time,
        dry_run=args.dry_run,
        quiet=args.quiet,
        bitrate=args.bitrate,
        quality=args.quality,
        sample_rate=args.sample_rate,
        channels=args.channels,
    )


def install_signal_handlers() -> None:
    def handle_signal(signum: int, _frame: object) -> None:
        raise KeyboardInterrupt(f"received signal {signum}")

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)


def main(argv: Sequence[str] | None = None) -> int:
    install_signal_handlers()
    args = parse_args(argv or sys.argv[1:])

    try:
        ffmpeg = require_command("ffmpeg")
        ffprobe = require_command("ffprobe")
        raw_inputs = load_raw_inputs(args)
    except ConversionError as exc:
        eprint(f"error: {exc}")
        return 3

    if not raw_inputs:
        eprint("error: no input paths were provided")
        return 2

    config = build_config(args)
    files, early_results = expand_inputs(
        raw_inputs,
        recursive=config.recursive,
        include_hidden=config.include_hidden,
    )

    results: list[Result] = list(early_results)

    try:
        if args.jobs == 1:
            for input_path in files:
                result = convert_one(ffmpeg, ffprobe, input_path, config)
                results.append(result)
                print_result(result, quiet=config.quiet)
        else:
            with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as executor:
                future_to_path = {
                    executor.submit(
                        convert_one,
                        ffmpeg,
                        ffprobe,
                        input_path,
                        config,
                    ): input_path
                    for input_path in files
                }

                for future in concurrent.futures.as_completed(future_to_path):
                    result = future.result()
                    results.append(result)
                    print_result(result, quiet=config.quiet)

    except KeyboardInterrupt:
        eprint("\nInterrupted.")
        return 130

    for result in early_results:
        print_result(result, quiet=config.quiet)

    converted = sum(result.status == "converted" for result in results)
    skipped = sum(result.status == "skipped" for result in results)
    failed = sum(result.status == "failed" for result in results)

    eprint(
        f"Summary: converted={converted} skipped={skipped} failed={failed}"
    )

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())