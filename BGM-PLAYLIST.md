# Shared BGM playlist

Audio Studio now supports sequential multiple-MP3 upload, reorder, individual removal and clear. The previous MP3 is migrated into a one-track playlist without deleting its original file. Select files in the desired order, upload, wait for both workers to report Ready, then enable BGM and Save audio. Both the Chrome and independent audio backends play in order and repeat; switching tracks never restarts the video encoder. A short audio transition gap may occur. No game renderer, video quality, bitrate, frame pacing or animation changes.

Uploads are 1 MiB chunks through the existing authenticated admin endpoint, not a large base64 heartbeat. There is no 4 MiB individual file limit. Total quota 512 MiB, 100 tracks and 1 GiB minimum free disk per node protect the small Instabox volumes. Files are probed as MP3 before committing. Partial uploads are aborted by the UI or reclaimed after 24 hours on a later upload. Clearing removes stored tracks and disables BGM.

Workers download checksummed tracks using the existing private Tailscale worker authentication only when the cluster is idle. A background sync thread preserves worker heartbeat responsiveness; start is blocked until both caches are synchronized when a playlist exists. The public preview gateway does not expose worker downloads. The same playlist is used by local benchmark captures. Existing single-file fallback remains available for non-playlist local runs.

After pulling on both machines, managed services update only when idle. The added unit tests cover >4 MiB chunk assembly, reorder/remove/clear, legacy migration and synchronization gating. Validate on Instabox with two short MP3 test tracks, watch both track changes and loop repeat, and verify audio and live stability before production.
