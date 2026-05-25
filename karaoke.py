#!/usr/bin/env python3
"""
karaoke.py — turn a song + lyrics into a follow-along karaoke video.

Pipeline:
  1. Forced-align your lyrics to your VOCAL recording (stable-ts / Whisper)
     -> word-level timings, grouped back into your original lyric lines.
  2. Generate an .ass subtitle with a karaoke "fill" highlight per word.
  3. Burn it over a plain background + your BACKING track with ffmpeg -> .mp4

Usage:
  python karaoke.py songs/MySong
  python karaoke.py songs/MySong --model small --mode word --size 1920x1080

A song folder must contain:
  lyrics.txt          your lyrics, one line per displayed line (required)
  vocals.<ext>        a recording WITH your voice, used only to find timings (required)
  backing.<ext>       instrumental track used as the video's audio (optional;
                      falls back to vocals.* if missing)

Audio extensions recognised: mp3 wav m4a flac ogg aac opus
"""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

AUDIO_EXTS = ["wav", "flac", "mp3", "m4a", "aac", "ogg", "opus"]


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def find_audio(folder: Path, stems) -> Path | None:
    """Return the first audio file whose name (without ext) is in `stems`."""
    for stem in stems:
        for ext in AUDIO_EXTS:
            p = folder / f"{stem}.{ext}"
            if p.exists():
                return p
    return None


def ffprobe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, check=True,
    )
    return float(out.stdout.strip())


def cs(seconds: float) -> int:
    """Seconds -> centiseconds, clamped non-negative."""
    return max(0, round(seconds * 100))


def ass_time(seconds: float) -> str:
    """Seconds -> ASS H:MM:SS.cc timestamp."""
    seconds = max(0.0, seconds)
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return f"{h:d}:{m:02d}:{s:05.2f}"


def ass_escape(text: str) -> str:
    # Avoid characters that would break the override/brace syntax.
    return text.replace("{", "(").replace("}", ")").replace("\n", " ")


# --------------------------------------------------------------------------- #
# alignment
# --------------------------------------------------------------------------- #
def align(vocals: Path, lyrics_text: str, model_name: str, language: str):
    """Force-align lyrics to the vocal audio. Returns list of lines, each a
    list of {word, start, end} dicts (one inner list per lyric line)."""
    import stable_whisper

    print(f"  loading Whisper model '{model_name}' (first run downloads it)...")
    model = stable_whisper.load_model(model_name)

    print("  aligning lyrics to audio (this can take a minute on CPU)...")
    # original_split=True keeps each line of lyrics.txt as its own segment.
    result = model.align(
        str(vocals), lyrics_text, language=language, original_split=True
    )

    lines = []
    for seg in result.segments:
        words = []
        for w in seg.words:
            token = w.word.strip()
            if token:
                words.append({"word": token, "start": float(w.start), "end": float(w.end)})
        if words:
            lines.append(words)
    return lines


# --------------------------------------------------------------------------- #
# .ass generation
# --------------------------------------------------------------------------- #
def row_breaks(tokens, max_chars):
    """Indices at which a new visual row should start, so each row stays
    within `max_chars` characters. Long lyric lines wrap instead of
    overflowing the frame."""
    breaks = set()
    length = 0
    for i, t in enumerate(tokens):
        add = len(t) + (1 if length > 0 else 0)
        if length > 0 and length + add > max_chars:
            breaks.add(i)
            length = len(t)
        else:
            length += add
    return breaks


def wrap_plain(tokens, max_chars):
    breaks = row_breaks(tokens, max_chars)
    out = []
    for i, t in enumerate(tokens):
        if i > 0:
            out.append("\\N" if i in breaks else " ")
        out.append(t)
    return "".join(out)


def build_ass(lines, audio_dur, width, height, font, title, mode, context_lines=3) -> str:
    # Scale font sizes to the video height (tuned against 720p).
    base = height / 720.0
    main_fs = int(50 * base)   # active (highlighted) line
    prev_fs = int(40 * base)   # upcoming context lines
    title_fs = int(28 * base)
    bar_fs = int(34 * base)    # countdown progress bar
    top_y = int(height * 0.28)  # top of the lyric block (\an8 anchor)
    # Rough chars-per-row budgets so text wraps within the frame.
    main_max = max(14, int((width - 140) / (main_fs * 0.60)))
    prev_max = max(14, int((width - 140) / (prev_fs * 0.60)))

    COUNTDOWN_MIN = 5.0   # show a "get ready" bar before gaps at least this long
    LINGER = 1.0          # how long a line stays after it's sung, before a long gap
    NUM_BLOCKS = 16       # segments in the progress bar

    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Kara,{font},{main_fs},&H0000F0FF,&H00FFFFFF,&H00202020,&H00000000,-1,0,0,0,100,100,0,0,1,3,1,8,60,60,40,1
Style: Title,{font},{title_fs},&H60FFFFFF,&H60FFFFFF,&H60000000,&H00000000,0,0,0,0,100,100,0,0,1,2,0,8,40,40,28,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""

    def karaoke_run(words, line_start):
        """Per-word \\k fill string for the active line (wraps long lines)."""
        toks = [ass_escape(w["word"]) for w in words]
        brk = row_breaks(toks, main_max)
        parts = []
        prev_end = line_start
        for j, w in enumerate(words):
            gap = cs(w["start"] - prev_end)
            dur = max(1, cs(w["end"] - w["start"]))
            sep = "" if j == 0 else ("\\N" if j in brk else " ")
            if gap > 0:
                parts.append(f"{{\\k{gap}}}{sep}")
                sep = ""
            parts.append(f"{sep}{{\\k{dur}}}{toks[j]}")
            prev_end = w["end"]
        return "".join(parts)

    def plain_run(words, max_chars):
        return wrap_plain([ass_escape(w["word"]) for w in words], max_chars)

    def dim_prefix(distance):
        # Nearer upcoming lines brighter; further ones fade out.
        alpha = min(0xC0, 0x40 + 0x28 * distance)
        return f"{{\\fs{prev_fs}\\c&HFFFFFF&\\alpha&H{alpha:02X}&}}"

    def countdown_bar(cstart, cend):
        """A progress bar that fills (grey -> yellow) over [cstart, cend],
        reaching full exactly when the next line begins. Like real karaoke."""
        gap_cs = cs(cend - cstart)
        per = [gap_cs // NUM_BLOCKS] * NUM_BLOCKS
        for k in range(gap_cs % NUM_BLOCKS):
            per[k] += 1
        blocks = "".join(f"{{\\k{max(1, p)}}}█" for p in per)
        # \1c = filled colour (yellow), \2c = not-yet-filled (grey).
        style = f"{{\\fs{bar_fs}\\1c&H00F0FF&\\2c&H505050&\\alpha&H00&}}"
        return style + "♪  " + blocks + "  ♪"

    events = []
    if title:
        events.append(
            f"Dialogue: 0,{ass_time(0)},{ass_time(audio_dur)},Title,,0,0,0,,{ass_escape(title)}"
        )

    pos = f"{{\\an8\\pos({width // 2},{top_y})}}"
    yellow = "&H0000F0FF&"

    prev_end = 0.0
    for i in range(len(lines)):
        line_start = lines[i][0]["start"]
        line_end = lines[i][-1]["end"]

        # ---- countdown during a long instrumental gap before this line ----
        if line_start - prev_end >= COUNTDOWN_MIN:
            cstart = 0.0 if i == 0 else min(prev_end + LINGER, line_start - 0.5)
            block = [countdown_bar(cstart, line_start)]
            for d in range(0, context_lines - 1):
                if i + d < len(lines):
                    block.append(dim_prefix(d + 1) + plain_run(lines[i + d], prev_max))
            events.append(
                f"Dialogue: 1,{ass_time(cstart)},{ass_time(line_start)},Kara,,0,0,0,,{pos}"
                + "\\N".join(block)
            )

        # ---- active (top) line + upcoming context lines ----
        if mode == "word":
            active = f"{{\\fs{main_fs}\\alpha&H00&}}" + karaoke_run(lines[i], line_start)
        else:
            active = f"{{\\fs{main_fs}\\c{yellow}\\alpha&H00&}}" + plain_run(lines[i], main_max)
        block = [active]
        for d in range(1, context_lines):
            if i + d < len(lines):
                block.append(dim_prefix(d) + plain_run(lines[i + d], prev_max))

        # Don't let a line linger across a long upcoming gap (a countdown fills it).
        next_start = lines[i + 1][0]["start"] if i + 1 < len(lines) else line_end + 2.0
        if i + 1 < len(lines) and next_start - line_end >= COUNTDOWN_MIN:
            display_end = line_end + LINGER
        else:
            display_end = max(line_end, next_start)

        events.append(
            f"Dialogue: 1,{ass_time(line_start)},{ass_time(display_end)},Kara,,0,0,0,,{pos}"
            + "\\N".join(block)
        )
        prev_end = line_end

    return header + "\n".join(events) + "\n"


# --------------------------------------------------------------------------- #
# render
# --------------------------------------------------------------------------- #
def render(ass_path: Path, audio: Path, out_path: Path, width, height, bg):
    # libass reads the ass via the subtitles/ass filter; use a relative path
    # from the song's parent to avoid colon-escaping headaches.
    vf = f"ass={ass_escape_path(ass_path)}"
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"color=c={bg}:s={width}x{height}:r=30",
        "-i", str(audio),
        "-shortest",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k",
        str(out_path),
    ]
    print("  rendering video with ffmpeg...")
    subprocess.run(cmd, check=True)


def ass_escape_path(p: Path) -> str:
    # ffmpeg filter args: escape ':' and '\' and wrap nothing special on Linux.
    s = str(p)
    return s.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main():
    ap = argparse.ArgumentParser(description="Make a follow-along karaoke video.")
    ap.add_argument("song_dir", help="folder containing lyrics.txt + vocals.* (+ backing.*)")
    ap.add_argument("--model", default="base",
                    help="Whisper model: tiny|base|small|medium (bigger = better+slower). Default base.")
    ap.add_argument("--lang", default="en", help="language code (default en)")
    ap.add_argument("--mode", choices=["word", "line"], default="word",
                    help="word = per-word fill highlight; line = highlight whole line. Default word.")
    ap.add_argument("--lines", type=int, default=3,
                    help="how many lyric lines to show at once (active + upcoming). Default 3.")
    ap.add_argument("--size", default="1280x720", help="video size WxH (default 1280x720)")
    ap.add_argument("--font", default="DejaVu Sans", help="font name (default 'DejaVu Sans')")
    ap.add_argument("--bg", default="0x10121A", help="background colour hex (default 0x10121A)")
    ap.add_argument("--out", default=None, help="output mp4 path (default out/<song>.mp4)")
    args = ap.parse_args()

    folder = Path(args.song_dir).resolve()
    if not folder.is_dir():
        sys.exit(f"error: {folder} is not a folder")

    width, height = (int(x) for x in args.size.lower().split("x"))

    lyrics_file = folder / "lyrics.txt"
    if not lyrics_file.exists():
        sys.exit(f"error: missing {lyrics_file}")
    raw = lyrics_file.read_text(encoding="utf-8")
    # Keep non-empty lines; collapse internal whitespace.
    lyric_lines = [re.sub(r"\s+", " ", ln).strip() for ln in raw.splitlines()]
    lyric_lines = [ln for ln in lyric_lines if ln]
    if not lyric_lines:
        sys.exit("error: lyrics.txt has no text")
    lyrics_text = "\n".join(lyric_lines)

    vocals = find_audio(folder, ["vocals", "vocal", "recording", "rec", "performance"])
    backing = find_audio(folder, ["backing", "instrumental", "track", "accompaniment", "minus"])

    # If there are no stems but a full mix named song.* is present, split it.
    if not vocals and not backing:
        mix = find_audio(folder, ["song"])
        if mix is not None:
            import separate
            print(f"  found '{mix.name}', no stems — splitting into vocals + backing...")
            vocals, backing = separate.separate(mix, folder, ext="mp3")

    if not vocals:
        sys.exit("error: no audio found.\n"
                 "       Add vocals.mp3 (+ optional backing.mp3), or a full mix named song.mp3 to split.")

    audio_for_video = backing or vocals

    name = folder.name
    out_path = Path(args.out).resolve() if args.out else (Path.cwd() / "out" / f"{name}.mp4")
    out_path.parent.mkdir(parents=True, exist_ok=True)

    print(f"Song:    {name}")
    print(f"  vocals (align):  {vocals.name}")
    print(f"  audio  (video):  {audio_for_video.name}" + ("" if backing else "  [no backing.* — using vocals]"))
    print(f"  lyric lines:     {len(lyric_lines)}")

    # 1. align
    lines = align(vocals, lyrics_text, args.model, args.lang)
    if not lines:
        sys.exit("error: alignment produced no words — check the recording/lyrics match")

    # save raw timings for inspection / manual tweaking
    words_json = out_path.parent / f"{name}.words.json"
    words_json.write_text(json.dumps(lines, indent=2), encoding="utf-8")

    # 2. build .ass
    audio_dur = ffprobe_duration(audio_for_video)
    ass_text = build_ass(lines, audio_dur, width, height, args.font, name, args.mode, args.lines)
    ass_path = out_path.parent / f"{name}.ass"
    ass_path.write_text(ass_text, encoding="utf-8")
    print(f"  subtitle: {ass_path.name}  (edit this to fine-tune timings, then re-run the ffmpeg step)")

    # 3. render
    render(ass_path, audio_for_video, out_path, width, height, args.bg)

    print(f"\n✅ Done: {out_path}")


if __name__ == "__main__":
    main()
