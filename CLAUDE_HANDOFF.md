# Claude handoff — AI Song Studio Phase 3

## Exact handoff rule

At completion of Phase 2, `claude/feature-kit` must be moved to the exact same commit as the final `chatgpt/feature-kit` HEAD. Do not create another branch. The Claude branch currently contains only an outdated starter snapshot; replace it only after the final checks and preserve the final common SHA as the Phase 3 starting point.

After synchronization:
- Claude owns and works only on `claude/feature-kit`.
- ChatGPT owns and works only on `chatgpt/feature-kit`.
- Neither assistant modifies `main` or pushes to the other assistant's branch.
- Changes are independent after the common starting commit. Do not merge or resync branches unless the owner requests it.

## Project purpose and non-negotiable constraints

- Discover and package existing music only. Do not generate songs.
- Production music comes only from the owner-approved manifest and `songs/human/`.
- Preserve the seven owner-approved production recordings in `approved.json`; do not edit, remove, replace, or silently reclassify them.
- `Traveling Lights` is a content-type reference example, not a production track. Keep it excluded unless the owner explicitly confirms otherwise.
- Never import candidates automatically into production. All discovery output stays in `songs/candidates/` with `UNREVIEWED - DO NOT PUBLISH`.
- Every candidate requires full human listening to confirm singing with instrumental backing, plus recording/composition rights review for commercial use, YouTube monetization, compilation redistribution and attribution.
- Tags, categories, titles, filenames, file validity, a CC licence label, or metadata ranking do not prove that a track has sung vocals with instrumental accompaniment.
- A CC licence on a track does not automatically authorize commercial API use. Jamendo remains disabled unless the owner has explicit written commercial API permission.
- Internet Archive remains disabled pending reliable uploader/source provenance and recording-rights checks.
- YAMNet remains disabled: it failed all seven owner-approved positive controls (0/7). Never use it as a reject filter.
- Do not add YouTube Shorts extraction.
- Do not create MP4s or run production video renders as part of discovery.
- Preserve the existing production-duration behavior. Do not force a 30-minute output or change production duration without owner instruction.
- No paid service, card-required tool, free trial, or unapproved commercial API dependency.

## Phase 2 delivered

The final verified discovery run is GitHub Actions run **52716993230**:
- Openverse completed its searches but returned 0 new, previously unseen candidates; the existing history prevented re-adding known results.
- Jamendo safely skipped because written commercial API authorization is not present.
- ccMixter added 12 candidates after 27 previously unseen upload checks.
- Wikimedia Commons added 4 candidates.
- The existing quarantine was restored and pruned first; 0 additional explicit a-cappella/stem or disabled-source files needed pruning in that run.
- Final artifact: **85 candidate audio files** (46 ccMixter, 39 Wikimedia Commons).
- Candidate metadata tiers: 57 high, 17 medium, 11 low. These tiers are review priority based on source metadata only, not audio classification or approval.
- Licences in the final manifest: 6 CC BY 2.5, 69 CC BY 3.0, 6 CC BY 4.0, and 4 CC0. ccMixter generic/HTTP licence metadata is normalized to exact CC BY version labels and canonical HTTPS URLs before review/import.
- All 85 items remain **UNREVIEWED - DO NOT PUBLISH**.
- Persistent history backup contains 1,250 unique source records.
- Candidate artifact ID: `18226459379`; history backup artifact ID: `18226976443`. GitHub retention expires around 2027-01-29.

Technical checks:
- **120 tests passed** in the latest test run (run `52717522702`); compile and fail-closed approval checks passed.
- Feature branch packaging succeeded (run `52717522604`).
- All 85 candidate files matched their recorded SHA-256, passed ffprobe, had durations within the discovery bounds and decoded fully with FFmpeg. This proves file integrity, not music suitability.
- A simulated approval-schema check passed for all 85 after canonical licence normalization; this did not approve any track.
- The seven owner-approved production entries are unchanged: the `approved.json` blob SHA matches the pre-work snapshot exactly.
- No candidate was moved into production and no production video was generated.

## Phase 3 discipline

Before coding, read the current README, `FEATURE_KIT_SPLIT.md`, project structure and tests on `claude/feature-kit`. Build on the exact shared starting commit. Keep changes small, test before claiming completion, and document changed behavior. Do not expand scope into song generation, Shorts extraction, paid APIs, automatic candidate approval or production rendering during discovery.
