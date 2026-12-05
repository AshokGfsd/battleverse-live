#!/usr/bin/env bash
# Native, single-machine baseline: no inter-machine video transport.
set -Eeuo pipefail
umask 077
cd "$(dirname "$0")"
[[ $EUID != 0 ]] || { echo "Run as your normal Linux user."; exit 1; }
N="${QUALITY_SECONDS:-30}"
[[ "$N" =~ ^[0-9]+$ ]] && ((10#$N>=15 && 10#$N<=120)) || { echo "QUALITY_SECONDS must be 15–120"; exit 1; }
N=$((10#$N))
mkdir -p runtime recordings
exec 8>runtime/dual.lock
flock -n 8 || { echo "Stop dual-node session first"; exit 1; }
flock -n runtime/stream.lock true || { echo "Stop current stream first"; exit 1; }
need=()
for cmd in ffmpeg ffprobe Xvfb xdpyinfo xvfb-run pactl pulseaudio python3 vmstat curl; do
  command -v "$cmd" >/dev/null || need+=("$cmd")
done
if (("${#need[@]}">0)); then
  sudo -n apt-get update
  sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y ffmpeg xvfb xauth x11-utils pulseaudio pulseaudio-utils python3 procps curl ca-certificates fonts-liberation
fi
TMP="$(mktemp -d)"
MON=
cleanup(){ if [[ -n "$MON" ]]; then kill "$MON" 2>/dev/null || true; wait "$MON" 2>/dev/null || true; fi; rm -rf "$TMP"; }
trap cleanup EXIT
BROWSER=
find_browser(){
  local name p
  for name in google-chrome google-chrome-stable chromium chromium-browser; do
    p="$(command -v "$name" || true)"; [[ -n "$p" ]] || continue
    rm -rf "$TMP/profile"
    if timeout -k 5 35 xvfb-run -a "$p" --headless --disable-dev-shm-usage --user-data-dir="$TMP/profile" --dump-dom about:blank >"$TMP/dom" 2>"$TMP/browser.log" && grep -q '<html' "$TMP/dom"; then BROWSER="$p"; return 0; fi
  done
  return 1
}
if ! find_browser; then
  sudo -n apt-get update
  if [[ "$(dpkg --print-architecture)" == amd64 ]]; then
    curl -fL --retry 3 --proto '=https' https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -o "$TMP/chrome.deb"
    chmod 755 "$TMP"; chmod 644 "$TMP/chrome.deb"
    sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y "$TMP/chrome.deb"
  else
    sudo -n env DEBIAN_FRONTEND=noninteractive apt-get install -y chromium
  fi
  find_browser || { tail -20 "$TMP/browser.log"; echo "No working sandbox-enabled browser"; exit 1; }
fi
OUT="$PWD/recordings/local-quality-$(date +%Y%m%d-%H%M%S)-$$"
mkdir "$OUT"
df -h .
avail="$(df -Pk . | awk 'END{print $4}')"
((avail > N*22000+262144)) || { echo "Insufficient disk for four test recordings"; exit 1; }
nproc
free -h
for profile in 1080p60 1440p60 4k30 4k60; do
  printf '\n===== %s AUDIO ON / NO NETWORK =====\n' "$profile"
  vmstat 1 >"$OUT/$profile.cpu" 8>&- & MON=$!
  start="$(date +%s)"
  if BATTLEVERSE_BENCH_AUDIO=on BATTLEVERSE_BENCH_PROFILE="$profile" BATTLEVERSE_BENCH_BROWSER="$BROWSER" BATTLEVERSE_BENCH_OUTPUT="$OUT/$profile.mp4" timeout -k 20 "$((N+90))" ./scripts/stream.sh preview "$N" 8>&- 2>&1 | tee "$OUT/$profile.log"; then rc=0; else rc=$?; fi
  elapsed="$(($(date +%s)-start))"
  kill "$MON" 2>/dev/null || true; wait "$MON" 2>/dev/null || true; MON=
  echo "$rc $elapsed" >"$OUT/$profile.exit"
  [[ ! -f runtime/browser.log ]] || cp runtime/browser.log "$OUT/$profile.browser.log"
  if [[ -f "$OUT/$profile.mp4" ]]; then
    ffprobe -v error -select_streams v:0 -count_frames -show_entries stream=width,height,avg_frame_rate,nb_read_frames,duration -of json "$OUT/$profile.mp4" >"$OUT/$profile.probe" || true
    ffmpeg -hide_banner -nostdin -i "$OUT/$profile.mp4" -vn -af volumedetect -f null - >"$OUT/$profile.audio" 2>&1 || true
  fi
done
python3 - "$OUT" "$N" <<'PY'
import json,sys,re,socket
from fractions import Fraction
from pathlib import Path
p=Path(sys.argv[1]); n=int(sys.argv[2]); report={"machine":socket.gethostname(),"seconds":n,"transport":"none, native local encode","profiles":{}}
for name,w,h,fps in [("1080p60",1080,1920,60),("1440p60",1440,2560,60),("4k30",2160,3840,30),("4k60",2160,3840,60)]:
    def read(suffix):
        f=p/(name+"."+suffix); return f.read_text(errors="replace") if f.exists() else ""
    lines=[l for l in read("log").splitlines() if re.search(r"frame=\s*\d+",l)]
    last=lines[-1] if lines else ""
    def num(pattern,default=None,text=last):
        m=re.search(pattern,text); return float(m.group(1)) if m else default
    dup=num(r"\bdup=\s*(\d+)",0 if lines else None); drop=num(r"\bdrop=\s*(\d+)",0 if lines else None)
    speed=num(r"speed=\s*([\d.]+)x")
    peak=num(r"max_volume:\s*(-?[\d.]+)\s*dB",text=read("audio"))
    rc,elapsed=map(int,read("exit").split())
    try:
        v=json.loads(read("probe"))["streams"][0]; frames=int(v["nb_read_frames"]); dur=float(v["duration"])
        valid=rc==0 and (v["width"],v["height"])==(w,h) and float(Fraction(v["avg_frame_rate"]))==fps and frames==n*fps and abs(dur-n)<.1
    except (ValueError,KeyError,IndexError,ZeroDivisionError):
        valid=False; frames=0; dur=None
    rows=[]; idx=None
    for l in read("cpu").splitlines():
        a=l.split()
        if "st" in a: idx=a.index("st")
        elif idx is not None and len(a)>idx and all(x.isdigit() for x in a): rows.append(int(a[idx]))
    rows=rows[1:]; steal=round(sum(rows)/len(rows),2) if rows else None
    passed=valid and speed is not None and speed>=.95 and dup is not None and drop is not None and dup/max(frames,1)<=.01 and drop/max(frames,1)<=.01 and elapsed<=n+15 and peak is not None and peak>-60 and (steal is None or steal<=10)
    report["profiles"][name]={"status":"PASS" if passed else "WARNING" if valid else "FAIL","frames":frames,"duration":dur,"dup":dup,"drop":drop,"speed":speed,"audio_peak_db":peak,"elapsed_seconds":elapsed,"cpu_steal_pct":steal}
report["highest_passed"]=next((k for k in reversed(report["profiles"]) if report["profiles"][k]["status"]=="PASS"),None)
body=json.dumps(report,indent=2)+"\n"
(p/"report.json").write_text(body); Path("runtime/local-quality-report.json").write_text(body); print(body)
PY
echo "Local quality report: $OUT/report.json"
echo "No live stream started. This is an encoder/capture benchmark, not a browser FPS or long-duration guarantee."
