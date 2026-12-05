#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
ROOT="$PWD"
MODE="${1:-preview}"
case "$MODE" in preview|live|relay) ;; *) echo 'Usage: scripts/stream.sh preview|live|relay [seconds; relay 0=continuous]' >&2; exit 2;; esac
if [[ "${BATTLEVERSE_CLUSTER:-0}" != 1 && -f .env ]]; then
  set -a; source .env; set +a
fi
# Benchmark overrides are process-local and never rewrite user settings.
case "${BATTLEVERSE_BENCH_AUDIO:-}" in
  "") ;;
  on|off)
    [[ "$MODE" == preview || "$MODE" == relay ]] || { echo "Benchmark only supports preview or private relay" >&2; exit 2; }
    VIDEO_PRESET=ultrafast
    case "${BATTLEVERSE_BENCH_PROFILE:-1080p60}" in
      1080p60) VIDEO_BITRATE=17000k; VIDEO_HEIGHT=1920; VIDEO_FPS=60;;
      1440p60) VIDEO_BITRATE=34000k; VIDEO_HEIGHT=2560; VIDEO_FPS=60;;
      4k30) VIDEO_BITRATE=42000k; VIDEO_HEIGHT=3840; VIDEO_FPS=30;;
      4k60) VIDEO_BITRATE=50000k; VIDEO_HEIGHT=3840; VIDEO_FPS=60;;
      *) echo "Invalid benchmark profile"; exit 2;;
    esac
    export BATTLEVERSE_BENCH_AUDIO VIDEO_HEIGHT VIDEO_FPS
    if [[ "$BATTLEVERSE_BENCH_AUDIO" == off ]]; then AUDIO_SOURCE=silent; else AUDIO_SOURCE=auto; fi
    ;;
  *) echo "Invalid benchmark audio mode"; exit 2;;
esac
VIDEO_BITRATE="${VIDEO_BITRATE:-17000k}"
VIDEO_PRESET="${VIDEO_PRESET:-ultrafast}"
DISPLAY_NUMBER="${DISPLAY_NUMBER:-97}"
VIDEO_HEIGHT="${VIDEO_HEIGHT:-1920}"
VIDEO_FPS="${VIDEO_FPS:-60}"
case "$VIDEO_HEIGHT" in 1280) VIDEO_WIDTH=720;; 1920) VIDEO_WIDTH=1080;; 2560) VIDEO_WIDTH=1440;; 3840) VIDEO_WIDTH=2160;; *) echo "Invalid VIDEO_HEIGHT"; exit 2;; esac
[[ "$VIDEO_FPS" == 30 || "$VIDEO_FPS" == 60 ]] || { echo "Invalid VIDEO_FPS"; exit 2; }
export VIDEO_HEIGHT VIDEO_FPS
SIZE="${VIDEO_WIDTH}x${VIDEO_HEIGHT}"
GOP=$((VIDEO_FPS * 2))
[[ "$DISPLAY_NUMBER" =~ ^[0-9]+$ ]] || exit 2
[[ "$VIDEO_BITRATE" =~ ^[1-9][0-9]*k$ ]] || { echo 'VIDEO_BITRATE must be in kbit/s, e.g. 17000k'; exit 2; }
if [[ "$MODE" == live ]]; then
  [[ -n "${YOUTUBE_STREAM_KEY:-}" ]] || { echo 'Set YOUTUBE_STREAM_KEY in .env first'; exit 2; }
  [[ "${YOUTUBE_RTMPS_URL:-rtmps://a.rtmps.youtube.com/live2}" =~ ^rtmps://[a-zA-Z0-9.-]+(:[0-9]+)?/live2/?$ ]] || { echo 'Invalid RTMPS URL'; exit 2; }
elif [[ "$MODE" == relay ]]; then
  [[ "${2:-0}" =~ ^(0|[1-9][0-9]*)$ ]] || { echo "Invalid relay duration" >&2; exit 2; }
else
  [[ "${2:-15}" =~ ^[1-9][0-9]*$ ]] || { echo 'Preview duration must be a positive integer'; exit 2; }
fi
for cmd in python3 Xvfb ffmpeg xdpyinfo flock; do command -v "$cmd" >/dev/null || { echo "Missing: $cmd"; exit 1; }; done
BROWSER="${CHROMIUM_BIN:-}"
if [[ -n "${BATTLEVERSE_BENCH_AUDIO:-}" && -n "${BATTLEVERSE_BENCH_BROWSER:-}" ]]; then BROWSER="$BATTLEVERSE_BENCH_BROWSER"; fi
if [[ -z "$BROWSER" ]]; then BROWSER="$(command -v google-chrome || command -v chromium || command -v chromium-browser || true)"; fi
[[ -n "$BROWSER" ]] || { echo 'Install Chromium'; exit 1; }
mkdir -p runtime recordings
exec 9>runtime/stream.lock
flock -n 9 || { echo 'A stream is already running'; exit 1; }
export DISPLAY=":$DISPLAY_NUMBER"
if xdpyinfo >/dev/null 2>&1; then echo 'Display already in use; choose another DISPLAY_NUMBER'; exit 1; fi
XVFB_PID= BROWSER_PID= ENCODER_PID= SINK_MODULE=
SINK_NAME="battleverse_${DISPLAY_NUMBER}"
cleanup() {
  for pid in "$ENCODER_PID" "$BROWSER_PID" "$XVFB_PID"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi
  done
  if [[ -n "$SINK_MODULE" ]]; then pactl unload-module "$SINK_MODULE" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
BGM_FILE=
BGM_VOLUME=0
if [[ "${BATTLEVERSE_CLUSTER:-0}" == 1 ]]; then
  read -r BGM_ENABLED BGM_VOLUME < <(python3 - <<'PY'
import json,os
with open(os.environ["BATTLEVERSE_CLUSTER_AUDIO"]) as f: a=json.load(f)
v=float(a["bgm_volume"])
if not 0<=v<=1: raise SystemExit("Invalid BGM volume")
print(int(a["bgm_enabled"] is True),v)
PY
)
  if [[ "$BGM_ENABLED" == 1 ]]; then
    BGM_FILE="$ROOT/runtime/cluster-bgm.mp3"
    [[ -s "$BGM_FILE" ]] || { echo "BGM enabled but MP3 missing"; exit 1; }
    ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$BGM_FILE" | grep -qx mp3 || { echo "Invalid BGM MP3 audio"; exit 1; }
    export BATTLEVERSE_EXTERNAL_BGM=1
  fi
fi
python3 scripts/prepare.py >/dev/null
# Dedicated PulseAudio sink mixes browser sound effects and uploaded BGM.
if [[ "${AUDIO_SOURCE:-}" != silent ]] && command -v pactl >/dev/null && command -v pulseaudio >/dev/null; then
  pactl info >/dev/null 2>&1 || pulseaudio --start --exit-idle-time=-1 >/dev/null 2>&1 || true
  if [[ -z "${AUDIO_SOURCE:-}" || "${AUDIO_SOURCE:-}" == auto ]]; then
    SINK_MODULE=$(pactl load-module module-null-sink "sink_name=$SINK_NAME" rate=44100 channels=2 2>/dev/null || true)
    if [[ -n "$SINK_MODULE" ]]; then export PULSE_SINK="$SINK_NAME"; AUDIO_SOURCE="$SINK_NAME.monitor"; fi
  fi
fi
if [[ ( "${BATTLEVERSE_BENCH_AUDIO:-}" == on || "${BATTLEVERSE_CLUSTER:-0}" == 1 ) && -z "$SINK_MODULE" ]]; then echo "Benchmark audio ON requires a working PulseAudio sink"; exit 1; fi
if [[ "${AUDIO_SOURCE:-}" == auto || "${AUDIO_SOURCE:-}" == silent ]]; then AUDIO_SOURCE=; fi
printf "%s\n" "${AUDIO_SOURCE:-silent}" > runtime/audio-source
Xvfb "$DISPLAY" -screen 0 "${SIZE}x24" -nolisten tcp >runtime/xvfb.log 2>&1 & XVFB_PID=$!
for i in {1..50}; do xdpyinfo >/dev/null 2>&1 && break; sleep .1; done
xdpyinfo >/dev/null 2>&1 || { echo 'Virtual display startup failed'; exit 1; }
# Optional local-only Chromium control for the admin console.
CDP_ARGS=()
if [[ -n "${BATTLEVERSE_CDP_PORT:-}" ]]; then
  [[ "$BATTLEVERSE_CDP_PORT" =~ ^[0-9]{4,5}$ ]] || { echo "Invalid browser control port"; exit 2; }
  CDP_ARGS=(--remote-debugging-address=127.0.0.1 "--remote-debugging-port=$BATTLEVERSE_CDP_PORT")
fi

# Use a dedicated non-root Linux user; Chromium sandbox remains enabled.
"$BROWSER" --user-data-dir="$ROOT/runtime/chromium" --disable-dev-shm-usage --no-first-run --no-default-browser-check --disable-session-crashed-bubble --disable-infobars --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows --autoplay-policy=no-user-gesture-required --window-position=0,0 "--window-size=$VIDEO_WIDTH,$VIDEO_HEIGHT" "${CDP_ARGS[@]}" --kiosk "file://$ROOT/runtime/broadcast.html" >runtime/browser.log 2>&1 & BROWSER_PID=$!
sleep 4
kill -0 "$BROWSER_PID" 2>/dev/null || { echo 'Chromium exited; see runtime/browser.log'; exit 1; }
if [[ -n "${AUDIO_SOURCE:-}" ]]; then AUDIO=(-f pulse -i "$AUDIO_SOURCE"); else AUDIO=(-f lavfi -i 'anullsrc=channel_layout=stereo:sample_rate=44100'); fi
BGM_INPUT=()
AUDIO_MAP=(-map 1:a:0)
AUDIO_PATH=pulse
[[ -n "${AUDIO_SOURCE:-}" ]] || AUDIO_PATH=silent
if [[ -n "$BGM_FILE" ]]; then
  BGM_INPUT=(-thread_queue_size 64 -stream_loop -1 -re -i "$BGM_FILE")
  AUDIO_MAP=(-filter_complex "[1:a]aresample=44100,aformat=channel_layouts=stereo[sfx];[2:a]aresample=44100,aformat=channel_layouts=stereo,volume=$BGM_VOLUME[bgm];[sfx][bgm]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95:level=0[aout]" -map '[aout]')
  AUDIO_PATH=ffmpeg-mix
fi
printf '%s\n' "$AUDIO_PATH" > runtime/audio-path
BUF="$(( ${VIDEO_BITRATE%k} * 2 ))k"
ARGS=(-hide_banner -nostdin -loglevel warning -stats -thread_queue_size 64 -f x11grab -draw_mouse 0 -framerate "$VIDEO_FPS" -video_size "$SIZE" -i "$DISPLAY.0" -thread_queue_size 64 "${AUDIO[@]}" "${BGM_INPUT[@]}" -map 0:v:0 "${AUDIO_MAP[@]}" -c:v libx264 -preset "$VIDEO_PRESET" -pix_fmt yuv420p -r "$VIDEO_FPS" -g "$GOP" -keyint_min "$GOP" -sc_threshold 0 -b:v "$VIDEO_BITRATE" -minrate "$VIDEO_BITRATE" -maxrate "$VIDEO_BITRATE" -bufsize "$BUF" -x264-params 'nal-hrd=cbr:force-cfr=1' -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 128k -ar 44100 -ac 2)
if [[ "$MODE" == preview ]]; then
  ffmpeg "${ARGS[@]}" -t "${2:-15}" -movflags +faststart -y "${BATTLEVERSE_BENCH_OUTPUT:-recordings/preview.mp4}" & ENCODER_PID=$!
elif [[ "$MODE" == relay ]]; then
  LIMIT=()
  if [[ "${2:-0}" != 0 ]]; then LIMIT=(-t "$2"); fi
  ffmpeg "${ARGS[@]}" "${LIMIT[@]}" -f mpegts -mpegts_flags +resend_headers -muxdelay 0 -muxpreload 0 pipe:1 & ENCODER_PID=$!
else
  echo 'Starting explicitly requested YouTube output. Check YouTube Studio for ingestion health.'
  ffmpeg "${ARGS[@]}" -f flv "${YOUTUBE_RTMPS_URL:-rtmps://a.rtmps.youtube.com/live2}/${YOUTUBE_STREAM_KEY}" 2>runtime/encoder.log & ENCODER_PID=$!
fi
wait "$ENCODER_PID"
