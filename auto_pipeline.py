"""Turn freshly discovered ccMixter candidates into a production manifest, unattended.

Nothing here claims human review: every record is marked automatic.
  python auto_pipeline.py            select songs and write songs/approved_tracks.json
  python auto_pipeline.py --remember mark the built songs as used
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
from pathlib import Path

import used_tracks
from discovery_history import DiscoveryHistory
from fetch_human_tracks import allowed_license

ROOT = Path(__file__).resolve().parent
TARGET_SECONDS = 1260
VOCAL = re.compile(r"(^|[^a-z])(female_vocals|male_vocals|vocals|vocal|singing)($|[^a-z])")
BLOCKED = re.compile(r"a[ _-]?cappell?a|acapella|instrumental[ _-]only|spoken|speech|poetry|podcast|"
                     r"stems?($|[^a-z])|sample($|[^a-z])|loop")


def eligible(item: dict, used: set[str]) -> bool:
    tags = f"{item.get('discovery_tags', '')} {item.get('source_page_tags', '')}".lower()
    keys = {str(item.get("sha256", "")).lower(), str(item.get("page_url", "")).lower().rstrip("/")}
    return (
        item.get("discovery_source") == "ccMixter"
        and allowed_license(str(item.get("license", "")), str(item.get("license_url", "")))
        and 120 <= float(item.get("duration_seconds", 0)) <= 480
        and bool(VOCAL.search(tags))
        and not BLOCKED.search(f"{tags} {str(item.get('title', '')).lower()}")
        and not keys & used
    )


def select(manifest: dict, used: set[str], target: int = TARGET_SECONDS) -> list[tuple[str, dict]]:
    chosen, artists, total = [], set(), 0.0
    for name, item in sorted(manifest.items()):
        artist = str(item.get("artist", "")).casefold()
        if not artist or artist in artists or not eligible(item, used):
            continue
        chosen.append((name, item))
        artists.add(artist)
        total += float(item["duration_seconds"])
        if total >= target:
            return chosen
    raise RuntimeError(f"Only {total / 60:.1f} minutes of eligible new songs; run again to find more.")


def production_record(name: str, item: dict) -> dict:
    return {
        "id": item["sha256"][:16], "path": f"songs/human/{name}", "title": item["title"],
        "artist": item["artist"], "source_url": item["page_url"], "license": item["license"],
        "license_url": item["license_url"], "approved": True,
        "approval_mode": "automatic_owner_policy", "human_reviewed": False,
        "rights_verified": False, "commercial_use_allowed": True,
        "compilation_redistribution_allowed": True, "content_type": "vocal_with_instrumental",
        "attribution_text": f"{item['title']} by {item['artist']} ({item['license']}) {item['page_url']}",
    }


def remember_used(root: Path) -> None:
    records = json.loads((root / "songs" / "approved_tracks.json").read_text(encoding="utf-8"))["tracks"]
    built = (root / "output" / "tracklist.txt").read_text(encoding="utf-8")
    history = DiscoveryHistory(root / "discovery_history.json")
    published = []
    for record in records:
        if record["title"] not in built:
            continue
        record["sha256"] = __import__("hashlib").sha256((root / record["path"]).read_bytes()).hexdigest()
        published.append(record)
        for entry in history.records.values():
            if str(entry.get("sha256", "")).lower() == record["sha256"]:
                entry["status"] = "approved"
    used_tracks.record(root, published, "auto")
    history.save()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--remember", action="store_true")
    if parser.parse_args().remember:
        remember_used(ROOT)
        return
    candidates = ROOT / "songs" / "candidates"
    manifest = json.loads((candidates / "candidate_manifest.json").read_text(encoding="utf-8"))
    chosen = select(manifest, used_tracks.keys(used_tracks.load(ROOT)))
    human = ROOT / "songs" / "human"
    human.mkdir(parents=True, exist_ok=True)
    for name, _ in chosen:
        shutil.copyfile(candidates / name, human / name)
    (ROOT / "songs" / "approved_tracks.json").write_text(json.dumps(
        {"schema_version": 1, "tracks": [production_record(n, i) for n, i in chosen]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Automatically selected {len(chosen)} songs (not human reviewed).")


if __name__ == "__main__":
    main()
