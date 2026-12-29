# AI Song Studio

This project assembles a 30-minute video from audio files you provide.

## Important: music sources and rights

The workflow does **not** download songs from Free Music Archive, RaoMusic, Tunolo, or any other website. It does not scrape websites, bypass limits, or assume that a free AI plan grants commercial rights.

Before adding a track:
1. Confirm the exact license/terms for that specific track and your account tier.
2. Confirm commercial use and YouTube monetization are allowed.
3. Confirm that placing the track inside a 30-minute music compilation is allowed. Some licenses prohibit redistribution or standalone music collections.
4. Save the track's artist, source URL, and license details so you can complete `output/description.txt`.
5. Do not add tracks with `NC` (NonCommercial) licenses to a monetized channel.

## Add songs

- Real artists: put permitted vocal songs in `songs/human/`.
- AI-generated songs: put permitted vocal songs in `songs/ai/`.

Supported formats: MP3, WAV, M4A, OGG.

## Run

Open GitHub Actions -> AI Song Studio -> Run workflow. On success, download the `song-compilation` artifact from that run. The scheduled workflow is set for 16:00 UTC (19:00 Iraq time), but GitHub may delay scheduled runs.

The workflow creates an MP4 artifact. It does not upload or schedule videos to YouTube. GitHub Actions has usage limits and is not guaranteed to support unlimited daily 30-minute renders.

## Monetization warning

A compilation of third-party tracks may be considered reused or repetitive content by YouTube, even if the tracks are licensed. Add meaningful original value and review YouTube's monetization policies. No monetization outcome is guaranteed.

## Automation limitations

This version only assembles tracks already present in the repository. It does not automatically generate songs, download from libraries, obtain licenses, or publish to YouTube.
