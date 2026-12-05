#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
die(){ echo "ERROR: $*" >&2; exit 1; }
step(){ printf '\n===== %s =====\n' "$*"; }
trap 'echo "Deployment error at line $LINENO" >&2' ERR
[[ -r /etc/os-release ]] || die "Linux required."
. /etc/os-release
case " $ID ${ID_LIKE:-} " in *debian*|*ubuntu*) ;; *) die "Supported distributions: Debian/Ubuntu and apt-based derivatives.";; esac
N="${BENCHMARK_SECONDS:-60}"
PORT="${ADMIN_PORT:-8088}"
HOST="${ADMIN_HOST:-127.0.0.1}"
BRANCH="${DEPLOY_BRANCH:-main}"
[[ "$BRANCH" == main || "$BRANCH" == pre-audio ]] || die "Choose main or pre-audio."
[[ "$N" =~ ^[1-9][0-9]{1,2}$ ]] && ((N>=15 && N<=600)) || die "BENCHMARK_SECONDS: 15–600."
[[ "$PORT" =~ ^[1-9][0-9]{3,4}$ ]] && ((PORT>=1024 && PORT<=65535)) || die "Invalid ADMIN_PORT."
[[ "$HOST" == 127.0.0.1 || "$HOST" == 0.0.0.0 ]] || die "Invalid ADMIN_HOST."
[[ "$HOST" != 0.0.0.0 ]] || echo "WARNING: use only behind private HTTPS or a trusted VPN."
# Root bootstrap installs packages, then drops privileges permanently for the app.
PACKAGES=(ca-certificates curl git ffmpeg xvfb xauth x11-utils python3 python3-websocket util-linux tmux procps iproute2 fonts-liberation pulseaudio pulseaudio-utils)
if [[ $EUID == 0 ]]; then
  step "Root bootstrap: install packages"
  apt-get update
  DEBIAN_FRONTEND=noninteractive apt-get install -y "${PACKAGES[@]}"
  BOOT="$(mktemp -d /tmp/battleverse-bootstrap.XXXXXX)"
  trap 'rm -rf -- "$BOOT"' EXIT
  chmod 755 "$BOOT"
  if [[ "$(dpkg --print-architecture)" == amd64 ]]; then
    if ! command -v google-chrome >/dev/null && ! command -v google-chrome-stable >/dev/null; then
      curl -fL --retry 3 --proto '=https' https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -o "$BOOT/chrome.deb"
      chmod 644 "$BOOT/chrome.deb"
      DEBIAN_FRONTEND=noninteractive apt-get install -y "$BOOT/chrome.deb"
    fi
  elif ! command -v chromium >/dev/null; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y chromium
  fi
  APP_USER=battleverse
  if ! id "$APP_USER" >/dev/null 2>&1; then
    useradd --create-home --shell /bin/bash "$APP_USER"
  fi
  [[ "$(id -u "$APP_USER")" != 0 ]] || die "Application account cannot be root."
  APP_HOME="$(getent passwd "$APP_USER" | cut -d: -f6)"
  [[ -n "$APP_HOME" && -d "$APP_HOME" ]] || die "Application user has no home directory."
  DEFAULT_TARGET="$APP_HOME/battleverse-live"
  [[ "$BRANCH" != pre-audio ]] || DEFAULT_TARGET="$APP_HOME/battleverse-live-pre-audio"
  TARGET="${INSTALL_DIR:-$DEFAULT_TARGET}"
  [[ "$TARGET" == /* ]] || die "INSTALL_DIR must be an absolute path when running as root."
  install -m 700 -o "$APP_USER" -g "$(id -gn "$APP_USER")" "${BASH_SOURCE[0]}" "$BOOT/deploy.sh"
  step "Run application setup as $APP_USER (no sudo privileges granted)"
  echo "Install directory: $TARGET"
  cd "$APP_HOME"
  runuser -u "$APP_USER" -- env -i HOME="$APP_HOME" USER="$APP_USER" LOGNAME="$APP_USER" \
    PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    BATTLEVERSE_DEPS_READY=1 INSTALL_DIR="$TARGET" DEPLOY_BRANCH="$BRANCH" \
    BENCHMARK_SECONDS="$N" ADMIN_PORT="$PORT" ADMIN_HOST="$HOST" \
    bash "$BOOT/deploy.sh"
  exit 0
fi
if [[ "${BATTLEVERSE_DEPS_READY:-0}" != 1 ]]; then
  command -v sudo >/dev/null || die "sudo required (or run the installer as root)."
  sudo -v
  step "Install dependencies"
  sudo apt-get update
  sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y "${PACKAGES[@]}"
fi
HERE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
if [[ "${BATTLEVERSE_DEPS_READY:-0}" != 1 && -f "$HERE/scripts/stream.sh" && -f "$HERE/admin/server.py" ]]; then
  cd "$HERE"
elif [[ "${BATTLEVERSE_DEPS_READY:-0}" != 1 && -f scripts/stream.sh && -f admin/server.py ]]; then
  :
else
  TARGET="${INSTALL_DIR:-$HOME/battleverse-live}"
  if [[ ! -d "$TARGET/.git" ]]; then
    [[ ! -e "$TARGET" ]] || die "Install directory already exists and is not a checkout."
    mkdir -p "$(dirname "$TARGET")"
    git clone --branch "$BRANCH" https://github.com/AshokGfsd/battleverse-live.git "$TARGET"
  fi
  cd "$TARGET"
fi
ROOT="$PWD"
if [[ "${BATTLEVERSE_DEPS_READY:-0}" == 1 && "$(git branch --show-current)" != "$BRANCH" ]]; then die "Existing checkout is on another branch; choose a separate INSTALL_DIR."; fi
BRANCH="$(git branch --show-current)"
[[ "$BRANCH" == main || "$BRANCH" == pre-audio ]] || die "Use main or pre-audio."
[[ -f scripts/stream.sh && -f admin/server.py ]] || die "Invalid checkout."
grep -q BATTLEVERSE_BENCH_AUDIO scripts/stream.sh || die "Pull the latest branch before running this installer."
mkdir -p runtime recordings config
exec 8>runtime/deploy.lock
flock -n 8 || die "Deployment already running."
flock -n runtime/stream.lock true || die "Stop the active stream first."
WORK="$(mktemp -d)"
MONITOR=
cleanup(){ if [[ -n "$MONITOR" ]]; then kill "$MONITOR" 2>/dev/null || true; wait "$MONITOR" 2>/dev/null || true; fi; rm -rf -- "$WORK"; }
trap cleanup EXIT
step "Find sandbox-compatible browser"
BROWSER=
try_browser(){
  local bin="$1"
  [[ -x "$bin" ]] || return 1
  rm -rf "$WORK/profile"
  if timeout -k 5 35 xvfb-run -a "$bin" --headless --disable-dev-shm-usage \
    --user-data-dir="$WORK/profile" --dump-dom about:blank >"$WORK/dom" 2>"$WORK/browser.log" && grep -q '<html' "$WORK/dom"; then
    BROWSER="$bin"; return 0
  fi
  return 1
}
for name in google-chrome google-chrome-stable chromium chromium-browser; do
  bin="$(command -v "$name" || true)"
  if [[ -n "$bin" ]] && try_browser "$bin"; then break; fi
done
if [[ -z "$BROWSER" && "${BATTLEVERSE_DEPS_READY:-0}" != 1 ]]; then
  if [[ "$(dpkg --print-architecture)" == amd64 ]]; then
    curl -fL --retry 3 --proto '=https' https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb -o "$WORK/chrome.deb"
    chmod 755 "$WORK"; chmod 644 "$WORK/chrome.deb"
    sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y "$WORK/chrome.deb"
    chmod 700 "$WORK"
    try_browser "$(command -v google-chrome || true)" || true
  else
    sudo env DEBIAN_FRONTEND=noninteractive apt-get install -y chromium
    try_browser "$(command -v chromium || true)" || true
  fi
fi
if [[ -z "$BROWSER" ]]; then
  tail -20 "$WORK/browser.log" 2>/dev/null || true
  die "No working sandbox-enabled browser. Some ARM/Ubuntu containers require manual browser installation."
fi
"$BROWSER" --version
step "Configure browser and validate application"
[[ -f .env ]] || cp .env.example .env
chmod 600 .env
python3 - "$BROWSER" <<'PY'
import os,re,shlex,sys,tempfile
from pathlib import Path
p=Path(".env")
lines=[l for l in p.read_text().splitlines() if not re.match(r"^\s*(?:export\s+)?CHROMIUM_BIN\s*=",l)]
lines.append("CHROMIUM_BIN="+shlex.quote(sys.argv[1]))
fd,tmp=tempfile.mkstemp(dir=".",prefix=".env.deploy.")
try:
    with os.fdopen(fd,"w") as f: f.write("\n".join(lines)+"\n")
    os.replace(tmp,p)
finally:
    if os.path.exists(tmp): os.unlink(tmp)
PY
bash -n scripts/stream.sh
python3 -m py_compile scripts/prepare.py admin/server.py
python3 -c 'import websocket'
python3 -m unittest discover -s tests -v
printf 'CPU cores: '; nproc
free -h
df -h .
avail="$(df -Pk . | awk 'END{print $4}')"
((avail >= N*6000+262144)) || die "Not enough disk for two benchmark recordings."
STAMP="$(date +%Y%m%d-%H%M%S)-$$"
OUT="$ROOT/recordings/benchmark-$STAMP"
mkdir "$OUT"
# Preserve previous preview, even if a benchmark fails or is interrupted.
had_preview=0
if [[ -f recordings/preview.mp4 ]]; then
  mv recordings/preview.mp4 "$OUT/previous-preview.mp4"
  had_preview=1
fi
restore_preview(){
  cleanup
  if [[ -f "$OUT/previous-preview.mp4" ]]; then
    mv -f "$OUT/previous-preview.mp4" recordings/preview.mp4
  fi
}
trap restore_preview EXIT
for mode in off on; do
  step "Benchmark audio $mode: 1080x1920 / 60 FPS / 17 Mbps / ${N}s"
  vmstat 1 >"$OUT/$mode.cpu.log" 8>&- &
  MONITOR=$!
  if BATTLEVERSE_BENCH_AUDIO="$mode" timeout -k 20 "$((N+120))" ./scripts/stream.sh preview "$N" 8>&- 2>&1 | tee "$OUT/$mode.encoder.log"; then
    result=0
  else
    result=$?
  fi
  kill "$MONITOR" 2>/dev/null || true
  wait "$MONITOR" 2>/dev/null || true
  MONITOR=
  printf '%s\n' "$result" >"$OUT/$mode.exit"
  if [[ -f runtime/audio-source ]]; then cp runtime/audio-source "$OUT/$mode.source"; fi
  if [[ -f runtime/browser.log ]]; then cp runtime/browser.log "$OUT/$mode.browser.log"; fi
  if [[ -f recordings/preview.mp4 ]]; then
    mv recordings/preview.mp4 "$OUT/$mode.mp4"
    ffprobe -v error -select_streams v:0 -count_frames \
      -show_entries stream=codec_name,width,height,avg_frame_rate,nb_read_frames,duration \
      -of json "$OUT/$mode.mp4" >"$OUT/$mode.probe.json" || true
    ffmpeg -hide_banner -nostdin -i "$OUT/$mode.mp4" -vn -af volumedetect -f null - >"$OUT/$mode.audio.log" 2>&1 || true
  fi
done
if ((had_preview==0)) && [[ -f "$OUT/off.mp4" ]]; then
  cp "$OUT/off.mp4" recordings/preview.mp4
fi
step "Benchmark comparison"
python3 - "$OUT" "$N" "$BRANCH" <<'PY'
import json,re,sys
from pathlib import Path
from fractions import Fraction
out=Path(sys.argv[1]); seconds=int(sys.argv[2]); branch=sys.argv[3]
def read(name):
    p=out/name
    return p.read_text(errors="replace") if p.exists() else ""
def number(text,pat,default=None):
    m=re.search(pat,text)
    return float(m.group(1)) if m else default
def report(mode):
    log=read(mode+".encoder.log")
    lines=[l for l in log.splitlines() if re.search(r"frame=\s*\d+",l)]
    last=lines[-1] if lines else ""
    try:
        v=json.loads(read(mode+".probe.json"))["streams"][0]
        frames=int(v["nb_read_frames"]); fps=float(Fraction(v["avg_frame_rate"]))
        duration=float(v["duration"])
        valid=v["codec_name"]=="h264" and (v["width"],v["height"])==(1080,1920) and abs(fps-60)<.01 and abs(duration-seconds)<.1 and frames==seconds*60 and read(mode+".exit").strip()=="0"
    except (ValueError,KeyError,IndexError,ZeroDivisionError):
        frames=0; fps=None; duration=None; valid=False
    dup=number(last,r"\bdup=\s*(\d+)",0 if lines else None)
    drop=number(last,r"\bdrop=\s*(\d+)",0 if lines else None)
    speed=number(last,r"\bspeed=\s*([\d.]+)x")
    peak=number(read(mode+".audio.log"),r"max_volume:\s*(-?[\d.]+)\s*dB")
    source=read(mode+".source").strip() or None
    st=[]; idx=None
    for l in read(mode+".cpu.log").splitlines():
        a=l.split()
        if "st" in a: idx=a.index("st")
        elif idx is not None and len(a)>idx and all(x.isdigit() for x in a): st.append(int(a[idx]))
    st=st[1:]
    steal=round(sum(st)/len(st),2) if st else None
    # A measurable non-silent peak is required for audio ON.
    audio_ok=(source=="silent" and peak is not None and peak<=-80) if mode=="off" else (bool(source and source!="silent") and peak is not None and peak>-60)
    healthy=valid and audio_ok and speed is not None and speed>=.95 and dup is not None and drop is not None and dup/max(1,frames)<=.01 and drop/max(1,frames)<=.01 and (steal is None or steal<=10)
    return dict(status="PASS" if healthy else "WARNING" if valid else "FAIL",valid_video=valid,audio_verified=audio_ok,audio_source=source,peak_db=peak,fps=fps,frames=frames,duration=duration,duplicates=dup,drops=drop,duplicate_pct=round(100*dup/frames,3) if frames and dup is not None else None,drop_pct=round(100*drop/frames,3) if frames and drop is not None else None,speed=speed,cpu_steal_pct=steal)
off=report("off"); on=report("on")
r={"branch":branch,"audio_engine":"melody" if branch=="main" else "original legacy tones (benchmark only)","profile":"1080x1920 60fps 17000k ultrafast","seconds_per_test":seconds,"bgm":"disabled for comparison","audio_off":off,"audio_on":on}
for k in ("duplicate_pct","drop_pct","speed","cpu_steal_pct"):
    a,b=off[k],on[k]
    if a is not None and b is not None: r.setdefault("on_minus_off",{})[k]=round(b-a,4)
(out/"report.json").write_text(json.dumps(r,indent=2)+"\n")
Path("runtime/deploy-report.json").write_text(json.dumps(r,indent=2)+"\n")
print(json.dumps(r,indent=2))
if not off["valid_video"] and not on["valid_video"]: sys.exit("Both previews failed; inspect benchmark logs.")
if off["status"]!="PASS" or on["status"]!="PASS": print("WARNING: benchmark did not fully pass. Review before live streaming.")
PY
step "Start admin panel"
SESSION="battleverse-admin-$PORT"
check_admin(){
python3 - "$PORT" <<'PY'
import base64,sys,urllib.request
from pathlib import Path
try:
    password=Path("runtime/admin.password").read_text().strip()
    req=urllib.request.Request("http://127.0.0.1:"+sys.argv[1]+"/",headers={"Authorization":"Basic "+base64.b64encode(("admin:"+password).encode()).decode()})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=2) as r:
        assert r.status==200 and r.read()==Path("admin/index.html").read_bytes()
except Exception: sys.exit(1)
PY
}
if ! check_admin; then
  if tmux has-session -t "=$SESSION" 2>/dev/null; then die "Existing admin session unhealthy; inspect runtime/deploy-admin.log."; fi
  if ss -H -ltn "sport = :$PORT" | grep -q .; then die "Admin port is occupied; choose another ADMIN_PORT."; fi
  printf -v CMD 'umask 077; exec python3 admin/server.py --host %q --port %q >>runtime/deploy-admin.log 2>&1' "$HOST" "$PORT"
  tmux new-session -d -s "$SESSION" -c "$ROOT" "$CMD" 8>&-
  for ((i=0;i<20;i++)); do if check_admin; then break; fi; sleep 1; done
fi
check_admin || die "Admin health check failed."
step "Deployment complete"
echo "Branch: $BRANCH"
echo "Admin: http://127.0.0.1:$PORT (use private HTTPS port preview or SSH tunnel remotely)"
echo "Username: admin"
echo "Application Linux user: $(id -un)"
printf 'Password command: cd %q && cat runtime/admin.password\n' "$ROOT"
echo "Benchmark report: $OUT/report.json"
echo "Latest report: $ROOT/runtime/deploy-report.json"
echo "Audio OFF and ON recordings: $OUT"
echo "No YouTube stream started. Set stream key and start live explicitly."
echo "Panel runs in tmux while machine is running; no automatic reboot startup."
