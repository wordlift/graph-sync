#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

python3 -B "$ROOT_DIR/tests/test_exchange_wordlift_keys.py"

# load-wordlift-keys.sh exports valid lines only and never prints values.
keys_file="$TMP_DIR/keys.env"
printf 'WORDLIFT_API_KEY=wle_secret1=\nbad-name=wle_x\nnoequals\nEMPTY=\nLAST=wle_secret2' > "$keys_file"
out="$(WORDLIFT_API_KEY=old WORDLIFT_KEYS_FILE="$keys_file" bash -c '
  source "'"$ROOT_DIR"'/scripts/load-wordlift-keys.sh"
  load_wordlift_keys
  echo "value=$WORDLIFT_API_KEY last=$LAST empty=${EMPTY-unset}"')"
expected=$'Using exchanged WordLift key for WORDLIFT_API_KEY.\nUsing exchanged WordLift key for LAST.\nvalue=wle_secret1= last=wle_secret2 empty=unset'
if [[ "$out" != "$expected" ]]; then
  echo "FAIL: load_wordlift_keys output"; echo "$out"; exit 1
fi

# Without a keys file the caller's secret is untouched.
out="$(WORDLIFT_API_KEY=old bash -c 'source "'"$ROOT_DIR"'/scripts/load-wordlift-keys.sh"; load_wordlift_keys; echo "$WORDLIFT_API_KEY"')"
[[ "$out" == "old" ]] || { echo "FAIL: fallback secret changed"; exit 1; }
echo "load-wordlift-keys: 2 checks passed"
