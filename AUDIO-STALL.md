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

## Single-machine sustained audio cleanup
Every cinematic sound now disconnects its source, filter, envelope and per-voice reverb-send gain after playback, including start failures. Previously the send node stayed connected to the shared reverb input. Active voices capped at 48 even within layered events. This is a concrete lifecycle correction, not confirmation that it caused a particular live stall. The live-health sampler reports browser audio state, BGM playback position, and voice creation/release/peak counters, and commentary playback metrics. Under sustained SFX, created minus released should equal active, send_active should not grow beyond active. Existing public live continues until idle managed deployment. Reproduce on a private stream with the same six-player roster and audio settings for at least two hours; compare FPS, memory, CPU steal, network and audible output before claiming stability.
