# AI Song Studio

A free-first workflow for discovering existing music, reviewing candidates, and assembling approved recordings into a 20+ minute video. It does not generate music.

## Project structure

- `.github/workflows/`: production builds, automated tests, source discovery, and source snapshots.
- `fetch_*.py`: source-specific discovery and owner-approved import adapters.
- `audio_screening.py`: optional YAMNet pre-screen; never a replacement for listening.
- `playlist_intelligence.py`: approved-manifest validation, in-playlist duplicate prevention, and playlist selection.
- `discovery_history.py`: permanent source-ID, URL, title/creator, and SHA-256 history shared by discovery sources.
- `main.py`: normalization, video rendering, track credits, and final MP4 validation.
- `songs/human/`: the only production music library; discovered candidates remain quarantined until reviewed.
- `tests/`: offline regression tests, including a synthetic media-render smoke test.
- `docs/`: architecture and operational notes.

Production builds and discovery are separate workflows. Discovery only starts when `.discovery-request` changes on `chatgpt/feature-kit`; this keeps searches out of ordinary code pushes. Runs are serialized and commit `discovery_history.json` back to the same branch, so Actions runners do not forget earlier searches.

## Safety: search results are not approved songs

The first discovery version made a serious classification mistake: it treated membership in a broad Commons category such as "Audio files of songs", a supported audio extension, a duration range, and a CC license as enough to call a file a song. That does not prove the recording has instrumental backing. It also copied the Commons `Artist` field as the performer, although it may identify the uploader/metadata creator.

The repository contains discovery adapters for Wikimedia Commons, Internet Archive, ccMixter and Openverse, plus an optional Jamendo adapter. The current manual discovery workflow invokes Openverse, Internet Archive, ccMixter and Wikimedia Commons. Jamendo is present but safely skipped unless the owner sets an explicit commercial-API authorization flag and supplies a developer client ID:
- keeps search results quarantined and records the source page, license, tags, exact media URL and SHA-256;
- ccMixter searches multiple vocal/genre routes with offset pagination; Openverse searches openly licensed audio with page pagination and local license, category, duration, filetype and vocal/instrument-tag checks;
- every result ID is recorded before filtering, including rejected results, so the same source item is not repeatedly rechecked on later runs; source APIs still return result pages, but known records are skipped locally before metadata lookup, download, or audio screening;
- the persistent ledger is seeded from the existing approved library and then enriched with candidate IDs, source-page/media URLs, audio SHA-256 values, and normalized title/creator identities;
- cross-source exact audio duplicates are skipped by SHA-256, and stable URL or title/creator matches are also skipped when reliable metadata exists;
- malformed history fails closed rather than silently resetting and rediscovering old tracks;
- accepts varied genres, tempos, rhythms, languages, singers and arrangements; the approved reference song defines only “singing with instrumental accompaniment”, not a style to imitate;
- uses YAMNet (AudioSet) as a triage signal to look for singing and identifiable instruments occurring together in the recording;
- rejects only clear non-song cases from source metadata before downloading; YAMNet results are recorded as triage evidence and do not automatically discard downloaded candidates;
- records the model's singing, instrument, overlap, and speech evidence;
- labels the Commons creator separately from the unverified performer;
- keeps every candidate marked **UNREVIEWED - DO NOT PUBLISH** until listening and rights checks are completed.

YAMNet is a 521-class sound-event model, not a perfect music-production judge. It can miss audible vocals, so candidates from ccMixter, Openverse, Wikimedia Commons and Internet Archive remain in quarantine even when YAMNet rejects or cannot screen them. The Wikimedia adapter merges into the shared candidate manifest and never clears other sources' downloaded files. Interrupted records marked as seen are eligible for a safe retry; candidates, approved records and duplicates remain terminal. The user's approved example is a positive reference for the content type only; it does not retrain YAMNet. Metadata and tags do not certify the presence of accompaniment or prove copyright ownership. Manual content and rights review remains required before a new track can enter the publishing playlist. Openverse is an index and its license metadata must be checked on the original source page.

Jamendo's API terms state that API access is free for non-commercial uses; commercial use, including use directed toward advertising revenue, requires separate permission from Jamendo. Individual track Creative Commons licenses do not override those API terms. Therefore the Jamendo adapter is disabled by default and must not be enabled for monetized publishing without explicit commercial API permission. See the [official Jamendo API terms](https://devportal.jamendo.com/api_terms_of_use).

## Build safeguards

- The builder uses only manually approved existing recordings in `songs/human/`.
- Candidate files are never used automatically.
- The builder requires more than 20 minutes of unique audio. It will fail instead of repeating one short clip to fake a 20+ minute compilation.
- No track is looped or repeated to reach the target.
- The old Actions cache for `songs/human` has been removed so the previously cached false-positive cannot silently return.

## Add approved tracks

- Existing songs with vocals and instrumental backing: `songs/human/`
- AI-generated music is deliberately outside this project: no AI song generation, AI-song import folder, or AI-generated track path is supported. AI may still assist with audio screening, metadata checks, and playlist analysis.

Supported formats: MP3, WAV, M4A, OGG, FLAC.

Before adding a track, verify the exact recording and composition rights, commercial use, YouTube monetization, and permission to redistribute it inside a compilation. CC BY/CC0 metadata alone is not a legal guarantee. Content ID claims can still occur.

## Feature kit / roadmap (free-only)

1. **Better source discovery:** multi-query search, category-aware filtering, license metadata, persistent deduplication, and a quarantine/review queue. Sources must permit commercial use and compilation redistribution; API terms are checked separately from track-level licenses.
2. **Song quality gate:** YAMNet now provides a conservative singing/instrument co-occurrence pre-screen. Its thresholds still need calibration against confirmed positive and negative recordings; human listening and rights review remain mandatory.
3. **Playlist intelligence:** artist/source diversity, duplicate detection, duration planning, loudness consistency, transitions, and no excessive repetition.
4. **Video packaging:** reusable visual templates, tracklist/timestamps, complete credits, and quality checks for final MP4/audio duration.
5. **Retti-inspired AI Retention & Growth Engine:** connect the channel's YouTube Analytics data (with user authorization), identify retention dips and strong segments, review titles/thumbnails/hooks, and generate actionable editing recommendations. It must not invent retention data when Analytics is not connected.
6. **Free/open-source integrations only:** no paid APIs, trials, card-required tools, or subscription dependencies.

## Run

Open GitHub Actions → AI Song Studio → Run workflow to build from already approved songs. To request music discovery, edit `.discovery-request` on `chatgpt/feature-kit` and commit the change. The discovery workflow then checks `discovery_history.json`, pages past known results, and persists the updated ledger. Discovery never adds candidates to production automatically. If 20 minutes or less of reviewed music are available, the build correctly fails and no MP4 artifact is published.

The schedule is 16:00 UTC (19:00 Iraq time); GitHub may delay scheduled runs. Actions has usage limits and is not guaranteed to support unlimited daily rendering.

## YouTube monetization

A compilation can still be considered reused or repetitive content even when every track is licensed. Add meaningful original value and check YouTube's current monetization policies. No monetization outcome is guaranteed.
