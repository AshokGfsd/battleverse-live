# HANDOFF (branch cluster-v3): stability pass

Read this first. Written for the next agent; the owner runs two Instabox machines (4 vCPU, 8 GiB, no GPU).

## Context
- cluster-v3 already has a controller + two workers, supervisor, failover, benchmark interlock and cinematic game. Do NOT add a restart loop inside `scripts/stream.sh`: `stream.sh` must exit when FFmpeg exits so the cluster supervisor can detect it and decide on failover. (A restart loop was written for `main` only.)
- Symptom: stream gets stuck now and then, then a splash screen appears. Root cause NOT proven.

## Changes in this patch (small, safe, default behaviour unchanged)
1. `scripts/stream.sh`: FFmpeg `-thread_queue_size` 64 -> 512 (fewer input-queue stalls). New optional env `CHROMIUM_EXTRA_FLAGS` (A/B test e.g. `--disable-gpu`) and `BROWSER_WARMUP` (default stays 4 s).
2. `scripts/prepare.py`: game renders no faster than `VIDEO_FPS` (30 or 60); physics unchanged. At the default 1080p60 this changes nothing; at a 30 FPS profile it halves canvas raster work and keeps browser render FPS equal to encoder FPS.
3. `scripts/diagnose.sh` (read-only, hides the key, shows CPU steal, encoder and cluster logs) and `scripts/bench.sh` (A/B profiles; needs the stream stopped, `stream.lock` prevents overlap).

## NOT verified
- Nothing measured on the Instabox machines (no SSH from the authoring sandbox, 1-core sandbox).
- `--disable-gpu` effect unknown. Run `scripts/bench.sh`.

## Suspects for stuck + splash (check in this order)
1. Instabox limits: auto-pause after 30 min idle, max runtime 2 h (grows to 8 h). The cluster README says an unreachable active node blocks takeover, so a paused or stopped machine ends the stream until the operator acts.
2. CPU steal on a shared VM (controller already tracks it) or encoder speed below 1.0x with growing `drop=`.
3. Network blips to YouTube.
4. Chromium memory growth over hours.

## Next steps
1. During or right after a stall run `scripts/diagnose.sh` on both machines and read encoder log, steal and cluster logs.
2. Note the stall times against the Instabox limits.
3. Run `scripts/bench.sh` with the stream stopped; try `1080p30` if `1080p60` cannot hold speed >= 0.99x.
4. Only then consider tuning supervisor thresholds.

## Security
SSH tokens and the stream key were pasted in chat. Regenerate the Instabox SSH tokens and rotate the stream key.
