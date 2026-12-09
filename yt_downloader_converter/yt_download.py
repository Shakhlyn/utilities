#!/usr/bin/env python3
"""
YouTube Downloader
- Download single videos or full playlists
- Convert to audio (MP3/M4A)
- Choose video quality
- Requires: pip install yt-dlp
"""

import argparse
import sys
import subprocess
import shutil
from urllib.parse import unquote

# ── Dependency check ──────────────────────────────────────────────────────────
def check_dependencies():
    missing = []
    if not shutil.which("yt-dlp"):
        missing.append("yt-dlp  →  pip install yt-dlp")
    if not shutil.which("ffmpeg"):
        print("⚠  ffmpeg not found. Audio conversion won't work.")
        print("   Install: https://ffmpeg.org/download.html\n")
    if missing:
        print("Missing required tools:")
        for m in missing:
            print(f"  {m}")
        sys.exit(1)

# ── URL sanitization ─────────────────────────────────────────────────────────
def sanitize_url(url: str) -> str:
    r"""Remove shell escape backslashes (e.g. \? \& \=) from URLs."""
    clean = url.replace("\\?", "?").replace("\\&", "&").replace("\\=", "=")
    clean = unquote(clean)  # also decode any %xx encoding
    if clean != url:
        print(f"🔗 Sanitized URL: {clean}")
    return clean

# ── Core download function ────────────────────────────────────────────────────
def build_command(url: str, args) -> list[str]:
    # cmd = ["yt-dlp"]
    cmd = [
    "yt-dlp",
    "--js-runtimes",
    "node",
]

    # ── Output path ──
    if args.output:
        cmd += ["-o", f"{args.output}/%(playlist_index)s-%(title)s.%(ext)s"
                       if args.playlist
                       else f"{args.output}/%(title)s.%(ext)s"]
    else:
        template = "%(playlist_index)s-%(title)s.%(ext)s" if args.playlist else "%(title)s.%(ext)s"
        cmd += ["-o", template]

    # ── Audio-only mode ──
    if args.audio:
        fmt = args.format or "mp3"
        cmd += [
            "-x",
            "--audio-format", fmt,
            "--audio-quality", str(args.quality) if args.quality else "0",  # 0 = best
        ]

    # ── Video mode ──
    else:
        if args.resolution:
            # e.g. "1080" → best video ≤1080p + best audio, merged
            cmd += [
                "-f",
                f"bestvideo[height<={args.resolution}]+bestaudio/best[height<={args.resolution}]",
                "--merge-output-format", "mp4",
            ]
        else:
            cmd += ["-f", "bestvideo+bestaudio/best", "--merge-output-format", "mp4"]

    # ── Playlist ──
    if not args.playlist:
        cmd += ["--no-playlist"]   # prevent accidental playlist download
    else:
        if args.start:
            cmd += ["--playlist-start", str(args.start)]
        if args.end:
            cmd += ["--playlist-end", str(args.end)]

    # ── Extra options ──
    if args.subtitles:
        cmd += ["--write-auto-subs", "--sub-lang", "en"]
    if args.cookies:
        cmd += ["--cookies", args.cookies]
    if args.cookies_from_browser:
        cmd += ["--cookies-from-browser", args.cookies_from_browser]
    if args.verbose:
        cmd += ["--verbose"]
    else:
        cmd += ["--progress"]

    cmd.append(url)
    return cmd


def download(url: str, args):
    cmd = build_command(url, args)
    print("\n🔧 Running:", " ".join(cmd), "\n")
    try:
        subprocess.run(cmd, check=True)
        print("\n✅ Done!")
    except subprocess.CalledProcessError as e:
        print(f"\n❌ Download failed (exit {e.returncode})")
        sys.exit(e.returncode)


# ── CLI ───────────────────────────────────────────────────────────────────────
def main():
    check_dependencies()

    parser = argparse.ArgumentParser(
        description="YouTube downloader powered by yt-dlp",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Download a video (best quality)
  python yt_downloader.py https://youtu.be/abc123

  # Download as MP3 audio
  python yt_downloader.py https://youtu.be/abc123 -a

  # Download as M4A audio
  python yt_downloader.py https://youtu.be/abc123 -a -f m4a

  # Download 1080p video
  python yt_downloader.py https://youtu.be/abc123 -r 1080

  # Download full playlist as MP3
  python yt_downloader.py https://youtube.com/playlist?list=PLxxx -a -p

  # Download playlist items 3–10 as MP3 into a folder
  python yt_downloader.py https://youtube.com/playlist?list=PLxxx -a -p --start 3 --end 10 -o ~/Music/playlist
        """,
    )

    parser.add_argument("url", help="YouTube video or playlist URL")

    parser.add_argument(
        "-a", "--audio", action="store_true",
        help="Extract audio only (default format: mp3)"
    )
    parser.add_argument(
        "-f", "--format", default="mp3",
        choices=["mp3", "m4a", "opus", "wav", "flac", "aac"],
        help="Audio format when using -a (default: mp3)"
    )
    parser.add_argument(
        "-q", "--quality", type=int, default=0,
        help="Audio quality 0=best … 9=worst (VBR, default: 0)"
    )
    parser.add_argument(
        "-r", "--resolution", type=int,
        choices=[360, 480, 720, 1080, 1440, 2160],
        help="Max video resolution, e.g. 1080"
    )
    parser.add_argument(
        "-p", "--playlist", action="store_true",
        help="Download the entire playlist"
    )
    parser.add_argument(
        "--start", type=int, metavar="N",
        help="Playlist start index (1-based)"
    )
    parser.add_argument(
        "--end", type=int, metavar="N",
        help="Playlist end index (inclusive)"
    )
    parser.add_argument(
        "-o", "--output", metavar="DIR",
        help="Output directory (default: current directory)"
    )
    parser.add_argument(
        "-s", "--subtitles", action="store_true",
        help="Download English auto-generated subtitles"
    )
    parser.add_argument(
        "--cookies", metavar="FILE",
        help="Cookies file for age-restricted/private videos (Netscape format)"
    )
    parser.add_argument(
        "-b", "--cookies-from-browser", metavar="BROWSER",
        help="Load cookies from a browser (e.g. firefox, chrome, brave) "
             "to get past YouTube's \"Sign in to confirm you're not a bot\""
    )
    parser.add_argument(
        "-v", "--verbose", action="store_true",
        help="Verbose yt-dlp output"
    )

    args = parser.parse_args()
    args.url = sanitize_url(args.url)
    download(args.url, args)


if __name__ == "__main__":
    main()