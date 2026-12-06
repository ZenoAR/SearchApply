#!/usr/bin/env python3
"""Run source -> ingest -> analyze -> draft unattended, across every company
in companies.yaml, so there's a ranked batch of drafts ready to review later.

Deliberately stops short of review/track/cover-letter: those need a human (or
an API key + your explicit choice to spend on it), which is the whole reason
`review` exists as a separate hard gate. Run this once - e.g. right before
heading out for the day - then work through the printed review queue (ranked
by interest first, skill fit second) with review.py when you're back.

Usage:
    python pipeline.py
    python pipeline.py --min-fit 0.3   # skip drafting postings below this fit_score
"""

from __future__ import annotations

import argparse
import traceback
from datetime import datetime
from pathlib import Path

import yaml

import analyze
import digest
import draft
import source
import track

LOG_PATH = Path(__file__).parent / "pipeline.log"


def load_yaml(path: Path) -> dict | list:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def log(message: str) -> None:
    print(message)
    with LOG_PATH.open("a", encoding="utf-8") as f:
        f.write(message + "\n")


def run_sourcing() -> None:
    if not source.COMPANIES_PATH.exists():
        log("No companies.yaml found - skipping sourcing. Use ingest.py manually instead.")
        return

    prefs = source.load_prefs()
    companies = load_yaml(source.COMPANIES_PATH) or []
    for company in companies:
        try:
            source.source_company(company, prefs)
        except Exception as e:
            log(f"  [error] sourcing {company['name']}: {e}")

    try:
        source.source_remote_boards(prefs)
    except Exception as e:
        log(f"  [error] remote boards: {e}")


def posting_rank_key(posting: dict, interest_keywords: dict) -> tuple[int, float, list[str]]:
    """(interest_score, fit_for_ranking, matched_categories) - sort by this,
    descending, to put on-interest + good-fit postings first. An unknown fit
    (None) ranks as 0.5 so it can still be sorted against real scores."""
    text = f"{posting['company']} {posting['title']} {posting['raw_text']}"
    interest_score, categories = source.score_interest(text, interest_keywords)
    fit_score = analyze.fit_for_ranking(posting["analysis"]["fit_score"])
    return interest_score, fit_score, categories


def run_analyze_and_draft(min_fit: float, interest_keywords: dict) -> int:
    tracked_ids = {row["posting_id"] for row in track.read_rows()}
    pending = []  # postings that still need analysis and/or a draft

    for posting_path in sorted(analyze.POSTINGS_DIR.glob("*.yaml")):
        posting = load_yaml(posting_path)
        posting_id = posting["id"]

        if posting_id in tracked_ids:
            continue  # already reviewed in a prior run - leave it alone

        # Re-analyze every unreviewed posting each run (cheap regex work), so
        # edits to skills.yaml or skill_vocabulary.yaml re-score old postings
        # too, not just ones ingested after the edit.
        try:
            analyze.analyze_posting(posting_path)
            posting = load_yaml(posting_path)
        except Exception as e:
            log(f"  [error] analyzing {posting_id}: {e}")
            continue
        fit = posting["analysis"]["fit_score"]
        if fit is not None and fit < min_fit:
            continue  # unknown fit is never skipped - we can't tell it's low
        if (draft.DRAFTS_DIR / f"{posting_id}_resume.md").exists():
            continue  # already drafted in a prior run

        pending.append(posting)

    # Interest first, fit second: draft (and log) the best-ranked postings first.
    # Sort on just (interest_score, fit_score) - comparing the categories list
    # too would be a meaningless alphabetical tiebreak, and lists of differing
    # content can't always be compared cleanly anyway.
    pending.sort(key=lambda p: posting_rank_key(p, interest_keywords)[:2], reverse=True)

    drafted = 0
    for posting in pending:
        interest_score, fit_score, categories = posting_rank_key(posting, interest_keywords)
        try:
            draft.draft_resume(posting["id"])
            draft.draft_briefing(posting["id"])
            drafted += 1
            tag = f"[{', '.join(categories)}]" if categories else "[no interest match]"
            log(f"  drafted: {posting['id']} fit={analyze.fit_display(posting['analysis']['fit_score'])} {tag}")
        except Exception as e:
            log(f"  [error] drafting {posting['id']}: {e}")

    return drafted


def print_review_queue(interest_keywords: dict) -> None:
    """Everything drafted but not yet reviewed, ranked interest-first,
    fit-second - this is the actual "what do I look at tonight" list."""
    tracked_ids = {row["posting_id"] for row in track.read_rows()}
    queue = []

    for posting_path in sorted(analyze.POSTINGS_DIR.glob("*.yaml")):
        posting = load_yaml(posting_path)
        posting_id = posting["id"]
        has_draft = (draft.DRAFTS_DIR / f"{posting_id}_resume.md").exists()
        if posting.get("analysis") and has_draft and posting_id not in tracked_ids:
            queue.append(posting)

    if not queue:
        log("Review queue is empty.")
        return

    queue.sort(key=lambda p: posting_rank_key(p, interest_keywords)[:2], reverse=True)

    log("\nReview queue (interest first, fit second):")
    for posting in queue:
        interest_score, fit_score, categories = posting_rank_key(posting, interest_keywords)
        tag = ", ".join(categories) if categories else "no interest match"
        fit_text = analyze.fit_display(posting["analysis"]["fit_score"])
        log(f"  {posting['id']:65s} fit={fit_text:<5} {tag}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run source -> ingest -> analyze -> draft unattended for every company in companies.yaml."
    )
    parser.add_argument(
        "--min-fit", type=float, default=0.0,
        help="Skip drafting postings below this fit_score (0.0-1.0). Default 0.0 = draft everything matched.",
    )
    parser.add_argument(
        "--allow-weekends", action="store_true",
        help="Run even on Saturday/Sunday. Without this flag, weekend runs are a no-op - "
             "lets a scheduler fire this every day without listing weekdays itself, "
             "while still letting you manually test on a weekend with this flag.",
    )
    parser.add_argument(
        "--no-digest", action="store_true",
        help="Skip writing the phone digest (digest.py) at the end of the run.",
    )
    args = parser.parse_args()

    if datetime.now().weekday() >= 5 and not args.allow_weekends:  # 5=Saturday, 6=Sunday
        log(f"\n=== pipeline run: {datetime.now().isoformat(timespec='seconds')} - skipped (weekend) ===")
        return

    interest_keywords = source.load_interest_keywords()

    log(f"\n=== pipeline run: {datetime.now().isoformat(timespec='seconds')} ===")
    run_sourcing()
    drafted = run_analyze_and_draft(args.min_fit, interest_keywords)
    log(f"Done. {drafted} new posting(s) drafted this run.")
    print_review_queue(interest_keywords)

    if not args.no_digest:
        try:
            log(f"Digest written to {digest.build_digest()}")
        except Exception as e:
            log(f"  [error] building digest: {e}")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        # Unattended runs have no console - make sure a crash lands in the log.
        log("[fatal]\n" + traceback.format_exc())
        raise
