#!/usr/bin/env python3
"""Digest step: score every unreviewed posting and write a phone-friendly
daily digest (HTML + PDF) to `digest_dir` from preferences.yaml - point that
at a OneDrive/Dropbox/iCloud folder and read it on your phone between gigs.

Match score (0-100) blends:
  skill fit (analyze.py's fit_score)      up to 40
  interest categories touched (x12)       up to 36
  location: KC metro +12, remote +6
  listed pay meets min_salary             up to 12
  experience asked: entry-level +8, 3-4 yrs -8, 5+ yrs -20

Usage:
    python digest.py            # build the digest now
    python digest.py --no-pdf   # HTML only
"""

from __future__ import annotations

import argparse
import html
import os
import re
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path

import yaml

import analyze
import draft
import source
import track

ROOT = Path(__file__).parent
DEFAULT_DIGEST_DIR = ROOT / "digest"
KEEP_DATED_DIGESTS = 14

EDGE_PATHS = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
    Path("/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
]

YEARS_RE = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years|yrs)", re.I)
ENTRY_RE = re.compile(r"\b(entry[- ]level|new grad|recent graduate|junior|early career|0-2 years)\b", re.I)


def load_yaml(path: Path):
    with path.open(encoding="utf-8") as f:
        return yaml.safe_load(f)


# --- Scoring -----------------------------------------------------------------

def min_years_required(text: str) -> int | None:
    """Smallest 'N years' mentioned near the word experience - postings list
    the minimum first and nice-to-haves after, so the min is the bar."""
    found = []
    for m in YEARS_RE.finditer(text):
        window = text[max(0, m.start() - 80): m.end() + 80].lower()
        if "experience" in window:
            found.append(int(m.group(1)))
    return min(found) if found else None


def match_score(posting: dict, prefs: dict) -> tuple[int, dict]:
    analysis = posting.get("analysis") or {}
    text = f"{posting['company']} {posting['title']} {posting.get('raw_text', '')}"
    fit = analyze.fit_for_ranking(analysis.get("fit_score"))  # unknown -> 0.5 (20 of 40 pts)
    interest_count, categories = source.score_interest(text, prefs.get("interest_keywords", {}))

    location = (posting.get("location") or "").lower()
    local_terms = [k for k in prefs.get("location_keywords", []) if k.lower() != "remote"]
    local_terms += prefs.get("_company_local_sites", {}).get(posting["company"], [])
    is_local = source.matches_keywords(location, local_terms) if local_terms else False
    is_remote = "remote" in location

    floor = prefs.get("min_salary") or 0
    low, high = posting.get("salary_min"), posting.get("salary_max")
    if low and floor and low >= floor:
        pay_points = 12
    elif high and floor and high >= floor:
        pay_points = 8
    else:
        pay_points = 0

    years = min_years_required(posting.get("raw_text", ""))
    if ENTRY_RE.search(text) or (years is not None and years <= 2):
        exp_points = 8
    elif years is not None and years >= 5:
        exp_points = -20
    elif years is not None and years >= 3:
        exp_points = -8
    else:
        exp_points = 0

    score = 40 * fit + 12 * min(interest_count, 3) + (12 if is_local else 6 if is_remote else 0) + pay_points + exp_points
    return max(0, min(100, round(score))), {
        "fit": fit, "categories": categories, "is_local": is_local, "is_remote": is_remote,
        "years": years, "salary": (low, high),
    }


def load_queue(prefs: dict) -> list[dict]:
    """Analyzed postings not yet reviewed (not in tracker.csv) and not older
    than digest_max_age_days, scored and sorted best-first."""
    tracked = {row["posting_id"] for row in track.read_rows()}
    max_age = int(prefs.get("digest_max_age_days", 14))
    cutoff = (date.today() - timedelta(days=max_age)).isoformat()
    # Read companies.yaml once here rather than once per posting in match_score.
    # The leading underscore marks it as computed at runtime, not a user setting.
    prefs = {**prefs, "_company_local_sites": source.company_local_sites()}
    queue = []
    for path in sorted(analyze.POSTINGS_DIR.glob("*.yaml")):
        posting = load_yaml(path)
        if not posting.get("analysis") or posting["id"] in tracked:
            continue
        if str(posting.get("date_added", "")) < cutoff:
            continue
        # Re-apply the state rule to postings saved before it existed (or before
        # remote_states changed), e.g. a "CA-REMOTE" job ingested earlier.
        parts = [p for p in (posting.get("location") or "").split(";") if p.strip()]
        if parts and all(source.remote_elsewhere(p, prefs) for p in parts):
            continue
        score, why = match_score(posting, prefs)
        posting["_score"], posting["_why"] = score, why
        queue.append(posting)
    queue.sort(key=lambda p: p["_score"], reverse=True)
    return queue


def write_cover_letter_drafts(queue: list[dict], n: int) -> list[str]:
    """Draft a cover letter (no API needed) for the top-n NEW postings that
    don't have one yet. Returns the posting ids drafted."""
    today = date.today().isoformat()
    drafted = []
    for posting in [p for p in queue if str(p.get("date_added")) == today][:n]:
        out = draft.DRAFTS_DIR / f"{posting['id']}_cover_letter_draft.md"
        if out.exists():
            continue
        draft.draft_cover_letter_template(posting["id"], posting["_why"]["categories"], posting["_why"]["is_local"])
        drafted.append(posting["id"])
    return drafted


# --- Rendering ---------------------------------------------------------------

CSS = """
:root{--bg:#f6f5f1;--card:#fff;--ink:#1f2328;--muted:#6b6f76;--line:#e4e2dc;--accent:#1f6f54;--warn:#a15c07}
@media (prefers-color-scheme:dark){:root{--bg:#141517;--card:#1d1f22;--ink:#e8e6e1;--muted:#a0a3a8;--line:#2e3135;--accent:#5cc49b;--warn:#e0a24a}}
*{box-sizing:border-box}html,body{overflow-x:hidden}body{overflow-wrap:anywhere;margin:0;background:var(--bg);color:var(--ink);font:16px/1.5 -apple-system,Segoe UI,Roboto,sans-serif}
main{max-width:720px;margin:0 auto;padding:16px}
h1{font-size:24px;margin:8px 0 2px}h2{font-size:18px;margin:28px 0 10px}
.sub{color:var(--muted);margin:0 0 12px}
.stats{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}
.stat{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px}
.stat b{font-size:20px;display:block}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin:10px 0;page-break-inside:avoid}
.top{display:flex;gap:12px;align-items:flex-start}.top>div:last-child{min-width:0;flex:1}
.stat{flex:1 1 90px}
.score{min-width:46px;height:46px;border-radius:10px;background:var(--accent);color:#fff;font-weight:700;display:flex;align-items:center;justify-content:center;font-size:18px}
.score.mid{background:#5b7f99}.score.low{background:#8a8d91}
.title{font-weight:650;font-size:17px}.meta{color:var(--muted);font-size:14px}
.tags{margin-top:6px}.tag{display:inline-block;font-size:12px;border:1px solid var(--line);border-radius:999px;padding:1px 8px;margin:2px 4px 0 0}
.tag.new{border-color:var(--accent);color:var(--accent)}
.row{font-size:14px;margin-top:6px}.gap{color:var(--warn)}
a.btn{display:inline-block;margin-top:8px;color:var(--accent);font-weight:600;text-decoration:none}
pre{white-space:pre-wrap;font:14px/1.5 Georgia,serif;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px}
.foot{color:var(--muted);font-size:13px;margin:28px 0}
"""


def _e(text) -> str:
    return html.escape(str(text if text is not None else ""))


def _money(low, high) -> str:
    if not (low or high):
        return "pay not listed"
    fmt = lambda v: f"${v / 1000:.0f}k"
    return f"{fmt(low)}–{fmt(high)}" if low and high and low != high else fmt(high or low)


def render_card(p: dict, is_new: bool) -> str:
    why, analysis = p["_why"], p["analysis"]
    score = p["_score"]
    cls = "" if score >= 60 else "mid" if score >= 40 else "low"
    tags = [f'<span class="tag new">NEW</span>'] if is_new else []
    tags += [f'<span class="tag">{_e(c)}</span>' for c in why["categories"]]
    if why["is_local"]:
        tags.append('<span class="tag">KC metro</span>')
    elif why["is_remote"]:
        tags.append('<span class="tag">remote</span>')
    have = [s for s in analysis["required_skills"] + analysis["preferred_skills"]
            if s not in {g["skill"] for g in analysis["gaps"]}]
    gaps = [g["skill"] for g in analysis["gaps"][:4]]
    years = f" · asks {why['years']}+ yrs" if why["years"] is not None else ""
    return f"""<div class="card"><div class="top"><div class="score {cls}">{score}</div><div>
<div class="title">{_e(p['title'])}</div>
<div class="meta">{_e(p['company'])} · {_e(p.get('location') or 'location n/a')} · {_e(_money(*why['salary']))}{_e(years)}</div>
<div class="tags">{''.join(tags)}</div>
{f'<div class="row">✓ You have: {_e(", ".join(have))}</div>' if have else ''}
{f'<div class="row gap">△ Gaps: {_e(", ".join(gaps))}</div>' if gaps else ''}
<a class="btn" href="{_e(p.get('url') or '#')}">Open posting →</a>
<div class="meta" style="font-size:12px">id: {_e(p['id'])}</div>
</div></div></div>"""


def render_digest(queue: list[dict], prefs: dict) -> str:
    today = date.today()
    top_n = int(prefs.get("digest_top_n", 15))
    new = [p for p in queue if str(p.get("date_added")) == today.isoformat()]
    older = [p for p in queue if str(p.get("date_added")) != today.isoformat()]
    rows = track.read_rows()
    applied = sum(r["status"] in ("applied", "interviewing", "offer") for r in rows)

    letters = []
    for p in new[:int(prefs.get("cover_letters_top_n", 5))]:
        path = draft.DRAFTS_DIR / f"{p['id']}_cover_letter_draft.md"
        if path.exists():
            body = re.sub(r"<!--.*?-->\s*", "", path.read_text(encoding="utf-8"), flags=re.S)
            letters.append(f"<h3>{_e(p['title'])} · {_e(p['company'])}</h3><pre>{_e(body)}</pre>")

    parts = [
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>Job Digest {today.isoformat()}</title><style>{CSS}</style></head><body><main>",
        f"<h1>Job digest · {today.strftime('%a %b %d')}</h1>",
        "<p class='sub'>Ranked by match score. Nothing has been submitted - you review and apply.</p>",
        "<div class='stats'>",
        f"<div class='stat'><b>{len(new)}</b>new today</div>",
        f"<div class='stat'><b>{len(queue)}</b>waiting on review</div>",
        f"<div class='stat'><b>{applied}</b>applied / in progress</div></div>",
        "<h2>New today</h2>",
        "".join(render_card(p, True) for p in new[:top_n]) or "<p class='sub'>No new matches today.</p>",
    ]
    room = max(0, top_n - min(len(new), top_n))
    if older and room:
        parts += ["<h2>Still in your queue</h2>", "".join(render_card(p, False) for p in older[:room])]
    if letters:
        parts += ["<h2>Cover letter drafts (edit before using)</h2>", "".join(letters)]
    parts += [
        "<p class='foot'>When you're at the PC: <code>python review.py &lt;id&gt;</code> to approve one, "
        "<code>python track.py update &lt;id&gt; --status applied</code> after you apply. "
        "Tailored resume + briefing for every job are in the SearchApply drafts folder.</p>",
        "</main></body></html>",
    ]
    return "\n".join(parts)


def safe_write(dest: Path, data: bytes, attempts: int = 4) -> None:
    """Write via a new temp file + rename instead of overwriting in place.
    On macOS, a file in OneDrive/iCloud that's currently cloud-only (e.g. the
    other computer wrote it) can't be opened for writing - that's the
    "[Errno 11] Resource deadlock avoided" error - but replacing it with a
    freshly written file works. Retries briefly in case sync has it locked."""
    tmp = dest.with_name(f".{dest.name}.{os.getpid()}.tmp")
    for attempt in range(attempts):
        try:
            tmp.write_bytes(data)
            os.replace(tmp, dest)
            return
        except OSError:
            tmp.unlink(missing_ok=True)
            if attempt == attempts - 1:
                raise
            time.sleep(2 * (attempt + 1))


def html_to_pdf(html_path: Path, pdf_path: Path) -> bool:
    browser = next((p for p in EDGE_PATHS if p.exists()), None)
    if not browser:
        return False
    # A private profile dir stops the call from being handed to an already-open
    # browser window (which returns before the PDF exists).
    profile = DEFAULT_DIGEST_DIR / ".browser-profile"
    subprocess.run(
        [str(browser), "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
         "--no-first-run", f"--user-data-dir={profile}",
         f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri()],
        capture_output=True, timeout=120,
    )
    for _ in range(20):  # the file can land a moment after the process exits
        if pdf_path.exists() and pdf_path.stat().st_size > 0:
            return True
        time.sleep(0.5)
    print("  [warn] PDF not created - is Chrome or Edge installed? HTML digest still written.")
    return False


def resolve_digest_dir(setting: str | None) -> Path:
    """digest_dir from preferences.yaml. "auto" (or blank) picks the first
    cloud-synced folder that exists on this machine - OneDrive on Windows or
    Mac, then iCloud Drive - so the same preferences.yaml works on both."""
    if setting and setting.strip().lower() != "auto":
        return Path(setting).expanduser()
    home = Path.home()
    candidates = [home / "OneDrive"]
    cloud = home / "Library" / "CloudStorage"
    if cloud.exists():
        candidates += sorted(cloud.glob("OneDrive*"))
    candidates.append(home / "Library" / "Mobile Documents" / "com~apple~CloudDocs")
    for folder in candidates:
        if folder.is_dir():
            return folder / "SearchApply"
    return DEFAULT_DIGEST_DIR


def build_digest(make_pdf: bool = True) -> Path:
    prefs = source.load_prefs()
    out_dir = resolve_digest_dir(prefs.get("digest_dir"))
    out_dir.mkdir(parents=True, exist_ok=True)

    queue = load_queue(prefs)
    write_cover_letter_drafts(queue, int(prefs.get("cover_letters_top_n", 5)))

    # Render into the local project folder first (the browser's PDF printer also
    # writes in place), then publish each file into the synced folder via safe_write.
    local_dir = DEFAULT_DIGEST_DIR
    local_dir.mkdir(exist_ok=True)
    local_html = local_dir / "Job Digest.html"
    local_html.write_text(render_digest(queue, prefs), encoding="utf-8")
    html_path = out_dir / "Job Digest.html"
    if out_dir.resolve() != local_dir.resolve():
        safe_write(html_path, local_html.read_bytes())

    if make_pdf:
        local_pdf = local_dir / "Job Digest.pdf"
        local_pdf.unlink(missing_ok=True)
        if html_to_pdf(local_html, local_pdf):
            pdf_bytes = local_pdf.read_bytes()
            safe_write(out_dir / f"Job Digest {date.today().isoformat()}.pdf", pdf_bytes)
            safe_write(out_dir / "Job Digest (latest).pdf", pdf_bytes)
        for old in sorted(out_dir.glob("Job Digest 20*.pdf"))[:-KEEP_DATED_DIGESTS]:
            old.unlink(missing_ok=True)

    # Copy the cover-letter drafts next to the digest so they open on the phone too.
    letters_dir = out_dir / "Cover letter drafts"
    letters_dir.mkdir(exist_ok=True)
    for p in queue:
        src = draft.DRAFTS_DIR / f"{p['id']}_cover_letter_draft.md"
        if src.exists():
            name = re.sub(r'[<>:"/\\|?*]+', "-", f"{p['company']} - {p['title']}")[:90] + ".txt"
            try:
                safe_write(letters_dir / name, src.read_bytes())
            except OSError as e:
                print(f"  [warn] couldn't copy cover letter {name}: {e}")
    return html_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Build the daily job digest.")
    parser.add_argument("--no-pdf", action="store_true", help="Skip the PDF copy")
    args = parser.parse_args()
    path = build_digest(make_pdf=not args.no_pdf)
    print(f"Digest written to {path}")


if __name__ == "__main__":
    main()
