"""Rank quarantined candidates with Meta AudioBox Aesthetics.

AudioBox axes: CE (Content Enjoyment), PQ (Production Quality),
PC (Production Complexity), CU (Content Usefulness).
This is only a review-priority aid. It never approves or publishes audio.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
import subprocess
from pathlib import Path
import tempfile
from typing import Any

import used_tracks
from ranking_intelligence import build_balanced_ranking, rank_manifest
from fetch_human_tracks import allowed_license

MODEL_ID = "facebook/audiobox-aesthetics"
MODEL_VERSION = "0.0.4"
DEFAULT_SAMPLES = 4
DEFAULT_WINDOW_SECONDS = 10
DEFAULT_MAX_CANDIDATES = 20


def plan_windows(duration_seconds: float, samples: int = DEFAULT_SAMPLES,
                 window_seconds: int = DEFAULT_WINDOW_SECONDS) -> list[tuple[int, int]]:
    """Spread equal-duration windows across the entire recording."""
    duration = float(duration_seconds)
    if not math.isfinite(duration) or duration < 5:
        raise ValueError("Recording is too short for aesthetic sampling")
    if samples < 1 or window_seconds < 5:
        raise ValueError("At least one sample of five seconds or longer is required")
    window = min(int(window_seconds), int(duration))
    latest_start = max(0, int(duration) - window)
    starts = (
        [latest_start // 2]
        if samples == 1
        else [round(latest_start * index / (samples - 1)) for index in range(samples)]
    )
    result = []
    for start in starts:
        pair = (int(start), int(start) + window)
        if pair not in result:
            result.append(pair)
    return result


def aggregate_scores(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    """Aggregate section predictions into a stable 0–100 ranking signal."""
    if not predictions:
        raise ValueError("AudioBox returned no predictions")
    axes: dict[str, float] = {}
    for axis in ("CE", "PQ", "PC", "CU"):
        values = []
        for row in predictions:
            try:
                value = float(row[axis])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f"AudioBox output is missing a valid {axis} value") from exc
            if not math.isfinite(value):
                raise ValueError(f"AudioBox returned an invalid {axis} score")
            values.append(value)
        axes[axis] = round(sum(values) / len(values), 3)

    ce_values = sorted(float(row["CE"]) for row in predictions)
    enjoyment_floor = ce_values[max(0, math.floor((len(ce_values) - 1) * 0.25))]
    # 70% enjoyment, 20% technical production quality, 10% lower-quartile enjoyment.
    blended = 0.70 * axes["CE"] + 0.20 * axes["PQ"] + 0.10 * enjoyment_floor
    rank_score = round(min(10.0, max(0.0, blended)) * 10.0, 1)
    return {
        "status": "scored",
        "model": MODEL_ID,
        "model_version": MODEL_VERSION,
        "rank_score_100": rank_score,
        "axes_mean": axes,
        "content_enjoyment_floor": round(enjoyment_floor, 3),
        "sample_count": len(predictions),
        "sample_scores": [
            {axis: round(float(row[axis]), 3) for axis in ("CE", "PQ", "PC", "CU")}
            for row in predictions
        ],
        "ranking_only": True,
        "human_listening_required": True,
        "rights_review_required": True,
        "approval_status": "UNREVIEWED - DO NOT PUBLISH",
        "interpretation": (
            "Relative AI review priority across sampled song sections; "
            "not a guarantee of listener preference."
        ),
    }


def _identity_keys(records: dict) -> set[str]:
    result: set[str] = set()
    if not isinstance(records, dict):
        return result
    for item in records.values():
        if not isinstance(item, dict):
            continue
        for key in (
            str(item.get("sha256", "")).strip().lower(),
            str(item.get("page_url", "")).strip().lower().rstrip("/"),
            used_tracks.identity_key(str(item.get("title", "")), str(item.get("artist", ""))),
        ):
            if key:
                result.add(key)
    return result


def select_candidates(manifest: dict, candidate_dir: Path, used: set[str],
                      approved: dict, limit: int = DEFAULT_MAX_CANDIDATES) -> list[tuple[str, dict]]:
    """Select eligible unreviewed vocal-metadata candidates from quarantine."""
    if not isinstance(manifest, dict):
        raise RuntimeError("Candidate manifest must be a JSON object")
    excluded = set(used) | _identity_keys(approved)
    ranked = []
    candidate_root = Path(candidate_dir).resolve()

    for name, item in manifest.items():
        if not isinstance(item, dict) or Path(str(name)).name != str(name):
            continue
        if not allowed_license(str(item.get("license", "")), str(item.get("license_url", ""))):
            continue
        evidence = item.get("metadata_evidence")
        if not isinstance(evidence, dict) or evidence.get("vocal_metadata_level") not in {"high", "medium"}:
            continue
        quality = item.get("audio_quality")
        if isinstance(quality, dict) and quality.get("status") == "scored" and quality.get("model") == MODEL_ID:
            continue
        try:
            duration = float(item.get("duration_seconds", 0) or 0)
        except (TypeError, ValueError):
            continue
        if not 60 <= duration <= 900:
            continue

        path = (candidate_root / str(name)).resolve()
        if path.parent != candidate_root or not path.is_file() or path.stat().st_size == 0:
            continue
        digest = str(item.get("sha256", "")).strip().lower()
        if len(digest) != 64 or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            continue
        source = str(item.get("page_url", "")).strip().lower().rstrip("/")
        identity = used_tracks.identity_key(str(item.get("title", "")), str(item.get("artist", "")))
        keys = {digest, source, identity} - {""}
        if keys & excluded:
            continue

        priority = int(evidence.get("review_priority", 3) or 3)
        ranked.append((priority, -duration, str(name).casefold(), str(name), item))

    ranked.sort(key=lambda row: (row[0], row[1], row[2]))
    return [(row[3], row[4]) for row in ranked[:max(0, int(limit))]]


def _atomic_json(path: Path, payload: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temp_name, path)
    except Exception:
        Path(temp_name).unlink(missing_ok=True)
        raise


def _install_soundfile_torchaudio_loader() -> None:
    """Provide a reliable WAV decoder for AudioBox on minimal CPU runners.

    torchaudio 2.8 may route load() through TorchCodec and fail when its
    FFmpeg backend is unavailable. SoundFile/librosa's libsndfile wheel can
    decode the normalized PCM WAV without relying on that backend.
    """
    import soundfile as sf
    import torch
    import torchaudio

    def load_with_soundfile(uri, frame_offset=0, num_frames=-1, normalize=True,
                            channels_first=True, format=None, buffer_size=4096,
                            backend=None):
        audio, sample_rate = sf.read(
            str(uri), start=int(frame_offset), frames=int(num_frames),
            dtype="float32", always_2d=True,
        )
        waveform = torch.from_numpy(audio.copy())
        if channels_first:
            waveform = waveform.transpose(0, 1).contiguous()
        return waveform, int(sample_rate)

    torchaudio.load = load_with_soundfile


def _convert_to_audiobox_wav(source: Path, destination: Path) -> None:
    """Decode any FFmpeg-supported source format to a stable PCM WAV for AudioBox."""
    command = [
        "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
        "-i", str(source), "-vn", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", str(destination),
    ]
    completed = subprocess.run(command, capture_output=True, text=True, timeout=180)
    if completed.returncode != 0 or not destination.is_file() or destination.stat().st_size < 1024:
        detail = (completed.stderr or completed.stdout or "FFmpeg produced no usable WAV").strip()
        raise RuntimeError(f"FFmpeg audio normalization failed: {detail[-1200:]}")


def score_queue(root: Path, manifest_path: Path, candidate_dir: Path,
                predictor: Any | None = None, limit: int = DEFAULT_MAX_CANDIDATES,
                samples: int = DEFAULT_SAMPLES,
                window_seconds: int = DEFAULT_WINDOW_SECONDS) -> dict:
    """Score quarantine candidates in place; never moves or approves any audio."""
    root = Path(root).resolve()
    manifest_path = Path(manifest_path)
    candidate_dir = Path(candidate_dir)
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Candidate manifest cannot be read: {exc}") from exc
    if not isinstance(manifest, dict):
        raise RuntimeError("Candidate manifest must be a JSON object")

    used = used_tracks.keys(used_tracks.load(root))
    approved_path = root / "approved.json"
    try:
        approved = json.loads(approved_path.read_text(encoding="utf-8")) if approved_path.exists() else {}
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Owner approval file is unreadable; refusing to continue: {exc}") from exc

    selected = select_candidates(manifest, candidate_dir, used, approved, limit)
    if not selected:
        rank_manifest(manifest)
        _atomic_json(manifest_path, manifest)
        report = {
            "status": "no_eligible_unscored_candidates",
            "model": MODEL_ID,
            "selected_count": 0,
            "scored_count": 0,
            "ranking": [],
            "balanced_ranking": build_balanced_ranking(manifest),
            "human_listening_required": True,
            "rights_review_required": True,
            "automatic_approval": False,
        }
        _atomic_json(root / "output" / "music_quality_report.json", report)
        return report

    if predictor is None:
        try:
            from audiobox_aesthetics.infer import initialize_predictor
            predictor = initialize_predictor()
        except Exception as exc:
            reason = f"AudioBox unavailable: {type(exc).__name__}: {exc}"
            for name, item in selected:
                item["audio_quality"] = {
                    "status": "not_scored", "model": MODEL_ID, "reason": reason,
                    "human_listening_required": True,
                    "approval_status": "UNREVIEWED - DO NOT PUBLISH",
                }
            rank_manifest(manifest)
            _atomic_json(manifest_path, manifest)
            report = {
                "status": "scorer_unavailable", "model": MODEL_ID,
                "selected_count": len(selected), "scored_count": 0,
                "reason": reason, "ranking_is_advisory": True,
                "balanced_ranking": build_balanced_ranking(manifest),
            }
            _atomic_json(root / "output" / "music_quality_report.json", report)
            return report

    ranking = []
    scored = 0
    failed = 0
    failure_reasons: list[dict[str, str]] = []
    for name, item in selected:
        path = (candidate_dir / name).resolve()
        try:
            duration = float(item["duration_seconds"])
            windows = plan_windows(duration, samples=samples, window_seconds=window_seconds)
            # AudioBox/torchaudio on current CPU runners may not have a decoder
            # registered for MP3/OGG/OGA. Decode with FFmpeg first, then give
            # AudioBox a plain mono PCM WAV while retaining original time windows.
            with tempfile.TemporaryDirectory(prefix="audiobox-") as temp_dir:
                normalized = Path(temp_dir) / "normalized.wav"
                _convert_to_audiobox_wav(path, normalized)
                _install_soundfile_torchaudio_loader()
                batch = [
                    {"path": str(normalized), "start_time": start, "end_time": end}
                    for start, end in windows
                ]
                prediction = predictor.forward(batch)
            assessment = aggregate_scores(prediction)
            assessment["window_seconds"] = min(window_seconds, int(duration))
            assessment["windows"] = [{"start": start, "end": end} for start, end in windows]
            item["audio_quality"] = assessment
            ranking.append({
                "file": name, "title": item.get("title", ""), "artist": item.get("artist", ""),
                "rank_score_100": assessment["rank_score_100"],
                "content_enjoyment": assessment["axes_mean"]["CE"],
                "production_quality": assessment["axes_mean"]["PQ"],
                "sample_count": assessment["sample_count"],
                "approval_status": "UNREVIEWED - DO NOT PUBLISH",
            })
            scored += 1
        except Exception as exc:
            failed += 1
            reason = f"{type(exc).__name__}: {exc}"
            item["audio_quality"] = {
                "status": "error", "model": MODEL_ID,
                "reason": reason,
                "human_listening_required": True,
                "approval_status": "UNREVIEWED - DO NOT PUBLISH",
            }
            failure_reasons.append({"file": name, "reason": reason})
            print(f"AUDIOBOX_SCORE_ERROR {name}: {reason}", flush=True)
        # Persist after each recording so a cancelled Actions job does not lose scores.
        _atomic_json(manifest_path, manifest)

    rank_manifest(manifest)
    ranking.sort(key=lambda row: row["rank_score_100"], reverse=True)
    report = {
        "status": "completed" if scored else "no_candidates_scored",
        "model": MODEL_ID, "model_version": MODEL_VERSION,
        "created_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "candidate_limit": limit, "selected_count": len(selected),
        "scored_count": scored, "failed_count": failed,
        "failure_reasons": failure_reasons,
        "ranking": ranking,
        "balanced_ranking": build_balanced_ranking(manifest),
        "scoring_policy": {
            "appeal": "40% AudioBox Content Enjoyment",
            "audio_quality": "30% AudioBox Production Quality",
            "popularity": "20% source-returned community counters; otherwise an explicitly weak ccMixter query-rank proxy",
            "diversity": "10% candidate-pool genre/artist/source novelty",
            "missing_data": "Unavailable components are omitted and remaining weights renormalized, never set to zero.",
            "not_a_virality_prediction": True,
        },
        "human_listening_required": True,
        "rights_review_required": True, "automatic_approval": False,
    }
    _atomic_json(manifest_path, manifest)
    _atomic_json(root / "output" / "music_quality_report.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Rank vocal song candidates with Meta AudioBox Aesthetics.")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--max-candidates", type=int, default=DEFAULT_MAX_CANDIDATES)
    parser.add_argument("--samples", type=int, default=DEFAULT_SAMPLES)
    parser.add_argument("--window-seconds", type=int, default=DEFAULT_WINDOW_SECONDS)
    args = parser.parse_args()
    root = args.root.resolve()
    report = score_queue(
        root, root / "songs" / "candidates" / "candidate_manifest.json",
        root / "songs" / "candidates", limit=args.max_candidates,
        samples=args.samples, window_seconds=args.window_seconds,
    )
    print(json.dumps({k: v for k, v in report.items() if k != "ranking"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
