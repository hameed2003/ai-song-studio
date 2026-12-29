# Feature Kit Work Split

Both work branches start from the same baseline commit:
`246edfcee1e4044718073bf183b898f054ca9664`.

- `chatgpt/feature-kit`: Playlist Intelligence and Media Quality Assurance.
- `claude/feature-kit`: Music discovery, vocal/content screening, and candidate approval workflow.

## Shared non-negotiable rules

- Do not make paid API, subscription, trial, or card-required services a dependency.
- Verify licenses and commercial/redistribution rights per recording and per model.
- Keep unreviewed candidates quarantined; never auto-publish them.
- Never classify spoken word, a cappella, or instrumental-only recordings as full vocal songs with instrumental backing.
- Never fake 30 minutes by looping a short clip.
- A workflow success is not proof that the audio is music. Validate audio and final MP4.
- Do not merge either work branch into `main` until it passes review and its tests.

## ChatGPT scope

Build an independent, testable playlist planner and media preflight:
- explicit approval/rights metadata checks;
- exact duplicate detection;
- unique-duration planning (minimum 30 minutes, no track looping);
- artist/source diversity where metadata is available;
- FFprobe-based technical checks and a machine-readable report;
- standard-library tests, with no new paid or model dependencies.

Do not silently approve any file or claim that technical checks prove a track is a song.

## Claude scope

Improve the free/open music sourcing and candidate review pipeline:
- find enough candidates beyond the current Wikimedia Commons set;
- screen for genuine music and distinguish vocal-with-backing, a cappella, instrumental, speech, and podcast;
- preserve candidate quarantine and per-recording source/license metadata;
- require explicit human approval and documented commercial/compilation rights;
- test rate limits, API requirements, and all license filters.

Do not weaken the production safeguards to force a successful build.

## Integration

Keep work isolated in the assigned branches. When both parts are ready, compare changes against the common baseline, review conflicts and tests, then integrate through pull requests. The first release milestone remains a genuine, verified 30-minute music MP4.
