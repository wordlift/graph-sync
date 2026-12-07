#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$ROOT_DIR/scripts/run-worai.sh"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

pass_count=0
fail_count=0

assert_eq() {
  local expected="$1"
  local actual="$2"
  local message="$3"
  if [[ "$expected" == "$actual" ]]; then
    pass_count=$((pass_count + 1))
  else
    fail_count=$((fail_count + 1))
    echo "FAIL: $message"
    echo "  expected: $expected"
    echo "  actual:   $actual"
  fi
}

run_case() {
  local name="$1"
  shift
  local out_file="$TMP_DIR/${name}.out"
  local err_file="$TMP_DIR/${name}.err"
  set +e
  "$@" >"$out_file" 2>"$err_file"
  local code=$?
  set -e
  echo "$code"
}

FAKE_BIN="$TMP_DIR/bin"
mkdir -p "$FAKE_BIN"
cat > "$FAKE_BIN/worai" <<'EOS'
#!/usr/bin/env bash
if [[ "$1" == "version" ]]; then
  echo "6.20.1"
  exit 0
fi
printf '%s\n' "$*" > "$WORAI_ARGS_FILE"
printf '%s\n' "${WORAI_LOG_LEVEL:-}" > "$WORAI_LOG_LEVEL_FILE"
printf '%s\n' "${WORDLIFT_API_KEY:-}" > "${WORAI_API_KEY_FILE:-/dev/null}"
EOS
chmod +x "$FAKE_BIN/worai"

FAKE_BIN_OLD="$TMP_DIR/bin-old"
mkdir -p "$FAKE_BIN_OLD"
cat > "$FAKE_BIN_OLD/worai" <<'EOS'
#!/usr/bin/env bash
if [[ "$1" == "version" ]]; then
  echo "6.18.0"
  exit 0
fi
printf '%s\n' "$*" > "$WORAI_ARGS_FILE"
printf '%s\n' "${WORAI_LOG_LEVEL:-}" > "$WORAI_LOG_LEVEL_FILE"
EOS
chmod +x "$FAKE_BIN_OLD/worai"

GITHUB_OUTPUT_FILE="$TMP_DIR/github-output.txt"
BASE_ENV=(env PATH="$FAKE_BIN:$PATH" WORAI_ARGS_FILE="$TMP_DIR/args.txt" WORAI_LOG_LEVEL_FILE="$TMP_DIR/log-level.txt" GITHUB_OUTPUT="$GITHUB_OUTPUT_FILE" GITHUB_WORKSPACE="$TMP_DIR")
BASE_ENV_OLD=(env PATH="$FAKE_BIN_OLD:$PATH" WORAI_ARGS_FILE="$TMP_DIR/args.txt" WORAI_LOG_LEVEL_FILE="$TMP_DIR/log-level.txt" GITHUB_OUTPUT="$GITHUB_OUTPUT_FILE" GITHUB_WORKSPACE="$TMP_DIR")

# Case 1: missing profile
code=$(run_case missing_profile "${BASE_ENV[@]}" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "1" "$code" "missing profile should fail"

# Case 2: standard invocation without config
rm -f "$TMP_DIR/args.txt" "$TMP_DIR/log-level.txt"
code=$(run_case no_config "${BASE_ENV[@]}" INPUT_PROFILE="demo" INPUT_DEBUG="false" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "0" "$code" "no config should succeed"
args=$(cat "$TMP_DIR/args.txt")
assert_eq "--profile demo graph sync run --output-dir $TMP_DIR/output/demo" "$args" "command without config/debug"
log_level=$(cat "$TMP_DIR/log-level.txt")
assert_eq "warning" "$log_level" "default log level should be warning"
step_output=$(grep "^output_dir=" "$GITHUB_OUTPUT_FILE" | tail -1)
assert_eq "output_dir=$TMP_DIR/output/demo" "$step_output" "step output should contain resolved output_dir"

# Case 3: with config and debug
rm -f "$TMP_DIR/args.txt"
code=$(run_case with_config_debug "${BASE_ENV[@]}" INPUT_PROFILE="prod" INPUT_CONFIG_PATH="./worai.toml" INPUT_DEBUG="true" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "0" "$code" "config+debug should succeed"
args=$(cat "$TMP_DIR/args.txt")
assert_eq "--config ./worai.toml --profile prod graph sync run --output-dir $TMP_DIR/output/prod --debug" "$args" "command with config/debug"

# Case 4: invalid debug
code=$(run_case invalid_debug "${BASE_ENV[@]}" INPUT_PROFILE="demo" INPUT_DEBUG="maybe" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "1" "$code" "invalid debug should fail"

# Case 5: valid log level
rm -f "$TMP_DIR/args.txt" "$TMP_DIR/log-level.txt"
code=$(run_case valid_log_level "${BASE_ENV[@]}" INPUT_PROFILE="demo" INPUT_LOG_LEVEL="WARNING" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "0" "$code" "valid log level should succeed"
args=$(cat "$TMP_DIR/args.txt")
assert_eq "--profile demo graph sync run --output-dir $TMP_DIR/output/demo" "$args" "command with log level should not add extra args"
log_level=$(cat "$TMP_DIR/log-level.txt")
assert_eq "warning" "$log_level" "explicit log level should be exported via WORAI_LOG_LEVEL"

# Case 6: invalid log level
code=$(run_case invalid_log_level "${BASE_ENV[@]}" INPUT_PROFILE="demo" INPUT_LOG_LEVEL="trace" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "1" "$code" "invalid log level should fail"

# Case 7: missing working directory
code=$(run_case bad_workdir "${BASE_ENV[@]}" INPUT_PROFILE="demo" INPUT_WORKING_DIRECTORY="$ROOT_DIR/nope" "$SCRIPT")
assert_eq "1" "$code" "invalid working directory should fail"

# Case 8: output_dir passed to new worai (--help advertises --output-dir)
rm -f "$TMP_DIR/args.txt"
code=$(run_case output_dir_new "${BASE_ENV[@]}" INPUT_PROFILE="demo" INPUT_OUTPUT_DIR="/tmp/out" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "0" "$code" "output_dir with new worai should succeed"
args=$(cat "$TMP_DIR/args.txt")
assert_eq "--profile demo graph sync run --output-dir /tmp/out" "$args" "output_dir should be passed when worai supports it"

# Case 9: output_dir skipped with warning for old worai (--help does not advertise --output-dir)
rm -f "$TMP_DIR/args.txt"
code=$(run_case output_dir_old "${BASE_ENV_OLD[@]}" INPUT_PROFILE="demo" INPUT_OUTPUT_DIR="/tmp/out" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "0" "$code" "output_dir with old worai should still succeed"
args=$(cat "$TMP_DIR/args.txt")
assert_eq "--profile demo graph sync run" "$args" "output_dir should be skipped for old worai"
stderr=$(cat "$TMP_DIR/output_dir_old.err")
assert_eq "warning: installed worai (6.18.0) does not support --output-dir; output artifacts will not be written" "$stderr" "old worai should emit a warning about missing --output-dir support"

# Case: an exchanged key file overrides the caller's secret (KEY-07)
printf 'WORDLIFT_API_KEY=wle_exchanged\n' > "$TMP_DIR/keys.env"
code=$(run_case exchanged_key "${BASE_ENV[@]}" WORAI_API_KEY_FILE="$TMP_DIR/api-key.txt" WORDLIFT_API_KEY="legacy" WORDLIFT_KEYS_FILE="$TMP_DIR/keys.env" INPUT_PROFILE="demo" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "0" "$code" "exchanged key run should succeed"
assert_eq "wle_exchanged" "$(cat "$TMP_DIR/api-key.txt")" "worai should see the exchanged key"
if grep -q wle_exchanged "$TMP_DIR/exchanged_key.out" "$TMP_DIR/exchanged_key.err"; then
  assert_eq "no key in logs" "key in logs" "exchanged key must not be printed"
fi

# Case: without a keys file the secret is used as before
code=$(run_case legacy_key "${BASE_ENV[@]}" WORAI_API_KEY_FILE="$TMP_DIR/api-key.txt" WORDLIFT_API_KEY="legacy" INPUT_PROFILE="demo" INPUT_WORKING_DIRECTORY="$ROOT_DIR" "$SCRIPT")
assert_eq "0" "$code" "legacy key run should succeed"
assert_eq "legacy" "$(cat "$TMP_DIR/api-key.txt")" "worai should see the secret without a keys file"

if [[ "$fail_count" -ne 0 ]]; then
  echo "\n$fail_count test(s) failed, $pass_count passed"
  exit 1
fi

echo "$pass_count test(s) passed"
