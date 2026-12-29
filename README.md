# AI Song Studio

A free-first workflow for researching licensed music candidates and assembling reviewed tracks into a 30-minute video.

## Safety: search results are not approved songs

The Wikimedia Commons search step is improved to:
- search several song/music-specific phrases rather than broad voice terms;
- inspect file categories and metadata;
- reject obvious podcast, speech, interview, voice-intro, and audiobook candidates;
- accept only CC BY or CC0 metadata at the discovery stage;
- place downloads in `songs/candidates/` with an explicit **UNREVIEWED - DO NOT PUBLISH** status.

These filters improve discovery but cannot reliably determine whether a recording is actually a song. A person must listen to every candidate. Move only confirmed songs into `songs/human/` and keep the source/license information. The known false-positive `VIP-Teresa-Drozda.wav` is explicitly excluded.

## Build safeguards

- The builder uses only approved files in `songs/human/` and `songs/ai/`.
- Candidate files are never used automatically.
- The builder requires at least 30 minutes of unique audio. It will fail instead of repeating one short clip to fake a 30-minute compilation.
- Each track can be played at most twice if a future playlist policy needs a small top-up; the current 30-minute unique-audio requirement normally makes that unnecessary.
- The old Actions cache for `songs/human` has been removed so the previously cached false-positive cannot silently return.

## Add approved tracks

- Real songs: `songs/human/`
- AI-generated songs: `songs/ai/`

Supported formats: MP3, WAV, M4A, OGG, FLAC.

Before adding a track, verify the exact recording and composition rights, commercial use, YouTube monetization, and permission to redistribute it inside a compilation. CC BY/CC0 metadata alone is not a legal guarantee. Content ID claims can still occur.

## Feature kit / roadmap (free-only)

1. **Better source discovery:** multi-query search, category-aware filtering, license metadata, deduplication, and a quarantine/review queue. Future sources must be genuinely free, require no card/subscription, and explicitly permit commercial use and compilation redistribution.
2. **Song quality gate:** add a tested open-source audio classifier only after validating it against real songs and speech samples. Until then, listening review is mandatory; no fake AI verification.
3. **Playlist intelligence:** artist/source diversity, duplicate detection, duration planning, loudness consistency, transitions, and no excessive repetition.
4. **Video packaging:** reusable visual templates, tracklist/timestamps, complete credits, and quality checks for final MP4/audio duration.
5. **Retti-inspired AI Retention & Growth Engine:** connect the channel's YouTube Analytics data (with user authorization), identify retention dips and strong segments, review titles/thumbnails/hooks, and generate actionable editing recommendations. It must not invent retention data when Analytics is not connected.
6. **Free/open-source integrations only:** no paid APIs, trials, card-required tools, or subscription dependencies.

## طريقة التشغيل

1. في GitHub افتح **Actions → AI Song Studio → Run workflow**.
2. أول تشغيل سيظهر **فاشلاً**، وهذا متوقع لأنك لم تعتمد أي أغنية بعد. نزّل الملف `music-candidates-unreviewed` من صفحة التشغيل.
3. فك الضغط وافتح `review.html` في المتصفح. استمع لكل مقطع واختر قبول أو رفض.
4. انسخ النتيجة والصقها مكان محتوى `songs/approved.json` ثم احفظ (Commit).
5. شغّل مرة ثانية. إذا بلغ مجموع المقبول 30 دقيقة ستجد الفيديو في `song-compilation`. وإلا كرر الخطوات، فالمقاطع التي قررت بشأنها لا تظهر مجدداً.

The schedule is 16:00 UTC (19:00 Iraq time); GitHub may delay scheduled runs. Actions has usage limits and is not guaranteed to support unlimited daily rendering.

## YouTube monetization

A compilation can still be considered reused or repetitive content even when every track is licensed. Add meaningful original value and check YouTube's current monetization policies. No monetization outcome is guaranteed.
