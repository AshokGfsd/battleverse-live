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
XVFB_PID= BROWSER_PID= ENCODER_PID= BGM_PID= SINK_MODULE=
rm -f runtime/bgm-player.pid runtime/audio-path runtime/bgm.log
SINK_NAME="battleverse_${DISPLAY_NUMBER}"
cleanup() {
  for pid in "$ENCODER_PID" "$BGM_PID" "$BROWSER_PID" "$XVFB_PID"; do
    if [[ -n "$pid" ]]; then kill "$pid" 2>/dev/null || true; wait "$pid" 2>/dev/null || true; fi
  done
  rm -f runtime/bgm-player.pid
  if [[ -n "$SINK_MODULE" ]]; then pactl unload-module "$SINK_MODULE" >/dev/null 2>&1 || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
BGM_FILE=
BGM_VOLUME=0
BGM_BACKEND=separate
unset BATTLEVERSE_EXTERNAL_BGM
if [[ "${BATTLEVERSE_CLUSTER:-0}" == 1 ]]; then
  read -r BGM_ENABLED BGM_VOLUME BGM_BACKEND < <(python3 - <<'PY'
import json,os
with open(os.environ["BATTLEVERSE_CLUSTER_AUDIO"]) as f: a=json.load(f)
v=float(a["bgm_volume"])
if not 0<=v<=1: raise SystemExit("Invalid BGM volume")
backend=a.get("bgm_backend","separate")
if backend not in ("browser","separate"):raise SystemExit("Invalid BGM backend")
print(int(a["bgm_enabled"] is True),v,backend)
PY
)
  if [[ "$BGM_ENABLED" == 1 || ( "$MODE" == live && -n "${BV_LIVE_BGM_CONTROL:-}" && -n "${BATTLEVERSE_CLUSTER_PLAYLIST:-}" ) ]]; then
    if [[ -n "${BATTLEVERSE_CLUSTER_PLAYLIST:-}" ]]; then
      first_track="$(python3 bgm_playlist.py check "$BATTLEVERSE_CLUSTER_PLAYLIST")"
      BGM_FILE="$ROOT/runtime/$first_track"
    else
      BGM_FILE="$ROOT/runtime/cluster-bgm.mp3"
      [[ -s "$BGM_FILE" ]] || { echo "BGM enabled but MP3 missing"; exit 1; }
      ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$BGM_FILE" | grep -qx mp3 || { echo "Invalid BGM MP3 audio"; exit 1; }
    fi
    if [[ "$BGM_BACKEND" == separate ]]; then export BATTLEVERSE_EXTERNAL_BGM=1; fi
  fi
fi
python3 scripts/prepare.py >/dev/null
# Dedicated PulseAudio sink mixes browser sound effects and uploaded BGM.
if [[ "${AUDIO_SOURCE:-}" != silent ]] && command -v pactl >/dev/null && command -v pulseaudio >/dev/null; then
  if [[ "${BV_BENCH_PRIVATE_PULSE:-0}" == 1 ]]; then
    [[ "$MODE" == preview ]] || { echo "Private benchmark audio is preview-only"; exit 1; }
    pactl info >runtime/pulse-connect.log 2>&1 || { echo "Private benchmark PulseAudio connection failed"; cat runtime/pulse-connect.log >&2; exit 1; }
  else
    pactl info >/dev/null 2>&1 || pulseaudio --start --exit-idle-time=-1 >/dev/null 2>&1 || true
  fi
  if [[ -z "${AUDIO_SOURCE:-}" || "${AUDIO_SOURCE:-}" == auto ]]; then
    if [[ "${BV_BENCH_PRIVATE_PULSE:-0}" == 1 ]]; then
      SINK_MODULE=$(pactl load-module module-null-sink "sink_name=$SINK_NAME" rate=44100 channels=2 2>runtime/pulse-sink.log || true)
      if [[ ! "$SINK_MODULE" =~ ^[0-9]+$ ]]; then echo "Private benchmark null sink creation failed"; cat runtime/pulse-sink.log >&2; exit 1; fi
    else
      SINK_MODULE=$(pactl load-module module-null-sink "sink_name=$SINK_NAME" rate=44100 channels=2 2>/dev/null || true)
    fi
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
EXTRA_FLAGS=(); [[ -z "${CHROMIUM_EXTRA_FLAGS:-}" ]] || read -r -a EXTRA_FLAGS <<<"$CHROMIUM_EXTRA_FLAGS"
"$BROWSER" --user-data-dir="$ROOT/runtime/chromium" --disable-dev-shm-usage --no-first-run --no-default-browser-check --disable-session-crashed-bubble --disable-infobars --disable-background-timer-throttling --disable-renderer-backgrounding --disable-backgrounding-occluded-windows --autoplay-policy=no-user-gesture-required --window-position=0,0 "--window-size=$VIDEO_WIDTH,$VIDEO_HEIGHT" "${EXTRA_FLAGS[@]}" "${CDP_ARGS[@]}" --kiosk "file://$ROOT/runtime/broadcast.html" >runtime/browser.log 2>&1 & BROWSER_PID=$!
sleep "${BROWSER_WARMUP:-4}"
kill -0 "$BROWSER_PID" 2>/dev/null || { echo 'Chromium exited; see runtime/browser.log'; exit 1; }
if [[ -n "${AUDIO_SOURCE:-}" ]]; then AUDIO=(-f pulse -i "$AUDIO_SOURCE"); else AUDIO=(-f lavfi -i 'anullsrc=channel_layout=stereo:sample_rate=44100'); fi
# Keep just one live audio clock/input in the video encoder.
# The independent MP3 player writes into the same dedicated PulseAudio sink
# as browser SFX. A stalled/exited player cannot hold the video muxer open.
AUDIO_PATH=pulse
[[ -n "${AUDIO_SOURCE:-}" ]] || AUDIO_PATH=silent
if [[ -n "$BGM_FILE" && "$BGM_BACKEND" == browser ]]; then
  AUDIO_PATH=browser-mix
elif [[ -n "$BGM_FILE" ]]; then
  if [[ -n "${BATTLEVERSE_CLUSTER_PLAYLIST:-}" ]]; then
    python3 bgm_playlist.py play "$BATTLEVERSE_CLUSTER_PLAYLIST" "$BGM_VOLUME" "$SINK_NAME" >runtime/bgm.log 2>&1 &
  else
    ffmpeg -hide_banner -nostdin -loglevel warning -re -stream_loop -1 \
      -i "$BGM_FILE" -vn -sn -dn -af "volume=$BGM_VOLUME" \
      -c:a pcm_s16le -ar 44100 -ac 2 -f pulse -device "$SINK_NAME" \
      -name BattleVerse-BGM -stream_name BackgroundMusic BattleVerse-BGM \
      >runtime/bgm.log 2>&1 &
  fi
  BGM_PID=$!
  printf '%s\n' "$BGM_PID" > runtime/bgm-player.pid
  sleep 1
  if kill -0 "$BGM_PID" 2>/dev/null; then
    AUDIO_PATH=pulse-mix
  else
    wait "$BGM_PID" || true
    BGM_PID=
    rm -f runtime/bgm-player.pid
    AUDIO_PATH=bgm-error
    echo 'BGM player failed; video continues with game audio. See runtime/bgm.log.' >&2
  fi
fi
printf '%s\n' "$AUDIO_PATH" > runtime/audio-path
# Idle-only pipeline benchmark: same browser, canvas, audio, display and warmup.
# Skip video capture and encoding to isolate their resource cost.
if [[ "${BV_BENCH_BROWSER_ONLY:-0}" == 1 ]]; then
  if [[ "$MODE" != preview || "${BV_BENCH_PRIVATE_PULSE:-0}" != 1 ]]; then
    echo "Browser-only benchmark requires an isolated local preview" >&2
    exit 2
  fi
  SECONDS_TO_RUN="${2:-60}"
  if [[ ! "$SECONDS_TO_RUN" =~ ^[0-9]+$ ]] || (( SECONDS_TO_RUN < 15 || SECONDS_TO_RUN > 90 )); then
    echo "Browser-only duration must be 15-90 seconds" >&2
    exit 2
  fi
  for ((i=0;i<SECONDS_TO_RUN;i++)); do
    kill -0 "$BROWSER_PID" 2>/dev/null || { echo "Browser exited during isolated test" >&2; exit 1; }
    sleep 1
  done
  exit 0
fi
# Raw capture buffers must be bounded on 8 GiB CPU-only workers.
# Aim for about 512 MiB maximum raw video packets, not 512 frames.
VIDEO_QUEUE=$(( 536870912 / (VIDEO_WIDTH * VIDEO_HEIGHT * 4) ))
(( VIDEO_QUEUE >= 8 )) || VIDEO_QUEUE=8
(( VIDEO_QUEUE <= 64 )) || VIDEO_QUEUE=64
AUDIO_QUEUE=128
printf 'video_queue=%s audio_queue=%s\n' "$VIDEO_QUEUE" "$AUDIO_QUEUE" > runtime/queue-config
BUF="$(( ${VIDEO_BITRATE%k} * 2 ))k"
ARGS=(-hide_banner -nostdin -loglevel warning -stats -thread_queue_size "$VIDEO_QUEUE" -f x11grab -draw_mouse 0 -framerate "$VIDEO_FPS" -video_size "$SIZE" -i "$DISPLAY.0" -thread_queue_size "$AUDIO_QUEUE" "${AUDIO[@]}" -map 0:v:0 -map 1:a:0 -c:v libx264 -preset "$VIDEO_PRESET" -pix_fmt yuv420p -r "$VIDEO_FPS" -g "$GOP" -keyint_min "$GOP" -sc_threshold 0 -b:v "$VIDEO_BITRATE" -minrate "$VIDEO_BITRATE" -maxrate "$VIDEO_BITRATE" -bufsize "$BUF" -x264-params 'nal-hrd=cbr:force-cfr=1' -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 128k -ar 44100 -ac 2)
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
