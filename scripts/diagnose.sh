#!/usr/bin/env bash
# Read-only health report (cluster-v3 aware). The stream key is never printed.
cd "$(dirname "$0")/.."
hide(){ sed -E 's#(rtmps?://[^ ]*/)[^ ]+#\1<hidden>#g'; }
echo "== time =="; date -Is; uptime
echo "== cpu / memory / disk =="; nproc; free -m; df -h . | tail -1
echo "== cpu steal (st) =="; (command -v vmstat >/dev/null && vmstat 1 3 | tail -3) || grep '^cpu ' /proc/stat
echo "== top processes =="; ps -eo pid,pcpu,pmem,etime,comm --sort=-pcpu | head -8
echo "== stream/cluster processes =="; pgrep -a -f 'ffmpeg|chrom|Xvfb|cluster|admin/server.py' | cut -c1-170 | hide
echo "== services =="; systemctl --user list-units --no-pager 'battleverse*' 2>/dev/null | head -8
echo "== encoder (want speed>=0.99x, drop= not growing) =="; tail -c 2000 runtime/encoder.log 2>/dev/null | tr '\r' '\n' | hide | tail -6
echo "== chromium log =="; tail -8 runtime/browser.log 2>/dev/null | cut -c1-200
echo "== cluster logs =="; for f in runtime/cluster/*.log runtime/*.log; do [[ -f "$f" && "$f" != runtime/encoder.log && "$f" != runtime/browser.log ]] && { echo "-- $f"; tail -5 "$f" | hide | cut -c1-200; }; done
echo "== OOM kills =="; dmesg 2>/dev/null | grep -i -E 'out of memory|killed process' | tail -3
