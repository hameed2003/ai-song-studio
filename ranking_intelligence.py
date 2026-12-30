"""Transparent, evidence-aware scoring for quarantined song candidates.

Scores prioritize human review; they never approve tracks or predict virality.
Missing evidence is omitted and the remaining weights are renormalized.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

WEIGHTS = {
    "appeal": 0.40,
    "audio_quality": 0.30,
    "popularity": 0.20,
    "diversity": 0.10,
}
COUNTER_WEIGHTS = {
    "play_count": 0.40,
    "downloads_count": 0.25,
    "playlist_inclusions": 0.20,
    "ratings_count": 0.10,
    "remix_count": 0.05,
}
MAX_CC_MIXTER_RANK = 120

GENRES = (
    "drum and bass", "trip hop", "hip hop", "r&b", "rhythm and blues",
    "alternative", "classical", "electronic", "experimental", "orchestral",
    "downtempo", "ambient", "acoustic", "indie", "country", "reggae",
    "metal", "punk", "blues", "jazz", "soul", "funk", "folk", "rock",
    "house", "techno", "dance", "pop", "latin", "world", "disco",
    "gospel", "afrobeat", "synthwave", "singer songwriter",
)


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(parsed) or parsed < 0:
        return None
    return parsed


def _percentile_scores(values: dict[str, float]) -> dict[str, float]:
    """Return tie-aware percentile ranks; a lone observation is neutral, not 100."""
    if not values:
        return {}
    ordered = sorted((value, key) for key, value in values.items())
    count = len(ordered)
    if count == 1:
        return {ordered[0][1]: 50.0}
    result: dict[str, float] = {}
    index = 0
    while index < count:
        end = index + 1
        while end < count and ordered[end][0] == ordered[index][0]:
            end += 1
        average_rank = (index + end - 1) / 2
        score = 100.0 * average_rank / (count - 1)
        for position in range(index, end):
            result[ordered[position][1]] = round(score, 2)
        index = end
    return result


def _community(item: dict) -> dict:
    evidence = item.get("community_engagement")
    return evidence if isinstance(evidence, dict) else {}


def _metric_values(manifest: dict) -> dict[str, dict[str, float]]:
    values: dict[str, dict[str, float]] = {name: {} for name in COUNTER_WEIGHTS}
    for filename, item in manifest.items():
        if not isinstance(item, dict):
            continue
        metrics = _community(item).get("metrics")
        if not isinstance(metrics, dict):
            continue
        for metric in COUNTER_WEIGHTS:
            number = _number(metrics.get(metric))
            if number is not None:
                values[metric][filename] = math.log1p(number)
    return values


def popularity_evidence(filename: str, item: dict,
                        percentile_tables: dict[str, dict[str, float]]) -> dict:
    """Use source counters when available; query rank is explicitly a weaker proxy."""
    community = _community(item)
    metrics = community.get("metrics")
    metrics = metrics if isinstance(metrics, dict) else {}
    component_scores = []
    used_fields = []
    for metric, weight in COUNTER_WEIGHTS.items():
        score = percentile_tables.get(metric, {}).get(filename)
        if score is not None:
            component_scores.append((score, weight))
            used_fields.append(metric)

    if component_scores:
        total_weight = sum(weight for _, weight in component_scores)
        score = sum(value * weight for value, weight in component_scores) / total_weight
        return {
            "score_100": round(score, 2),
            "basis": "source_returned_community_counters",
            "metrics_used": used_fields,
            "observed_metric_values": {
                field: metrics[field] for field in used_fields if field in metrics
            },
            "sample_count_by_metric": {
                field: len(percentile_tables.get(field, {})) for field in used_fields
            },
            "confidence": "medium" if max(
                len(percentile_tables.get(field, {})) for field in used_fields
            ) >= 3 else "low",
            "play_count_available": "play_count" in metrics,
            "interpretation": (
                "Relative community-counter evidence within this candidate pool. "
                "Ratings, downloads and playlist counts are not interchangeable with plays."
            ),
        }

    rank = _number(community.get("within_query_rank"))
    method = str(community.get("ranking_method", "")).lower()
    if rank is not None and rank >= 1 and "num_scores" in method:
        score = max(0.0, 100.0 * (1.0 - (rank - 1.0) / (MAX_CC_MIXTER_RANK - 1.0)))
        return {
            "score_100": round(score, 2),
            "basis": "ccmixter_query_rank_proxy",
            "metrics_used": [],
            "query_rank": int(rank),
            "confidence": "low",
            "play_count_available": False,
            "interpretation": (
                "Search-result prominence proxy based on num_scores order; "
                "not a verified audience, download or stream count."
            ),
        }

    return {
        "score_100": None,
        "basis": "unavailable",
        "metrics_used": [],
        "confidence": "unavailable",
        "play_count_available": False,
        "interpretation": "No comparable source engagement counter is available; missing is not zero.",
    }


def _tag_text(item: dict) -> str:
    values = []
    for key in ("discovery_tags", "source_page_tags", "genres", "genre"):
        value = item.get(key)
        if isinstance(value, (list, tuple, set)):
            values.extend(str(part) for part in value)
        elif value:
            values.append(str(value))
    return " ".join(values).casefold()


def _genres_for(item: dict) -> set[str]:
    text = re.sub(r"[_-]+", " ", _tag_text(item))
    found = set()
    for genre in GENRES:
        pattern = r"(?<![a-z0-9])" + re.escape(genre) + r"(?![a-z0-9])"
        if re.search(pattern, text):
            found.add(genre)
    return found


def diversity_evidence(filename: str, item: dict, manifest: dict,
                       genre_counts: Counter, artist_counts: Counter,
                       source_counts: Counter) -> dict:
    genres = _genres_for(item)
    artist = str(item.get("artist") or item.get("attributed_creator") or "").strip().casefold()
    source = str(item.get("discovery_source") or "").strip().casefold()
    parts = []
    if genres:
        novelty = sum(100.0 / math.sqrt(max(1, genre_counts[genre])) for genre in genres) / len(genres)
        parts.append(("genre_novelty", novelty, 0.50))
    if artist and artist not in {"unknown", "n/a", "none"}:
        parts.append(("artist_novelty", 100.0 / math.sqrt(max(1, artist_counts[artist])), 0.30))
    if source:
        parts.append(("source_novelty", 100.0 / math.sqrt(max(1, source_counts[source])), 0.20))
    if not parts:
        return {
            "score_100": None, "basis": "insufficient_metadata",
            "genres": sorted(genres), "confidence": "unavailable",
        }
    weight_total = sum(weight for _, _, weight in parts)
    score = sum(value * weight for _, value, weight in parts) / weight_total
    return {
        "score_100": round(min(100.0, max(0.0, score)), 2),
        "basis": "candidate_pool_metadata_novelty",
        "genres": sorted(genres),
        "artist_track_count": artist_counts[artist] if artist else None,
        "source_candidate_count": source_counts[source] if source else None,
        "components": {name: round(value, 2) for name, value, _ in parts},
        "confidence": "medium" if genres and artist else "low",
        "interpretation": (
            "Metadata-based novelty within the current candidate pool, not an objective "
            "genre classification or proof of musical originality."
        ),
    }


def combine_components(appeal_score: float | None,
                       quality_score: float | None,
                       popularity_score: float | None,
                       diversity_score: float | None) -> dict:
    supplied = {
        "appeal": appeal_score,
        "audio_quality": quality_score,
        "popularity": popularity_score,
        "diversity": diversity_score,
    }
    available = {}
    for name, value in supplied.items():
        number = _number(value)
        if number is not None:
            available[name] = min(100.0, number)
    covered_weight = sum(WEIGHTS[name] for name in available)
    if "appeal" not in available or "audio_quality" not in available or covered_weight <= 0:
        return {
            "status": "awaiting_audio_quality",
            "score_100": None,
            "coverage_percent": round(covered_weight * 100, 1),
            "components": available,
            "weights": WEIGHTS.copy(),
        }
    score = sum(available[name] * WEIGHTS[name] for name in available) / covered_weight
    return {
        "status": "scored",
        "score_100": round(score, 2),
        "coverage_percent": round(covered_weight * 100, 1),
        "components": available,
        "weights": WEIGHTS.copy(),
        "available_components": list(available),
        "missing_components": [name for name in WEIGHTS if name not in available],
        "missing_data_policy": "Omit unavailable components and renormalize; never treat missing as zero.",
    }


def rank_manifest(manifest: dict) -> dict:
    """Attach auditable popularity, diversity and balanced scores in-place."""
    if not isinstance(manifest, dict):
        raise TypeError("Candidate manifest must be a dictionary")
    metric_values = _metric_values(manifest)
    percentiles = {
        metric: _percentile_scores(values) for metric, values in metric_values.items()
    }
    genre_counts = Counter()
    artist_counts = Counter()
    source_counts = Counter()
    for item in manifest.values():
        if not isinstance(item, dict):
            continue
        genre_counts.update(_genres_for(item))
        artist = str(item.get("artist") or item.get("attributed_creator") or "").strip().casefold()
        source = str(item.get("discovery_source") or "").strip().casefold()
        if artist and artist not in {"unknown", "n/a", "none"}:
            artist_counts[artist] += 1
        if source:
            source_counts[source] += 1

    for filename, item in manifest.items():
        if not isinstance(item, dict):
            continue
        popularity = popularity_evidence(filename, item, percentiles)
        diversity = diversity_evidence(
            filename, item, manifest, genre_counts, artist_counts, source_counts
        )
        item["popularity_evidence"] = popularity
        item["diversity_evidence"] = diversity

        audio = item.get("audio_quality")
        axes = audio.get("axes_mean") if isinstance(audio, dict) else None
        appeal = quality = None
        if isinstance(axes, dict):
            ce = _number(axes.get("CE"))
            pq = _number(axes.get("PQ"))
            if ce is not None and pq is not None and ce <= 10 and pq <= 10:
                appeal = round(ce * 10.0, 2)
                quality = round(pq * 10.0, 2)

        components = combine_components(
            appeal,
            quality,
            popularity.get("score_100"),
            diversity.get("score_100"),
        )
        if components["status"] == "scored":
            coverage = components["coverage_percent"]
            confidence = (
                "high" if coverage >= 99 and popularity.get("confidence") == "medium"
                else "medium" if coverage >= 70
                else "limited"
            )
        else:
            confidence = "not_scored"
        item["balanced_score"] = {
            **components,
            "confidence": confidence,
            "human_listening_required": True,
            "english_audio_confirmation_required": True,
            "rights_review_required": True,
            "automatic_approval": False,
            "interpretation": (
                "Review-priority score only. Appeal is AudioBox Content Enjoyment; "
                "audio quality is AudioBox Production Quality; popularity uses only "
                "source-returned counters or a clearly labelled weak query-rank proxy; "
                "diversity is metadata novelty within this candidate pool. "
                "This does not predict virality."
            ),
        }
    return {
        "candidate_count": len(manifest),
        "audiobox_scored_count": sum(
            1 for item in manifest.values()
            if isinstance(item, dict)
            and isinstance(item.get("balanced_score"), dict)
            and item["balanced_score"].get("status") == "scored"
        ),
        "popularity_counter_coverage": {
            metric: len(values) for metric, values in metric_values.items()
        },
        "weights": WEIGHTS.copy(),
        "missing_data_policy": "No missing component is converted to zero.",
    }


def build_balanced_ranking(manifest: dict) -> list[dict]:
    rows = []
    for filename, item in manifest.items():
        if not isinstance(item, dict):
            continue
        score = item.get("balanced_score")
        if not isinstance(score, dict) or score.get("status") != "scored":
            continue
        audio = item.get("audio_quality") or {}
        axes = audio.get("axes_mean") or {}
        popularity = item.get("popularity_evidence") or {}
        rows.append({
            "file": filename,
            "title": item.get("title", ""),
            "artist": item.get("artist", ""),
            "balanced_score_100": score.get("score_100"),
            "coverage_percent": score.get("coverage_percent"),
            "confidence": score.get("confidence"),
            "appeal_score_100": score.get("components", {}).get("appeal"),
            "audio_quality_score_100": score.get("components", {}).get("audio_quality"),
            "popularity_score_100": score.get("components", {}).get("popularity"),
            "popularity_basis": popularity.get("basis"),
            "diversity_score_100": score.get("components", {}).get("diversity"),
            "content_enjoyment_10": axes.get("CE"),
            "production_quality_10": axes.get("PQ"),
            "english_audio_confirmation_required": True,
            "rights_review_required": True,
            "approval_status": "UNREVIEWED - DO NOT PUBLISH",
        })
    rows.sort(key=lambda row: (
        float(row.get("balanced_score_100") or 0),
        float(row.get("coverage_percent") or 0),
    ), reverse=True)
    return rows
