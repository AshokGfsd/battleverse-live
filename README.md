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


## Browser admin panel
The CLI runner still works. The admin panel starts the same runner, with optional localhost-only Chromium debugging port 9229 for fixed live game commands. The original game HTML and 1080 × 1920 / 60 FPS encoder profile are unchanged.

Install the optional dependency for live game control:

```bash
sudo apt install -y python3-websocket
cd ~/battleverse-live
git pull --ff-only origin main
python3 -m py_compile admin/server.py scripts/prepare.py
bash -n scripts/stream.sh
python3 -m unittest discover -s tests -v
python3 admin/server.py --host 127.0.0.1 --port 8088
```

In another terminal:

```bash
cd ~/battleverse-live
cat runtime/admin.password
```

Sign in with username **admin** and the generated password. Open http://127.0.0.1:8088 on the server itself, or use an SSH tunnel from your computer:

```bash
ssh -L 8088:127.0.0.1:8088 user@YOUR_SERVER
```

For Instabox's private HTTPS port preview, launch with `--host 0.0.0.0 --port 8088` only if the preview is authenticated and HTTPS-protected. Never expose plain HTTP on a public network, or expose debugging port 9229. Keep the generated password and .env private. TLS is provided by your trusted reverse proxy or tunnel, not this Python service.

### Operator workflow

1. Starting the panel does not interrupt an existing CLI broadcast. It detects the stream lock and shows an external-output state. Stop the CLI stream in its original terminal, then start a stream through the panel to enable live controls.
2. The panel reuses the saved YouTube key and encoder settings. Save settings for the next run or explicitly apply to the live game (resets the championship without restarting the encoder).
3. Run a local preview, inspect the actual capture and download the finished MP4. Then explicitly start live output and check YouTube Studio.
4. Use start/stop/restart, nine-game selection, pause/resume, round restart, championship reset, player boost/vote, roster and rules. Live game actions require a panel-started stream and the optional websocket dependency.
5. Monitor actual browser FPS separately from encoder FPS, bitrate, speed, CPU, RAM, and disk. Preview uses a low-resolution JPEG snapshot every four seconds, not a smooth 60 FPS monitor. Disable snapshots if server load is high.

Keep the panel running in tmux:

```bash
tmux new -s battleverse-admin
cd ~/battleverse-live
python3 admin/server.py --host 127.0.0.1 --port 8088
```

Detach with Ctrl+B then D. Managed streams use a separate session; the panel records the runner PID and process identity for later reattachment. No automatic stream start on boot or automatic reconnect. The admin console controls RTMPS ingestion, not YouTube's public broadcast state. Check actual ingestion health and audio in Studio.

### Admin smoke tests

The unit tests exercise configuration validation and encoder parsing without starting a stream or contacting YouTube.

## One-command deployment and audio A/B benchmark

Run as root or as a non-root sudo-enabled Debian/Ubuntu user:

```bash
curl -fsSL https://raw.githubusercontent.com/AshokGfsd/battleverse-live/pre-audio/deploy.sh -o deploy.sh
DEPLOY_BRANCH=pre-audio bash deploy.sh
```

Inside an up-to-date checkout simply run `bash deploy.sh`. Installs dependencies, checks a sandbox-enabled browser, runs unit tests and two local 60-second 1080x1920 60fps recordings (silent AAC versus actual game SFX captured through PulseAudio, BGM disabled for isolation). The legacy branch uses original game tones for its audio-ON test only; normal legacy behavior is unchanged. Benchmark settings are process-local, and existing key, roster, saved audio settings and admin password are preserved. Results: `runtime/deploy-report.json` and recordings/benchmark-*; reports verify audio peak as well as frame timing, speed and CPU steal. Performance warnings do not silently lower quality. The admin starts in tmux after at least one valid preview; no automatic YouTube transmission. Use `ADMIN_HOST=0.0.0.0 bash deploy.sh` only behind an authenticated private HTTPS proxy. Optional: BENCHMARK_SECONDS=120, ADMIN_PORT=8089, INSTALL_DIR=/path. Debian/Ubuntu with working browser sandbox and sudo required; not all containers/ARM distributions support automatic browser installation. Keep Codespaces for development testing, not production hosting.

Root execution installs dependencies as root and creates/reuses the unprivileged `battleverse` account (no sudo rights added). It then installs into `/home/battleverse/battleverse-live` for main or `/home/battleverse/battleverse-live-pre-audio` for pre-audio by default. Existing root-owned checkouts are not moved or modified. Use a separate accessible INSTALL_DIR if needed. For root installs, use `runuser -u battleverse -- tmux ls` to inspect sessions. Browser sandbox stays enabled; unsupported sandbox environments stop with diagnostics.
