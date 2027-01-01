"""Canonical names and HTTPS URLs for supported Creative Commons licences."""
from __future__ import annotations

import re
from urllib.parse import urlsplit, urlunsplit

CC_BY_VERSIONS = ("2.0", "2.5", "3.0", "4.0")


def normalize_license_url(value: str) -> str:
    """Return a canonical HTTPS Creative Commons URL, or empty for unsupported URLs."""
    raw = str(value or "").strip()
    try:
        parsed = urlsplit(raw)
        port = parsed.port
    except ValueError:
        return ""
    if (
        parsed.scheme.lower() not in {"http", "https"}
        or parsed.hostname != "creativecommons.org"
        or parsed.username is not None
        or parsed.password is not None
        or port not in {None, 443}
    ):
        return ""
    path = re.sub(r"/+", "/", parsed.path or "").rstrip("/")
    allowed = {f"/licenses/by/{version}" for version in CC_BY_VERSIONS}
    allowed.update({"/publicdomain/zero/1.0", "/publicdomain/mark/1.0"})
    if path not in allowed:
        return ""
    return urlunsplit(("https", "creativecommons.org", path + "/", "", ""))


def canonical_license_name(value: str) -> str:
    """Map supported licence URLs to the exact display labels used by production."""
    normalized = normalize_license_url(value)
    if not normalized:
        return ""
    path = urlsplit(normalized).path.rstrip("/")
    match = re.fullmatch(r"/licenses/by/(2\\.0|2\\.5|3\\.0|4\\.0)", path)
    if match:
        return f"CC BY {match.group(1)}"
    if path == "/publicdomain/zero/1.0":
        return "CC0 1.0"
    if path == "/publicdomain/mark/1.0":
        return "Public Domain Mark 1.0"
    return ""
