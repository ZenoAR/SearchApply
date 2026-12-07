#!/usr/bin/env python3
"""Report step: cross-posting skill frequency, to prioritize study time.

Aggregates every already-analyzed postings/*.yaml into one frequency table -
which skills come up most often across postings you've saved, cross-referenced
against your own skills.yaml self-rating. This is PLAN.md's "highest-leverage
feature": study the skills that are both frequently required AND ones you're
weak on first, not in whatever order postings happen to be sitting in.

Usage:
    python report.py
"""

from __future__ import annotations

import argparse
import math
from collections import Counter
from pathlib import Path

import yaml

import draft

POSTINGS_DIR = Path(__file__).parent / "postings"
SKILLS_PATH = Path(__file__).parent / "data" / "skills.yaml"

STRONG_LEVELS = {"comfortable", "confident"}


def load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_my_skills() -> dict[str, str]:
    if not SKILLS_PATH.exists():
        return {}
    return {s["name"]: s["level"] for s in load_yaml(SKILLS_PATH)["skills"]}


def load_analyzed_postings() -> list[dict]:
    if not POSTINGS_DIR.exists():
        return []
    postings = [load_yaml(p) for p in sorted(POSTINGS_DIR.glob("*.yaml"))]
    return [p for p in postings if p.get("analysis")]


def build_frequency_table(postings: list[dict]) -> list[dict]:
    required_counts: Counter[str] = Counter()
    preferred_counts: Counter[str] = Counter()

    for posting in postings:
        analysis = posting["analysis"]
        required_counts.update(analysis["required_skills"])
        preferred_counts.update(analysis["preferred_skills"])

    my_skills = load_my_skills()
    total = len(postings)

    rows = []
    for skill in required_counts.keys() | preferred_counts.keys():
        req = required_counts[skill]
        rows.append({
            "skill": skill,
            "required_count": req,
            "required_pct": (100 * req / total) if total else 0.0,
            "preferred_count": preferred_counts[skill],
            "your_level": my_skills.get(skill, "none"),
        })

    rows.sort(key=lambda r: (-r["required_count"], -r["preferred_count"], r["skill"]))
    return rows


def print_report(rows: list[dict], total_postings: int) -> None:
    if not rows:
        print("No analyzed postings yet - run analyze.py on some postings first.")
        return

    print(f"Across {total_postings} analyzed posting(s):\n")
    # Size the skill column to the longest name (+2 spaces) so long names like
    # "requirements-gathering" don't run into the next column.
    w = max(len("SKILL"), *(len(row["skill"]) for row in rows)) + 2
    header = f"{'SKILL':<{w}}{'REQUIRED IN':<16}{'PREFERRED IN':<14}{'YOUR LEVEL':<12}STUDY FIRST"
    print(header)
    print("-" * len(header))

    for row in rows:
        required_str = f"{row['required_count']} ({row['required_pct']:.0f}%)"
        weak_and_needed = row["your_level"] not in STRONG_LEVELS and row["required_count"] > 0
        flag = "*" if weak_and_needed else ""
        print(
            f"{row['skill']:<{w}}{required_str:<16}"
            f"{row['preferred_count']:<14}{row['your_level']:<12}{flag}"
        )


# A skill you already rate "learning" is partway there, so it costs less to finish.
LEVEL_HOURS_FACTOR = {"none": 1.0, "learning": 0.5}


def build_study_plan(postings: list[dict], my_skills: dict[str, str],
                     paths: dict[str, dict]) -> tuple[list[dict], int]:
    """Rank gap skills by payoff per study hour, across every analyzed posting.

    Payoff = postings that REQUIRE the skill. Walking the list in order, also
    track cumulative hours, % of all required-gap slots closed, and how many
    postings end up with no required gaps left ("gap-free").
    Returns (plan, postings_already_gap_free)."""
    # Each posting's required gaps, judged against your CURRENT levels (so
    # bumping a level in skills.yaml shows up without re-analyzing).
    posting_gaps = [
        {s for s in p["analysis"]["required_skills"] if my_skills.get(s, "none") not in STRONG_LEVELS}
        for p in postings
    ]
    counts = Counter(s for gaps in posting_gaps for s in gaps)
    total_slots = sum(counts.values())

    candidates = []
    for skill, count in counts.items():
        level = my_skills.get(skill, "none")
        base = paths.get(skill, {}).get("hours", draft.FALLBACK_GAP_HOURS)
        hours = max(1, round(base * LEVEL_HOURS_FACTOR.get(level, 1.0)))
        candidates.append({"skill": skill, "level": level, "hours": hours,
                           "required_count": count, "per_hour": count / hours})
    # Sorting by payoff/hour IS the best order here: each skill's payoff doesn't
    # depend on which others you've learned, so greedy = optimal.
    candidates.sort(key=lambda c: (-c["per_hour"], -c["required_count"], c["skill"]))

    learned: set[str] = set()
    cum_hours = 0
    cum_slots = 0
    for c in candidates:
        learned.add(c["skill"])
        cum_hours += c["hours"]
        cum_slots += c["required_count"]
        c["cum_hours"] = cum_hours
        c["gaps_closed_pct"] = 100 * cum_slots / total_slots if total_slots else 0.0
        # gaps <= learned: "every gap in this posting is in the learned set"
        c["gap_free"] = sum(1 for gaps in posting_gaps if gaps <= learned)
    already_free = sum(1 for gaps in posting_gaps if not gaps)
    return candidates, already_free


def print_study_plan(plan: list[dict], already_free: int, total_postings: int,
                     hours_per_week: float, top_n: int) -> None:
    if not plan:
        print("\nNo required-skill gaps across your postings - nothing to study.")
        return

    print(f"\nSTUDY PLAN - most payoff per hour first ({hours_per_week:g} hrs/week)")
    print(f"Already gap-free today: {already_free}/{total_postings} postings.\n")
    w = max(len("SKILL"), *(len(c["skill"]) for c in plan[:top_n])) + 2
    header = (f"{'#':<4}{'SKILL':<{w}}{'HRS':<6}{'REQUIRED IN':<13}{'JOBS/HR':<9}"
              f"{'TOTAL HRS':<11}{'WEEKS':<7}{'GAPS CLOSED':<13}JOBS GAP-FREE")
    print(header)
    print("-" * len(header))
    for i, c in enumerate(plan[:top_n], start=1):
        weeks = math.ceil(c["cum_hours"] / hours_per_week)
        print(f"{i:<4}{c['skill']:<{w}}{c['hours']:<6}{c['required_count']:<13}"
              f"{c['per_hour']:<9.1f}{c['cum_hours']:<11}{weeks:<7}"
              f"{str(round(c['gaps_closed_pct'])) + '%':<13}{c['gap_free']}/{total_postings}")
    print("\nHRS is halved for skills you rate 'learning'. Study paths: see the "
          "Catch-up plan in any briefing, or data/learning_paths.yaml.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Cross-posting skill frequency report.")
    parser.add_argument("--top", type=int, default=10, help="Rows in the study plan (default 10)")
    args = parser.parse_args()

    postings = load_analyzed_postings()
    rows = build_frequency_table(postings)
    print_report(rows, len(postings))
    if postings:
        plan, already_free = build_study_plan(postings, load_my_skills(), draft.load_learning_paths())
        print_study_plan(plan, already_free, len(postings), draft.study_hours_per_week(), args.top)


if __name__ == "__main__":
    main()
