#!/usr/bin/env sh
# commit-msg validator: the first line must follow Conventional Commits 1.0.0,
#   <type>[(scope)][!]: <description>
# Git-generated subjects (merge, revert, fixup!/squash!) are let through.
# Usage: check-commit-msg.sh <path-to-commit-message-file>

file="${1:?usage: check-commit-msg.sh <commit-message-file>}"

# First line that is neither empty nor an editor comment.
subject=$(grep -v '^[[:space:]]*#' "$file" | grep -v '^[[:space:]]*$' | head -n 1)

case "$subject" in
  "Merge "*|"Revert \""*|"fixup! "*|"squash! "*) exit 0 ;;
esac

TYPES='feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert'
if printf '%s\n' "$subject" | grep -Eq "^($TYPES)(\([A-Za-z0-9._/-]+\))?!?: [^[:space:]].*$" \
  && [ "${#subject}" -le 100 ]; then
  exit 0
fi

cat >&2 <<MSG
Commit message rejected: the first line must follow Conventional Commits 1.0.0.

  <type>[optional scope][!]: <description>      (at most 100 characters)

  type:  feat fix docs style refactor perf test build ci chore revert
  e.g.   feat(scope): add a color theme
         fix: preserve the existing hook
         feat(api)!: drop the v1 routes

Yours: ${subject:-<empty>}
MSG
exit 1
