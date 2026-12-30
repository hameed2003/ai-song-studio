# Independent Feature Kit Copies

The user has requested two independent copies of the same complete project state.

## Branch ownership

- `chatgpt/feature-kit`: maintained by ChatGPT only.
- `claude/feature-kit`: to be overwritten with the final `chatgpt/feature-kit` snapshot only after Phase 2 is complete and verified; maintained by Claude after that.
- `main`: production branch; neither assistant may modify it during this parallel development period.

At the Phase 2 handoff, both feature branches must point to the exact same commit. After that snapshot, commits, workflows, candidate history and artifacts stay independent per branch. Neither assistant merges its changes into the other branch. The user will choose whether and when to compare or merge work.

## Shared project rules

- No paid API, subscription, free trial or card-required dependency.
- The project discovers existing music only; it does not generate AI songs.
- Preserve all seven owner-approved recordings. Never edit or delete them.
- Do not force 30 minutes by looping songs. The build requires more than 20 minutes of unique approved audio.
- Never move an unreviewed candidate into production.
- Verify the exact source page, creator/uploader, license, commercial use, redistribution/compilation permission and attribution for each recording.
- A title, category, file extension, license label, tag or model score alone does not prove a recording is a complete song with vocals and instrumental backing.
- Keep discovery and production workflows separate.

## Phase 2: music discovery quality

Phase 2 must be complete before either assistant starts Phase 3. Its completion criteria are:
- reliable, bounded and diverse discovery from Openverse, ccMixter and Wikimedia Commons;
- Internet Archive remains disabled until uploader/source provenance and recording-level rights can be checked reliably;
- Jamendo remains disabled for monetized use unless separate written commercial API permission is obtained;
- persistent per-branch search history and candidate quarantine artifacts with deduplication;
- explicit handling of rate limits, partial runs, corrupted manifests and concurrent branch commits;
- no automated vocal classifier unless it first passes the seven owner-approved positive controls and verified negative examples;
- all candidates remain marked UNREVIEWED until full-track listening and rights review.

YAMNet failed positive-control calibration (0/7 owner-approved reference tracks passed) and is therefore disabled in the discovery workflow. Human listening is currently the quality gate.

## Phase 3 handoff

When Phase 2 is complete:
1. Verify the latest ChatGPT branch tests and a real discovery run, including the saved history and candidate artifact.
2. Replace the existing `claude/feature-kit` branch head with the exact final `chatgpt/feature-kit` commit; do not make a new branch.
3. Verify both branch refs point to the same commit SHA.
4. Only then start Phase 3 on both branches independently.

After the handoff, ChatGPT must work only on `chatgpt/feature-kit`; Claude must work only on `claude/feature-kit`. Do not touch `main`, and do not sync branches again unless the user requests it.
