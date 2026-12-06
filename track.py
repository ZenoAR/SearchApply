#!/usr/bin/env python3
"""Track step: the application-status ledger (data/tracker.csv).

A posting gets its first row here the moment `review` approves a draft for it
(status="saved") - reviewing IS what starts tracking an application. After
that, update status by hand as things progress.

Usage:
    python track.py update <posting_id> --status applied
    python track.py update <posting_id> --status interviewing --notes "Phone screen scheduled"
    python track.py list
"""

from __future__ import annotations

import argparse
import csv
from datetime import date
from pathlib import Path

TRACKER_PATH = Path(__file__).parent / "data" / "tracker.csv"

FIELDNAMES = [
    "posting_id", "company", "role", "source", "tier",
    "date_saved", "date_applied", "status", "fit_score", "feedback_notes",
]
VALID_STATUSES = {"saved", "applied", "interviewing", "offer", "rejected", "withdrawn"}


def ensure_tracker_exists() -> None:
    if not TRACKER_PATH.exists():
        TRACKER_PATH.parent.mkdir(exist_ok=True)
        with TRACKER_PATH.open("w", newline="", encoding="utf-8") as f:
            csv.DictWriter(f, fieldnames=FIELDNAMES).writeheader()


def read_rows() -> list[dict]:
    ensure_tracker_exists()
    with TRACKER_PATH.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_rows(rows: list[dict]) -> None:
    with TRACKER_PATH.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(rows)


def add_posting(posting_id: str, company: str, role: str, source: str,
                tier: str = "", fit_score: float | str = "") -> None:
    """Add the first tracker row for a posting, status='saved'. No-op if it's
    already tracked (re-reviewing a posting shouldn't duplicate its row)."""
    rows = read_rows()
    if any(r["posting_id"] == posting_id for r in rows):
        return

    rows.append({
        "posting_id": posting_id,
        "company": company,
        "role": role,
        "source": source,
        "tier": tier,
        "date_saved": date.today().isoformat(),
        "date_applied": "",
        "status": "saved",
        "fit_score": fit_score,
        "feedback_notes": "",
    })
    write_rows(rows)


def update_status(posting_id: str, status: str, notes: str | None = None) -> None:
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {sorted(VALID_STATUSES)}, got {status!r}")

    rows = read_rows()
    match = next((r for r in rows if r["posting_id"] == posting_id), None)
    if match is None:
        raise ValueError(f"{posting_id} is not tracked yet - run review.py on it first")

    match["status"] = status
    if status == "applied" and not match["date_applied"]:
        match["date_applied"] = date.today().isoformat()
    if notes:
        match["feedback_notes"] = notes

    write_rows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description="Update or list tracked applications.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    update_parser = subparsers.add_parser("update", help="Update a tracked posting's status")
    update_parser.add_argument("posting", help="Posting id")
    update_parser.add_argument("--status", required=True, choices=sorted(VALID_STATUSES))
    update_parser.add_argument("--notes", default=None)

    subparsers.add_parser("list", help="List all tracked postings")

    args = parser.parse_args()

    try:
        if args.command == "update":
            update_status(args.posting, args.status, args.notes)
            print(f"{args.posting} -> {args.status}")
        elif args.command == "list":
            rows = read_rows()
            if not rows:
                print("Nothing tracked yet.")
            for r in rows:
                print(f"{r['posting_id']:45s} {r['status']:14s} fit={r['fit_score']}")
    except ValueError as e:
        raise SystemExit(f"Error: {e}")


if __name__ == "__main__":
    main()
