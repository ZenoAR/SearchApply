# SearchApply

A CLI pipeline that pulls job postings, analyzes them against your real skills, drafts a tailored resume/cover letter, and tracks applications. See [PLAN.md](PLAN.md) for the full design.

Pipeline: `source → ingest → analyze → draft → review → track → report`

## Setup

```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
cp data/skills.example.yaml data/skills.yaml
cp data/resume.example.yaml data/resume.yaml
cp data/stories.example.yaml data/stories.yaml
cp data/voice_samples.example.md data/voice_samples.md
cp data/companies.example.yaml data/companies.yaml
cp data/preferences.example.yaml data/preferences.yaml
```

Edit each copied file with your real information — they're gitignored, so nothing personal ever gets committed. `data/skill_vocabulary.yaml` is the one exception: it's shared reference data (a keyword list used to detect skill mentions in postings), not personal, so it's tracked directly.

For the optional LLM-assisted cover letter feature, copy `.env.example` to `.env` and fill in a real `ANTHROPIC_API_KEY` (from console.anthropic.com — a Claude.ai subscription alone does not include API access).

## Usage

**Get a posting in**, either by hand:
```bash
python draft.py resume <posting_id>          # not yet analyzed? see below first
python ingest.py --company "Foo Corp" --title "Backend Engineer" --url "..." < posting.txt
```
or automatically from a company's public Greenhouse/Lever board:
```bash
python source.py discover <slug>              # find out which ATS a company uses
python source.py fetch "GitLab"                # pull + filter by preferences.yaml + ingest
python source.py fetch --all                   # do that for every company in companies.yaml
```

**Analyze it** against your `skills.yaml`:
```bash
python analyze.py <posting_id>
```

**Draft artifacts** for it:
```bash
python draft.py resume <posting_id>            # tailored resume variant -> drafts/
python draft.py briefing <posting_id>           # cover-letter context doc, dependency-free
python draft.py cover-letter <posting_id>        # LLM-generated cover letter (needs ANTHROPIC_API_KEY)
```

**Review before anything counts as ready** — this is the hard gate; nothing gets tracked without your explicit approval:
```bash
python review.py <posting_id>
```

**Update status** as an application progresses:
```bash
python track.py update <posting_id> --status applied
python track.py list
```

**See what to study**, aggregated across every posting you've analyzed:
```bash
python report.py
```

### Running it unattended

`pipeline.py` chains `source → ingest → analyze → draft` (resume + briefing, no cover letter) across every company in `companies.yaml` in one command — useful if you're busy most of the day and want a batch of drafts ready to review when you're back. It's safe to re-run daily: already-analyzed postings aren't reanalyzed, already-drafted postings aren't redrafted, and anything already in `tracker.csv` is left alone. Output goes to both the terminal and `pipeline.log` (gitignored), so it's readable even if you weren't watching when it ran.

It also prints a **review queue** at the end — everything drafted but not yet reviewed, ranked by `preferences.yaml`'s `interest_keywords` first (how many of your interest categories a posting touches) and `fit_score` second, so the postings most worth your limited evening time surface at the top instead of being buried in whatever order they happened to get pulled in.
```bash
python pipeline.py                # draft everything matched, regardless of fit_score
python pipeline.py --min-fit 0.3  # skip drafting postings scoring below 0.3
```
It deliberately stops before `review` — that stays a manual, human gate — and never generates cover letters (no API key needed to run it; generate those by hand afterward, only for postings you've decided to actually pursue).

### Running it on a schedule, unattended (macOS)

To have `pipeline.py` run automatically while you're away — not just a command you remember to type — macOS's `launchd` can fire it on a schedule. The included template runs it four times a day (8am/11am/2pm/5pm), Monday–Friday only — each run is quick (seconds, not minutes; nothing lingers in the background between triggers) and safe to repeat, since already-analyzed postings and already-drafted artifacts are skipped on reruns. Requires your Mac to stay powered on and logged in (not asleep) at the scheduled times.

```bash
# 1. Copy the template and fill in your real project path
cp com.searchapply.pipeline.plist.example com.searchapply.pipeline.plist
# then edit it: replace every /ABSOLUTE/PATH/TO/SearchApply with the output of `pwd`,
# and set the Hour/Minute to whenever you want it to run

# 2. Install it
cp com.searchapply.pipeline.plist ~/Library/LaunchAgents/
launchctl load ~/Library/LaunchAgents/com.searchapply.pipeline.plist

# 3. Test it immediately, without waiting for the scheduled time
launchctl start com.searchapply.pipeline
cat launchd-stdout.log   # or pipeline.log - should show a fresh run

# Confirm it's loaded and scheduled
launchctl list | grep searchapply

# To stop/remove it later
launchctl unload ~/Library/LaunchAgents/com.searchapply.pipeline.plist
```

## Data files

| File | What it is | Tracked in git? |
|---|---|---|
| `data/skills.yaml` | Your honest self-assessment (learning/comfortable/confident) | No — personal |
| `data/resume.yaml` | Your experience as stated publicly, bullets tagged by skill | No — personal |
| `data/stories.yaml` | STAR-format behavioral stories, linked to resume bullet ids | No — personal |
| `data/voice_samples.md` | Writing samples, for cover-letter tone matching | No — personal |
| `data/companies.yaml` | Target companies, tier, ATS type + board slug | No — personal |
| `data/preferences.yaml` | Role/location keywords for filtering sourced postings | No — personal |
| `data/tracker.csv` | Application status ledger | No — personal |
| `data/skill_vocabulary.yaml` | Keyword list used to detect skills in posting text | Yes — reference data |
| `postings/*.yaml` | One file per posting: raw text + analysis | No — generated |
| `drafts/*.md` | Tailored resume / briefing / cover letter per posting | No — generated |

Every personal file above has a `*.example.*` counterpart committed to git as a template — copy it, then fill in your real information (see Setup).
