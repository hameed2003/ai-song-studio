# Project architecture

## Production path

1. `import_approved_tracks.py` downloads only existing recordings explicitly listed in the owner-controlled `approved.json` manifest; it does not generate or import AI-created songs.
2. `playlist_intelligence.py` accepts production files only from `songs/human/` and validates approval flags, rights declarations, media duration, unique file hashes, and unique track IDs.
3. `main.py` normalizes approved audio, builds the visualizer video, writes timestamps and credits, then validates the resulting MP4 with FFprobe and FFmpeg.
4. The `AI Song Studio` GitHub Actions workflow uploads the output and diagnostic reports as separate artifacts.

## Discovery path

The discovery workflow runs independently on `chatgpt/feature-kit` and `claude/feature-kit`, triggered only by changes to `.discovery-request` or manual dispatch. Each run checks out and writes back only its current branch. It restores the previous branch-specific candidate artifact, uses `discovery_history.py` to record each result before filtering, merges `discovery_history.json` safely if the branch moves during a run, and keeps a separate concurrency lock per branch. Openverse searches separate vocal-related tag fields and ccMixter uses offset pagination; ccMixter rejects explicit a-cappella and isolated-stem declarations in API/page tags and synchronizes those decisions to discovery history; Wikimedia searches song/vocal recording categories. Internet Archive is disabled in the automatic workflow pending source/uploader provenance checks; Jamendo is gated behind written commercial API permission. Results remain quarantined until the owner listens to the full recording and verifies the exact recording/composition rights. The review queue ranks items by source-metadata evidence for vocals (high/medium/low); it does not classify audio or prove instrumental backing. Discovery results never enter production automatically.

## Music scope

The production library contains existing human-created recordings only. There is no AI song generation workflow, no `songs/ai/` directory, and the playlist validator rejects paths outside `songs/human/`. Automated vocal screening is currently disabled: YAMNet rejected all seven owner-approved positive controls. Human listening and source/rights review are the active candidate quality gate.

## Quality boundaries

Automated checks verify file integrity, duration, stream layout, codecs, frame rate, resolution, and non-silent audio. They cannot prove that a track is genuinely sung with instrumental accompaniment, that metadata is truthful, or that a rights holder will not issue a Content ID claim. Human listening and rights review remain required.

## Test strategy

- Unit tests cover manifest validation, approval rules, duplicate detection, persistent discovery history merging, branch-safe workflow state, pagination, source filters, and safe candidate pruning.
- A synthetic short tone is used only to smoke-test FFmpeg rendering and MP4 validation; it is never an approved song or a publishing asset.
- The production workflow independently downloads the current approved library and renders a fresh compilation from scratch.
