# HANDOFF: stability and performance pass

Read this first. It tells the next agent what was done, what is unproven, and what to do next.

## Situation
- Stack: Xvfb -> Chromium kiosk (software rendering, no GPU) -> `x11grab` -> libx264 -> YouTube RTMPS.
- Machines: Instabox, 4 vCPU / 8 GiB / no GPU, two machines (SSH tokens are held by the owner, not stored here).
- Symptom reported by the owner: the stream gets stuck from time to time, then a splash screen appears.
- The original game file `public/index.html` is untouched. All changes go through `scripts/prepare.py` or the shell scripts.

## Done in this pass
1. **Watchdog** (`scripts/stream.sh`, live mode): FFmpeg and Chromium are restarted if they exit, with backoff (3 to 30 s) and a stop after 10 consecutive early exits. Events go to `runtime/watchdog.log`. Before this the stream simply ended on any hiccup.
2. **Render cap** (`scripts/prepare.py`): the game renders at the encoder FPS (30 or 60) while physics still runs at full rate. Tested: at 30 FPS the page renders 30 frames/s and updates physics 60 times/s. This halves canvas raster work at 30 FPS.
3. **Safer defaults**: 30 FPS and 9000k bitrate (was 60 FPS / 17000k) in `stream.sh` and `.env.example`. An existing `.env` or admin panel setting still wins, so machines already configured keep their old values until changed.
4. **FFmpeg input queue** raised from 64 to 512 to avoid input-queue blocking warnings and dropped frames.
5. **Chromium**: extra background features disabled, 8 s warm-up before capture (was 4 s, which can show a blank page on a slow start), and `CHROMIUM_EXTRA_FLAGS` / `BROWSER_WARMUP` env options for A/B tests.
6. **Tools**: `scripts/diagnose.sh` (read-only health report, hides the key) and `scripts/bench.sh` (A/B profiles with and without `--disable-gpu`).

## NOT verified (no SSH from the authoring sandbox)
- Nothing was measured on the Instabox machines. The sandbox had 1 core, so real encoder speed on 4 vCPU is unknown.
- Whether `--disable-gpu` helps is untested. `scripts/bench.sh` answers it.
- The likely cause of "stuck then splash" is not proven. Suspects, in order:
  1. Instabox limits: auto-pause after 30 min idle and a max runtime of 2 h (grows with use, up to 8 h). A pause or stop kills the stream. If stalls happen at regular times, this is it.
  2. Encoder not keeping up (`speed` below 1.0x or growing `drop=` in `runtime/encoder.log`), caused by Chromium software rendering sharing 4 vCPUs with x264.
  3. Network blips to YouTube, now recovered by the watchdog.
  4. Memory growth in Chromium over hours (check `free -m` and OOM lines).

## Next steps
1. Run `scripts/diagnose.sh` on each machine during or right after a stall and read the output.
2. Run `scripts/bench.sh` with the stream stopped. Pick the highest profile that keeps speed >= 0.99x with no drops. Set it in `.env` or the admin panel.
3. Note the time pattern of stalls and compare it with the Instabox limits above.
4. Only then consider 60 FPS or 1440p.
5. Not done: the cinematic layer and voice commentary from the earlier BattleVerse upgrade are NOT in this repo. Voice commentary cannot work in the headless server browser (no speech voices).

## Security
- SSH tokens and the YouTube stream key were pasted in chat. Regenerate the SSH tokens in Instabox and rotate the stream key if the chat is shared.
- Never commit `.env`; `diagnose.sh` hides the key.
