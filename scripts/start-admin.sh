#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOST="${1:-127.0.0.1}"

case "$HOST" in 127.0.0.1|0.0.0.0) ;; *) echo "Use localhost or trusted private HTTPS preview"; exit 2;; esac
if tmux has-session -t "=battleverse-admin" 2>/dev/null; then
  echo "Admin tmux session already exists. Attach with: tmux attach -t battleverse-admin"
  exit 0
fi
if ! command -v tmux >/dev/null; then echo "Install tmux first"; exit 1; fi
tmux new-session -d -s battleverse-admin -c "$ROOT" "exec python3 admin/server.py --host $HOST --port 8088"
echo "Admin launched in background. Inspect with: tmux attach -t battleverse-admin"
echo "Sign in with admin and password in runtime/admin.password after startup."
