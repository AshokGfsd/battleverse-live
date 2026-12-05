# Audio stall isolation

Cluster BGM now plays in a separate audio-only FFmpeg process into the dedicated PulseAudio null sink. The video encoder uses only the original screen and sink-monitor inputs, with no extra paced file input or amix graph. A failed music player does not terminate the video encoder. The browser BGM is suppressed to prevent double playback. The independent player and sink are cleaned up with the stream. This change does not address CPU steal or video/game render starvation.

Update both workers while idle. Restart controller and HTTPS gateway. Test an unlisted 1080p60 stream with AI and snapshots disabled, first game SFX only, then BGM enabled. Use the same machine and game mode. Dashboard audio pipeline should show PulseAudio · BGM + game SFX (separate player). A running player status is not proof of audible audio; listen to the YouTube preview. The error status points to runtime/bgm.log on the active worker.

For safe diagnostics (no stream key or process command-line arguments):
    cat runtime/audio-path
    tail -n 15 runtime/bgm.log
    tr '\r' '\n' < runtime/encoder.log | grep '^frame=' | tail -3
    pactl list short sink-inputs
    vmstat 1 10

Do not share unfiltered encoder logs; they can contain the stream URL/key. BGM volume and enabling changes still require stream restart.
