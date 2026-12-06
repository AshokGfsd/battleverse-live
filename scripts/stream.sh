#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
ROOT="$PWD"
MODE="${1:-preview}"
case "$MODE" in preview|live) ;; *) echo 'Usage: scripts/stream.sh preview|live [preview-seconds]'; exit 2;; esac
if [[ -f .env ]]; then
  set -a; source .env; set +a
fi
# Benchmark overrides are process-local and never rewrite user settings.
case "${BATTLEVERSE_BENCH_AUDIO:-}" in
  "") ;;
  on|off)
    [[ "$MODE" == preview ]] || { echo "Benchmark only supports local preview"; exit 2; }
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
VIDEO_BITRATE="${VIDEO_BITRATE:-9000k}"
VIDEO_PRESET="${VIDEO_PRESET:-ultrafast}"
DISPLAY_NUMBER="${DISPLAY_NUMBER:-97}"
VIDEO_HEIGHT="${VIDEO_HEIGHT:-1920}"
VIDEO_FPS="${VIDEO_FPS:-30}"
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
else
  [[ "${2:-15}" =~ ^[1-9][0-9]*$ ]] || { echo 'Preview duration must be a positive integer'; exit 2; }
fi
for cmd in python3 Xvfb ffmpeg xdpyinfo flock; do command -v "$cmd" >/dev/null || { echo "Missing: $cmd"; exit 1; }; done
BROWSER="${CHROMIUM_BIN:-}"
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
python3 scripts/prepare.py >/dev/null
# Dedicated PulseAudio sink mixes browser sound effects and uploaded BGM.
if [[ "${AUDIO_SOURCE:-}" != silent ]] && command -v pactl >/dev/null && command -v pulseaudio >/dev/null; then
  pactl info >/dev/null 2>&1 || pulseaudio --start --exit-idle-time=-1 >/dev/null 2>&1 || true
  if [[ -z "${AUDIO_SOURCE:-}" || "${AUDIO_SOURCE:-}" == auto ]]; then
    SINK_MODULE=$(pactl load-module module-null-sink "sink_name=$SINK_NAME" rate=44100 channels=2 2>/dev/null || true)
    if [[ -n "$SINK_MODULE" ]]; then export PULSE_SINK="$SINK_NAME"; AUDIO_SOURCE="$SINK_NAME.monitor"; fi
  fi
fi
if [[ "${BATTLEVERSE_BENCH_AUDIO:-}" == on && -z "$SINK_MODULE" ]]; then echo "Benchmark audio ON requires a working PulseAudio sink"; exit 1; fi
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
EXTRA_FLAGS=(); [[ -z "${CHROMIUM_EXTRA_FLAGS:-}" ]] || read -r -a EXTRA_FLAGS <<<"$CHROMIUM_EXTRA_FLAGS"
start_browser() {
  "$BROWSER" --user-data-dir="$ROOT/runtime/chromium" --disable-dev-shm-usage --no-first-run --disable-extensions --disable-component-update --disable-sync --disable-breakpad --disable-background-networking --disable-features=Translate,MediaRouter --disk-cache-size=1 --no-default-browser-check --disable-session-crashed-bubble --disable-infobars --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows --autoplay-policy=no-user-gesture-required --window-position=0,0 "--window-size=$VIDEO_WIDTH,$VIDEO_HEIGHT" "${EXTRA_FLAGS[@]}" "${CDP_ARGS[@]}" --kiosk "file://$ROOT/runtime/broadcast.html" >>runtime/browser.log 2>&1 & BROWSER_PID=$!
  sleep "${BROWSER_WARMUP:-8}"
  kill -0 "$BROWSER_PID" 2>/dev/null || { echo 'Chromium exited; see runtime/browser.log'; return 1; }
}
start_browser || exit 1
if [[ -n "${AUDIO_SOURCE:-}" ]]; then AUDIO=(-f pulse -i "$AUDIO_SOURCE"); else AUDIO=(-f lavfi -i 'anullsrc=channel_layout=stereo:sample_rate=44100'); fi
BUF="$(( ${VIDEO_BITRATE%k} * 2 ))k"
# Bound uncompressed capture queue memory (4K BGR0 frame ~= 32 MiB).
VIDEO_QUEUE=$(( 268435456 / (VIDEO_WIDTH * VIDEO_HEIGHT * 4) ))
(( VIDEO_QUEUE >= 4 )) || VIDEO_QUEUE=4
(( VIDEO_QUEUE <= 64 )) || VIDEO_QUEUE=64
ARGS=(-hide_banner -nostdin -loglevel warning -stats -thread_queue_size "$VIDEO_QUEUE" -f x11grab -draw_mouse 0 -framerate "$VIDEO_FPS" -video_size "$SIZE" -i "$DISPLAY.0" -thread_queue_size 512 "${AUDIO[@]}" -map 0:v:0 -map 1:a:0 -c:v libx264 -preset "$VIDEO_PRESET" -pix_fmt yuv420p -r "$VIDEO_FPS" -g "$GOP" -keyint_min "$GOP" -sc_threshold 0 -b:v "$VIDEO_BITRATE" -minrate "$VIDEO_BITRATE" -maxrate "$VIDEO_BITRATE" -bufsize "$BUF" -x264-params 'nal-hrd=cbr:force-cfr=1' -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 128k -ar 44100 -ac 2)
if [[ "$MODE" == preview ]]; then
  ffmpeg "${ARGS[@]}" -t "${2:-15}" -movflags +faststart -y "${BATTLEVERSE_BENCH_OUTPUT:-recordings/preview.mp4}" & ENCODER_PID=$!
  wait "$ENCODER_PID"
  exit
fi
echo 'Starting explicitly requested YouTube output. Check YouTube Studio for ingestion health.'
# Watchdog: restart Chromium and/or FFmpeg if either exits, with backoff. Ctrl+C still stops everything.
fails=0
while true; do
  kill -0 "$BROWSER_PID" 2>/dev/null || { echo "$(date -Is) chromium exited; restarting" >>runtime/watchdog.log; start_browser || true; }
  t0=$SECONDS
  ffmpeg "${ARGS[@]}" -f flv "${YOUTUBE_RTMPS_URL:-rtmps://a.rtmps.youtube.com/live2}/${YOUTUBE_STREAM_KEY}" 2>>runtime/encoder.log & ENCODER_PID=$!
  wait "$ENCODER_PID" || true
  up=$((SECONDS - t0))
  if (( up > 120 )); then fails=0; else fails=$((fails + 1)); fi
  (( fails < 10 )) || { echo "$(date -Is) giving up after repeated early exits" | tee -a runtime/watchdog.log; exit 1; }
  delay=$((fails * 5)); (( delay >= 3 )) || delay=3; (( delay <= 30 )) || delay=30
  echo "$(date -Is) ffmpeg exited after ${up}s; restarting in ${delay}s" | tee -a runtime/watchdog.log
  sleep "$delay"
done
