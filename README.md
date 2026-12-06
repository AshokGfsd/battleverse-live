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
- AAC 128 kbps stereo, 44.1 kHz. With PulseAudio installed, an empty or `auto` AUDIO_SOURCE creates a dedicated browser audio sink. Without it the runner falls back to silent AAC; check the panel's audio status.
- The 60 fps encoder output does not prove that the browser renders 60 distinct frames. Software rendering and encoding on a small CPU-only server may fall short. Benchmark on the target server before production use.
- Official reference: https://support.google.com/youtube/answer/2853702

## Project structure

- `public/index.html`: original nine-game arena and configuration UI.
- `scripts/prepare.py`: creates native FHD clean broadcast page.
- `scripts/stream.sh`: virtual display, Chromium and FFmpeg preview/live runner.
- `config/settings.json`: optional private exported game settings, ignored by Git.
- `runtime/`, `recordings/`: generated files, ignored by Git.


## Browser admin panel
The CLI runner still works. The admin panel starts the same runner, with optional localhost-only Chromium debugging port 9229 for fixed live game commands. The original game HTML is unchanged; 1080 × 1920 / 60 FPS remains the default encoder profile.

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
5. Monitor actual browser FPS separately from encoder FPS, bitrate, speed, CPU, RAM, and disk. Preview offers a 540 × 960, 5 FPS motion monitor or lightweight snapshots; neither is the 60 FPS encoded feed. Disable snapshots if server load is high.

Keep the panel running in tmux:

```bash
tmux new -s battleverse-admin
cd ~/battleverse-live
python3 admin/server.py --host 127.0.0.1 --port 8088
```

Detach with Ctrl+B then D. Managed streams use a separate session; the panel records the runner PID and process identity for later reattachment. No automatic stream start on boot or automatic reconnect. The admin console controls RTMPS ingestion, not YouTube's public broadcast state. Check actual ingestion health and audio in Studio.

### Admin smoke tests

The unit tests exercise configuration validation and encoder parsing without starting a stream or contacting YouTube.

## Admin V2 — Quality, audio and champion celebration

Install audio and browser-control dependencies:

```bash
sudo apt update
sudo apt install -y pulseaudio pulseaudio-utils python3-websocket tmux
cd ~/battleverse-live
git pull --ff-only origin main
python3 -m py_compile admin/server.py scripts/prepare.py
bash -n scripts/stream.sh scripts/start-admin.sh
python3 -m unittest discover -s tests -v
```

Stop any running broadcast before restarting the old admin process to load V2. Existing `.env` and settings are kept. For background use:

```bash
./scripts/start-admin.sh
cat runtime/admin.password
```

Open the existing private HTTPS preview on port 8088, or use an SSH tunnel. The launcher binds localhost by default; `./scripts/start-admin.sh 0.0.0.0` is only for trusted private HTTPS access. The launcher does not kill an existing tmux session; stop the old admin first, after stopping its broadcast. `tmux attach -t battleverse-admin` to inspect. Detaching or closing the browser does not stop the admin or its stream.

Optional startup on server boot (requires systemd user service and lingering; default checkout ~/battleverse-live):

```bash
mkdir -p ~/.config/systemd/user
cp deploy/battleverse-admin.service ~/.config/systemd/user/
sudo loginctl enable-linger "$USER"
systemctl --user daemon-reload
systemctl --user enable --now battleverse-admin.service
```

Use either tmux OR systemd, not both. The systemd unit binds localhost. Do not restart or stop the systemd service during a live broadcast; it also stops child processes. The service auto-starts only the admin, never a YouTube broadcast. Instabox sleep/suspension cannot be overridden by the panel.

### Quality and controls

- Encoder settings: portrait 720p, 1080p or 1440p, 30 or 60 FPS, bitrate and preset. Save then restart the stream to apply; 1080p60 remains default. Benchmark 1440p before using it live.
- Players & rules: global radius 17–45 (new default 32; saved configuration retained), individual radius 0 (inherit) or 17–45, speed multiplier 0.5–1.5, player name/photo/color/enabled. Apply to live resets championship. Boost/vote and game changes work while encoding.
- Motion monitor: 540 × 960 at 5 FPS, one viewer at a time, with snapshot fallback. Some HTTPS proxies buffer multipart MJPEG; select snapshot mode if motion is unavailable. Disable preview to reduce CPU load.
- Audio studio: upload an owned/licensed MP3 up to 8 MB; looping BGM on/off and BGM/SFX volume controls. New default enables game sound; for an existing saved roster enable Game sound and apply. Audio mix changes can be sent live to a V2-managed browser.
- Empty or auto AUDIO_SOURCE enables the dedicated PulseAudio sink when available. A custom existing AUDIO_SOURCE is retained. Check that the panel reports capture active and listen to a local recording; silent fallback is explicitly shown. BGM and game effects are mixed by Chromium and encoded as AAC.
- Champion animation: seven-second trophy, animated gold halo, confetti and a short synthesized victory cue when game sound and effects are enabled. Enhancements are applied to the generated broadcast page only; the original public game HTML is preserved.

Run a 30–60 second local preview after changing profile or audio. Verify video dimensions/FPS, game FPS, CPU load and audible audio before streaming. The admin's browser monitor does not carry audio. This version does not auto-reconnect live streams, and server suspension or reboot interrupts active streaming.


## Detailed procedural game audio

The generated broadcast now includes `scripts/game-sfx.js`, an original Web Audio sound engine with 24 event-specific cues, stereo positioning, velocity-sensitive collision sounds, layered impacts and synthesized champion fanfare. All nine games receive mode-specific effects. A shared compressor, global/per-event cooldowns and a 36-source ceiling limit sound overlap. The existing admin Game sound toggle, SFX volume, BGM upload and BGM volume remain unchanged. No additional sound files or downloads are required.

To deploy: stop the running broadcast, pull main, then start a new local preview from the existing admin panel. Make sure Game sound is enabled in Players & rules, SFX volume is above zero and the audio capture state is active. Start at SFX 65% and BGM 15–25%. A fresh broadcast is required to load the new engine. Existing saved preferences are retained. Listen to the downloaded preview MP4 (the admin motion monitor is silent) before restarting YouTube output.

Optional developer smoke test (Node.js, no real audio device needed):

```bash
node tests/game-sfx.test.js
python3 scripts/prepare.py
```

The smoke test uses mocked Web Audio nodes, not real playback; the actual audio mix and performance must be verified on the target server. The original public game and customized admin HTML are unchanged.


### Melodic SFX update

The sound engine now uses an original C-major pentatonic motif, soft sine/triangle plucks, gentle attacks and longer decays. Bounce, collisions and cuts advance the motif; reward, countdown, elimination and champion events use short musical phrases. Harsh noise and bass impact sweeps are removed. The global event spacing is 105 ms for ordinary cues, and the voice cap is 28. The existing SFX volume and BGM controls are unchanged. Try SFX 45–60%, BGM off initially. Restart the broadcast to load the new engine. The sound is event-driven, not a continuous background music track. Actual playback must still be assessed from a local preview.

## One-command deployment and audio A/B benchmark

Run as root or as a non-root sudo-enabled Debian/Ubuntu user:

```bash
curl -fsSL https://raw.githubusercontent.com/AshokGfsd/battleverse-live/main/deploy.sh -o deploy.sh
DEPLOY_BRANCH=main bash deploy.sh
```

Inside an up-to-date checkout simply run `bash deploy.sh`. Installs dependencies, checks a sandbox-enabled browser, runs unit tests and two local 60-second 1080x1920 60fps recordings (silent AAC versus actual game SFX captured through PulseAudio, BGM disabled for isolation). The legacy branch uses original game tones for its audio-ON test only; normal legacy behavior is unchanged. Benchmark settings are process-local, and existing key, roster, saved audio settings and admin password are preserved. Results: `runtime/deploy-report.json` and recordings/benchmark-*; reports verify audio peak as well as frame timing, speed and CPU steal. Performance warnings do not silently lower quality. The admin starts in tmux after at least one valid preview; no automatic YouTube transmission. Use `ADMIN_HOST=0.0.0.0 bash deploy.sh` only behind an authenticated private HTTPS proxy. Optional: BENCHMARK_SECONDS=120, ADMIN_PORT=8089, INSTALL_DIR=/path. Debian/Ubuntu with working browser sandbox and sudo required; not all containers/ARM distributions support automatic browser installation. Keep Codespaces for development testing, not production hosting.

Root execution installs dependencies as root and creates/reuses the unprivileged `battleverse` account (no sudo rights added). It then installs into `/home/battleverse/battleverse-live` for main or `/home/battleverse/battleverse-live-pre-audio` for pre-audio by default. Existing root-owned checkouts are not moved or modified. Use a separate accessible INSTALL_DIR if needed. For root installs, use `runuser -u battleverse -- tmux ls` to inspect sessions. Browser sandbox stays enabled; unsupported sandbox environments stop with diagnostics.

## Dual-node experimental single-stream deployment

Run the same installer on two Debian/Ubuntu machines:

```bash
curl -fsSL https://raw.githubusercontent.com/AshokGfsd/battleverse-live/dual-node/dual-node.sh -o dual-node.sh && bash dual-node.sh
```

Choose encoder on machine 2 first, select a target profile and benchmark duration. Choose renderer on machine 1, paste the encoder's pairing code. Both must be connected to the same Tailscale network. The installer installs Tailscale when missing; login is interactive. The encoder measures single-connection TCP throughput and selects raw BGR0 or FFV1 lossless RGB transport, then encodes H.264/AAC only once. Both audio OFF and ON tests run locally, with reports at recordings/dual-*/report.json. Renderer-side logs are under runtime/dual. The operator can explicitly start one YouTube stream after both tests pass. No automatic quality downgrade. BGM is disabled in benchmarks. Root installs drop privileges. Do not open port 48260 publicly. Keep both terminals open (or use existing tmux). Single-machine admin panel is not integrated with this experimental dual-node path. The original game and admin UI are unchanged. Real 4K60 capability and YouTube playback are not guaranteed. Do not use on Codespaces for persistent production streaming.

## Cluster V3 single-machine edition

Use `cluster-v3-single`, derived from cluster-v3, not main. Same Studio dashboard (`studio.html`), cinematic game, audio playlist, AI director and managed release system. One local controller + worker, no Tailscale, no second node, no failover. Port 8090 localhost only; authenticated private HTTPS gateway 8091. Stop old live output and old services first; no automatic stop of unrelated processes. Run `bash single-deploy.sh` as the normal Instabox user. Existing runtime data in other checkouts is not migrated. Local quality benchmark while idle: `cd ~/battleverse-cluster-single && python3 benchmark-audio.py --profile`. This measures the cluster-v3 game and renderer pipeline, not the earlier main-based game. Never publish plain HTTP. No automatic live start. Actual machine validation required.
