# Playlist Intelligence — ChatGPT branch

This module is an isolated preflight tool. It does not modify the production builder or approve any discovered music automatically.

## Approval manifest

Create `songs/approved_tracks.json` from this example only after personally listening to each recording and verifying the rights:

```json
{
  "schema_version": 1,
  "tracks": [
    {
      "id": "unique-track-id",
      "path": "songs/human/example-song.mp3",
      "title": "Example Song",
      "artist": "Artist Name",
      "source_url": "https://source.example/recording-page",
      "license": "Exact license name",
      "license_url": "https://license.example/terms",
      "approved": true,
      "human_reviewed": true,
      "rights_verified": true,
      "commercial_use_allowed": true,
      "compilation_redistribution_allowed": true,
      "content_type": "vocal_with_instrumental"
    }
  ]
}
```

A self-entered `true` value is an approval declaration, not proof of rights. Keep documentation of the license and permission outside this minimal manifest as appropriate.

Supported content type for this playlist is `vocal_with_instrumental`. A cappella, instrumental-only, speech, podcast, and unknown content must not be marked as this type.

## Run preflight

Requirements: Python 3.11+ and FFprobe (installed with FFmpeg).

```bash
python playlist_intelligence.py
```

Options:

```bash
python playlist_intelligence.py --root . --manifest songs/approved_tracks.json --target-seconds 900 --report output/playlist_preflight.json
```

The default target is 900 seconds (15 minutes).\n\nExit code is 0 only when at least the requested duration of unique, technically readable, manually approved audio is available. Otherwise it exits non-zero and still writes a JSON report.

## What this proves — and does not prove

It checks file location, extension, audio stream, duration, duplicate SHA-256 content, explicit review/rights declarations, and a simple artist/source-diversity preference in playlist selection.

It cannot determine whether a file is genuinely a song, whether instruments are audible, whether the lyrics are acceptable, or whether the uploader truly owns the rights. A human must listen and verify those facts. It also does not claim to detect near-duplicate recordings with different encodings.
