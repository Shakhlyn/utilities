#!/usr/bin/env python3
"""
pdf_to_audio.py — Convert a PDF book to a single MP3 audiobook.

Usage:
    python pdf_to_audio.py yourbook.pdf
    python pdf_to_audio.py yourbook.pdf --voice bm_george --speed 1.15
    python pdf_to_audio.py yourbook.pdf --voice af_bella --output mybook.mp3

Available voices:
    American female : af_heart (default), af_bella, af_nicole, af_sarah, af_sky
    American male   : am_adam, am_michael
    British female  : bf_emma, bf_isabella
    British male    : bm_george, bm_lewis
"""

import argparse
import os
import re
import sys
import tempfile
import urllib.request

#!/usr/bin/env python3
"""
pdf_to_audio.py — Convert a PDF book to a single MP3 audiobook.

Usage:
    python pdf_to_audio.py yourbook.pdf
    python pdf_to_audio.py yourbook.pdf --voice bm_george --speed 1.15
    python pdf_to_audio.py yourbook.pdf --voice af_bella --output mybook.mp3

Available voices:
    American female : af_heart (default), af_bella, af_nicole, af_sarah, af_sky
    American male   : am_adam, am_michael
    British female  : bf_emma, bf_isabella
    British male    : bm_george, bm_lewis
"""

import argparse
import os
import re
import sys
import tempfile
import urllib.request

# ── Dependency check ─────────────────────────────────────────────────────────

REQUIRED = ["kokoro_onnx", "pydub", "pdfplumber", "soundfile"]

def check_dependencies():
    missing = []
    for pkg in REQUIRED:
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg.replace("_", "-"))
    if missing:
        print("Missing dependencies. Install with:")
        print(f"  pip install {' '.join(missing)}")
        sys.exit(1)

check_dependencies()

import pdfplumber
import soundfile as sf
from kokoro_onnx import Kokoro
from pydub import AudioSegment

# ── Model download ────────────────────────────────────────────────────────────

MODEL_BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL_FILE  = "kokoro-v1.0.int8.onnx"   # 88 MB — quantized, faster on CPU, same quality
VOICES_FILE = "voices-v1.0.bin"          # ~5 MB
CACHE_DIR   = os.path.join(os.path.expanduser("~"), ".cache", "kokoro-onnx")


def ensure_models():
    """Download model files to ~/.cache/kokoro-onnx/ if not already present."""
    os.makedirs(CACHE_DIR, exist_ok=True)

    paths = []
    for filename in (MODEL_FILE, VOICES_FILE):
        dest = os.path.join(CACHE_DIR, filename)
        if not os.path.exists(dest):
            url = MODEL_BASE_URL + filename
            print(f"  Downloading {filename} …")
            urllib.request.urlretrieve(url, dest)
            print(f"  Saved → {dest}")
        else:
            print(f"  Cached: {dest}")
        paths.append(dest)

    return paths[0], paths[1]


# ── Text extraction ───────────────────────────────────────────────────────────

def extract_text(pdf_path):
    """Extract full text from PDF, page by page."""
    print(f"[1/3] Extracting text from: {pdf_path}")
    pages_text = []
    with pdfplumber.open(pdf_path) as pdf:
        total = len(pdf.pages)
        for i, page in enumerate(pdf.pages, 1):
            print(f"  Page {i}/{total}", end="\r")
            text = page.extract_text() or ""
            pages_text.append(text)
    print(f"  Extracted {total} pages.          ")
    return "\n\n".join(pages_text)


def clean_text(text):
    """Clean common PDF extraction noise."""
    # Fix soft hyphen line breaks: "contin-\nue" → "continue"
    text = re.sub(r'-\n([a-z])', r'\1', text)
    # Remove standalone page numbers
    text = re.sub(r'(?m)^\s*\d{1,4}\s*$', '', text)
    # Remove very short lines (headers/footers noise)
    text = re.sub(r'(?m)^.{1,4}\n', '', text)
    # Collapse 3+ newlines to paragraph break
    text = re.sub(r'\n{3,}', '\n\n', text)
    # Strip trailing whitespace per line
    text = re.sub(r'[ \t]+\n', '\n', text)
    return text.strip()


# ── Text chunking ─────────────────────────────────────────────────────────────

def split_into_chunks(text, max_chars=200):
    """
    Split text into chunks Kokoro can handle.
    Kokoro's 510-phoneme limit maps to ~200-250 chars of English text,
    so we stay well under that. Splits on sentence boundaries first, then
    hard-truncates anything still too long.
    """
    # Flatten to sentences across the whole text
    flat = text.replace('\n\n', ' . ').replace('\n', ' ')
    sentences = re.split(r'(?<=[.!?])\s+', flat)

    chunks = []
    current_parts = []
    current_len = 0

    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue

        # Hard-truncate a single sentence that still exceeds the limit
        while len(sent) > max_chars:
            # Break at comma or semicolon if possible, else at word boundary
            cut = sent.rfind(',', 0, max_chars)
            if cut == -1:
                cut = sent.rfind(';', 0, max_chars)
            if cut == -1:
                cut = sent.rfind(' ', 0, max_chars)
            if cut == -1:
                cut = max_chars
            chunks.append(sent[:cut].strip())
            sent = sent[cut:].lstrip(', ')

        if current_len + len(sent) > max_chars and current_parts:
            chunks.append(' '.join(current_parts))
            current_parts = [sent]
            current_len = len(sent)
        else:
            current_parts.append(sent)
            current_len += len(sent)

    if current_parts:
        chunks.append(' '.join(current_parts))

    return [c for c in chunks if c.strip()]

def synthesize(text, output_path, voice, speed):
    """Synthesize full text to MP3 via Kokoro, chunk by chunk."""
    print(f"\n[2/3] Synthesizing audio  (voice={voice}, speed={speed})")

    model_path, voices_path = ensure_models()
    kokoro = Kokoro(model_path, voices_path)

    chunks = split_into_chunks(text)
    total = len(chunks)
    print(f"  {total} chunks to process …\n")

    segments = []
    paragraph_pause = AudioSegment.silent(duration=500)   # 0.5s between paragraphs
    chapter_pause   = AudioSegment.silent(duration=2000)  # 2s at chapter headings

    with tempfile.TemporaryDirectory() as tmpdir:
        for i, chunk in enumerate(chunks, 1):
            bar_len = 30
            filled = int(bar_len * i / total)
            bar = '█' * filled + '░' * (bar_len - filled)
            print(f"  [{bar}] {i}/{total}  {chunk[:45].strip()!r}", end="\r")

            tmp_wav = os.path.join(tmpdir, f"chunk_{i}.wav")
            samples, sample_rate = kokoro.create(chunk, voice=voice, speed=speed, lang="en-us")
            sf.write(tmp_wav, samples, sample_rate)
            seg = AudioSegment.from_wav(tmp_wav)

            is_chapter = bool(re.match(
                r'(chapter|part|section|prologue|epilogue|introduction|conclusion)\b',
                chunk.strip(), re.IGNORECASE))
            if is_chapter and segments:
                segments.append(chapter_pause)
            segments.append(seg)
            segments.append(paragraph_pause)

    print(f"\n\n[3/3] Exporting MP3 → {output_path}")
    combined = sum(segments, AudioSegment.empty())
    combined.export(output_path, format="mp3", bitrate="64k",
                    tags={"album": os.path.basename(output_path)})

    duration_min = len(combined) // 60000
    size_mb = os.path.getsize(output_path) / 1_048_576
    print(f"  Duration : {duration_min} min")
    print(f"  File size: {size_mb:.1f} MB")
    print(f"\nDone! → {output_path}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Convert a PDF book to an MP3 audiobook using Kokoro TTS.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument("pdf", help="Path to the PDF file")
    parser.add_argument("--voice", default="af_heart",
                        help="Kokoro voice ID (default: af_heart)")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="Speech speed multiplier (default: 1.0, try 1.15 for commute)")
    parser.add_argument("--output", default=None,
                        help="Output MP3 path (default: same name as PDF)")
    args = parser.parse_args()

    if not os.path.isfile(args.pdf):
        print(f"Error: file not found: {args.pdf}")
        sys.exit(1)

    output = args.output or os.path.splitext(args.pdf)[0] + ".mp3"

    text = extract_text(args.pdf)
    text = clean_text(text)

    if not text.strip():
        print("\nError: No text could be extracted from this PDF.")
        print("It may be a scanned/image-based PDF. Fix it first with:")
        print("  sudo apt install ocrmypdf && ocrmypdf yourbook.pdf yourbook_ocr.pdf")
        sys.exit(1)

    word_count = len(text.split())
    est_minutes = round(word_count / 150)
    print(f"  Word count : {word_count:,}")
    print(f"  Est. audio : ~{est_minutes} min ({est_minutes // 60}h {est_minutes % 60}m)")
    print(f"  Est. gen time: ~{est_minutes // 3}–{est_minutes // 2} min on CPU\n")

    synthesize(text, output, voice=args.voice, speed=args.speed)


if __name__ == "__main__":
    main()

# ── Dependency check ─────────────────────────────────────────────────────────

REQUIRED = ["kokoro_onnx", "pydub", "pdfplumber", "soundfile"]

def check_dependencies():
    missing = []
    for pkg in REQUIRED:
        try:
            __import__(pkg)
        except ImportError:
            missing.append(pkg.replace("_", "-"))
    if missing:
        print("Missing dependencies. Install with:")
        print(f"  pip install {' '.join(missing)}")
        sys.exit(1)

check_dependencies()



# ── Model download ────────────────────────────────────────────────────────────

MODEL_BASE_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
MODEL_FILE  = "kokoro-v1.0.int8.onnx"   # 88 MB — quantized, faster on CPU, same quality
VOICES_FILE = "voices-v1.0.bin"          # ~5 MB
CACHE_DIR   = os.path.join(os.path.expanduser("~"), ".cache", "kokoro-onnx")


def ensure_models():
    """Download model files to ~/.cache/kokoro-onnx/ if not already present."""
    os.makedirs(CACHE_DIR, exist_ok=True)

    paths = []
    for filename in (MODEL_FILE, VOICES_FILE):
        dest = os.path.join(CACHE_DIR, filename)
        if not os.path.exists(dest):
            url = MODEL_BASE_URL + filename
            print(f"  Downloading {filename} …")
            urllib.request.urlretrieve(url, dest)
            print(f"  Saved → {dest}")
        else:
            print(f"  Cached: {dest}")
        paths.append(dest)

    return paths[0], paths[1]


# ── Text extraction ───────────────────────────────────────────────────────────

def extract_text(pdf_path):
    """Extract full text from PDF, page by page."""
    print(f"[1/3] Extracting text from: {pdf_path}")
    pages_text = []
    with pdfplumber.open(pdf_path) as pdf:
        total = len(pdf.pages)
        for i, page in enumerate(pdf.pages, 1):
            print(f"  Page {i}/{total}", end="\r")
            text = page.extract_text() or ""
            pages_text.append(text)
    print(f"  Extracted {total} pages.          ")
    return "\n\n".join(pages_text)


def clean_text(text):
    """Clean common PDF extraction noise."""
    # Fix soft hyphen line breaks: "contin-\nue" → "continue"
    text = re.sub(r'-\n([a-z])', r'\1', text)
    # Remove standalone page numbers
    text = re.sub(r'(?m)^\s*\d{1,4}\s*$', '', text)
    # Remove very short lines (headers/footers noise)
    text = re.sub(r'(?m)^.{1,4}\n', '', text)
    # Collapse 3+ newlines to paragraph break
    text = re.sub(r'\n{3,}', '\n\n', text)
    # Strip trailing whitespace per line
    text = re.sub(r'[ \t]+\n', '\n', text)
    return text.strip()


# ── Text chunking ─────────────────────────────────────────────────────────────

def split_into_chunks(text, max_chars=200):
    """
    Split text into chunks Kokoro can handle.
    Kokoro's 510-phoneme limit maps to ~200-250 chars of English text,
    so we stay well under that. Splits on sentence boundaries first, then
    hard-truncates anything still too long.
    """
    # Flatten to sentences across the whole text
    flat = text.replace('\n\n', ' . ').replace('\n', ' ')
    sentences = re.split(r'(?<=[.!?])\s+', flat)

    chunks = []
    current_parts = []
    current_len = 0

    for sent in sentences:
        sent = sent.strip()
        if not sent:
            continue

        # Hard-truncate a single sentence that still exceeds the limit
        while len(sent) > max_chars:
            # Break at comma or semicolon if possible, else at word boundary
            cut = sent.rfind(',', 0, max_chars)
            if cut == -1:
                cut = sent.rfind(';', 0, max_chars)
            if cut == -1:
                cut = sent.rfind(' ', 0, max_chars)
            if cut == -1:
                cut = max_chars
            chunks.append(sent[:cut].strip())
            sent = sent[cut:].lstrip(', ')

        if current_len + len(sent) > max_chars and current_parts:
            chunks.append(' '.join(current_parts))
            current_parts = [sent]
            current_len = len(sent)
        else:
            current_parts.append(sent)
            current_len += len(sent)

    if current_parts:
        chunks.append(' '.join(current_parts))

    return [c for c in chunks if c.strip()]

def synthesize(text, output_path, voice, speed):
    """Synthesize full text to MP3 via Kokoro, chunk by chunk."""
    print(f"\n[2/3] Synthesizing audio  (voice={voice}, speed={speed})")

    model_path, voices_path = ensure_models()
    kokoro = Kokoro(model_path, voices_path)

    chunks = split_into_chunks(text)
    total = len(chunks)
    print(f"  {total} chunks to process …\n")

    segments = []
    paragraph_pause = AudioSegment.silent(duration=500)   # 0.5s between paragraphs
    chapter_pause   = AudioSegment.silent(duration=2000)  # 2s at chapter headings

    with tempfile.TemporaryDirectory() as tmpdir:
        for i, chunk in enumerate(chunks, 1):
            bar_len = 30
            filled = int(bar_len * i / total)
            bar = '█' * filled + '░' * (bar_len - filled)
            print(f"  [{bar}] {i}/{total}  {chunk[:45].strip()!r}", end="\r")

            tmp_wav = os.path.join(tmpdir, f"chunk_{i}.wav")
            samples, sample_rate = kokoro.create(chunk, voice=voice, speed=speed, lang="en-us")
            sf.write(tmp_wav, samples, sample_rate)
            seg = AudioSegment.from_wav(tmp_wav)

            is_chapter = bool(re.match(
                r'(chapter|part|section|prologue|epilogue|introduction|conclusion)\b',
                chunk.strip(), re.IGNORECASE))
            if is_chapter and segments:
                segments.append(chapter_pause)
            segments.append(seg)
            segments.append(paragraph_pause)

    print(f"\n\n[3/3] Exporting MP3 → {output_path}")
    combined = sum(segments, AudioSegment.empty())
    combined.export(output_path, format="mp3", bitrate="64k",
                    tags={"album": os.path.basename(output_path)})

    duration_min = len(combined) // 60000
    size_mb = os.path.getsize(output_path) / 1_048_576
    print(f"  Duration : {duration_min} min")
    print(f"  File size: {size_mb:.1f} MB")
    print(f"\nDone! → {output_path}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Convert a PDF book to an MP3 audiobook using Kokoro TTS.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__
    )
    parser.add_argument("pdf", help="Path to the PDF file")
    parser.add_argument("--voice", default="af_heart",
                        help="Kokoro voice ID (default: af_heart)")
    parser.add_argument("--speed", type=float, default=1.0,
                        help="Speech speed multiplier (default: 1.0, try 1.15 for commute)")
    parser.add_argument("--output", default=None,
                        help="Output MP3 path (default: same name as PDF)")
    args = parser.parse_args()

    if not os.path.isfile(args.pdf):
        print(f"Error: file not found: {args.pdf}")
        sys.exit(1)

    output = args.output or os.path.splitext(args.pdf)[0] + ".mp3"

    text = extract_text(args.pdf)
    text = clean_text(text)

    if not text.strip():
        print("\nError: No text could be extracted from this PDF.")
        print("It may be a scanned/image-based PDF. Fix it first with:")
        print("  sudo apt install ocrmypdf && ocrmypdf yourbook.pdf yourbook_ocr.pdf")
        sys.exit(1)

    word_count = len(text.split())
    est_minutes = round(word_count / 150)
    print(f"  Word count : {word_count:,}")
    print(f"  Est. audio : ~{est_minutes} min ({est_minutes // 60}h {est_minutes % 60}m)")
    print(f"  Est. gen time: ~{est_minutes // 3}–{est_minutes // 2} min on CPU\n")

    synthesize(text, output, voice=args.voice, speed=args.speed)


if __name__ == "__main__":
    main()