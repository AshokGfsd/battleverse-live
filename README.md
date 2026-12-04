# BattleVerse Live

A separate Linux starter repository for streaming the original BattleVerse arena to YouTube at a target of 1080 × 1920 / 60 fps. The uploaded HTML is preserved byte-for-byte in `public/index.html`; the broadcast page is generated separately. No external stream is started by default.

## Setup (Debian/Ubuntu)

Install the required packages as appropriate for your distribution (Debian package names shown):

```bash
sudo apt update
sudo apt install chromium ffmpeg xvfb x11-utils python3 util-linux
```

Use a non-root account with working Chromium sandbox support. On Ubuntu install Chromium through your distribution's supported method if the package differs.

1. Open `public/index.html` in a browser for the original game control deck. Configure players, images, rules and modes. Export settings JSON and copy it to `config/settings.json` before streaming. Without this file the original default roster and game settings are used. The broadcast overrides native quality to FHD, enables automatic next rounds, disables demo votes and hides all controls.
2. Run a local preview first:

```bash
./scripts/stream.sh preview 15
ffprobe -v error -show_entries stream=codec_name,width,height,avg_frame_rate -of json recordings/preview.mp4
```

3. Check visual quality, actual renderer FPS, encoder speed, audio and server load. Only then copy `.env.example` to `.env`, `chmod 600 .env`, and set the RTMPS URL and stream key from YouTube Studio. Keep credentials private, including encoder logs and local process access.
4. Explicitly start live ingestion:

```bash
./scripts/stream.sh live
```

Stop with Ctrl+C. For a remote terminal, use tmux if desired. Review YouTube Studio preview and visibility settings before going public. There is no auto-restart, remote control dashboard, or YouTube chat integration in this initial version.

## Streaming profile

- Portrait 1080 × 1920 native canvas, 60 fps capture target; H.264, CBR 17 Mbps by default (configurable), 2-second GOP, 8-bit YUV420p.
- AAC 128 kbps stereo, 44.1 kHz. Default source is silence; optional `AUDIO_SOURCE` is a configured PulseAudio monitor capturing browser audio. Original game sound is disabled by default and the existing game may require user interaction to initialize Web Audio.
- The 60 fps encoder output does not prove that the browser renders 60 distinct frames. Software rendering and encoding on a small CPU-only server may fall short. Benchmark on the target server before production use.
- Official reference: https://support.google.com/youtube/answer/2853702

## Project structure

- `public/index.html`: original nine-game arena and configuration UI.
- `scripts/prepare.py`: creates native FHD clean broadcast page.
- `scripts/stream.sh`: virtual display, Chromium and FFmpeg preview/live runner.
- `config/settings.json`: optional private exported game settings, ignored by Git.
- `runtime/`, `recordings/`: generated files, ignored by Git.
