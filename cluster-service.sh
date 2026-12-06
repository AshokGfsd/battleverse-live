#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
ROOT="$PWD"
[[ $EUID != 0 ]] || { echo "Run as normal Instabox user"; exit 1; }
[[ "$(git branch --show-current)" == cluster-v3 ]] || { echo "Use cluster-v3"; exit 1; }
mkdir -p runtime/cluster/deploy recordings config
D=runtime/cluster/deploy
cmd="${1:-status}"
service=battleverse-cluster.service
status() {
  echo "===== MANAGED SERVICE ====="
  if [[ -f "$D/backend" ]] && [[ "$(cat "$D/backend")" == systemd ]]; then
    systemctl is-active "$service" || true
  elif command -v tmux >/dev/null && tmux has-session -t battleverse-managed 2>/dev/null; then echo "tmux: running"; else echo "Not running"; fi
  cat runtime/cluster/deploy-status.json 2>/dev/null || true
  echo
  if [[ -s runtime/cluster/preview.password ]]; then
    echo "Private HTTPS preview: port 8091"
    echo "Username: admin"
    printf 'Password: '; cat runtime/cluster/preview.password
    printf 'Worker pairing code: '; tailscale ip -4 | head -1 | tr -d '\n'; printf ':'; cat runtime/cluster/pair.token
  fi
  echo "Keep credentials private."
}
case "$cmd" in
status) status; exit 0;;
setup) ;;
*) echo "Usage: bash cluster-service.sh setup 1|2   OR   bash cluster-service.sh status"; exit 2;;
esac
role="${2:-}"
[[ "$role" == 1 || "$role" == 2 ]] || { echo "Select role: setup 1 or setup 2"; exit 2; }
if ! flock -n runtime/dual.lock true || ! flock -n runtime/stream.lock true; then
  echo "Existing cluster or stream is running. Do not stop a live stream for an update."
  echo "For first migration only: after the live ends, stop old cluster and preview terminals, then retry."
  exit 1
fi
for c in git python3 ffmpeg Xvfb xdpyinfo pactl pulseaudio tailscale flock; do command -v "$c" >/dev/null || { echo "Missing $c"; exit 1; }; done
if ! python3 -c 'import websocket' 2>/dev/null; then sudo -n apt-get update && sudo -n apt-get install -y python3-websocket; fi
if [[ "$role" == 1 ]]; then
  if command -v ss >/dev/null && ss -ltnH '( sport = :8090 or sport = :8091 )' | grep -q .; then echo "Stop old controller/preview gateway while idle first"; exit 1; fi
  host="$(tailscale ip -4 | head -1)"
  token=
else
  if [[ -s "$D/service.json" ]]; then
    read -rp "Reuse saved worker pairing? [Y/n] " reuse
  else reuse=n; fi
  if [[ "${reuse,,}" != n ]]; then
    read -r host token < <(python3 -c 'import json; d=json.load(open("runtime/cluster/deploy/service.json")); assert d["role"]==2; print(d["host"],d["token"])')
  else
    read -rsp "Controller pairing code: " pair; echo
    host="${pair%%:*}"; token="${pair#*:}"
  fi
  [[ "$token" =~ ^[A-Za-z0-9_-]{43}$ ]] || { echo "Invalid token"; exit 1; }
fi
[[ "$host" =~ ^100\.[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "Tailscale IPv4 required"; exit 1; }
BV_ROLE="$role" BV_HOST="$host" BV_TOKEN="$token" python3 - <<'PY'
import os,json
from pathlib import Path
p=Path("runtime/cluster/deploy/service.json")
tmp=p.with_suffix(".tmp");tmp.write_text(json.dumps({"role":int(os.environ["BV_ROLE"]),"host":os.environ["BV_HOST"],"token":os.environ["BV_TOKEN"]}));os.chmod(tmp,0o600);tmp.replace(p)
PY
# Persist via systemd where available, otherwise a detached tmux session.
if [[ "$(ps -p 1 -o comm=)" == systemd ]] && sudo -n true 2>/dev/null && [[ "$ROOT" =~ ^/[A-Za-z0-9_./-]+$ && "$(id -un)" =~ ^[A-Za-z0-9_-]+$ ]]; then
  user="$(id -un)"
  sudo -n tee "/etc/systemd/system/$service" >/dev/null <<EOF
[Unit]
Description=BattleVerse managed cluster
After=network-online.target tailscaled.service
Wants=network-online.target
[Service]
Type=simple
User=$user
WorkingDirectory=$ROOT
ExecStart=/usr/bin/python3 $ROOT/cluster-supervisor.py
Restart=on-failure
RestartSec=10
TimeoutStopSec=45
KillMode=mixed
[Install]
WantedBy=multi-user.target
EOF
  printf 'systemd\n' > "$D/backend"
  sudo -n systemctl daemon-reload
  sudo -n systemctl enable --now "$service"
else
  command -v tmux >/dev/null || { echo "Install tmux or enable systemd with passwordless sudo"; exit 1; }
  printf 'tmux\n' > "$D/backend"
  printf -v launch 'cd %q && exec python3 cluster-supervisor.py >>%q 2>&1' "$ROOT" "$ROOT/$D/supervisor.log"
  tmux new-session -d -s battleverse-managed "$launch"
fi
echo "Managed service started. Initial validation must pass before ports open."
echo "Use: bash cluster-service.sh status"
echo "After setup, only git pull --ff-only on both machines. Updates apply when idle."
