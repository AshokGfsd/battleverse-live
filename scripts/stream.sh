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
    VIDEO_BITRATE=17000k; VIDEO_PRESET=ultrafast; VIDEO_HEIGHT=1920; VIDEO_FPS=60
    export BATTLEVERSE_BENCH_AUDIO VIDEO_HEIGHT VIDEO_FPS
    if [[ "$BATTLEVERSE_BENCH_AUDIO" == off ]]; then AUDIO_SOURCE=silent; else AUDIO_SOURCE=auto; fi
    ;;
  *) echo "Invalid benchmark audio mode"; exit 2;;
esac
VIDEO_BITRATE="${VIDEO_BITRATE:-17000k}"
VIDEO_PRESET="${VIDEO_PRESET:-ultrafast}"
DISPLAY_NUMBER="${DISPLAY_NUMBER:-97}"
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
# Legacy tones are enabled only for an explicitly requested audio benchmark.
if [[ "${BATTLEVERSE_BENCH_AUDIO:-}" == on ]]; then
  pactl info >/dev/null 2>&1 || pulseaudio --start --exit-idle-time=-1
  SINK_NAME="battleverse_${DISPLAY_NUMBER}"
  SINK_MODULE="$(pactl load-module module-null-sink "sink_name=$SINK_NAME" rate=44100 channels=2)"
  [[ -n "$SINK_MODULE" ]] || { echo "PulseAudio sink creation failed"; exit 1; }
  export PULSE_SINK="$SINK_NAME"
  AUDIO_SOURCE="$SINK_NAME.monitor"
elif [[ "${AUDIO_SOURCE:-}" == silent ]]; then AUDIO_SOURCE=; fi
printf '%s\n' "${AUDIO_SOURCE:-silent}" >runtime/audio-source
Xvfb "$DISPLAY" -screen 0 1080x1920x24 -nolisten tcp >runtime/xvfb.log 2>&1 & XVFB_PID=$!
for i in {1..50}; do xdpyinfo >/dev/null 2>&1 && break; sleep .1; done
xdpyinfo >/dev/null 2>&1 || { echo 'Virtual display startup failed'; exit 1; }
# Optional local-only Chromium control for the admin console.
CDP_ARGS=()
if [[ -n "${BATTLEVERSE_CDP_PORT:-}" ]]; then
  [[ "$BATTLEVERSE_CDP_PORT" =~ ^[0-9]{4,5}$ ]] || { echo "Invalid browser control port"; exit 2; }
  CDP_ARGS=(--remote-debugging-address=127.0.0.1 "--remote-debugging-port=$BATTLEVERSE_CDP_PORT")
fi

# Use a dedicated non-root Linux user; Chromium sandbox remains enabled.
"$BROWSER" --user-data-dir="$ROOT/runtime/chromium" --disable-dev-shm-usage --no-first-run --no-default-browser-check --disable-session-crashed-bubble --disable-infobars --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows --autoplay-policy=no-user-gesture-required --window-position=0,0 --window-size=1080,1920 "${CDP_ARGS[@]}" --kiosk "file://$ROOT/runtime/broadcast.html" >runtime/browser.log 2>&1 & BROWSER_PID=$!
sleep 4
kill -0 "$BROWSER_PID" 2>/dev/null || { echo 'Chromium exited; see runtime/browser.log'; exit 1; }
if [[ -n "${AUDIO_SOURCE:-}" ]]; then AUDIO=(-f pulse -i "$AUDIO_SOURCE"); else AUDIO=(-f lavfi -i 'anullsrc=channel_layout=stereo:sample_rate=44100'); fi
BUF="$(( ${VIDEO_BITRATE%k} * 2 ))k"
ARGS=(-hide_banner -nostdin -loglevel warning -stats -thread_queue_size 64 -f x11grab -draw_mouse 0 -framerate 60 -video_size 1080x1920 -i "$DISPLAY.0" -thread_queue_size 64 "${AUDIO[@]}" -map 0:v:0 -map 1:a:0 -c:v libx264 -preset "$VIDEO_PRESET" -pix_fmt yuv420p -r 60 -g 120 -keyint_min 120 -sc_threshold 0 -b:v "$VIDEO_BITRATE" -minrate "$VIDEO_BITRATE" -maxrate "$VIDEO_BITRATE" -bufsize "$BUF" -x264-params 'nal-hrd=cbr:force-cfr=1' -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 128k -ar 44100 -ac 2)
if [[ "$MODE" == preview ]]; then
  ffmpeg "${ARGS[@]}" -t "${2:-15}" -movflags +faststart -y recordings/preview.mp4 & ENCODER_PID=$!
else
  echo 'Starting explicitly requested YouTube output. Check YouTube Studio for ingestion health.'
  ffmpeg "${ARGS[@]}" -f flv "${YOUTUBE_RTMPS_URL:-rtmps://a.rtmps.youtube.com/live2}/${YOUTUBE_STREAM_KEY}" 2>runtime/encoder.log & ENCODER_PID=$!
fi
wait "$ENCODER_PID"
