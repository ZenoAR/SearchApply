#!/usr/bin/env python3
"""Review step: print a posting's drafts, gate them behind human confirmation.

Nothing gets tracked without you explicitly approving it here - this is the
hard gate PLAN.md calls for between `draft` and `track`. Approving prints
every draft you've generated for the posting (resume, cover letter, briefing -
whichever exist) in one pass, then adds the posting to tracker.csv with
status="saved" if you confirm.

Usage:
    python review.py <posting_id>
"""

from __future__ import annotations

import argparse
from pathlib import Path

import yaml

import track

POSTINGS_DIR = Path(__file__).parent / "postings"
DRAFTS_DIR = Path(__file__).parent / "drafts"
COMPANIES_PATH = Path(__file__).parent / "data" / "companies.yaml"

DRAFT_KINDS = ["resume", "cover_letter", "cover_letter_draft", "briefing"]


def load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def lookup_tier(company: str) -> str:
    """Best-effort tier lookup from companies.yaml. Empty string if the file
    doesn't exist yet or the company isn't on your target list - reviewing a
    posting never depends on it being pre-listed there."""
    if not COMPANIES_PATH.exists():
        return ""
    companies = load_yaml(COMPANIES_PATH) or []
    for c in companies:
        if c["name"].lower() == company.lower():
            return c.get("tier", "")
    return ""


def print_draft(path: Path, label: str) -> None:
    print(f"\n{'=' * 70}\n{label}\n{'=' * 70}")
    print(path.read_text(encoding="utf-8"))


def review_posting(posting_id: str) -> None:
    posting_path = POSTINGS_DIR / f"{posting_id}.yaml"
    if not posting_path.exists():
        raise ValueError(f"no posting found for {posting_id}")
    posting = load_yaml(posting_path)

    found_any = False
    for kind in DRAFT_KINDS:
        draft_path = DRAFTS_DIR / f"{posting_id}_{kind}.md"
        if draft_path.exists():
            label = f"{kind.upper()} DRAFT — {posting['title']} at {posting['company']}"
            print_draft(draft_path, label)
            found_any = True

    if not found_any:
        raise ValueError(f"no drafts found for {posting_id} - run draft.py first")

    answer = input("\nMark this posting ready to track? [y/N] ").strip().lower()
    if answer != "y":
        print("Not marked ready. Edit the draft file(s) directly, then re-run review when ready.")
        return

    tier = lookup_tier(posting["company"])
    fit_score = (posting.get("analysis") or {}).get("fit_score", "")
    track.add_posting(
        posting_id=posting_id,
        company=posting["company"],
        role=posting["title"],
        source=posting.get("source", ""),
        tier=tier,
        fit_score=fit_score,
    )
    print(f"Marked ready - added to {track.TRACKER_PATH}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Review a posting's drafts before tracking it.")
    parser.add_argument("posting", help="Posting id")
    args = parser.parse_args()

    try:
        review_posting(args.posting)
    except ValueError as e:
        raise SystemExit(f"Error: {e}")


if __name__ == "__main__":
    main()
