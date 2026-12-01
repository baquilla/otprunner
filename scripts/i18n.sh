#!/bin/sh
# Translation maintenance (needs: pip install -e '.[dev]').
#   scripts/i18n.sh update    extracts the strings and updates the .po files
#   scripts/i18n.sh compile   compiles the .mo files shipped in the package
#   scripts/i18n.sh init XX   creates the catalog for a new language
set -eu
cd "$(dirname "$0")/.."
LOCALE=src/otprunner/locale
POT=$LOCALE/otprunner.pot
case "${1:-}" in
  update)
    pybabel extract -o "$POT" --project=OTPRunner --copyright-holder="OTPRunner contributors" \
      --no-location --sort-output -k _ -k N_ -k ngettext:1,2 src/otprunner
    pybabel update -i "$POT" -d "$LOCALE" -D otprunner --no-fuzzy-matching ;;
  compile)
    pybabel compile -d "$LOCALE" -D otprunner --statistics ;;
  init)
    pybabel init -i "$POT" -d "$LOCALE" -D otprunner -l "$2" ;;
  *)
    echo "usage: $0 update | compile | init <language>" >&2; exit 2 ;;
esac
