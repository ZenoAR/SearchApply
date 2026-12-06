#!/usr/bin/env bash
# One-command setup on macOS: venv + deps, personal data files, daily 6am launchd job.
#
#   ./setup_mac.sh                          # set up / refresh
#   ./setup_mac.sh ~/path/to/personal-data  # also copy your personal data files in
#                                           # (e.g. the "personal-data" folder in OneDrive/SearchApply)
#   ./setup_mac.sh --uninstall              # remove the scheduled job
set -euo pipefail

cd "$(dirname "$0")"
ROOT="$(pwd)"
LABEL="com.searchapply.pipeline"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"

if [[ "${1:-}" == "--uninstall" ]]; then
  launchctl unload "$PLIST" 2>/dev/null || true
  rm -f "$PLIST"
  echo "Removed the daily SearchApply job."
  exit 0
fi

# 1. Python environment
if ! command -v python3 >/dev/null; then
  echo "python3 not found - install it (xcode-select --install, or brew install python) and re-run." >&2
  exit 1
fi
[[ -d .venv ]] || python3 -m venv .venv
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt

# 2. Personal data files (gitignored, so they don't come with git pull)
SRC="${1:-}"
for f in skills.yaml resume.yaml stories.yaml voice_samples.md companies.yaml preferences.yaml cover_letter.yaml; do
  if [[ ! -f "data/$f" ]]; then
    if [[ -n "$SRC" && -f "$SRC/$f" ]]; then
      cp "$SRC/$f" "data/$f"; echo "  copied data/$f"
    else
      example="data/${f%.*}.example.${f##*.}"
      [[ -f "$example" ]] && cp "$example" "data/$f" && echo "  data/$f created from template - fill it in"
    fi
  fi
done

# 3. Daily 6am job (launchd runs it when the Mac wakes if it was asleep at 6am)
mkdir -p "$HOME/Library/LaunchAgents"
sed "s#/ABSOLUTE/PATH/TO/SearchApply#$ROOT#g" com.searchapply.pipeline.plist.example > "$PLIST"
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"

echo
echo "Done. SearchApply runs daily at 6:00am."
echo "  Test it now:     launchctl start $LABEL   (then: tail -n 30 pipeline.log)"
echo "  Digest folder:   $(./.venv/bin/python -c 'import digest, source; print(digest.resolve_digest_dir(source.load_prefs().get("digest_dir")))')"
echo "  Remove the job:  ./setup_mac.sh --uninstall"
