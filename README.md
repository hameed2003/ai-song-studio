# AI Song Studio

A free-first workflow for discovering existing music, reviewing candidates, and assembling approved recordings into a 15+ minute video. It does not generate music.

## Project structure

- `.github/workflows/`: production builds, automated tests, source discovery, and source snapshots.
- `fetch_*.py`: source-specific discovery and owner-approved import adapters.
- `audio_screening.py`: retained for offline diagnostics only; YAMNet is not used to accept or reject discovery candidates.
- `playlist_intelligence.py`: approved-manifest validation, in-playlist duplicate prevention, and playlist selection.
- `discovery_history.py`: permanent source-ID, URL, title/creator, and SHA-256 history shared by discovery sources.
- `main.py`: normalization, video rendering, track credits, and final MP4 validation.
- `songs/human/`: the only production music library; discovered candidates remain quarantined until reviewed.
- `tests/`: offline regression tests, including a synthetic media-render smoke test.
- `docs/`: architecture and operational notes.

Production and discovery now use `main` as the canonical branch. Discovery starts when `.discovery-request` changes on `main`; it restores the previous candidate quarantine and discovery history from successful runs on `main`, then safely persists the merged history.

## Safety: search results are not approved songs

The first discovery version made a serious classification mistake: it treated membership in a broad Commons category such as "Audio files of songs", a supported audio extension, a duration range, and a CC license as enough to call a file a song. That does not prove the recording has instrumental backing. It also copied the Commons `Artist` field as the performer, although it may identify the uploader/metadata creator.

The active workflow searches Openverse, ccMixter, Internet Archive and Wikimedia Commons. All results remain quarantined, and an unsupported or unverified source-rights case is rejected. Jamendo is an optional source that remains disabled unless the owner receives explicit commercial API permission:
- every discovered file remains quarantined; its source page, creator/uploader, license URL, direct media URL, duration, search route and SHA-256 are recorded;
- Openverse uses separate English genre/vocal-profile search routes, then locally validates music category, approved license, file type, duration and vocal metadata; the original source page still must be checked;
- ccMixter searches paired genre/vocal tags (for example `pop+male_vocals`) plus a separate recent-upload text-query lane with offset pagination, parses recording-page tags, and accepts only plain CC BY licenses for the current publishing workflow; it rejects explicit a-cappella/isolated-stem declarations found in API or recording-page tags, while generic `instrumental` tags alone are not treated as a disqualifier;
- Internet Archive builds 48 independent English genre/vocal-profile searches from title and subject phrases, with strict license and metadata exclusions; one candidate at most is admitted from each lane before manual review;
- Wikimedia searches English-song, male-vocalist, female-vocalist, folk, traditional and choir categories, validates upload URLs, supported audio MIME types, duration and CC BY/CC0 license metadata, and keeps uploader separate from unverified performer;
- every result ID is recorded before filtering; normalized URLs, title/creator identities and SHA-256 prevent repeat downloads across sources and runs;
- the shared quarantine manifest is restored from the previous branch artifact before a new search, so candidates stay available across separate Actions runners;
- malformed manifests fail closed; candidate-history persistence retries safe merges if the branch changes during a workflow;
- discovery includes English-specific search routes (ccMixter, Openverse and Wikimedia Commons); source language labels are only clues and the sung language must be confirmed by listening;
- candidate cards retain separate vocal-evidence and English-language metadata tiers; neither tier proves the audible content;
- ccMixter searches are ordered by its documented `num_scores` community-recommendation field. Rating, playlist, remix, download and play counters are saved only when actually returned by the source. A result rank is not a stream count; Openverse does not provide comparable engagement counts in this pipeline;
- every candidate remains **UNREVIEWED - DO NOT PUBLISH** until someone listens to the full recording and verifies the exact recording/composition rights.

**Automated vocal classifier: disabled.** YAMNet rejected all seven owner-approved positive-control tracks in the calibration run (0/7 passed), so it is not used in the discovery workflow and cannot reject candidates. No replacement classifier is enabled until it proves adequate performance on known approved and negative examples. The review page explicitly marks automated screening as not run. Human listening and rights review remain mandatory. Openverse is an index rather than a rights certifier; license metadata must be checked on the original source page.

Jamendo's API terms state that API access is free for non-commercial uses; commercial use, including use directed toward advertising revenue, requires separate permission from Jamendo. Individual track Creative Commons licenses do not override those API terms. Therefore the Jamendo adapter is disabled by default and must not be enabled for monetized publishing without explicit commercial API permission. See the [official Jamendo API terms](https://devportal.jamendo.com/api_terms_of_use).

## Isolated music packages (genre + vocal profile)

Discovery creates separate search lanes for 12 music styles — Romantic/Love Songs, Country/Western/Cowboy, Pop, Jazz, Rock, Blues, Soul/R&B, Folk/Acoustic, Hip-Hop/Rap, Electronic/Dance, Reggae, and Latin — crossed with four vocal profiles: male lead, female lead, mixed duet, and choir/group. Romantic and Western/Cowboy searches are prioritized first for male and female leads. Gospel/Spiritual and clearly religious music are excluded from searches, candidate previews, owner approval, and production. Metadata flags are hard exclusions, while every other candidate still needs a human listening confirmation that it has no clearly religious words or theme.

Search-lane labels are hints only. The review page requires a human reviewer to listen to the full recording and explicitly select its genre and vocal profile. A result found by a "male pop" query is not automatically classified as male or Pop. Mixed duets and choirs are their own packages and are not merged into solo male/female packages.

Every production track must carry an owner-confirmed `music_genre`, `vocal_profile`, and matching `package_id`. Package IDs use `genre__profile`, for example `pop__male`, `pop__female`, `jazz__male`, `jazz__female`, `country_western__male`, or `country_western__female`. Set the build workflow's `package_id` input to one exact package, or `auto` to choose one package with enough approved music. Even in auto mode, the planner selects one package only; minutes from other genres or vocal profiles never fill its 15-minute requirement. Each video cover, thumbnail, tracklist and upload title is labeled with the selected package.

## Build safeguards

- The builder uses only manually approved existing recordings in `songs/human/`.
- Candidate files are never used automatically.
- The builder requires at least 15 minutes of unique audio. It will fail instead of repeating one short clip to fake a 15+ minute compilation.
- No track is looped or repeated to reach the target.
- The old Actions cache for `songs/human` has been removed so the previously cached false-positive cannot silently return.

## Exact-duration build

`python main.py --exact-seconds 1361` is optional and trims the last track with a fade-out. The default build keeps every selected track complete and only requires at least 15 minutes. On `main`, edit `.build-request` to request a production build in GitHub Actions.

## No repeated songs

`used_tracks.json` lists every song already in a video. The build skips them and fails when fewer than 15 minutes of unused approved audio remain.

## Add approved tracks

- Existing songs with vocals and instrumental backing: `songs/human/`
- AI-generated music is deliberately outside this project: no AI song generation, AI-song import folder, or AI-generated track path is supported. AI may still assist with audio screening, metadata checks, and playlist analysis.

Supported formats: MP3, WAV, M4A, OGG, FLAC.

Before adding a track, verify the exact recording and composition rights, commercial use, YouTube monetization, and permission to redistribute it inside a compilation. CC BY/CC0 metadata alone is not a legal guarantee. Content ID claims can still occur.

## Roadmap (free-only)

1. **Better source discovery:** multi-query search, category-aware filtering, license metadata, persistent deduplication, and a quarantine/review queue. Sources must permit commercial use and compilation redistribution; API terms are checked separately from track-level licenses.
2. **Song quality gate:** source metadata may prioritize likely vocal recordings, but human listening decides whether a full song has vocals with instrumental backing. Automated classification stays disabled until a model passes positive-control validation.
3. **Playlist intelligence:** artist/source diversity, duplicate detection, duration planning, loudness consistency, transitions, and no excessive repetition.
4. **Video packaging:** reusable visual templates, tracklist/timestamps, complete credits, and quality checks for final MP4/audio duration.
5. **Retti-inspired AI Retention & Growth Engine:** connect the channel's YouTube Analytics data (with user authorization), identify retention dips and strong segments, review titles/thumbnails/hooks, and generate actionable editing recommendations. It must not invent retention data when Analytics is not connected.
6. **Free/open-source integrations only:** no paid APIs, trials, card-required tools, or subscription dependencies.

## Run

Open GitHub Actions → AI Song Studio → Run workflow to build from already approved songs. To request music discovery, edit `.discovery-request` on `main` and commit the change. The workflow restores the previous quarantine artifact, checks the persistent `discovery_history.json`, pages past known results, and saves the updated ledger to `main`. Discovery never adds candidates to production automatically. If less than 15 minutes of reviewed music are available, the build correctly fails and no MP4 artifact is published.

The schedule is 16:00 UTC (19:00 Iraq time); GitHub may delay scheduled runs. Actions has usage limits and is not guaranteed to support unlimited daily rendering.

## YouTube monetization

A compilation can still be considered reused or repetitive content even when every track is licensed. Add meaningful original value and check YouTube's current monetization policies. No monetization outcome is guaranteed.


## Production-hardening update

- Discovery scans up to 12 pages for each of 10 Openverse query routes, up to 4 pages for each ccMixter route, and up to 4 pages in each of 10 Wikimedia Commons categories. At 20/30/50 results per page respectively, that is a theoretical ceiling of about 5,680 indexed result slots per full run, not a promise that all results exist, are unique, or can be downloaded. Source rate limits, run budgets, duplicate history and per-source candidate caps remain in force.
- Downloaded files remain in candidate quarantine. Metadata evidence (high/medium/low) only prioritizes listening review; it is not an audio-quality verdict. "Beautiful" is subjective, and the previous YAMNet calibration rejected all seven known-positive reference tracks, so the model remains disabled. A person must listen to the whole recording and confirm it is a complete vocal song with instrumental backing.
- Production requires explicit owner approval, human listening, a written recording/composition rights review, a supported HTTPS commercial-use licence (plain CC BY 2.0/2.5/3.0/4.0, CC0 1.0 or Public Domain Mark 1.0), and compilation-redistribution permission. A metadata licence field alone is never treated as proof of rights.
- The unattended candidate shortlist cannot copy files into songs/human or write a production approval manifest. Discovery and production are separate Actions workflows.
- Duplicate checks now include prior SHA-256 and source URL compatibility, normalized title/performer identity, and Chromaprint fingerprints when fpcalc is installed. This is stronger cross-video protection, but no fingerprint system can guarantee detection of every alternate recording, remix or differently performed cover.
- The MP4 builder renders to a pending file, checks streams, codecs, 15+ minute duration, audio level and full FFmpeg decode, then atomically promotes the new MP4. A failed render or QA check does not delete the previous final MP4.
- No music is looped to fill a video. Production stops unless at least 15 minutes of unique, reviewed and rights-approved audio are available. Technical MP4 QA does not replace a final full listen or YouTube Content ID review.


## Audio aesthetics scoring and production capacity

- Candidate audio is ranked using Meta AudioBox Aesthetics. The model reports Content Enjoyment (CE), Production Quality (PQ), Production Complexity (PC), and Content Usefulness (CU). The current scorer samples four 10-second windows and treats its result as advisory; popularity and diversity are separate evidence until the next scoring phase. Human listening and recording/composition rights verification remain mandatory. The model card is CC-BY 4.0; the repository says most code is CC-BY 4.0 and some portions are MIT. See https://github.com/facebookresearch/audiobox-aesthetics and https://huggingface.co/facebook/audiobox-aesthetics.
- The scorer considers eligible quarantined files with an allowed source licence and real local audio. It never approves a track or copies it into the production library. Candidates are shown in descending score order in the review page.
- The production-capacity report separates unused, already-approved minutes from potential candidate minutes. Quarantined audio never counts as approved production time. A build still requires at least 900 seconds (15 minutes) of new, unique, owner-reviewed audio.
- A prior GitHub Actions run rendered and fully decoded a real 1,265.6-second (21-minute) 1080p MP4. That video used five songs. The two unused approved songs represent only about 6 minutes 57 seconds, so the next build correctly stopped. The solution is to replenish the reviewed catalogue, not loop or reuse the five recordings.
- AudioBox inference runs in a CPU-only virtual environment with model caching. If the model cannot be installed or loaded, discovery continues and records that scoring was unavailable; it never fabricates a score.


## Balanced candidate ranking (phase 3)

Each quarantined candidate can receive an advisory 0–100 review score after AudioBox sampling:
- 40% listener-appeal proxy from AudioBox Content Enjoyment (CE).
- 30% technical production proxy from AudioBox Production Quality (PQ).
- 20% popularity/community evidence from counters actually returned by the source. When only ccMixter num_scores ordering is available, it is shown as a weak query-rank proxy, never as a play count.
- 10% metadata-based diversity across genre tags, creator/artist metadata, and discovery sources.

Missing components are not scored as zero: available component weights are renormalized, and the evidence coverage and confidence are shown. Genre/artist/source novelty is calculated relative to the current candidate pool and is not an objective measure of musical originality.

English metadata remains a discovery clue, not proof of the sung language. Full human listening, confirmation of English vocals with instrumental backing, verification of the exact recording and composition rights, and compilation/monetization permission are still mandatory. The score never approves or publishes a song and is not a virality prediction.


## Trend discovery and English-language approval

- \`youtube_trend_radar.py\` uses the official YouTube Data API v3 \`videos.list\` mostPopular chart for the Music category in one region per run (default US). It records chart leads only: video title, artist-channel title, original chart order, published date and API-provided public statistics. It does not download audio, combine regions or merge YouTube API data with the candidate manifest.
- The radar requires a GitHub Actions secret named \`YOUTUBE_API_KEY\`, with YouTube Data API v3 enabled for that key. The workflow artifact expires after 7 days; trend metadata is not committed to the repository. The API response is not evidence of reuse rights or permission to monetize a song.
- Candidate metadata and English search terms are only discovery clues. The owner review page now requires a separate \`english_vocals_confirmed\` check based on listening to the recording. Playlist preflight rejects any song without this explicit confirmation. An English title or tag is not enough.
- SoundCloud's public API terms do not permit using its API to download/store tracks or mix SoundCloud music with other content for videos. Spotify's developer policy restricts automated analysis/aggregation of Spotify content and its use with AI. TikTok's Commercial Music Library licenses sounds for TikTok, not YouTube. YouTube Creator Music is currently available to eligible US YPP creators and restricts Art Tracks, visualizers, lyric and karaoke videos. These are not treated as sources of reusable YouTube compilation audio.
- For current/trending commercial recordings, the lawful path is a direct written licence from the actual master-recording owner and the composition/publishing rights holder. The permission must explicitly cover YouTube synchronization, monetization, territory, term, and use inside compilations; a Content ID channel allowlist/claim release should also be agreed. Do not assume an artist can grant rights controlled by a label, publisher, producer, or sample owner.
- **Important YouTube Partner Program limitation:** YouTube's reused-content examples expressly list collections of songs from different artists as ineligible for monetization, even with permission. A music licence clears copyright use; it does not override the separate YPP reused-content decision. See the current YouTube channel monetization policy before producing a mixed-artist compilation for ad revenue.


## New-upload discovery

ccMixter now has two separate discovery lanes: community-rating order (`num_scores`) and recent uploads ordered by upload date within the previous 12 months (`sort=date`, descending). Recency is not treated as popularity. The two lanes are interleaved before review so recent English-tagged uploads can appear even when established tracks dominate the rating order. Every candidate remains quarantined.


## Resilient multi-source discovery

Discovery now runs through `run_discovery.py`. Providers are isolated into separate subprocesses with individual time limits. A rate limit, timeout, missing optional credential, malformed response, or crash is written to `output/source_health.json` and the remaining providers continue. Candidate manifests and history are checkpointed so a later provider or runner failure does not discard earlier candidates.

The active search set is Openverse, Internet Archive, ccMixter, and Wikimedia Commons. Uncommon Ear is an additional independent catalog and is enabled by the `UNCOMMON_EAR_API_KEY` Actions secret; Jamendo remains disabled unless its commercial API permission is explicitly configured. Internet Archive is no longer pruned or disabled during history recovery.

### Optional Uncommon Ear API key

1. Create a free account at https://uncommonear.com/ and open **Account → API keys**.
2. Create a key and copy it once.
3. In this GitHub repository open **Settings → Secrets and variables → Actions → New repository secret**.
4. Name the secret `UNCOMMON_EAR_API_KEY` and paste the key as its value. Never commit the key into source files.

The adapter searches with commercial-use and no-ShareAlike filters, accepts only verified CC0/CC BY records, and requires a downloadable original on the same public host as the credited source page. Preview-only and cross-host results are skipped. Every accepted candidate still requires full listening and a separate human rights review. The provider's API documentation says its free account has a 20-calls-per-minute and 1,000-calls-per-day allowance, and exposes track-level commercial, ShareAlike, licence, preview, original, and credit fields: https://uncommonear.com/docs/api.

Jamendo remains intentionally gated: its developer terms state that commercial API use (including ad revenue) requires separate permission. We do not scrape sources that prohibit it or use APIs limited to non-commercial use.