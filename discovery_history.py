"""Persistent cross-run history for music discovery.

Every source result is recorded before filtering or downloading, so later Actions
runs can skip already-seen recordings. The ledger stores source IDs, stable URLs,
content hashes, and a conservative title/creator identity.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

SCHEMA_VERSION = 1

LEGACY_INCOMPLETE_SEEN_REASONS = {
    "Search result recorded before metadata/audio screening",
    "Source metadata inspected",
    "Archive item indexed; metadata and eligible audio files not yet reviewed",
    "Track indexed; license and audio access checked next",
    "Commons file indexed; metadata, license and audio checked next",
}
UNKNOWN_CREATORS = {
    "", "unknown", "creator not listed", "performer not verified",
    "artist not listed", "not available", "none",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normal_text(value: str) -> str:
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return " ".join(re.findall(r"[\w]+", value, flags=re.UNICODE))


def _normal_url(value: str) -> str:
    value = str(value or "").strip()
    if not value:
        return ""
    parts = urlsplit(value)
    if parts.scheme.lower() not in {"http", "https"} or not parts.hostname:
        return ""
    # Drop volatile query strings/fragments (tracking tokens and signatures)
    # while retaining the stable host and media/source path.
    host = parts.hostname.lower()
    if parts.port:
        host = f"{host}:{parts.port}"
    path = re.sub(r"/+", "/", parts.path or "/").rstrip("/")
    volatile = {"token", "access_token", "signature", "sig", "expires", "auth", "policy", "fbclid", "gclid"}
    stable_query = [
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.casefold() not in volatile and not key.casefold().startswith("utm_")
    ]
    return urlunsplit((parts.scheme.lower(), host, path, urlencode(sorted(stable_query)), ""))


def _identity(title: str, creator: str) -> str:
    normalized_title = _normal_text(title)
    normalized_creator = _normal_text(creator)
    if not normalized_title or normalized_creator in {
        _normal_text(value) for value in UNKNOWN_CREATORS
    }:
        return ""
    return normalized_title + "|" + normalized_creator


class DiscoveryHistory:
    """Read/write a durable discovery ledger; malformed ledgers fail closed."""

    def __init__(self, path: Path):
        self.path = Path(path)
        if self.path.exists():
            try:
                payload = json.loads(self.path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise RuntimeError(f"Discovery history is unreadable; refusing to reset it: {exc}") from exc
            if (
                not isinstance(payload, dict)
                or payload.get("schema_version") != SCHEMA_VERSION
                or not isinstance(payload.get("records"), dict)
            ):
                raise RuntimeError("Discovery history has an unsupported or malformed schema; refusing to reset it")
            self.records = payload["records"]
        else:
            self.records: dict[str, dict] = {}

    @staticmethod
    def key(source: str, source_id: str) -> str:
        source_key = _normal_text(source).replace(" ", "_")
        identifier = str(source_id or "").strip()
        if not source_key or not identifier:
            raise ValueError("A source name and stable source ID are required")
        return f"{source_key}:{identifier}"

    def find_match(
        self,
        source: str = "",
        source_id: str = "",
        *,
        title: str = "",
        creator: str = "",
        page_url: str = "",
        media_url: str = "",
        sha256: str = "",
        policy_version: int = 0,
    ) -> str | None:
        """Return an existing match, or allow one controlled recheck after a policy change.

        Approved, quarantined candidate and duplicate records remain immutable.
        Older non-terminal records may be inspected once under a newer policy.
        Transient failures are always eligible for a later retry.
        """
        rechecking_key = ""
        if source and source_id:
            exact_key = self.key(source, source_id)
            existing = self.records.get(exact_key)
            if isinstance(existing, dict):
                status = str(existing.get("status", ""))
                old_version = int(existing.get("policy_version", 0) or 0)
                if (
                    status in {"retryable", "processing"}
                    or (
                        status == "seen"
                        and str(existing.get("reason", "")) in LEGACY_INCOMPLETE_SEEN_REASONS
                    )
                ):
                    # A runner may have stopped in a legacy pre-screen state.
                    # Revisit only known incomplete legacy records; normal "seen" stays terminal.
                    rechecking_key = exact_key
                elif (
                    policy_version > old_version
                    and status not in {"approved", "candidate", "duplicate"}
                ):
                    rechecking_key = exact_key
                else:
                    return exact_key

        normalized_page = _normal_url(page_url)
        normalized_media = _normal_url(media_url)
        identity = _identity(title, creator)
        digest = str(sha256 or "").strip().lower()

        for key, record in self.records.items():
            if key == rechecking_key:
                # Do not match the same old record by its URL/title while it is
                # intentionally being reconsidered under a newer policy.
                continue
            if not isinstance(record, dict):
                continue
            if digest and record.get("sha256") == digest:
                return key
            if normalized_page and record.get("page_url_normalized") == normalized_page:
                return key
            if normalized_media and record.get("media_url_normalized") == normalized_media:
                return key
            if identity and record.get("title_creator_key") == identity:
                return key
        return None

    def remember(
        self,
        source: str,
        source_id: str,
        *,
        title: str = "",
        creator: str = "",
        page_url: str = "",
        media_url: str = "",
        sha256: str = "",
        query: str = "",
        status: str = "seen",
        reason: str = "",
        duplicate_of: str = "",
        policy_version: int | None = None,
    ) -> str:
        """Record a discovered item and enrich its metadata as it is checked."""
        key = self.key(source, source_id)
        now = _now()
        record = self.records.get(key)
        if not isinstance(record, dict):
            record = {
                "source": source,
                "source_id": str(source_id),
                "first_seen_at": now,
                "queries": [],
            }
            self.records[key] = record

        record["last_seen_at"] = now
        for field, value in (
            ("title", title),
            ("creator", creator),
            ("page_url", page_url),
            ("media_url", media_url),
            ("sha256", str(sha256 or "").strip().lower()),
            ("reason", reason),
            ("duplicate_of", duplicate_of),
        ):
            if value:
                record[field] = value
        if page_url:
            record["page_url_normalized"] = _normal_url(page_url)
        if media_url:
            record["media_url_normalized"] = _normal_url(media_url)
        identity = _identity(title or record.get("title", ""), creator or record.get("creator", ""))
        if identity:
            record["title_creator_key"] = identity

        queries = record.setdefault("queries", [])
        if query and query not in queries:
            queries.append(query)
            del queries[:-12]

        # Preserve terminal status and its precedence: approved > candidate > duplicate.
        # A duplicate can never replace an owner approval or an existing candidate.
        existing_status = record.get("status", "")
        if existing_status == "approved":
            if status == "approved":
                record["status"] = status
        elif existing_status == "candidate":
            if status in {"candidate", "approved"}:
                record["status"] = status
        elif existing_status == "duplicate":
            if status == "duplicate":
                record["status"] = status
        elif status:
            record["status"] = status
        if reason:
            record["reason"] = reason
        if policy_version is not None:
            record["policy_version"] = max(
                int(record.get("policy_version", 0) or 0),
                int(policy_version),
            )
        return key

    def seed_approved_manifest(self, manifest_path: Path) -> int:
        """Seed the ledger with all existing approved/owner-reviewed recordings."""
        manifest_path = Path(manifest_path)
        if not manifest_path.exists():
            return 0
        try:
            payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Cannot read approved music manifest: {exc}") from exc
        if not isinstance(payload, dict):
            raise RuntimeError("approved.json must be an object; refusing to seed an invalid file")

        added = 0
        for filename, item in payload.items():
            if not isinstance(item, dict):
                continue
            page_url = str(item.get("page_url") or item.get("source_url") or "").strip()
            media_url = str(item.get("direct_url") or "").strip()
            host = urlsplit(page_url).hostname or urlsplit(media_url).hostname or "approved"
            path_parts = [part for part in urlsplit(page_url).path.split("/") if part]
            if "ccmixter.org" in host:
                source = "ccmixter"
                source_id = path_parts[-1] if path_parts and path_parts[-1].isdigit() else Path(filename).stem
            elif "openverse" in host:
                source = "openverse"
                source_id = str(item.get("openverse_id") or Path(filename).stem)
            elif "archive.org" in host:
                source = "internet_archive"
                source_id = path_parts[-1] if path_parts else Path(filename).stem
            elif "wikimedia.org" in host:
                source = "wikimedia_commons"
                source_id = path_parts[-1] if path_parts else Path(filename).stem
            elif "jamendo.com" in host or "jamen.do" in host:
                source = "jamendo"
                source_id = str(item.get("jamendo_id") or (path_parts[-1] if path_parts else Path(filename).stem))
            else:
                source = host
                source_id = Path(filename).stem

            key = self.key(source, source_id)
            if key not in self.records:
                added += 1
            self.remember(
                source,
                source_id,
                title=str(item.get("title") or Path(filename).stem),
                creator=str(item.get("performer_confirmed") or item.get("artist") or ""),
                page_url=page_url,
                media_url=media_url,
                sha256=str(item.get("sha256") or ""),
                query="approved-library-seed",
                status="approved",
                reason="Already present in the owner-approved music library",
            )
        return added

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": SCHEMA_VERSION,
            "record_count": len(self.records),
            "records": self.records,
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        temporary.replace(self.path)
