# Project architecture

## Production path

1. `import_approved_tracks.py` downloads only existing recordings explicitly listed in the owner-controlled `approved.json` manifest; it does not generate or import AI-created songs.
2. `playlist_intelligence.py` accepts production files only from `songs/human/` and validates approval flags, rights declarations, media duration, unique file hashes, and unique track IDs.
3. `main.py` normalizes approved audio, builds the visualizer video, writes timestamps and credits, then validates the resulting MP4 with FFprobe and FFmpeg.
4. The `AI Song Studio` GitHub Actions workflow uploads the output and diagnostic reports as separate artifacts.

## Discovery path

The discovery workflow is triggered only by changes to `.discovery-request` on `chatgpt/feature-kit`, and is pinned to that branch. It uses `discovery_history.py` to record each result before content filtering, then persists source IDs, stable URLs, title/creator identities, and audio SHA-256 values in `discovery_history.json`. The ledger is seeded from `approved.json`, committed back to the branch at the end of each run, and protected from concurrent discovery runs. ccMixter uses limit/offset pagination and Openverse uses page pagination so previously-seen top results do not permanently block newer results. Results are candidates only and must stay quarantined until the owner listens to each recording and verifies the exact recording/composition rights. Discovery results never enter production automatically.

## Music scope

The production library contains existing human-created recordings only. There is no AI song generation workflow, no `songs/ai/` directory, and the playlist validator rejects paths outside `songs/human/`. AI-assisted audio screening is a quality triage step, not music generation.

## Quality boundaries

Automated checks verify file integrity, duration, stream layout, codecs, frame rate, resolution, and non-silent audio. They cannot prove that a track is genuinely sung with instrumental accompaniment, that metadata is truthful, or that a rights holder will not issue a Content ID claim. Human listening and rights review remain required.

## Test strategy

- Unit tests cover manifest validation, approval rules, duplicate detection, persistent discovery history, pagination, and candidate filters.
- A synthetic short tone is used only to smoke-test FFmpeg rendering and MP4 validation; it is never an approved song or a publishing asset.
- The production workflow independently downloads the current approved library and renders a fresh compilation from scratch.
