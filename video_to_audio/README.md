# Video to Audio Converter

A production-oriented Python command-line tool for converting one or more video or media files into audio files with FFmpeg.

The script supports individual files, multiple files, directories, recursive directory scans, manifest files, standard input, safe NUL-delimited input, parallel conversion, metadata preservation, dry runs, and overwrite protection.

## Features

- Converts media to `mp3`, `m4a`, `aac`, `opus`, `flac`, or `wav`
- Accepts one file, many files, or one or more directories
- Supports recursive directory traversal
- Supports newline-delimited and NUL-delimited input lists
- Validates that an input contains an audio stream before conversion
- Selects the first audio stream explicitly
- Copies metadata and chapters when the output format supports them
- Writes to a temporary file before replacing the final destination
- Skips existing output files unless overwrite mode is enabled
- Supports concurrent conversions with `--jobs`
- Provides a dry-run mode that prints commands without changing files
- Produces per-file results, a final summary, and meaningful exit codes

## Requirements

- Python 3.9 or newer
- FFmpeg
- `ffprobe`, normally installed with FFmpeg

Verify the dependencies:

```bash
python3 --version
ffmpeg -version
ffprobe -version
```

## Install FFmpeg

### Ubuntu or Debian

```bash
sudo apt update
sudo apt install ffmpeg
```

### Fedora

```bash
sudo dnf install ffmpeg
```

Depending on your Fedora configuration, FFmpeg may require RPM Fusion repositories.

### Arch Linux

```bash
sudo pacman -S ffmpeg
```

### macOS with Homebrew

```bash
brew install ffmpeg
```

### Windows with Winget

```powershell
winget install Gyan.FFmpeg
```

After installation, open a new terminal and verify that both `ffmpeg` and `ffprobe` are available in `PATH`.

## Download and setup

Place these files in the same project directory:

```text
video-audio-converter/
├── README.md
└── video_to_audio.py
```

Make the script executable on Linux or macOS:

```bash
chmod +x video_to_audio.py
```

You may then run it directly:

```bash
./video_to_audio.py video.mp4
```

Or invoke it through Python:

```bash
python3 video_to_audio.py video.mp4
```

On Windows:

```powershell
python video_to_audio.py video.mp4
```

## Command syntax

```text
video_to_audio.py [OPTIONS] INPUT [INPUT ...]
video_to_audio.py [OPTIONS] --list MANIFEST
video_to_audio.py [OPTIONS] --stdin
video_to_audio.py [OPTIONS] --stdin0
```

Display the built-in help:

```bash
python3 video_to_audio.py --help
```

## Quick start

Convert one video to MP3:

```bash
python3 video_to_audio.py video.mp4
```

This creates:

```text
video.mp3
```

The output is written beside the source file unless `--output-dir` is supplied.

Convert several videos:

```bash
python3 video_to_audio.py video1.mp4 video2.mkv "holiday video.mov"
```

Convert every regular file in a directory:

```bash
python3 video_to_audio.py ./videos
```

Convert a directory recursively:

```bash
python3 video_to_audio.py --recursive ./videos
```

Write all results into one directory:

```bash
python3 video_to_audio.py \
  --recursive \
  --output-dir ./audio \
  ./videos
```

## Input methods

Only one input method may be used per invocation. Positional inputs cannot be combined with `--list`, `--stdin`, or `--stdin0`.

### One file

```bash
python3 video_to_audio.py recording.mp4
```

### Multiple files

```bash
python3 video_to_audio.py first.mp4 second.mkv third.webm
```

Quote filenames containing spaces or shell-special characters:

```bash
python3 video_to_audio.py "Conference Session 01.mp4"
```

### Directory

```bash
python3 video_to_audio.py ./videos
```

Without `--recursive`, only regular files directly inside the directory are examined.

### Multiple directories

```bash
python3 video_to_audio.py ./recordings ./lectures ./meetings
```

### Recursive directory scan

```bash
python3 video_to_audio.py --recursive ./videos
```

The script sends discovered regular files to `ffprobe`. It does not depend solely on filename extensions. Non-media files or media files without audio are reported as failures.

### Include hidden files

Hidden files and files inside hidden directories are excluded during directory scans by default.

Include them with:

```bash
python3 video_to_audio.py \
  --recursive \
  --include-hidden \
  ./videos
```

This setting affects directory discovery. A hidden file supplied directly as a positional input is still processed.

### Manifest file

Create a UTF-8 text file containing one path per line:

```text
videos/intro.mp4
videos/chapter 1.mkv
/home/user/recordings/session.mov
```

Blank lines and lines beginning with `#` are ignored:

```text
# Training recordings
videos/lesson-01.mp4
videos/lesson-02.mp4

# Final session
videos/final session.mov
```

Run:

```bash
python3 video_to_audio.py --list videos.txt
```

Paths from a manifest are interpreted relative to the current working directory, not relative to the manifest file.

### Newline-delimited standard input

```bash
printf '%s\n' video1.mp4 video2.mkv | \
  python3 video_to_audio.py --stdin
```

You can also read a manifest through standard input:

```bash
python3 video_to_audio.py --list - < videos.txt
```

Newline-delimited input cannot safely represent filenames that themselves contain newline characters. Use `--stdin0` for arbitrary Unix filenames.

### NUL-delimited standard input

This is the safest input method for Unix pipelines because it correctly handles spaces, quotes, wildcard characters, tabs, and newlines in filenames.

```bash
find ./videos -type f -print0 | \
  python3 video_to_audio.py --stdin0
```

With additional options:

```bash
find ./videos -type f -print0 | \
  python3 video_to_audio.py \
    --stdin0 \
    --format opus \
    --bitrate 128k \
    --output-dir ./audio
```

## Output formats

Select a format with `--format` or `-f`:

```bash
python3 video_to_audio.py --format FORMAT video.mp4
```

Supported formats:

| Format | Codec | Default behavior | Typical use |
|---|---|---|---|
| `mp3` | LAME MP3 | Variable quality level 2 | Broad compatibility |
| `m4a` | AAC in M4A | 192 kbit/s | Apple devices and general playback |
| `aac` | AAC in ADTS | 192 kbit/s | Raw AAC workflows |
| `opus` | Opus | 128 kbit/s, VBR | Efficient speech and modern audio |
| `flac` | FLAC | Compression level 8 | Lossless archival |
| `wav` | PCM 16-bit | Uncompressed | Editing and maximum compatibility |

### MP3

Default MP3 conversion:

```bash
python3 video_to_audio.py --format mp3 video.mp4
```

High-quality variable-bitrate MP3:

```bash
python3 video_to_audio.py --format mp3 --quality 0 video.mp4
```

MP3 quality accepts integer values from `0` through `9`:

- `0` provides the highest quality and largest files
- `9` provides the lowest quality and smallest files
- The default is `2`

Constant or average target bitrate:

```bash
python3 video_to_audio.py --format mp3 --bitrate 320k video.mp4
```

`--quality` and `--bitrate` cannot be used together.

### M4A/AAC

```bash
python3 video_to_audio.py --format m4a video.mp4
```

Specify a bitrate:

```bash
python3 video_to_audio.py --format m4a --bitrate 256k video.mp4
```

Raw AAC output:

```bash
python3 video_to_audio.py --format aac --bitrate 192k video.mp4
```

Use `m4a` for most AAC use cases because its container generally handles metadata and playback compatibility better than raw ADTS AAC.

### Opus

```bash
python3 video_to_audio.py --format opus video.mp4
```

Specify a bitrate:

```bash
python3 video_to_audio.py --format opus --bitrate 96k lecture.mp4
```

The script also accepts the Opus target bitrate through `--quality` for compatibility with its codec-specific quality interface:

```bash
python3 video_to_audio.py --format opus --quality 128k video.mp4
```

For clarity, prefer `--bitrate` for Opus.

### FLAC

```bash
python3 video_to_audio.py --format flac video.mp4
```

FLAC is lossless, but it cannot restore quality already lost in the source audio. It preserves the decoded audio without introducing another lossy encoding stage.

`--bitrate` is not accepted for FLAC.

### WAV

```bash
python3 video_to_audio.py --format wav video.mp4
```

WAV output uses 16-bit PCM and may consume substantially more disk space than compressed formats.

`--bitrate` is not accepted for WAV.

## Output directory behavior

By default, each output is created beside its input:

```bash
python3 video_to_audio.py ./videos/demo.mp4
```

Output:

```text
./videos/demo.mp3
```

Specify one destination directory:

```bash
python3 video_to_audio.py \
  --output-dir ./audio \
  ./videos/demo.mp4
```

Output:

```text
./audio/demo.mp3
```

The output directory is created automatically when necessary.

### Important filename-collision behavior

When `--output-dir` is used, the source directory structure is not reproduced. All outputs are flattened into the selected destination directory.

For example, these inputs:

```text
course-a/lesson.mp4
course-b/lesson.mkv
```

both target:

```text
audio/lesson.mp3
```

Without `--overwrite`, the first completed output is retained and the other input is skipped or rejected because the destination already exists. With parallel jobs, completion order is not deterministic.

Avoid this situation by using unique source basenames, processing directories separately, or omitting `--output-dir` so outputs remain beside their inputs.

## Existing output files

Existing output files are protected by default.

```bash
python3 video_to_audio.py video.mp4
```

When `video.mp3` already exists, the conversion is skipped.

Allow replacement explicitly:

```bash
python3 video_to_audio.py --overwrite video.mp4
```

Short form:

```bash
python3 video_to_audio.py -y video.mp4
```

The script first writes FFmpeg output to a temporary file in the destination directory and moves it into place only after FFmpeg succeeds. This prevents a failed conversion from leaving a partially written final output.

## Audio controls

### Bitrate

```bash
python3 video_to_audio.py \
  --format m4a \
  --bitrate 256k \
  video.mp4
```

Accepted syntax is a positive integer with an optional `k`, `K`, `m`, or `M` suffix, such as:

```text
96000
96k
192K
1m
```

Bitrate applies to `mp3`, `m4a`, `aac`, and `opus`.

### Sample rate

```bash
python3 video_to_audio.py \
  --sample-rate 48000 \
  video.mp4
```

Accepted range: `8000` through `384000` Hz.

Common values:

- `44100` for music-oriented playback
- `48000` for video and professional media workflows

Avoid resampling unless you have a specific compatibility or processing requirement.

### Channel count

Convert to mono:

```bash
python3 video_to_audio.py --channels 1 lecture.mp4
```

Convert to stereo:

```bash
python3 video_to_audio.py --channels 2 video.mp4
```

Accepted range: `1` through `32` channels. The practical value depends on the selected codec and FFmpeg build.

## Parallel processing

Use `--jobs` or `-j` to run multiple FFmpeg processes concurrently:

```bash
python3 video_to_audio.py \
  --recursive \
  --jobs 4 \
  ./videos
```

Parallel conversion can significantly increase CPU, memory, disk, and thermal load. A practical starting point is:

```bash
python3 video_to_audio.py --jobs 2 ./videos
```

Increase the value only after observing system utilization.

Each FFmpeg process may already use multiple threads internally, so setting `--jobs` equal to the total CPU core count can oversubscribe the machine.

## Metadata and timestamps

The script asks FFmpeg to copy global metadata and chapters from the input. Actual preservation depends on the source, codec, destination container, and FFmpeg build.

Preserve filesystem access and modification timestamps:

```bash
python3 video_to_audio.py --preserve-time video.mp4
```

This copies the source file's access and modification times to the completed output file.

Embedded artwork is not copied because the script selects only the first audio stream and disables video streams. Some containers represent cover art as a video stream.

## Dry-run mode

Preview the generated FFmpeg command without creating directories or output files:

```bash
python3 video_to_audio.py --dry-run video.mp4
```

Short form:

```bash
python3 video_to_audio.py -n video.mp4
```

Recursive dry run:

```bash
python3 video_to_audio.py \
  --dry-run \
  --recursive \
  --format opus \
  --bitrate 128k \
  --output-dir ./audio \
  ./videos
```

A successful dry-run item is counted as `converted` in the final summary, but no conversion is performed.

## Quiet mode

```bash
python3 video_to_audio.py --quiet video.mp4
```

Quiet mode suppresses successful `CONVERTED` lines. Failures, skipped items, and the final summary may still be displayed.

## Complete option reference

| Option | Description |
|---|---|
| `INPUT [INPUT ...]` | One or more files or directories |
| `-f FORMAT`, `--format FORMAT` | Output format: `mp3`, `m4a`, `aac`, `opus`, `flac`, or `wav` |
| `-o DIR`, `--output-dir DIR` | Place all outputs in one directory |
| `-r`, `--recursive` | Recursively scan directories |
| `--include-hidden` | Include hidden files during directory scanning |
| `-l FILE`, `--list FILE` | Read newline-delimited paths from a manifest; use `-` for stdin |
| `--stdin` | Read newline-delimited paths from stdin |
| `--stdin0` | Read NUL-delimited paths from stdin |
| `-b RATE`, `--bitrate RATE` | Target bitrate such as `128k` or `320k` |
| `-q VALUE`, `--quality VALUE` | MP3 quality `0-9`, or an Opus bitrate |
| `--sample-rate HZ` | Set output sample rate, from `8000` to `384000` |
| `--channels N` | Set output channel count, from `1` to `32` |
| `-j N`, `--jobs N` | Number of concurrent conversions; minimum `1` |
| `-y`, `--overwrite` | Replace existing outputs |
| `--preserve-time` | Copy source filesystem timestamps |
| `-n`, `--dry-run` | Print conversion commands without executing them |
| `--quiet` | Suppress successful conversion messages |
| `-h`, `--help` | Display built-in help |

## Practical recipes

### Extract speech from a lecture as mono Opus

```bash
python3 video_to_audio.py \
  --format opus \
  --bitrate 64k \
  --channels 1 \
  lecture.mp4
```

### Create high-quality MP3 files from a directory

```bash
python3 video_to_audio.py \
  --format mp3 \
  --quality 0 \
  --recursive \
  --output-dir ./mp3 \
  ./videos
```

### Create Apple-friendly M4A files

```bash
python3 video_to_audio.py \
  --format m4a \
  --bitrate 256k \
  --output-dir ./m4a \
  video1.mp4 video2.mov
```

### Produce lossless FLAC from several media files

```bash
python3 video_to_audio.py \
  --format flac \
  recording1.mkv recording2.mov
```

### Convert safely from `find`

```bash
find ./archive -type f \( -name '*.mp4' -o -name '*.mkv' -o -name '*.mov' \) -print0 | \
  python3 video_to_audio.py \
    --stdin0 \
    --format opus \
    --bitrate 128k \
    --jobs 2 \
    --output-dir ./audio
```

### Preview a large batch

```bash
python3 video_to_audio.py \
  --dry-run \
  --recursive \
  --format mp3 \
  --quality 2 \
  ./videos
```

### Replace previously generated outputs

```bash
python3 video_to_audio.py \
  --overwrite \
  --recursive \
  --format mp3 \
  ./videos
```

## Result messages

Each input receives one status:

- `CONVERTED`: Conversion succeeded, or the command was accepted in dry-run mode
- `SKIPPED`: The input was intentionally not converted, commonly because the output already exists
- `FAILED`: Validation, probing, conversion, filesystem, or dependency processing failed

Example:

```text
[CONVERTED] videos/demo.mp4 -> videos/demo.mp3: conversion completed
[SKIPPED] videos/existing.mp4 -> videos/existing.mp3: output already exists
[FAILED] videos/silent.mp4: no audio stream found
Summary: converted=1 skipped=1 failed=1
```

With parallel processing, result lines are printed in completion order rather than input order.

## Exit codes

| Code | Meaning |
|---:|---|
| `0` | No input failed; converted and skipped items are both considered non-failing |
| `1` | One or more inputs failed |
| `2` | Command-line usage error or no usable input was supplied |
| `3` | Required dependency or manifest loading failure |
| `130` | Interrupted with `Ctrl+C` or termination signal |

Use the exit code in automation:

```bash
if python3 video_to_audio.py --recursive ./videos; then
  echo "Conversion batch completed without failures"
else
  echo "At least one conversion failed" >&2
fi
```

## Safety and operational behavior

### First audio stream only

The script converts the first audio stream, equivalent to FFmpeg mapping `0:a:0`.

A file containing multiple audio tracks, such as multiple languages or commentary tracks, will not have every track extracted. The script would need an additional stream-selection feature to choose or export other tracks.

### Non-video inputs

The tool technically accepts any regular media file that `ffprobe` can inspect and that contains an audio stream. It can therefore transcode audio-only files as well as extract audio from video.

### Symbolic links

A symbolic link to a regular file is normally treated as a file. Recursive directory traversal follows Python's standard `Path.rglob()` behavior and does not intentionally recurse through directory symlinks.

### Duplicate inputs

Discovered paths are de-duplicated by their supplied path representation. Different paths or symlinks referring to the same underlying file may still be processed independently.

### Partial output protection

FFmpeg writes into a uniquely named temporary file in the final destination directory. The script moves the temporary file into place only after FFmpeg exits successfully.

Because the temporary file and final output are in the same directory, the final `os.replace()` operation is normally atomic on the local filesystem.

### Concurrent destination collisions

The script checks for existing outputs before conversion and checks again before final replacement when overwrite is disabled. Avoid assigning multiple inputs to the same output name, especially with `--jobs` greater than one.

### Disk-space requirements

The destination filesystem must have enough space for the complete temporary output in addition to any existing destination file. WAV and FLAC outputs can be much larger than lossy formats.

## Troubleshooting

### `required command not found in PATH: ffmpeg`

Install FFmpeg and ensure the executable is available in your shell's `PATH`:

```bash
which ffmpeg
which ffprobe
```

On Windows:

```powershell
where.exe ffmpeg
where.exe ffprobe
```

### `no audio stream found`

The input may be silent, contain only video, use an unsupported or damaged audio stream, or not be a valid media file.

Inspect it directly:

```bash
ffprobe -hide_banner input.mp4
```

### `cannot inspect media`

Run `ffprobe` manually to obtain more detail:

```bash
ffprobe -v error -show_streams input.mp4
```

Common causes include truncated downloads, permission errors, unsupported formats, and invalid files discovered during broad directory scans.

### `output already exists`

The default behavior is safe skipping. Either remove or rename the existing output, choose another output directory, or explicitly overwrite:

```bash
python3 video_to_audio.py --overwrite video.mp4
```

### `output directory is not writable`

Check permissions and ownership:

```bash
ls -ld ./audio
```

Choose a writable destination or fix its permissions.

### FFmpeg reports `Unknown encoder`

Your FFmpeg build may not contain the required encoder, such as `libmp3lame` or `libopus`.

Check available encoders:

```bash
ffmpeg -hide_banner -encoders | grep -E 'libmp3lame|libopus|aac|flac'
```

Install a full FFmpeg build containing the desired codecs.

### Conversion is slow

- Use a lossy format such as Opus, MP3, or M4A instead of WAV or high-compression FLAC
- Increase `--jobs` carefully for batches
- Avoid unnecessary resampling
- Confirm that storage is not the bottleneck
- Remember that each FFmpeg process may use multiple internal threads

### Audio quality is poor

- Increase bitrate for M4A, AAC, Opus, or bitrate-controlled MP3
- Use a lower MP3 quality number, such as `--quality 0` or `--quality 2`
- Avoid repeatedly transcoding between lossy formats
- Use FLAC when another lossy encoding stage is undesirable

## Shell aliases

Optional Bash or Zsh alias:

```bash
alias v2a='python3 /absolute/path/to/video_to_audio.py'
```

Then run:

```bash
v2a video.mp4
v2a --format opus --bitrate 128k ./videos
```

Use an absolute script path in the alias so it works from every directory.

## Automation examples

### Cron job

Convert a directory every night while preserving existing outputs:

```cron
0 2 * * * /usr/bin/python3 /opt/video-to-audio/video_to_audio.py --recursive --output-dir /srv/audio /srv/videos >> /var/log/video-to-audio.log 2>&1
```

Confirm the actual paths with:

```bash
which python3
which ffmpeg
```

Cron often uses a smaller `PATH` than an interactive terminal.

### Simple batch wrapper

```bash
#!/usr/bin/env bash
set -euo pipefail

python3 /opt/video-to-audio/video_to_audio.py \
  --recursive \
  --format opus \
  --bitrate 128k \
  --jobs 2 \
  --output-dir /srv/audio \
  /srv/videos
```

## Limitations

- Only the first audio stream is converted
- Embedded cover artwork is not preserved
- `--output-dir` flattens directory structure
- A newline manifest cannot represent filenames containing newline characters
- Format support depends on the installed FFmpeg build
- Metadata and chapter preservation varies by destination container
- The script does not normalize loudness, trim silence, split chapters, or copy multiple audio tracks
- It does not delete or modify the source files

## License

No license has been assigned by default. Add a `LICENSE` file before distributing the project if you want others to use, modify, or redistribute it under explicit terms.
