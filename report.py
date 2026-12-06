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
from collections import Counter
from pathlib import Path

import yaml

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


def main() -> None:
    argparse.ArgumentParser(description="Cross-posting skill frequency report.").parse_args()
    postings = load_analyzed_postings()
    rows = build_frequency_table(postings)
    print_report(rows, len(postings))


if __name__ == "__main__":
    main()
