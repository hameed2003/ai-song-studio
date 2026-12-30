# AI Song Studio — consolidated handoff

## Canonical branch
- `main` is the only canonical project branch.
- Claude's useful feature-kit work and ChatGPT's production-hardening work were integrated through PR #4.
- PR #3 was closed as superseded: its separate `songs/approved.json` flow was older than the canonical approval and review implementation now in main.
- New code, discovery history, review workflow and production changes must target main.

## Project rules
- Discover and compile existing music only; do not generate AI songs.
- Preserve owner-approved recordings and used-track history.
- Never repeat or loop tracks to reach the duration target.
- Production requires at least 900 seconds (15 minutes) of owner-approved, unused, unique recordings.
- Discovered candidates remain quarantined until full human listening and recording/composition/commercial compilation rights review are complete.
- AudioBox aesthetics is advisory only and cannot approve a track.
- YAMNet remains disabled after failing the seven positive reference controls.
- Jamendo remains gated without written commercial API permission; Internet Archive remains disabled in automatic discovery pending stronger source/rights verification.
- Do not add YouTube Shorts extraction or paid API dependencies.

## Current verified status (2026-12-30)
- PR #4 merged into main at `8aa2d1f795a7163cd2e9b16d1280e82e8500e5f8`.
- Main-branch regression tests passed after merge.
- The latest production preflight imported 10 owner-approved tracks, but all 10 were already present in the used-track ledger. Available approved-unused duration was 0 seconds, so no new MP4 was produced. This is the intended no-reuse safeguard.
- No MP4 is stored as a tracked repository file. Previous validated videos remain in their GitHub Actions artifacts until artifact retention expires.

## Next production gate
Discover new eligible vocal songs, listen to each full recording, verify recording and composition rights, approve them, and confirm at least 900 seconds of approved-unused audio before building another MP4.
