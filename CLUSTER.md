# BattleVerse Cluster V3 — Phase 1

Experimental, private Tailscale controller + two direct-stream workers. No FFV1 or relay video path. Both machines must already have the dependencies from the existing BattleVerse setup. Stop all external encoders before using this branch.

On each existing battleverse-dual checkout:
```bash
cd ~/battleverse-dual && git fetch origin cluster-v3 && git switch cluster-v3 && bash cluster.sh
```
Machine 1: role 1. Machine 2: role 2, paste pairing code. Open the controller's private Tailscale URL (HTTP basic authentication; transport encrypted by Tailscale). Do not publicly expose port 8090. Wait for both idle workers and three healthy heartbeat samples. Explicitly start one stream from the dashboard. Stream key kept in process memory, sent over the private tailnet to the active worker only. Local privileged processes can inspect FFmpeg arguments; do not share raw encoder logs. Both terminal sessions must stay running.

The controller chooses low-steal healthy workers, detects sustained high steal or interval duplicate/drop/FPS degradation, and switches only after an acknowledged process-group shutdown. Worker lease expires if controller communication fails. Unreachable active node blocks takeover; operator must restore connectivity and confirm shutdown. Controller is a single point of failure; restart never auto-starts. Short outage and game restart on failover expected. No resolution downgrade. Shared exported roster JSON can be uploaded while idle. Existing game and admin UI remain unchanged. Audio/BGM use local configuration, game state is not synchronized. CPU/FPS stats are sampled, not actual unique rendered frame measurement. AI live chat, commentary, highlight/Shorts generation, automatic reboot persistence and redundant controller are not implemented. Do not use for unattended public live until tested on actual nodes.

