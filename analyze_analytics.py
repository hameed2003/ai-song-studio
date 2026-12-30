"""Rank videos from a YouTube Studio CSV export (English column names).

Usage: python analyze_analytics.py "Table data.csv"
It reports only what the export contains and never invents retention data.
"""
from __future__ import annotations

import csv
import sys


def seconds(value: str) -> int:
    total = 0
    for part in value.strip().split(":"):
        total = total * 60 + int(part)
    return total


def rank(path: str) -> list[tuple[str, int, int]]:
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        needed = {"Video title", "Views", "Average view duration"}
        if not needed <= set(reader.fieldnames or []):
            raise ValueError(f"The export must contain these columns: {sorted(needed)}")
        rows = [
            (row["Video title"], int(row["Views"].replace(",", "")), seconds(row["Average view duration"]))
            for row in reader
            if row["Video title"] and row["Average view duration"]
        ]
    return sorted(rows, key=lambda row: (row[2], row[1]), reverse=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    for title, views, duration in rank(sys.argv[1]):
        print(f"{duration // 60}:{duration % 60:02d} average | {views} views | {title}")
