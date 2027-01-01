"""Content preference filters for AI Song Studio discovery and approval.

The metadata filter rejects clearly religious titles/tags/categories. It is a
conservative screening aid, not an audio classifier; every track still needs
human listening and an explicit non-religious-content confirmation.
"""
from __future__ import annotations

import re

RELIGIOUS_CONTENT_TERMS = (
    "gospel", "hymn", "hymns", "hymnal", "worship", "praise and worship",
    "prayer", "prayers", "praying", "psalm", "psalms", "psalter",
    "church", "christian", "christianity", "jesus", "christ", "god", "lord",
    "mass", "sanctus", "credo", "agnus dei", "kyrie", "requiem",
    "ave maria", "gloria in excelsis", "hallelujah", "hosanna",
    "sacred", "spiritual", "liturgical", "liturgy", "magnificat", "te deum",
  "canticle", "benediction", "church service", "divine office",
    "religious", "religion", "bible", "scripture",
)


def _flatten(value) -> list[str]:
    if value is None or isinstance(value, (bool, int, float)):
        return []
    if isinstance(value, dict):
        return [part for child in value.values() for part in _flatten(child)]
    if isinstance(value, (list, tuple, set)):
        return [part for child in value for part in _flatten(child)]
    return [str(value)]


def religious_metadata_matches(*values) -> list[str]:
    """Return explicit religious-content indicators found in supplied metadata."""
    text = " ".join(_flatten(values)).casefold()
    normalized = re.sub(r"[^a-z0-9]+", " ", text).strip()
    padded = f" {normalized} "
    return [
        term for term in RELIGIOUS_CONTENT_TERMS
        if f" {term} " in padded
    ]


def has_religious_metadata(*values) -> bool:
    return bool(religious_metadata_matches(*values))
