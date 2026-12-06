#!/usr/bin/env python3
"""Ingest a manually-pasted job posting into postings/<id>.yaml.

Usage:
    python ingest.py --company "Foo Corp" --title "Backend Engineer" --url "https://..." < posting.txt
    python ingest.py --company "Foo Corp" --title "Backend Engineer" --file posting.txt
    python ingest.py --company "Foo Corp" --title "Backend Engineer"   # then paste, then Ctrl-D
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from datetime import date
from pathlib import Path

import yaml

POSTINGS_DIR = Path(__file__).parent / "postings"


def slugify(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-")


def make_posting_id(company: str, title: str, raw_text: str) -> str:
    digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:6]
    return f"{slugify(company)}-{slugify(title)}-{digest}"


def make_dedupe_key(company: str, title: str) -> str:
    """Same company + same title = same job, whichever board it came from or
    however its text was reworded. Company suffixes like "Inc" are dropped so
    "Hudl" and "Hudl, Inc." collapse together."""
    company_slug = re.sub(r"-(inc|llc|ltd|corp|corporation|co|company)$", "", slugify(company))
    return f"{company_slug}|{slugify(title)}"


_dedupe_index: dict[str, Path] | None = None


def dedupe_index() -> dict[str, Path]:
    """{dedupe_key: posting path} for everything already ingested. Built once
    per process, then kept current as new postings are ingested."""
    global _dedupe_index
    if _dedupe_index is None:
        _dedupe_index = {}
        for path in sorted(POSTINGS_DIR.glob("*.yaml")) if POSTINGS_DIR.exists() else []:
            with path.open(encoding="utf-8") as f:
                posting = yaml.safe_load(f) or {}
            key = posting.get("dedupe_key") or make_dedupe_key(posting.get("company", ""), posting.get("title", ""))
            _dedupe_index.setdefault(key, path)
    return _dedupe_index


def ingest_job(company: str, title: str, raw_text: str, url: str | None = None,
               source: str = "manual", location: str = "",
               salary_min: int | None = None, salary_max: int | None = None) -> tuple[Path, bool]:
    """Ingest one posting. Returns (path, is_new) - is_new is False when the
    same posting (exact text, or same company+title from another board) is
    already stored."""
    raw_text = raw_text.strip()
    if not raw_text:
        raise ValueError("raw_text is empty - nothing to ingest")

    posting_id = make_posting_id(company, title, raw_text)
    POSTINGS_DIR.mkdir(exist_ok=True)
    out_path = POSTINGS_DIR / f"{posting_id}.yaml"

    if out_path.exists():
        # Same company+title+raw_text hashes to the same id - this exact
        # posting was already ingested. Don't overwrite it: it may already
        # have analysis/drafts/review state we'd otherwise wipe out.
        return out_path, False

    key = make_dedupe_key(company, title)
    index = dedupe_index()
    if key in index:
        return index[key], False  # cross-source / reworded duplicate

    posting = {
        "id": posting_id,
        "company": company,
        "title": title,
        "url": url,
        "source": source,
        "location": location,
        "salary_min": salary_min,
        "salary_max": salary_max,
        "dedupe_key": key,
        "date_added": date.today().isoformat(),
        "raw_text": raw_text,
        "analysis": None,  # filled in by the `analyze` step
    }

    with out_path.open("w", encoding="utf-8") as f:
        yaml.safe_dump(posting, f, sort_keys=False, allow_unicode=True, width=100)

    index[key] = out_path
    return out_path, True


def ingest(company: str, title: str, raw_text: str, url: str | None = None,
           source: str = "manual") -> Path:
    return ingest_job(company, title, raw_text, url, source)[0]


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest a manually-pasted job posting.")
    parser.add_argument("--company", required=True)
    parser.add_argument("--title", required=True)
    parser.add_argument("--url", default=None)
    parser.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Path to a text file containing the posting body. If omitted, reads from stdin.",
    )
    args = parser.parse_args()

    if args.file:
        raw_text = args.file.read_text(encoding="utf-8")
    else:
        print("Paste the job posting text, then press Ctrl-D when done:", file=sys.stderr)
        raw_text = sys.stdin.read()

    out_path = ingest(args.company, args.title, raw_text, args.url)
    print(f"Saved posting to {out_path}")


if __name__ == "__main__":
    main()
