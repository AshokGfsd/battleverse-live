#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
[[ $EUID != 0 ]] || { echo "Run as normal Instabox user"; exit 1; }
[[ "$(git branch --show-current)" == cluster-v3-single ]] || { echo "Use cluster-v3-single"; exit 1; }
# Check idle before installing or synthesizing (voice generator also holds an idle fence).
python3 - <<'PY'
from pathlib import Path
import base64,urllib.request,json
p=Path("runtime/cluster/admin.password").read_text().strip()
req=urllib.request.Request("http://127.0.0.1:8090/api/status",headers={"Authorization":"Basic "+base64.b64encode(("admin:"+p).encode()).decode()})
with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=5) as r:s=json.load(r)
if s.get("active") or s.get("desired") or s.get("benchmark_running") or s.get("updating"):raise SystemExit("Stop stream and wait for idle service.")
PY
if [[ ! -x runtime/commentary-venv/bin/python ]]; then
  sudo -n apt-get install -y python3-venv espeak-ng libsndfile1
  python3 -m venv runtime/commentary-venv
  runtime/commentary-venv/bin/pip install --no-cache-dir kokoro-onnx soundfile
fi
mkdir -p runtime/commentary-model
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.1
for f in kokoro-v1.0.int8.onnx voices-v1.0.bin; do
  if [[ ! -s runtime/commentary-model/$f ]]; then
    curl --fail --location --retry 3 "$base/$f" -o "runtime/commentary-model/$f.tmp"
    mv "runtime/commentary-model/$f.tmp" "runtime/commentary-model/$f"
  fi
done
OMP_NUM_THREADS=2 OPENBLAS_NUM_THREADS=2 runtime/commentary-venv/bin/python commentary_bank.py --voice "${1:-am_fenrir}"
