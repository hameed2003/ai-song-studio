# Project architecture

## Production path

1. `import_approved_tracks.py` downloads only entries explicitly listed in the owner-controlled `approved.json` manifest.
2. `playlist_intelligence.py` validates file paths, approval flags, rights declarations, media duration, unique file hashes, and unique track IDs.
3. `main.py` normalizes approved audio, builds the visualizer video, writes timestamps and credits, then validates the resulting MP4 with FFprobe and FFmpeg.
4. The `AI Song Studio` GitHub Actions workflow uploads the output and diagnostic reports as separate artifacts.

## Discovery path

The discovery workflow is manually started. Results are candidates only and must stay quarantined until the owner listens to each recording and verifies the exact recording/composition rights. Discovery results never enter production automatically.

## Quality boundaries

Automated checks verify file integrity, duration, stream layout, codecs, frame rate, resolution, and non-silent audio. They cannot prove that a track is genuinely sung with instrumental accompaniment, that metadata is truthful, or that a rights holder will not issue a Content ID claim. Human listening and rights review remain required.

## Test strategy

- Unit tests cover manifest validation, approval rules, duplicate detection, and candidate filters.
- A synthetic short tone is used only to smoke-test FFmpeg rendering and MP4 validation; it is never an approved song or a publishing asset.
- The production workflow independently downloads the current approved library and renders a fresh compilation from scratch.
