#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID != 0 ]] || { echo "Run as normal Instabox user (not root)."; exit 1; }
cd "$(dirname "$0")"
[[ "$(git branch --show-current)" == cluster-v3 ]] || { echo "Use cluster-v3 branch"; exit 1; }
mkdir -p runtime/cluster recordings
python3 -m py_compile cluster.py cluster-preview.py scripts/prepare.py ai_director.py cinematic_config.py
if ! python3 -c "import websocket" >/dev/null 2>&1; then
  sudo -n apt-get update && sudo -n apt-get install -y python3-websocket
fi
python3 -m unittest discover -s tests -p test_cluster.py
python3 -m unittest discover -s tests -p test_studio.py
python3 -m unittest discover -s tests -p test_ai_director.py
python3 -m unittest discover -s tests -p test_live_controls.py
python3 -m unittest discover -s tests -p test_cinematic.py
bash -n scripts/stream.sh
exec 8>runtime/dual.lock
flock -n 8 || { echo "Stop the existing dual-node/relay session first."; exit 1; }
for c in python3 ffmpeg Xvfb xdpyinfo pactl pulseaudio tailscale; do command -v "$c" >/dev/null || { echo "Missing $c; run existing deploy/quality-check setup first."; exit 1; }; done
IP="$(tailscale ip -4 | head -1)"
[[ "$IP" == 100.* ]] || { echo "Connect to same Tailscale account first"; exit 1; }
printf 'BattleVerse Cluster V3\n1. Controller + worker (Machine 1, start first)\n2. Worker (Machine 2)\nChoose [1/2]: '
read -r role
case "$role" in
1)
  flock -n runtime/stream.lock true || { echo "Stop existing stream first"; exit 1; }
  python3 cluster.py controller "$IP" & C=$!
  W=
  trap '[[ -z "$W" ]] || kill "$W" 2>/dev/null || true; kill "$C" 2>/dev/null || true; wait || true' EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  for _ in {1..50}; do [[ -s runtime/cluster/pair.token ]] && break; kill -0 "$C" || exit 1; sleep .2; done
  BV_CLUSTER_TOKEN="$(cat runtime/cluster/pair.token)" python3 cluster.py worker "$IP" & W=$!
  wait -n "$C" "$W"
  ;;
2)
  flock -n runtime/stream.lock true || { echo "Stop existing stream first"; exit 1; }
  read -rsp "Paste controller pairing code: " pair; echo
  host="${pair%%:*}"; token="${pair#*:}"
  [[ "$host" =~ ^100\.[0-9]+\.[0-9]+\.[0-9]+$ && "$token" =~ ^[A-Za-z0-9_-]{43}$ ]] || { echo "Invalid pairing code"; exit 1; }
  BV_CLUSTER_TOKEN="$token" python3 cluster.py worker "$host"
  ;;
*) echo "Invalid role"; exit 1;;
esac
