# SearchApply: how to run it and how to change what it searches

Every morning at 6am it searches KC employer boards and remote job boards. It drops
jobs that don't fit, dedupes and scores the rest, drafts a tailored resume, a briefing
and (for the top 5 new jobs) a cover letter, then writes a phone digest to OneDrive.
**It never applies to anything.** You review and submit.

## First-time setup on the Mac (the main runner)

```bash
cd ~/path/to/SearchApply          # your existing clone
git fetch
git switch windows-autopilot
./setup_mac.sh ~/Library/CloudStorage/OneDrive-Personal/SearchApply/personal-data
launchctl start com.searchapply.pipeline     # test run now (takes ~3-4 min)
tail -n 30 pipeline.log
```

- `setup_mac.sh` builds `.venv`, installs packages, copies your personal data files in
  (resume, skills, preferences, etc.; they're gitignored, so they don't come with git)
  and installs the daily 6am job. If the Mac is asleep at 6am, the job runs when it wakes.
- The OneDrive folder name may differ slightly (check Finder's sidebar). No OneDrive on
  the Mac? AirDrop the `personal-data` folder over and pass its path instead.
- The PDF digest needs Chrome or Edge installed. Without one you still get the HTML digest.
- Remove the job: `./setup_mac.sh --uninstall`

## Reading the digest (phone)

OneDrive app → **SearchApply** → `Job Digest (latest).pdf`. Cover-letter drafts for the
top jobs are inside the PDF and also in `Cover letter drafts/` as .txt files.
The number on each job is its match score (0-100); higher is better.

## After you apply (at the computer)

```bash
python review.py <id>                              # read the drafts, approve -> tracked
python track.py update <id> --status applied       # after you submit it yourself
python report.py                                   # which skills postings ask for most
```
(Use `.venv/bin/python` on Mac, `.venv\Scripts\python.exe` on Windows.) The `id` is
printed under each job in the digest. Tracked jobs drop out of the digest.

## Changing what it searches: `data/preferences.yaml`

| Want to... | Edit |
|---|---|
| Search different job titles | `role_keywords` (title must contain one) |
| Hide senior/irrelevant titles | `exclude_title_keywords` (whole words) |
| Change the area | `location_keywords` (`remote` + KC suburbs) |
| Change the pay floor | `min_salary` (jobs with no listed pay are kept) |
| Change remote-board searches | `search_terms`, `remote_boards` |
| Rank sports/fintech higher | `interest_keywords` |
| Longer/shorter digest | `digest_top_n`, `cover_letters_top_n` |

**Add a company:** `data/companies.yaml` (the instructions are at the top of the file).
Workday boards look like `https://umb.wd1.myworkdayjobs.com/UMBExternal`.
**Cover-letter wording:** `data/cover_letter.yaml`. **Your skills/resume:** `data/skills.yaml`, `data/resume.yaml`.

## Keeping the PC and the Mac in sync

- **Code:** commit and push on whichever machine you changed it, then `git pull` on the other.
- **Personal data files:** edit them on the Mac. They're not in git. To bring changes back to
  the PC, copy them through `OneDrive/SearchApply/personal-data`.
- **Schedule only one machine** (the Mac). Two runners would overwrite the same digest.
  The PC backup is `setup_windows.ps1` (not installed).

## If something looks off

- No new digest → check `pipeline.log` for `[error]` or `[fatal]` lines.
- A company logs `422` → its Workday tenant name is wrong (see `companies.yaml`).
- SSL errors on a work network → the `truststore` package handles them; re-run setup.
