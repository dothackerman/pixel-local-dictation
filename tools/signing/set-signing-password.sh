#!/usr/bin/env bash
set -euo pipefail
if [ "${1:-}" = -h ] || [ "${1:-}" = --help ]; then
  cat <<'EOF'
usage: set-signing-password.sh

Asks twice for the password of the release keystore and writes the signing values to this
checkout's local.properties, mode 600. To change the password: rotate_signing_password.py.
It refuses what the build would misread, by the same rule as rotate_signing_password.py:
printable ASCII, no backslash, no leading space.

Exit status: 0 written; 1 no keystore, or an empty, differing or refused password.
EOF
  exit 0
fi
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
FILE="$ROOT/local.properties"
KEYSTORE="$HOME/.keys/pixel-dictation/release.jks"
[ -f "$KEYSTORE" ] || { echo "keystore not found at $KEYSTORE" >&2; exit 1; }

IFS= read -r -s -p "Keystore password: " PW; echo
IFS= read -r -s -p "Repeat: " PW2; echo
[ "$PW" = "$PW2" ] || { echo "passwords differ" >&2; exit 1; }
[ -n "$PW" ] || { echo "empty password" >&2; exit 1; }
LC_ALL=C
case "$PW" in
  *[!\ -~]*|*\\*|" "*)
    echo "the password must be printable ASCII without backslash or leading space, or the build misreads it" >&2
    exit 1;;
esac

tmp="$(mktemp)"
[ -f "$FILE" ] && grep -vE '^dictation\.' "$FILE" > "$tmp" || true
{
  cat "$tmp"
  echo "dictation.keystore=$KEYSTORE"
  echo "dictation.keyAlias=dictation"
  echo "dictation.keystorePassword=$PW"
} > "$FILE"
rm -f "$tmp"
chmod 600 "$FILE"
echo "written: $FILE (mode 600, ignored by git)"
