#!/usr/bin/env bash
# A/B benchmark on the target machine. Stop any live stream first. Pass = speed>=0.99x and drop=0 (or not growing).
cd "$(dirname "$0")/.."
for prof in "1920 30 6000k" "1920 60 12000k" "1280 30 4000k"; do
  set -- $prof
  for flags in "" "--disable-gpu"; do
    out=$(VIDEO_HEIGHT=$1 VIDEO_FPS=$2 VIDEO_BITRATE=$3 CHROMIUM_EXTRA_FLAGS="$flags" scripts/stream.sh preview 20 2>&1 | tr '\r' '\n' | grep 'speed=' | tail -1)
    echo "${1}p@${2}fps $3 flags='${flags}' -> ${out:-no stats (see runtime/browser.log)}"
  done
done
