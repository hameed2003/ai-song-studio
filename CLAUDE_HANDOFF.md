# Claude handoff — AI Song Studio Phase 3

## Shared starting point

This file belongs to the ChatGPT feature-kit branch. After Phase 2's final discovery run and tests are verified, move `claude/feature-kit` to the exact same commit as `chatgpt/feature-kit`. Do not create another branch.

Claude must work only on `claude/feature-kit`. Do not push commits to `chatgpt/feature-kit` or `main`. The two agents work independently; changes become visible to the other only after GitHub pushes and an intentional handoff.

## Project purpose and non-negotiable constraints

- Discover and package existing, human-created music. Do not generate new songs.
- Production music comes only from the owner-approved manifest and `songs/human/`.
- Preserve the seven owner-approved production recordings in `approved.json`; do not edit, remove, replace, or silently reclassify them.
- `Traveling Lights` is a content-type reference example, not a production track. Keep it excluded unless the owner explicitly confirms otherwise.
- Never import candidates automatically into production. All discovery output remains in `songs/candidates/` with `UNREVIEWED - DO NOT PUBLISH`.
- Every candidate requires full human listening to confirm singing with instrumental backing, plus recording/composition rights review for the intended commercial use, monetization, and compilation redistribution.
- A CC licence on the track does not automatically grant commercial API use. Jamendo remains disabled unless the owner has explicit written commercial API authorization.
- Internet Archive remains disabled pending source/uploader and recording-rights checks.
- YAMNet remains disabled: it failed all seven owner-approved positive controls (0/7). Never use it as a reject filter.
- Do not add YouTube Shorts extraction.
- Do not create MP4s or run production video renders as part of candidate discovery or Phase 2 tests.
- Keep the existing production duration behavior. Do not force a 30-minute output or change the production duration without owner instruction.
- No paid service, card-required tool, trial dependency, or API requiring unapproved commercial authorization.

## Phase 2 implementation already in the branch

- Openverse field-specific vocal search and metadata validation.
- ccMixter multi-route offset pagination, page-tag inspection, explicit a-cappella/stem filtering, and plain CC BY-only discovery.
- Wikimedia Commons searches for songs, vocal music, male/female singing and vocalists, folk, traditional, and choral categories.
- Persistent discovery history, URL/title/hash de-duplication, quarantine restoration, source disable rules, and safe history merges.
- Candidate pruning that updates history and protects approved/duplicate records.
- Metadata-only vocal evidence tiers (high/medium/low) that prioritize the review list but never decide whether audio is acceptable.
- Human-review checklist and rights confirmations remain mandatory.
- Production approval validation and branch-specific Actions workflows are separate from candidate discovery.

## Verification

At the Phase 2 handoff commit, re-check the latest GitHub Actions results. The latest completed test run observed during handoff preparation passed **114 tests**, including the metadata evidence tests and explicit-rejection merge regressions. The feature branch package workflow also completed successfully. A final discovery run was launched on the latest request revision; verify its final result and artifacts before treating Phase 2 as closed.

Run locally or in Actions:
```bash
python -m compileall -q main.py import_approved_tracks.py fetch_human_tracks.py playlist_intelligence.py audio_screening.py discovery_history.py fetch_ccmixter.py fetch_openverse.py fetch_internet_archive.py fetch_jamendo.py calibrate_audio_screening.py merge_discovery_history.py prune_candidate_sources.py candidate_evidence.py tests
python -m unittest discover -s tests -v
```

A passing test suite checks code behavior, not whether a candidate is genuinely a full song or whether all rights holders will refrain from issuing a Content ID claim.

## Phase 3 discipline

Before coding, read the current README, roadmap, project structure, and tests on `claude/feature-kit`. Build on the exact shared starting commit. Keep each Phase 3 change small, test it, and document any changed behavior. Do not expand the scope into generation, Shorts extraction, paid APIs, or automatic candidate approval. Preserve production safeguards and all owner-approved tracks.
