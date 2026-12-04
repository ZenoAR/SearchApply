#!/usr/bin/env python3
"""Source step: pull postings from a company's public ATS board and ingest
the ones matching your role/location keywords.

Supports Greenhouse and Lever's public, unauthenticated job-board APIs (see
PLAN.md's ATS integration notes). Companies whose ats/board_slug aren't known
yet are skipped - use `discover` to find them.

Usage:
    python source.py discover <slug>       # try slug against both ATS APIs
    python source.py fetch <company name>  # pull + filter + ingest from companies.yaml
    python source.py fetch --all           # do that for every company with a known ats
"""

from __future__ import annotations

import argparse
import html
from html.parser import HTMLParser
from pathlib import Path

import requests
import yaml

import ingest

COMPANIES_PATH = Path(__file__).parent / "data" / "companies.yaml"
PREFERENCES_PATH = Path(__file__).parent / "data" / "preferences.yaml"

REQUEST_TIMEOUT = 10


def load_yaml(path: Path) -> dict | list:
    with path.open() as f:
        return yaml.safe_load(f)


class _HTMLTextExtractor(HTMLParser):
    """Strips HTML tags down to plain text, inserting a newline at block-level
    tag boundaries so paragraphs/list items don't run together."""

    BLOCK_TAGS = {"p", "div", "li", "br", "h1", "h2", "h3", "h4", "ul", "ol"}

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def get_text(self) -> str:
        lines = [line.strip() for line in "".join(self.parts).splitlines()]
        return "\n".join(line for line in lines if line)


def html_to_text(raw_html: str) -> str:
    """Greenhouse's `content` field is HTML-entity-escaped (literal &lt;div&gt;
    instead of <div>); Lever's `lists[].content` is plain HTML. html.unescape()
    is a safe no-op on already-plain HTML, so this handles both."""
    extractor = _HTMLTextExtractor()
    extractor.feed(html.unescape(raw_html))
    return extractor.get_text()


# --- ATS discovery ---------------------------------------------------------

def probe_greenhouse(slug: str) -> bool:
    resp = requests.get(
        f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
        timeout=REQUEST_TIMEOUT,
    )
    return resp.status_code == 200


def probe_lever(slug: str) -> bool:
    resp = requests.get(
        f"https://api.lever.co/v0/postings/{slug}",
        params={"mode": "json"},
        timeout=REQUEST_TIMEOUT,
    )
    return resp.status_code == 200


def discover_ats(slug: str) -> str | None:
    if probe_greenhouse(slug):
        return "greenhouse"
    if probe_lever(slug):
        return "lever"
    return None


# --- Fetching ----------------------------------------------------------

def fetch_greenhouse_jobs(slug: str) -> list[dict]:
    resp = requests.get(
        f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
        params={"content": "true"},
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()

    jobs = []
    for job in resp.json()["jobs"]:
        jobs.append({
            "title": job["title"],
            "url": job.get("absolute_url"),
            "location": (job.get("location") or {}).get("name", ""),
            "raw_text": html_to_text(job.get("content", "")),
        })
    return jobs


def fetch_lever_jobs(slug: str) -> list[dict]:
    resp = requests.get(
        f"https://api.lever.co/v0/postings/{slug}",
        params={"mode": "json"},
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()

    jobs = []
    for job in resp.json():
        sections = [job.get("descriptionPlain", "")]
        for section in job.get("lists", []):
            sections.append(section.get("text", ""))  # section heading, e.g. "Nice-to-haves"
            sections.append(html_to_text(section.get("content", "")))
        jobs.append({
            "title": job["text"],
            "url": job.get("hostedUrl"),
            "location": (job.get("categories") or {}).get("location", ""),
            "raw_text": "\n\n".join(s for s in sections if s),
        })
    return jobs


def fetch_jobs(ats: str, slug: str) -> list[dict]:
    if ats == "greenhouse":
        return fetch_greenhouse_jobs(slug)
    if ats == "lever":
        return fetch_lever_jobs(slug)
    raise ValueError(f"unsupported ats: {ats!r}")


# --- Filtering ---------------------------------------------------------

def matches_keywords(text: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    text_lower = text.lower()
    return any(kw.lower() in text_lower for kw in keywords)


def filter_jobs(jobs: list[dict], role_keywords: list[str], location_keywords: list[str]) -> list[dict]:
    return [
        job for job in jobs
        if matches_keywords(job["title"], role_keywords)
        and matches_keywords(job.get("location", ""), location_keywords)
    ]


def load_preferences() -> tuple[list[str], list[str]]:
    if not PREFERENCES_PATH.exists():
        return [], []
    prefs = load_yaml(PREFERENCES_PATH) or {}
    return prefs.get("role_keywords", []), prefs.get("location_keywords", [])


def load_interest_keywords() -> dict[str, list[str]]:
    if not PREFERENCES_PATH.exists():
        return {}
    prefs = load_yaml(PREFERENCES_PATH) or {}
    return prefs.get("interest_keywords", {})


def score_interest(text: str, interest_keywords: dict[str, list[str]]) -> tuple[int, list[str]]:
    """How many distinct interest categories this text touches. A posting
    matching 2+ categories - a real blend of your interests - outranks a
    single-category match automatically, since the score is just the count."""
    text_lower = text.lower()
    matched = [
        category for category, keywords in interest_keywords.items()
        if any(kw.lower() in text_lower for kw in keywords)
    ]
    return len(matched), matched


# --- Orchestration -------------------------------------------------------

def source_company(company: dict) -> int:
    """Fetch, filter, and ingest postings for one companies.yaml entry.
    Returns the number of postings ingested (newly, or already-known)."""
    ats, slug = company.get("ats"), company.get("board_slug")
    if not ats or ats == "unknown" or not slug:
        print(f"  skipping {company['name']!r} - no confirmed ats/board_slug")
        return 0

    role_keywords, location_keywords = load_preferences()
    jobs = fetch_jobs(ats, slug)
    matched = filter_jobs(jobs, role_keywords, location_keywords)

    for job in matched:
        ingest.ingest(company["name"], job["title"], job["raw_text"], job["url"], source=ats)

    print(f"  {company['name']}: {len(jobs)} postings on the board, {len(matched)} matched your preferences")
    return len(matched)


def main() -> None:
    parser = argparse.ArgumentParser(description="Pull postings from a company's public ATS board.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    discover_parser = subparsers.add_parser("discover", help="Detect which ATS a company uses")
    discover_parser.add_argument("slug", help="Board slug to try, e.g. 'gitlab'")

    fetch_parser = subparsers.add_parser("fetch", help="Pull + filter + ingest postings")
    fetch_group = fetch_parser.add_mutually_exclusive_group(required=True)
    fetch_group.add_argument("company", nargs="?", help="Company name, as it appears in companies.yaml")
    fetch_group.add_argument("--all", action="store_true", help="Fetch every company with a known ats")

    args = parser.parse_args()

    if args.command == "discover":
        ats = discover_ats(args.slug)
        print(f"{args.slug}: {ats or 'not found on Greenhouse or Lever'}")
        return

    companies = load_yaml(COMPANIES_PATH) or []
    if args.all:
        targets = companies
    else:
        targets = [c for c in companies if c["name"].lower() == args.company.lower()]
        if not targets:
            raise SystemExit(f"Error: {args.company!r} not found in {COMPANIES_PATH}")

    for company in targets:
        source_company(company)


if __name__ == "__main__":
    main()
