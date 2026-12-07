#!/usr/bin/env bash
# Sourced by run-worai.sh and run-graph-kpis.sh. Exports the short-lived WordLift
# keys minted by exchange-wordlift-keys.py (KEY-07) over the caller's secrets.
# Lines are NAME=value; values are never evaluated or printed.
load_wordlift_keys() {
  local keys_file="${WORDLIFT_KEYS_FILE:-}"
  [[ -n "$keys_file" && -f "$keys_file" ]] || return 0
  local line name value
  while IFS= read -r line || [[ -n "$line" ]]; do
    name="${line%%=*}"
    value="${line#*=}"
    if [[ "$line" == *=* && "$name" =~ ^[A-Za-z_][A-Za-z0-9_]*$ && -n "$value" ]]; then
      export "$name=$value"
      echo "Using exchanged WordLift key for $name."
    fi
  done < "$keys_file"
}
