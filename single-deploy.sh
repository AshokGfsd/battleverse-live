#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
[[ $EUID != 0 ]] || { echo "Run as normal Instabox user, not root."; exit 1; }
sudo -n true || { echo "Passwordless sudo needed for dependencies."; exit 1; }
ROOT="$HOME/battleverse-cluster-single"
if [[ -e "$ROOT" && ! -d "$ROOT/.git" ]]; then echo "Install path exists; refusing overwrite."; exit 1; fi
if [[ ! -d "$ROOT/.git" ]]; then
  git clone --branch cluster-v3-single https://github.com/AshokGfsd/battleverse-live.git "$ROOT"
fi
cd "$ROOT"
[[ "$(git branch --show-current)" == cluster-v3-single ]] || { echo "Unexpected branch"; exit 1; }
git pull --ff-only
sudo -n apt-get update
sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y ffmpeg xvfb xauth x11-utils python3 python3-websocket pulseaudio pulseaudio-utils dbus util-linux tmux procps iproute2 ca-certificates curl fonts-liberation
if ! command -v google-chrome >/dev/null && ! command -v chromium >/dev/null; then
  if [[ "$(dpkg --print-architecture)" == amd64 ]]; then
    D="$(mktemp -d)"; trap 'rm -rf "$D"' EXIT; chmod 755 "$D"
    curl -fL --retry 3 https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -o "$D/chrome.deb"
    chmod 644 "$D/chrome.deb"
    sudo -n apt-get install -y "$D/chrome.deb"
  else sudo -n apt-get install -y chromium; fi
fi
bash -n cluster-service.sh
bash -n scripts/stream.sh
python3 -m unittest discover -s tests -p 'test_*.py'
if [[ -f runtime/cluster/deploy/backend ]]; then
  backend="$(cat runtime/cluster/deploy/backend)"
  if { [[ "$backend" == systemd ]] && systemctl is-active --quiet battleverse-cluster-single.service; } || { [[ "$backend" == tmux ]] && tmux has-session -t '=battleverse-single-managed' 2>/dev/null; }; then
    echo "Managed service already running; update applies when idle."
    bash cluster-service.sh status
    exit 0
  fi
fi
bash cluster-service.sh setup 1
for _ in {1..90}; do
  if [[ -s runtime/cluster/preview.password ]] && python3 - <<'PY'
import urllib.request,base64,json
from pathlib import Path
try:
    p=Path("runtime/cluster/preview.password").read_text().strip()
    req=urllib.request.Request("http://127.0.0.1:8091/api/status",headers={"Authorization":"Basic "+base64.b64encode(("admin:"+p).encode()).decode()})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=2) as r:
        s=json.load(r)
        assert s["required_workers"]==1 and len(s["nodes"])==1 and all(n["online"] for n in s["nodes"].values())
except Exception:raise SystemExit(1)
PY
  then bash cluster-service.sh status; echo "Studio available at private HTTPS port 8091."; echo "No live output started."; exit 0; fi
  sleep 1
done
echo "Service not yet healthy. Inspect runtime/cluster/deploy/validation.log and supervisor logs."
exit 1
