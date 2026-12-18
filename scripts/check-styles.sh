#!/usr/bin/env bash
# Style gate for the frontend design system (see AGENTS.md → Styling).
#
#   scripts/check-styles.sh              # whole tree
#   scripts/check-styles.sh file...      # lint-staged passes staged files
#   CHECK_LAYOUT=1 scripts/check-styles.sh   # also enforce the shell/width rules
#
# Every rule here is a class of drift that already happened once: undefined
# utilities that silently rendered nothing, raw palette colours that split
# "paused" into amber-and-yellow, three ad-hoc sizes below text-xs, six page
# widths under one navbar. A line ending in `styles-allow` is skipped.
set -uo pipefail
cd "$(dirname "$0")/.."

if [ $# -gt 0 ]; then
  candidates=("$@")
else
  mapfile -t candidates < <(find frontend/app frontend/components frontend/lib -type f \( -name '*.ts' -o -name '*.tsx' \))
fi

files=()
for f in "${candidates[@]}"; do
  case "$f" in
    *frontend/app/*|*frontend/components/*|*frontend/lib/*) ;;
    *) continue ;;
  esac
  case "$f" in
    # Brand colours and token definitions are allowed to name raw colours.
    *frontend/lib/platforms.ts|*frontend/lib/subscriptions.ts|*frontend/app/globals.css) continue ;;
  esac
  [ -f "$f" ] && files+=("$f")
done
[ ${#files[@]} -eq 0 ] && exit 0

fail=0
check() {
  local label="$1" pattern="$2" hits
  hits=$(grep -nE -- "$pattern" "${files[@]}" 2>/dev/null | grep -v 'styles-allow' || true)
  if [ -n "$hits" ]; then
    printf '\n✗ %s\n' "$label"
    printf '%s\n' "$hits" | sed 's/^/    /'
    fail=1
  fi
}

PALETTE='red|amber|yellow|blue|pink|cyan|emerald|sky|indigo|slate|stone|zinc|violet|rose|orange|lime|fuchsia|gray|neutral'
PREFIX='bg|text|border|ring|from|to|via|shadow|fill|stroke|divide|outline|decoration|accent|caret|placeholder'

check "undefined utilities (no token behind them)" '\b(font-heading|text-gradient|ring-accent-purple|shadow-pink-glow|z-200)\b'
check "raw hex colour in a class (use a token)" '\[#[0-9a-fA-F]{3,8}\]|(bg|text|border)-\[#'
check "ad-hoc font size (use text-2xs / the type scale)" 'text-\[[0-9.]+px\]'
check "rounded-2xl (cards are rounded-xl)" '\brounded-2xl\b'
check "raw palette family (use warning/danger/info/wishlist/catalog or a token)" "\\b(${PREFIX})-(${PALETTE})-[0-9]{2,3}\\b"

# The production build drops the leading space of a text run that follows an
# inline element and wraps onto a second line, so "</strong> in your library"
# renders as "ratingsin your library". Write {" "} after the tag instead.
glue=$(perl -0777 -ne '
  while (/<\/(?:strong|span|em|b|i|a|code|Link)>( [^<{>\n]+\n\s+[^<{\s])/g) {
    my $line = substr($_, 0, $-[1]) =~ tr/\n// + 1;
    (my $text = $1) =~ s/\n.*//s;
    print "$ARGV:$line:</tag>$text\n";
  }' "${files[@]}" 2>/dev/null | grep -v 'styles-allow' || true)
if [ -n "$glue" ]; then
  printf '\n✗ text after an inline tag starts with a space and wraps (the build drops it; use {" "})\n'
  printf '%s\n' "$glue" | sed 's/^/    /'
  fail=1
fi

if [ "${CHECK_LAYOUT:-0}" = "1" ]; then
  check "page renders its own full-height wrapper (the shell owns it)" 'min-h-screen bg-bg-base'
  check "page picks its own width (use the shell's max-w-page)" '\bmax-w-(3|4|5|6|7)xl\b'
  check "Tailwind container (no theme.container exists)" 'className="container'
fi

if [ $fail -ne 0 ]; then
  printf '\nStyle gate failed. See AGENTS.md → Styling.\n'
  exit 1
fi
