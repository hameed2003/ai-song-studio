"""Import only owner-approved tracks; do not run discovery during video builds."""
from fetch_human_tracks import fetch_approved


def main() -> int:
    records = fetch_approved()
    print(f"Owner-approved recordings imported for production: {len(records)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
