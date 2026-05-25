# Kara-videos — make follow-along karaoke videos from your songs

Drop in a recording + your lyrics, run one command, get an `.mp4` where the
words highlight in time with the music — so you can follow along at an open mic.

## How it works

1. **Forced alignment** — the computer listens to your *vocal* recording and
   lines your *typed lyrics* up to it, word by word.
2. **Subtitle** — those timings become a karaoke `.ass` subtitle (each word
   "fills" with colour as it's sung).
3. **Render** — ffmpeg burns the subtitle over a plain background and plays
   your *backing track*, producing the final video.

## One-time setup

```bash
./setup.sh
```

This makes a `.venv` and installs PyTorch (CPU) + stable-ts. ffmpeg must already
be installed (it is on this machine).

## Make a song

Create a folder under `songs/` containing:

| file            | required | what it is                                                        |
|-----------------|----------|-------------------------------------------------------------------|
| `lyrics.txt`    | yes      | your lyrics, **one displayed line per text line**                 |
| `vocals.<ext>`  | yes      | a recording **with your voice** — used only to find the timings   |
| `backing.<ext>` | no       | the instrumental — used as the video's audio (falls back to vocals)|

Audio can be `.mp3 .wav .m4a .flac .ogg .aac .opus`.

Then:

```bash
source .venv/bin/activate
python karaoke.py songs/MySong
```

### No instrumental? Split a full song automatically

If you only have the full mix (e.g. a song that isn't on YouTube, so there's
no ready-made instrumental), you don't need separate stems. Either:

- **Drop the full song in and let it split itself.** Name the full mix
  `song.mp3`, put it + `lyrics.txt` in the folder, and run `python karaoke.py
  songs/MySong`. When the only audio is `song.*` (no `vocals.*`/`backing.*`),
  it runs Demucs to make the stems, then carries on. The stems are saved in the
  folder so it only happens once.

- **Split first, then review.** `python separate.py "Full Song.mp3" --name mysong`
  creates `songs/mysong/vocals.mp3` + `backing.mp3` (and a `lyrics.txt`
  template). Useful if you want to listen to the instrumental before rendering.

Separation runs on the CPU here, so it takes a few minutes per song — that's
normal.

Output lands in `out/MySong.mp4`. It also writes `MySong.ass` (the subtitle)
and `MySong.words.json` (the raw timings) so you can fine-tune by hand.

## Options

```bash
python karaoke.py songs/MySong \
    --model small \        # tiny|base|small|medium  (bigger = more accurate, slower)
    --mode word \          # word = per-word fill, line = highlight whole line
    --lines 3 \            # how many lyric lines show at once (active + upcoming)
    --size 1920x1080 \     # video resolution
    --font "Liberation Sans" \
    --bg 0x101020          # background colour
```

The active line is highlighted on top with the next lines queued dimly below it,
so you can read ahead. Before any instrumental stretch of 5+ seconds (e.g. the
intro), a "get ready" progress bar fills up and hits 100% exactly when the
vocals come back in.

- Singing is harder to align than speech. If timings drift, try `--model small`
  or `--model medium`.
- If a line or two is still off, edit the `.ass` file's timestamps directly and
  re-render (see below) — no re-alignment needed.

## Re-render after editing the .ass by hand

```bash
ffmpeg -y -f lavfi -i color=c=0x10121A:s=1280x720:r=30 \
  -i songs/MySong/backing.mp3 -shortest \
  -vf "ass=out/MySong.ass" -c:v libx264 -pix_fmt yuv420p \
  -c:a aac -b:a 192k out/MySong.mp4
```

## Tips

- The **vocal** recording only needs to be clear enough to align — phone
  recordings are fine; it never appears in the final video.
- No backing track? Omit `backing.*` and the video will play your vocal
  recording instead (still a useful follow-along reference).
- Want a true instrumental but only have a full mix? You can split out the
  vocals first with a stem separator (e.g. `demucs`) — ask and I'll wire it in.
