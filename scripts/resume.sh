#!/usr/bin/env bash
# Private résumé source shared by /draft and /apply.
#   scripts/resume.sh text   print the résumé as plain text, contact lines removed (default)
#   scripts/resume.sh pdf    print the absolute path of the original PDF (for uploads)
# The PDF lives at .private/resume.pdf (gitignored); set RESUME_PDF to override.
# Text is cached in .private/resume.txt and rebuilt whenever the PDF's contents change.
# Exit codes: 0 ok, 3 résumé unavailable, 4 pdftotext missing, 2 bad usage.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pdf="${RESUME_PDF:-$root/.private/resume.pdf}"
cache_dir="$root/.private"
txt="$cache_dir/resume.txt"
sum="$cache_dir/resume.sha256"

if [[ ! -s "$pdf" ]]; then
  echo "RESUME_UNAVAILABLE: no PDF at $pdf" >&2
  exit 3
fi

case "${1:-text}" in
  pdf)
    echo "$pdf"
    ;;
  text)
    if ! command -v pdftotext >/dev/null 2>&1; then
      echo "RESUME_UNAVAILABLE: pdftotext not installed (brew install poppler)" >&2
      exit 4
    fi
    mkdir -p "$cache_dir"
    current="$(shasum -a 256 "$pdf" | cut -d' ' -f1)"
    if [[ ! -s "$txt" || ! -s "$sum" || "$(cat "$sum")" != "$current" ]]; then
      # Drop the contact header: emails, phone numbers, and profile links.
      pdftotext -layout "$pdf" - \
        | grep -viE '@|linkedin\.com|github\.com|\+?[0-9]{1,2}[ -]?\(?[0-9]{3}\)?[ -][0-9]{3}-[0-9]{4}' \
        > "$txt.tmp"
      mv "$txt.tmp" "$txt"
      echo "$current" > "$sum"
    fi
    cat "$txt"
    ;;
  *)
    echo "usage: scripts/resume.sh [text|pdf]" >&2
    exit 2
    ;;
esac
