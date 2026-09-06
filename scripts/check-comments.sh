#!/usr/bin/env bash
# Comment/docstring/test-name gate (see AGENTS.md → Comments and docstrings).
#
#   scripts/check-comments.sh              # whole tree
#   scripts/check-comments.sh file...      # lint-staged passes staged files
#
# A comment states the invariant the code upholds, not the story of how a
# bug was found. Every phrase here is a real incident-narrative pattern
# found in this codebase once: "confirmed live", a bare Phase/Round marker
# standing in for a point in time, a test name that describes an incident
# instead of a behavior. A line ending in `comments-allow` is skipped —
# deliberately a different marker from `styles-allow`, so a grep for either
# tells you which gate it silenced.
#
# Covers backend/frontend source and tests, plus the other tracked places
# this drift has actually shown up: scripts/*.py (one level of
# subdirectory, matching the spike-folder layout), docker-compose*.yml,
# and backend/requirements*.txt. Deliberately NOT specs/*.md, docs/*.md,
# or backend/alembic/versions/* — those are this rule's own designated
# home for narrative (see AGENTS.md), not a gap.
set -uo pipefail
cd "$(dirname "$0")/.."

if [ $# -gt 0 ]; then
  candidates=("$@")
else
  mapfile -t candidates < <(git ls-files -- \
    'backend/*.py' 'frontend/*.ts' 'frontend/*.tsx' \
    'scripts/*.py' 'scripts/*/*.py' \
    'docker-compose*.yml' 'backend/requirements*.txt')
fi

files=()
for f in "${candidates[@]}"; do
  case "$f" in
    *.py|*.ts|*.tsx|*.yml|*.txt) ;;
    *) continue ;;
  esac
  # Migration docstrings are immutable history — the incident narrative IS
  # the content there, on purpose. Left alone, not swept into this gate.
  case "$f" in
    backend/alembic/versions/*) continue ;;
  esac
  [ -f "$f" ] && files+=("$f")
done
[ ${#files[@]} -eq 0 ] && exit 0

fail=0
check() {
  local label="$1" pattern="$2" hits
  hits=$(grep -nEi -- "$pattern" "${files[@]}" 2>/dev/null | grep -v 'comments-allow' || true)
  if [ -n "$hits" ]; then
    printf '\n✗ %s\n' "$label"
    printf '%s\n' "$hits" | sed 's/^/    /'
    fail=1
  fi
}

# --- Tier 1: hard-banned incident-narrative phrases ------------------------

check "incident narrative (state the invariant, not how it was found)" \
  'confirmed[- ]live|a real,? confirmed|\btwice now\b|th(e|is) exact (bug|complaint|error)|seen in production|in the wild'

check "\"this session\" framed as a narrative confirmation (narrower than the bare SQLAlchemy/browser \"session\" sense, which is fine)" \
  '(confirmed|live|verified|seen) this session'

check "\"real dev account\" as narrative evidence" \
  '(the )?real dev account'

check "before/after-a-fix narrative marker" \
  'before this (suite|fix|change|commit|pr)'

check "\"real/confirmed/live user report(s)\" narrative (narrower than the bare \"user report\", which is fine)" \
  '(real|confirmed|live)[-, ]+(user )?(report|complaint)s?'

# Bare "Phase N" / "Round N" standing in for a point in time. A real spec
# citation naming the file (see AGENTS.md: "see specs/foo.md Phase 8") is
# fine — a prose sentence can wrap the citation and the phase number onto
# separate lines, so this checks a 2-line window (current + previous line),
# not just the one line the number itself sits on. Can't use the
# single-pattern check() helper above for that reason.
phase_hits=$(grep -B1 -nHE '\b(Phase|Round) [0-9]+\b' "${files[@]}" 2>/dev/null \
  | grep -v 'comments-allow' \
  | awk -v RS='--\n' '{ if ($0 !~ /specs\//) printf "%s", $0 }' \
  | grep -E '^[^-].*:[0-9]+[-:]' || true)
if [ -n "$phase_hits" ]; then
  printf '\n✗ %s\n' "bare Phase/Round marker with no specs/ citation nearby"
  printf '%s\n' "$phase_hits" | sed 's/^/    /'
  fail=1
fi

# --- Tier 2: incident-shaped test names, scoped to definition lines --------

check "Python test name describes an incident, not a behavior" \
  '^\s*(async )?def test_.*(reproduces_|real_case_|_scenario\(|the_live_|the_original_|confirms_the_fix)'

check "TS test name describes an incident, not a behavior" \
  '^\s*(it|test)\(\s*["`].*(\(.*scenario\)|no longer (exists|is|does)|the old wrong|reproduces the|the real [0-9])'

if [ $fail -ne 0 ]; then
  printf '\nComment gate failed. See AGENTS.md → Comments and docstrings.\n'
  exit 1
fi
