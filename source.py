#!/usr/bin/env python3
"""Source step: pull postings from public job boards and ingest the ones
matching preferences.yaml (title, location, salary floor).

Two kinds of sources:
  * Company boards listed in companies.yaml - Greenhouse, Lever, and Workday
    (Workday's career sites are backed by a public JSON endpoint; most KC
    employers use it).
  * Keyword searches on free remote-job boards (Remotive, Himalayas, Jobicy),
    configured under remote_boards/search_terms in preferences.yaml.

Usage:
    python source.py discover <slug>       # try slug against Greenhouse + Lever
    python source.py fetch <company name>  # pull + filter + ingest from companies.yaml
    python source.py fetch --all           # every company with a known ats
    python source.py remote                # keyword searches on the remote boards
"""

from __future__ import annotations

import argparse
import html
import re
from html.parser import HTMLParser
from pathlib import Path

try:
    # Use the OS certificate store (needed on Windows PCs whose antivirus
    # inspects HTTPS, e.g. ESET - Python's bundled CA list rejects its cert).
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass

import requests
import yaml
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

import ingest

COMPANIES_PATH = Path(__file__).parent / "data" / "companies.yaml"
PREFERENCES_PATH = Path(__file__).parent / "data" / "preferences.yaml"

REQUEST_TIMEOUT = 20
WORKDAY_PAGE_SIZE = 20       # Workday's max per request
WORKDAY_MAX_PER_TERM = 60    # stop paging a search term after this many results

SESSION = requests.Session()
SESSION.headers["User-Agent"] = "SearchApply/1.0 (personal job-search tool)"
# Retry flaky boards (timeouts, 429/5xx) a couple of times before giving up.
_retry = Retry(total=3, connect=3, read=2, backoff_factor=2,
               status_forcelist=(429, 500, 502, 503, 504), allowed_methods=None)
SESSION.mount("https://", HTTPAdapter(max_retries=_retry))


def load_yaml(path: Path) -> dict | list:
    with path.open(encoding="utf-8") as f:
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
    extractor.feed(html.unescape(raw_html or ""))
    return extractor.get_text()


# --- Salary parsing ----------------------------------------------------------

HOURS_PER_YEAR = 2080
_MONEY = r"\$\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?([kK])?"
_RANGE_RE = re.compile(_MONEY + r"\s*(?:-|–|—|to)\s*" + _MONEY + r"(\s*(?:/|per|an|a)?\s*(?:hour|hr|hourly))?")


def _money_to_number(amount: str, k_suffix: str | None) -> float:
    value = float(amount.replace(",", ""))
    return value * 1000 if k_suffix else value


def parse_salary(text: str) -> tuple[int | None, int | None]:
    """Find a pay range like "$65,000 - $80,000", "$70k-$90k" or "$25.00 to
    $30.00 per hour" and return it as (min, max) yearly USD. Only ranges count:
    single dollar amounts are too often bonuses or 401k matches."""
    for m in _RANGE_RE.finditer(text or ""):
        low = _money_to_number(m.group(1), m.group(2))
        high = _money_to_number(m.group(3), m.group(4))
        if m.group(5) or high < 200:  # hourly
            low, high = low * HOURS_PER_YEAR, high * HOURS_PER_YEAR
        if 15_000 <= low <= high <= 1_000_000:
            return int(low), int(high)
    return None, None


# --- ATS discovery -----------------------------------------------------------

def probe_greenhouse(slug: str) -> bool:
    resp = SESSION.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=REQUEST_TIMEOUT)
    return resp.status_code == 200


def probe_lever(slug: str) -> bool:
    resp = SESSION.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, timeout=REQUEST_TIMEOUT)
    return resp.status_code == 200


def discover_ats(slug: str) -> str | None:
    if probe_greenhouse(slug):
        return "greenhouse"
    if probe_lever(slug):
        return "lever"
    return None


# --- Company boards ----------------------------------------------------------

def fetch_greenhouse_jobs(slug: str, prefs: dict | None = None) -> list[dict]:
    resp = SESSION.get(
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


def fetch_lever_jobs(slug: str, prefs: dict | None = None) -> list[dict]:
    resp = SESSION.get(f"https://api.lever.co/v0/postings/{slug}", params={"mode": "json"}, timeout=REQUEST_TIMEOUT)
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


def fetch_workday_jobs(board_slug: str, prefs: dict | None = None) -> list[dict]:
    """board_slug is "<host>/<tenant>/<site>". Workday boards can hold
    thousands of jobs, so search once per role keyword, filter titles first,
    and only fetch full descriptions for the survivors."""
    prefs = prefs or {}
    host, tenant, site = board_slug.split("/")
    api = f"https://{host}/wday/cxs/{tenant}/{site}"

    stubs: dict[str, dict] = {}
    for term in prefs.get("role_keywords") or [""]:
        for offset in range(0, WORKDAY_MAX_PER_TERM, WORKDAY_PAGE_SIZE):
            resp = SESSION.post(
                f"{api}/jobs",
                json={"appliedFacets": {}, "limit": WORKDAY_PAGE_SIZE, "offset": offset, "searchText": term},
                timeout=REQUEST_TIMEOUT,
            )
            resp.raise_for_status()
            postings = resp.json().get("jobPostings", [])
            for p in postings:
                if p.get("externalPath") and p.get("title"):  # skip promo/placeholder tiles
                    stubs.setdefault(p["externalPath"], p)
            if len(postings) < WORKDAY_PAGE_SIZE:
                break

    jobs = []
    for path, stub in stubs.items():
        if not title_passes(stub["title"], prefs):
            continue
        info = SESSION.get(f"{api}{path}", timeout=REQUEST_TIMEOUT).json().get("jobPostingInfo", {})
        locations = [info.get("location", "")] + list(info.get("additionalLocations", []) or [])
        jobs.append({
            "title": info.get("title", stub["title"]),
            "url": info.get("externalUrl") or f"https://{host}/{site}{path}",
            "location": "; ".join(l for l in locations if l) or stub.get("locationsText", ""),
            "raw_text": html_to_text(info.get("jobDescription", "")),
        })
    return jobs


FETCHERS = {"greenhouse": fetch_greenhouse_jobs, "lever": fetch_lever_jobs, "workday": fetch_workday_jobs}


def fetch_jobs(ats: str, slug: str, prefs: dict | None = None) -> list[dict]:
    if ats not in FETCHERS:
        raise ValueError(f"unsupported ats: {ats!r}")
    return FETCHERS[ats](slug, prefs)


# --- Remote job boards (keyword search) --------------------------------------

US_OK = ("usa", "united states", "u.s.", "us only", "americas", "north america", "worldwide", "anywhere")


def _us_eligible(location_text: str) -> bool:
    text = (location_text or "").lower().strip()
    return not text or text in ("us", "u.s.") or any(tag in text for tag in US_OK)


def search_remotive(term: str) -> list[dict]:
    resp = SESSION.get("https://remotive.com/api/remote-jobs", params={"search": term, "limit": 50}, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    jobs = []
    for j in resp.json().get("jobs", []):
        if not _us_eligible(j.get("candidate_required_location", "")):
            continue
        low, high = parse_salary(j.get("salary") or "")
        jobs.append({
            "company": j.get("company_name", "Unknown"), "title": j["title"], "url": j.get("url"),
            "location": f"Remote ({j.get('candidate_required_location') or 'anywhere'})",
            "raw_text": html_to_text(j.get("description", "")), "salary": (low, high),
        })
    return jobs


def search_himalayas(term: str) -> list[dict]:
    resp = SESSION.get("https://himalayas.app/jobs/api/search", params={"q": term, "country": "US"}, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    jobs = []
    for j in resp.json().get("jobs", []):
        restrictions = ", ".join(j.get("locationRestrictions") or [])
        if not _us_eligible(restrictions):
            continue
        low, high = j.get("minSalary"), j.get("maxSalary")
        if (j.get("salaryPeriod") or "").lower().startswith("hour") and low and high:
            low, high = low * HOURS_PER_YEAR, high * HOURS_PER_YEAR
        if (j.get("currency") or "USD") != "USD":
            low = high = None
        jobs.append({
            "company": j.get("companyName", "Unknown"), "title": j["title"], "url": j.get("applicationLink"),
            "location": f"Remote ({restrictions or 'anywhere'})",
            "raw_text": html_to_text(j.get("description") or j.get("excerpt", "")),
            "salary": (int(low) if low else None, int(high) if high else None),
        })
    return jobs


def search_jobicy(term: str) -> list[dict]:
    resp = SESSION.get("https://jobicy.com/api/v2/remote-jobs", params={"count": 50, "geo": "usa", "tag": term}, timeout=REQUEST_TIMEOUT)
    resp.raise_for_status()
    jobs = []
    for j in resp.json().get("jobs", []) or []:
        low, high = j.get("annualSalaryMin"), j.get("annualSalaryMax")
        if (j.get("salaryCurrency") or "USD") != "USD":
            low = high = None
        jobs.append({
            "company": html.unescape(j.get("companyName", "Unknown")), "title": html.unescape(j["jobTitle"]), "url": j.get("url"),
            "location": f"Remote ({j.get('jobGeo') or 'USA'})",
            "raw_text": html_to_text(j.get("jobDescription") or j.get("jobExcerpt", "")),
            "salary": (int(low) if low else None, int(high) if high else None),
        })
    return jobs


REMOTE_BOARDS = {"remotive": search_remotive, "himalayas": search_himalayas, "jobicy": search_jobicy}


# --- Filtering ---------------------------------------------------------------

def matches_keywords(text: str, keywords: list[str]) -> bool:
    if not keywords:
        return True
    text_lower = (text or "").lower()
    return any(kw.lower() in text_lower for kw in keywords)


def matches_whole_word(text: str, words: list[str]) -> bool:
    return any(re.search(rf"(?<![a-z0-9]){re.escape(w.lower())}(?![a-z0-9])", (text or "").lower()) for w in words)


def title_passes(title: str, prefs: dict) -> bool:
    return (matches_keywords(title, prefs.get("role_keywords", []))
            and not matches_whole_word(title, prefs.get("exclude_title_keywords", [])))


def salary_of(job: dict) -> tuple[int | None, int | None]:
    low, high = job.get("salary") or (None, None)
    if low is None and high is None:
        low, high = parse_salary(job.get("raw_text", ""))
    return low, high


US_STATES = {
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN",
    "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH",
    "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT",
    "VT", "VA", "WA", "WV", "WI", "WY",
}
# "CA-REMOTE", "CA - Remote", "Remote - TX", "Remote, TX", "Remote (NY)". The state
# code must be uppercase (so "Remote, in" can't read as Indiana); only the word
# "remote" is case-insensitive, via the scoped (?i:...) flag.
STATE_REMOTE_RE = re.compile(
    r"\b([A-Z]{2})\s*-\s*(?i:remote)\b"
    r"|\b(?i:remote)\s*[-,(:]\s*([A-Z]{2})\b"
)


def remote_state(location_part: str) -> str | None:
    """The US state a remote job is restricted to, e.g. 'CA' for 'CA-REMOTE';
    None if the text names no state restriction."""
    for m in STATE_REMOTE_RE.finditer(location_part or ""):
        code = m.group(1) or m.group(2)
        if code in US_STATES:
            return code
    return None


# The text qualifying "remote": "Remote - Canada" / "Remote (EMEA)" -> after it,
# "Mexico - Remote" -> before it. Parenthesised or dash/colon/comma-separated only.
REMOTE_QUALIFIER_RE = re.compile(
    r"(?i:remote)\s*(?:\((.*)\)|[-–:,]\s*(.+))"  # greedy: lists can nest "(Malvinas)"
    r"|^\s*(.+?)\s*[-–]\s*(?i:remote)\b"
)
US_WIDE_RE = re.compile(
    r"\b(us|usa|u\.s\.a?\.?|united states|americas?|north america|worldwide|anywhere|global|nationwide)\b",
    re.I,
)


def remote_qualifier(location_part: str) -> str | None:
    """What a remote location is restricted to, e.g. 'Canada' for 'Remote - Canada';
    None for plain 'Remote' (or a non-remote location)."""
    m = REMOTE_QUALIFIER_RE.search(location_part or "")
    if not m:
        return None
    return next((g.strip() for g in m.groups() if g and g.strip()), None)


def remote_elsewhere(location_part: str, prefs: dict) -> bool:
    """True if this site is remote but only for somewhere you're not: another
    state ('CA-REMOTE', 'Remote - TX') or another country ('Remote - Canada')."""
    allowed = [s.upper() for s in prefs.get("remote_states", ["KS", "MO"])]
    state = remote_state(location_part)
    if state is not None:
        return state not in allowed
    qualifier = remote_qualifier(location_part)
    if qualifier is None:
        return False  # plain "Remote"
    return not (US_WIDE_RE.search(qualifier)
                or matches_keywords(qualifier, [k for k in prefs.get("location_keywords", []) if k.lower() != "remote"]))


def location_part_passes(part: str, prefs: dict, extra_local: list[str]) -> bool:
    if remote_elsewhere(part, prefs):
        return False
    return matches_keywords(part, list(prefs.get("location_keywords", [])) + list(extra_local))


def location_passes(location: str, prefs: dict, extra_local: list[str] | None = None) -> bool:
    """Workday lists multiple sites joined by '; ' - keep the job if ANY site fits.
    extra_local: a company's own local site names (companies.yaml `local_sites`)."""
    parts = [p.strip() for p in (location or "").split(";") if p.strip()] or [""]
    return any(location_part_passes(p, prefs, extra_local or []) for p in parts)


def company_local_sites() -> dict[str, list[str]]:
    """{company name: its local_sites} from companies.yaml, for code that sees a
    saved posting (company name only) rather than the companies.yaml entry."""
    if not COMPANIES_PATH.exists():
        return {}
    return {c["name"]: c.get("local_sites") or [] for c in (load_yaml(COMPANIES_PATH) or [])}


def job_passes(job: dict, prefs: dict, extra_local: list[str] | None = None) -> bool:
    if not title_passes(job["title"], prefs):
        return False
    if not location_passes(job.get("location", ""), prefs, extra_local):
        return False
    _, high = salary_of(job)
    floor = prefs.get("min_salary")
    if floor and high and high < floor:
        return False
    return bool((job.get("raw_text") or "").strip())


def filter_jobs(jobs: list[dict], role_keywords: list[str], location_keywords: list[str]) -> list[dict]:
    """Kept for backward compatibility; job_passes() is the full filter."""
    prefs = {"role_keywords": role_keywords, "location_keywords": location_keywords}
    return [job for job in jobs if job_passes(job, prefs)]


def load_prefs() -> dict:
    if not PREFERENCES_PATH.exists():
        return {}
    return load_yaml(PREFERENCES_PATH) or {}


def load_preferences() -> tuple[list[str], list[str]]:
    prefs = load_prefs()
    return prefs.get("role_keywords", []), prefs.get("location_keywords", [])


def load_interest_keywords() -> dict[str, list[str]]:
    return load_prefs().get("interest_keywords", {})


def score_interest(text: str, interest_keywords: dict[str, list[str]]) -> tuple[int, list[str]]:
    """How many distinct interest categories this text touches (whole-word
    matches, so "ai" doesn't fire on "maintain"). A posting matching 2+
    categories - a real blend of your interests - outranks a single-category
    match automatically, since the score is just the count."""
    matched = [
        category for category, keywords in interest_keywords.items()
        if matches_whole_word(text, keywords)
    ]
    return len(matched), matched


# --- Orchestration -----------------------------------------------------------

def ingest_matched(company: str, job: dict, source: str) -> bool:
    low, high = salary_of(job)
    _, is_new = ingest.ingest_job(
        company, job["title"], job["raw_text"], job.get("url"), source=source,
        location=job.get("location", ""), salary_min=low, salary_max=high,
    )
    return is_new


def source_company(company: dict, prefs: dict | None = None) -> int:
    """Fetch, filter, and ingest postings for one companies.yaml entry.
    Returns the number of NEW postings ingested."""
    prefs = load_prefs() if prefs is None else prefs
    ats, slug = company.get("ats"), company.get("board_slug")
    if not ats or ats == "unknown" or not slug:
        print(f"  skipping {company['name']!r} - no confirmed ats/board_slug")
        return 0

    jobs = fetch_jobs(ats, slug, prefs)
    local_sites = company.get("local_sites") or []
    matched = [job for job in jobs if job_passes(job, prefs, local_sites)]
    new = sum(ingest_matched(company["name"], job, ats) for job in matched)

    print(f"  {company['name']}: {len(jobs)} checked, {len(matched)} matched, {new} new")
    return new


def source_remote_boards(prefs: dict | None = None) -> int:
    """Keyword searches on the enabled remote boards. Returns NEW postings."""
    prefs = load_prefs() if prefs is None else prefs
    boards = prefs.get("remote_boards") or {}
    new = 0
    for board, enabled in boards.items():
        if not enabled or board not in REMOTE_BOARDS:
            continue
        seen: dict[tuple, dict] = {}
        for term in prefs.get("search_terms", []):
            try:
                for job in REMOTE_BOARDS[board](term):
                    seen.setdefault((job["company"], job["title"]), job)
            except Exception as e:
                print(f"  [error] {board} search {term!r}: {e}")
        matched = [job for job in seen.values() if job_passes(job, prefs)]
        board_new = sum(ingest_matched(job["company"], job, board) for job in matched)
        print(f"  {board}: {len(seen)} checked, {len(matched)} matched, {board_new} new")
        new += board_new
    return new


def main() -> None:
    parser = argparse.ArgumentParser(description="Pull postings from public job boards.")
    subparsers = parser.add_subparsers(dest="command", required=True)

    discover_parser = subparsers.add_parser("discover", help="Detect which ATS a company uses")
    discover_parser.add_argument("slug", help="Board slug to try, e.g. 'gitlab'")

    fetch_parser = subparsers.add_parser("fetch", help="Pull + filter + ingest postings")
    fetch_group = fetch_parser.add_mutually_exclusive_group(required=True)
    fetch_group.add_argument("company", nargs="?", help="Company name, as it appears in companies.yaml")
    fetch_group.add_argument("--all", action="store_true", help="Fetch every company with a known ats")

    subparsers.add_parser("remote", help="Keyword searches on the remote job boards")

    args = parser.parse_args()

    if args.command == "discover":
        ats = discover_ats(args.slug)
        print(f"{args.slug}: {ats or 'not found on Greenhouse or Lever'}")
        return

    if args.command == "remote":
        source_remote_boards()
        return

    companies = load_yaml(COMPANIES_PATH) or []
    if args.all:
        targets = companies
    else:
        targets = [c for c in companies if c["name"].lower() == args.company.lower()]
        if not targets:
            raise SystemExit(f"Error: {args.company!r} not found in {COMPANIES_PATH}")

    prefs = load_prefs()
    for company in targets:
        source_company(company, prefs)


if __name__ == "__main__":
    main()
