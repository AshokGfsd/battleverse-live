#!/usr/bin/env bash
# Read-only health report for a running or recently stopped broadcast. The stream key is never printed.
cd "$(dirname "$0")/.."
hide(){ sed -E 's#(rtmps?://[^ ]*/)[^ ]+#\1<hidden>#g'; }
echo "== time =="; date -Is; uptime
echo "== cpu / memory / disk =="; nproc; free -m; df -h . | tail -1
echo "== top processes =="; ps -eo pid,pcpu,pmem,etime,comm --sort=-pcpu | head -8
echo "== stream processes =="; pgrep -a -f 'ffmpeg|chrom|Xvfb|admin/server.py' | cut -c1-170 | hide
echo "== encoder (last stats; want speed>=0.99x and no growing drop=) =="; tail -c 2000 runtime/encoder.log 2>/dev/null | tr '\r' '\n' | hide | tail -6
echo "== watchdog restarts =="; tail -10 runtime/watchdog.log 2>/dev/null
echo "== chromium log =="; tail -8 runtime/browser.log 2>/dev/null | cut -c1-200
echo "== OOM kills =="; dmesg 2>/dev/null | grep -i -E 'out of memory|killed process' | tail -3
echo "== .env (key hidden) =="; sed -E 's/(YOUTUBE_STREAM_KEY=).*/\1<hidden>/' .env 2>/dev/null
