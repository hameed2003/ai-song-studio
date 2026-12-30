"""Rank candidate review priority using source metadata only.

This is not an audio classifier and never approves, rejects, or deletes a track.
Every candidate still requires full human listening and recording-level rights review.
"""
from __future__ import annotations

import re


def _normalize(value) -> str:
    if isinstance(value, (list, tuple, set)):
        value = " ".join(str(part) for part in value)
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).strip()


def evaluate_candidate_metadata(item: dict) -> dict:
    if not isinstance(item, dict):
        raise ValueError("Candidate metadata must be an object")

    source = _normalize(item.get("discovery_source"))
    title = _normalize(item.get("title"))
    query = _normalize(item.get("discovery_query") or item.get("discovery_category"))
    tags = _normalize([
        item.get("discovery_tags", ""),
        item.get("source_page_tags", []),
        item.get("categories", []),
    ])
    signals = []
    warnings = []

    if "ccmixter" in source:
        explicit_vocal_terms = (
            "male vocals", "female vocals", "vocals", "singer songwriter",
            "male vocal", "female vocal", "singing",
        )
        matched = [term for term in explicit_vocal_terms if term in tags]
        if matched:
            level = "high"
            signals.extend(f"ccMixter tag: {term}" for term in matched)
        elif any(term in query for term in ("vocals", "vocal", "singing", "singer", "song")):
            level = "medium"
            signals.append(f"Search route suggests vocal content: {query}")
        else:
            level = "low"
            warnings.append("No explicit vocal tag found in ccMixter source metadata.")

        has_instrumental_tag = "instrumental" in tags
        has_vocal_tag = bool(matched)
        if has_instrumental_tag and not has_vocal_tag:
            warnings.append(
                "Source tags mention instrumental music but do not explicitly mention vocals; "
                "listen before prioritizing."
            )
            level = "low"
        elif has_instrumental_tag and has_vocal_tag:
            signals.append("Source metadata mentions both vocals and instrumentation.")
    elif "openverse" in source:
        tags = _normalize(item.get("discovery_tags"))
        vocal_terms = (
            "vocal", "vocals", "singing", "singer", "female vocal",
            "male vocal", "choir", "chorus",
        )
        instrument_terms = (
            "guitar", "bass", "drum", "piano", "keyboard", "synth",
            "strings", "violin", "cello", "percussion", "trumpet",
            "saxophone", "harmonica", "banjo", "accordion", "ukulele",
            "flute", "organ", "orchestra",
        )
        vocal_matches = [term for term in vocal_terms if term in tags]
        instrument_matches = [term for term in instrument_terms if term in tags]
        if vocal_matches and instrument_matches:
            level = "high"
            signals.extend(f"Openverse vocal tag: {term}" for term in vocal_matches)
            signals.extend(f"Openverse instrument tag: {term}" for term in instrument_matches)
        elif vocal_matches:
            level = "medium"
            signals.extend(f"Openverse vocal tag: {term}" for term in vocal_matches)
            warnings.append("Openverse metadata has no clear instrument/accompaniment tag.")
        else:
            level = "low"
            warnings.append("Openverse metadata does not contain a clear vocal-performance tag.")
    elif "wikimedia" in source or "commons" in source:
        category = _normalize(item.get("discovery_category") or item.get("discovery_query"))
        page_categories = _normalize(item.get("categories", []))
        combined = " ".join((category, page_categories, title))
        strong_terms = (
            "vocal music", "male singing", "female singing", "male vocalist",
            "female vocalist", "choral music", "choir",
        )
        matched = [term for term in strong_terms if term in combined]
        if matched:
            level = "high"
            signals.extend(f"Wikimedia category/metadata: {term}" for term in matched)
        elif "song" in combined or "songs" in combined:
            level = "medium"
            signals.append("Wikimedia song category; vocal performance is not independently verified.")
        elif "folk music" in combined or "traditional music" in combined:
            level = "low"
            signals.append("Wikimedia folk/traditional category; may include instrumental recordings.")
        else:
            level = "low"
            warnings.append("Wikimedia metadata contains no clear vocal-performance category.")

        if not item.get("performer_verified", False):
            warnings.append("Performer is not verified; source attribution/creator is not necessarily the performer.")
    else:
        level = "low"
        warnings.append("No source-specific vocal metadata evaluator is available for this source.")

    priorities = {"high": 1, "medium": 2, "low": 3}
    if not signals:
        signals.append("No reliable positive vocal metadata signal.")
    warnings.append(
        "Metadata priority is only a review aid. It does not confirm audible singing, "
        "instrumental backing, completeness, or legal rights."
    )
    return {
        "vocal_metadata_level": level,
        "review_priority": priorities[level],
        "signals": signals,
        "warnings": warnings,
        "human_listening_required": True,
        "automated_audio_verdict": "not_performed",
    }
