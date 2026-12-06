# 4K60 sustained-stall investigation

The previous 512-packet x11grab queue could theoretically hold ~15.82 GiB at 2160x3840 BGR0. This release bounds the video queue by an approximate 512 MiB raw-packet budget (16 at 4K, 64 at 1080p), audio queue 128. This is risk reduction, not proof of the stall cause. Smaller queues may expose genuine producer/consumer overload sooner. No change to audio backend, resolution, 60 FPS, 50 Mbps, encoder preset, or game.

Pull on both managed nodes; changes take effect after current live ends and both are idle. Run on active worker during a stall: python3 scripts/live-health.py 120. It is read-only, prints numeric metrics only and avoids credentials/raw logs. Browser FPS requires the current media telemetry hook and local CDP port. Low encoder FPS with high steal suggests shared-host contention; declining available RAM and swap activity suggest memory pressure; growing TCP send queue suggests output backpressure; low browser FPS while encoder holds 60 FPS suggests duplicated visual frames. None alone proves root cause. Actual two-node long-duration validation remains required.

## Optional network A/B test

4k60-40 retains native 2160x3840 at 60 FPS but reduces H.264 target bitrate to 40 Mbps. Original 50 Mbps profile remains available and the default stays unchanged. This reduces network demand, not canvas work; there may be additional compression artifacts. Compare unlisted tests of at least 15 minutes on the same node with identical game/audio settings. Do not switch profiles during an active stream. Sustained network send queues and low browser FPS require independent diagnosis; no guarantee of 60 unique frames. 
