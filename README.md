# yt_downloader.py

A command-line YouTube downloader built on [`yt-dlp`](https://github.com/yt-dlp/yt-dlp).  
Download single videos, extract audio, or grab entire playlists — all from one script.

---

## Requirements

| Tool | Install |
|------|---------|
| Python 3.8+ | [python.org](https://www.python.org/downloads/) |
| yt-dlp | `pip install yt-dlp` |
| ffmpeg | Required for audio conversion — see below |

### Installing ffmpeg

```bash
# Ubuntu / Debian
sudo apt install ffmpeg

# macOS
brew install ffmpeg

# Windows
# Download from https://ffmpeg.org/download.html and add to PATH
```

---

## Usage

```
python yt_downloader.py <URL> [OPTIONS]
```

---

## Flags

| Flag | Long form | Values | Default | Description |
|------|-----------|--------|---------|-------------|
| `-a` | `--audio` | — | off | Extract audio only |
| `-f` | `--format` | `mp3` `m4a` `opus` `wav` `flac` `aac` | `mp3` | Audio output format (requires `-a`) |
| `-q` | `--quality` | `0`–`9` | `0` | Audio quality — `0` = best, `9` = smallest |
| `-r` | `--resolution` | `360` `480` `720` `1080` `1440` `2160` | best | Max video resolution |
| `-p` | `--playlist` | — | off | Download the entire playlist |
| | `--start` | integer | 1 | First playlist item to download (1-based) |
| | `--end` | integer | last | Last playlist item to download (inclusive) |
| `-o` | `--output` | path | `.` (current dir) | Output directory |
| `-s` | `--subtitles` | — | off | Download English auto-generated subtitles |
| | `--cookies` | file path | — | Cookies file for age-restricted/private videos |
| `-v` | `--verbose` | — | off | Show full yt-dlp output |

---

## Examples

### Single Video

```bash
# Best quality video (MP4)
python yt_downloader.py https://youtu.be/VIDEO_ID

# 1080p video
python yt_downloader.py https://youtu.be/VIDEO_ID -r 1080

# 720p video saved to a specific folder
python yt_downloader.py https://youtu.be/VIDEO_ID -r 720 -o ~/Videos
```

### Audio Extraction

```bash
# Download as MP3 (best quality)
python yt_downloader.py https://youtu.be/VIDEO_ID -a

# Download as M4A
python yt_downloader.py https://youtu.be/VIDEO_ID -a -f m4a

# Download as FLAC (lossless)
python yt_downloader.py https://youtu.be/VIDEO_ID -a -f flac

# Download as MP3, smaller file size (quality level 5)
python yt_downloader.py https://youtu.be/VIDEO_ID -a -q 5

# Save audio to a specific folder
python yt_downloader.py https://youtu.be/VIDEO_ID -a -o ~/Music
```

### Playlists

```bash
# Download full playlist as MP4 videos
python yt_downloader.py "https://youtube.com/playlist?list=PLxxx" -p

# Download full playlist as MP3 audio
python yt_downloader.py "https://youtube.com/playlist?list=PLxxx" -a -p

# Download playlist items 3 to 10
python yt_downloader.py "https://youtube.com/playlist?list=PLxxx" -p --start 3 --end 10

# Download full playlist as MP3 into a folder
python yt_downloader.py "https://youtube.com/playlist?list=PLxxx" -a -p -o ~/Music/MyPlaylist

# Download first 5 items of a playlist
python yt_downloader.py "https://youtube.com/playlist?list=PLxxx" -p --end 5
```

### Other

```bash
# Download with subtitles
python yt_downloader.py https://youtu.be/VIDEO_ID -s

# Age-restricted video using a cookies file
python yt_downloader.py https://youtu.be/VIDEO_ID --cookies cookies.txt

# Verbose output for debugging
python yt_downloader.py https://youtu.be/VIDEO_ID -v
```

---

## Output File Naming

| Mode | File name pattern |
|------|-------------------|
| Single video | `Title.mp4` |
| Single audio | `Title.mp3` (or chosen format) |
| Playlist video | `01-Title.mp4`, `02-Title.mp4`, … |
| Playlist audio | `01-Title.mp3`, `02-Title.mp3`, … |

---

## Getting a Cookies File

Some videos (age-restricted, members-only, private) require authentication.  
Export cookies from your browser using the [cookies.txt extension](https://chrome.google.com/webstore/detail/get-cookiestxt-locally/cclelndahbckbenkjhflpdbgdldlbecc) and pass the file with `--cookies`:

```bash
python yt_downloader.py https://youtu.be/VIDEO_ID --cookies ~/cookies.txt
```

---

## Updating yt-dlp

YouTube frequently changes its internals. Keep `yt-dlp` up to date to avoid download failures:

```bash
pip install -U yt-dlp
# or
yt-dlp -U
```

---

## Notes

- Always wrap playlist URLs in **quotes** to prevent shell interpretation of `&` characters.
- The `-r` / `--resolution` flag is ignored when `-a` (audio mode) is active.
- `--start` and `--end` only apply when `-p` / `--playlist` is used.
- ffmpeg must be installed and on your `PATH` for audio conversion and video merging to work.