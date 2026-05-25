#!/usr/bin/env python3
"""
separate.py — split a full-mix song into a vocal track + an instrumental
(backing) track using Demucs, so you can karaoke songs that have no
ready-made instrumental.

Standalone:
    python separate.py "path/to/Full Song.mp3" --name mysong
    # -> creates songs/mysong/vocals.mp3 + songs/mysong/backing.mp3
    #    (and a lyrics.txt template if one isn't there yet)

It's also called automatically by karaoke.py when a song folder has a full
mix but no vocals/backing stems.

Note: separation on CPU is slow (a few minutes per song). That's normal.
"""

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

MODEL = "htdemucs"  # Demucs' default high-quality model


def separate(input_path, out_dir, ext="mp3"):
    """Run Demucs two-stem separation. Writes vocals.<ext> and backing.<ext>
    into out_dir and returns (vocals_path, backing_path)."""
    input_path = Path(input_path).resolve()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        cmd = [
            sys.executable, "-m", "demucs",
            "--two-stems", "vocals",   # vocals + everything-else
            "-n", MODEL,
            "-o", tmp,
        ]
        if ext == "mp3":
            cmd += ["--mp3", "--mp3-bitrate", "320"]
        cmd.append(str(input_path))

        print("  separating vocals from instrumental with Demucs...")
        print("  (CPU separation is slow — give it a few minutes per song)")
        subprocess.run(cmd, check=True)

        # Demucs writes <tmp>/<model>/<trackname>/{vocals,no_vocals}.<ext>
        produced = next((Path(tmp) / MODEL).glob("*/"), None)
        if produced is None:
            sys.exit("error: Demucs produced no output")
        voc = produced / f"vocals.{ext}"
        bck = produced / f"no_vocals.{ext}"
        if not voc.exists() or not bck.exists():
            sys.exit(f"error: expected stems not found in {produced}")

        vocals_out = out_dir / f"vocals.{ext}"
        backing_out = out_dir / f"backing.{ext}"
        shutil.move(str(voc), str(vocals_out))
        shutil.move(str(bck), str(backing_out))

    print(f"  vocals  -> {vocals_out}")
    print(f"  backing -> {backing_out}")
    return vocals_out, backing_out


def main():
    ap = argparse.ArgumentParser(description="Split a song into vocals + backing.")
    ap.add_argument("input", help="full-mix audio file to split")
    ap.add_argument("--name", default=None,
                    help="song folder name under songs/ (default: the file name)")
    ap.add_argument("--wav", action="store_true", help="output WAV instead of MP3")
    args = ap.parse_args()

    src = Path(args.input)
    if not src.exists():
        sys.exit(f"error: {src} not found")
    name = args.name or src.stem
    out_dir = Path("songs") / name

    separate(src, out_dir, ext="wav" if args.wav else "mp3")

    lyrics = out_dir / "lyrics.txt"
    if not lyrics.exists():
        lyrics.write_text(
            "Paste your lyrics here, one displayed line per line.\n"
            "Remove this text first.\n", encoding="utf-8")
        print(f"  created {lyrics} — add your lyrics, then run: python karaoke.py {out_dir}")
    else:
        print(f"  ready — run: python karaoke.py {out_dir}")


if __name__ == "__main__":
    main()
