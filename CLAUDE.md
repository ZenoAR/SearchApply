# SearchApply - notes for Claude

A personal job-search pipeline in Python: `source → ingest → analyze → draft → review → track → report`,
plus `digest.py` (daily phone digest). [PLAN.md](PLAN.md) has the design, [README.md](README.md) the commands; [HOW_TO_RUN.md](HOW_TO_RUN.md) has day-to-day usage.

## Hard rules
- **Never submit, apply to, or contact an employer.** The tool drafts; the user reviews and submits by hand. Don't add features that do this.
- **This repo is public.** Personal data lives in gitignored files (`data/*.yaml` without `.example`, `data/voice_samples.md`, `data/tracker.csv`, `postings/`, `drafts/`, `digest/`). Never commit them or paste their contents into tracked files. New personal-data files need a `.gitignore` entry plus a `*.example.*` template.
- Only use public, unauthenticated job APIs (Greenhouse, Lever, Workday's `/wday/cxs/` JSON, Remotive, Himalayas, Jobicy). No scraping of sites that forbid it, no logins.

## Where it runs
- **Mac (main, scheduled):** launchd job at 6:00am daily via `setup_mac.sh`. The **system Python is 3.9**, so code must stay 3.9-compatible: keep `from __future__ import annotations` at the top of every module, no `match`, no runtime `X | Y` types. Check with `vermin -t=3.9- *.py`.
- **Windows PC (dev only, nothing scheduled):** `setup_windows.ps1` exists as a backup. HTTPS goes through antivirus inspection, so `truststore` (Python 3.10+ only, optional import) supplies the OS cert store.
- Both machines write the digest into the same OneDrive folder, so **schedule only one of them.**

## Gotchas
- Always pass `encoding="utf-8"` to file I/O (Windows defaults to cp1252).
- Files in OneDrive on macOS can be cloud-only placeholders; writing them in place raises `Errno 11 Resource deadlock avoided`. Use `digest.safe_write()` (temp file + `os.replace`) for anything written into the synced folder.
- Workday `board_slug` is `host/tenant/site`. A 422 means the tenant is wrong (it can differ from the host prefix, e.g. `osv_tifec`).
- `pipeline.py` skips weekends unless `--allow-weekends` is passed; the schedulers pass it.
- Dedupe key is company+title (`ingest.make_dedupe_key`), so the same job from two boards is stored once.

## Commands
```bash
python pipeline.py --allow-weekends   # full run (~3-4 min): source, analyze, draft, digest
python source.py fetch "UMB Bank"     # one company board
python source.py remote               # remote-board keyword searches
python digest.py --no-pdf             # rebuild digest only
python review.py <id>                 # human gate -> tracker.csv
python track.py update <id> --status applied
```
Use `.venv/bin/python` (Mac) or `.venv\Scripts\python.exe` (Windows). No test suite yet; verify changes by running the step on real data and checking `pipeline.log`.

## Search settings
All tuning lives in `data/preferences.yaml` (titles, excludes, locations, `min_salary`, remote search terms, interest categories, digest size) and `data/companies.yaml` (boards). Prefer changing those over changing code.
