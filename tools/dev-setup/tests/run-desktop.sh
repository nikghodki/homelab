#!/usr/bin/env bash
# Tests for the pure logic of install-desktop.sh (config rewriting, model filtering). No network, no timers.
# CI runs it on Linux (pr-checks "Unit tests: Mac dev-setup" runs both). Needs bash, jq, awk, python3.
# Usage: bash tools/dev-setup/tests/run-desktop.sh
set -u -o pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
fx="$here/fixtures"
export HD_SOURCE_ONLY=1
# shellcheck source=../install-desktop.sh
. "$here/../install-desktop.sh"

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export HOME="$work/home"; mkdir -p "$HOME"
hd_init_paths

pass=0; failed=0
check() { # name, command...
  local name=$1; shift
  if "$@"; then pass=$((pass + 1)); else failed=$((failed + 1)); printf 'FAIL: %s\n' "$name"; fi
}
eq() { [ "$1" = "$2" ] || { printf '  expected: %s\n  got:      %s\n' "$2" "$1"; return 1; }; }
json_eq() { eq "$(jq -cS . <<<"$1")" "$(jq -cS . <<<"$2")"; }
not() { ! "$@"; }

# --- model list (same fixtures as run.sh)
models=$(cat "$fx/v1-models.json"); info=$(cat "$fx/model-info.json")
check "filter: chat models only, sorted, no wildcard, no duplicates" \
  eq "$(hd_filter_models "$models" "$info" | tr '\n' ' ')" "flint-nvfp4 qwen3.8-27b qwen3.8-27b-nothink twil-8b "
check "filter: without /model/info every listed name counts" \
  eq "$(hd_filter_models "$models" "" | tr '\n' ' ')" "bge-m3 flint-nvfp4 qwen3.8-27b qwen3.8-27b-nothink twil-8b whisper-large-v3-turbo "
check "filter: empty list" eq "$(hd_filter_models '{"data":[]}' '')" ""
list=$(printf 'flint-nvfp4\nqwen3.8-27b\ntwil-8b')
check "pick: kept when served" eq "$(hd_pick_model flint-nvfp4 qwen3.8-27b "$list")" flint-nvfp4
check "pick: gone, falls back to the default" eq "$(hd_pick_model qwen3.6-35b qwen3.8-27b "$list")" qwen3.8-27b
check "pick: default gone too, first served" eq "$(hd_pick_model "" gone "$list")" flint-nvfp4

# --- Claude Code settings.json
orig='{"theme":"dark","permissions":{"allow":["Bash"]}}'
new=$(hd_claude_settings_apply "$orig" "$HD_HELPER claude-code" "$list" qwen3.8-27b)
check "claude: helper set" eq "$(jq -r .apiKeyHelper <<<"$new")" "$HD_HELPER claude-code"
check "claude: picker rows, default first" eq "$(jq -r '[.modelPicker.options[].model] | join(" ")' <<<"$new")" "qwen3.8-27b flint-nvfp4 twil-8b"
check "claude: picker replaces the built-in rows" eq "$(jq -r .modelPicker.replaceBuiltInOptions <<<"$new")" true
check "claude: other keys untouched" json_eq "$(jq 'del(.apiKeyHelper, .modelPicker)' <<<"$new")" "$orig"
check "claude: picker is ours" eq "$(hd_claude_picker_owner "$new")" ours
check "claude: no picker" eq "$(hd_claude_picker_owner "$orig")" none
check "claude: someone else's picker" eq "$(hd_claude_picker_owner '{"modelPicker":{"options":[{"model":"x"}]}}')" foreign
check "claude: idempotent" json_eq "$(hd_claude_settings_apply "$new" "$HD_HELPER claude-code" "$list" qwen3.8-27b)" "$new"
check "claude: remove gives the original back" json_eq "$(hd_claude_settings_remove "$new")" "$orig"
check "claude: remove keeps a foreign helper" eq "$(hd_claude_settings_remove '{"apiKeyHelper":"vault get"}' | jq -r .apiKeyHelper)" "vault get"
check "claude: empty settings" eq "$(hd_claude_settings_apply "" h "$list" qwen3.8-27b | jq -r '.modelPicker.options | length')" 3

# --- Claude Code auto-compact windows (hd_claude_windows_apply / _owned)
wins='{"qwen3.8-27b":262144,"flint-nvfp4":131072}'
wnew=$(hd_claude_windows_apply '{}' '' "$wins")
check "windows: set where absent" eq "$(jq -cS '.modelSettings' <<<"$wnew")" '{"flint-nvfp4":{"autoCompactWindow":131072},"qwen3.8-27b":{"autoCompactWindow":262144}}'
check "windows: owned records them" eq "$(hd_claude_windows_owned "$wnew" "$wins" '')" '{"qwen3.8-27b":262144,"flint-nvfp4":131072}'
check "windows: unknown windows touch nothing" json_eq "$(hd_claude_windows_apply "$wnew" "$wins" '')" "$wnew"
user_touched=$(jq -c '.modelSettings."qwen3.8-27b".autoCompactWindow = 999' <<<"$wnew")
check "windows: user-edited value kept, ours removed" eq "$(hd_claude_windows_apply "$user_touched" "$wins" '{"flint-nvfp4":131072}' | jq -c '.modelSettings."qwen3.8-27b".autoCompactWindow')" 999
check "windows: apply with picker" eq "$(hd_claude_settings_apply '{}' h "$list" qwen3.8-27b "$wins" '' | jq -r '.modelSettings."qwen3.8-27b".autoCompactWindow')" 262144

# --- Cursor settings.json
corig='{"claudeCode.environmentVariables":[{"name":"ANTHROPIC_BASE_URL","value":"https://old.example"}],"editor":{"formatOnSave":true}}'
cnew=$(hd_cursor_env_apply "$corig" "https://model.nghodki.ai" "$HD_CA" "$list" qwen3.8-27b)
check "cursor: base url replaced" eq "$(jq -r 'first(.["claudeCode.environmentVariables"][] | select(.name=="ANTHROPIC_BASE_URL") | .value)' <<<"$cnew")" "https://model.nghodki.ai"
check "cursor: CA set" eq "$(jq -r 'first(.["claudeCode.environmentVariables"][] | select(.name=="NODE_EXTRA_CA_CERTS") | .value)' <<<"$cnew")" "$HD_CA"
check "cursor: no key in the file" eq "$(jq -r '[.["claudeCode.environmentVariables"][] | select(.name=="ANTHROPIC_API_KEY")] | length' <<<"$cnew")" 0
check "cursor: other settings kept" eq "$(jq -r '.editor.formatOnSave' <<<"$cnew")" true
cbroken='{"claudeCode.environmentVariables":[{"name":"CLAUDE_CODE_USE_BEDROCK","value":"1"}]}'
check "cursor: bedrock left alone" json_eq "$(hd_cursor_env_apply "$cbroken" https://x /ca "$list" qwen3.8-27b)" "$cbroken"
cnone='{"editor":{"formatOnSave":true}}'
check "cursor: no gateway yet, left alone" json_eq "$(hd_cursor_env_apply "$cnone" https://x /ca "$list" qwen3.8-27b)" "$cnone"

# --- Codex config.toml
ctoml=$(hd_codex_config_apply /nonexistent "https://model.nghodki.ai" qwen3.8-27b "$HD_HELPER")
check "codex: model and provider set" bash -c 'grep -q "^model = \"qwen3.8-27b\"" <<<"$1" && grep -q "^\[model_providers.homelab\]" <<<"$1"' _ "$ctoml"
check "codex: base url" bash -c 'grep -q "base_url = \"https://model.nghodki.ai/v1\"" <<<"$1"' _ "$ctoml"
check "codex: auth command" eq "$(grep -cF "command = \"$HD_HELPER\"" <<<"$ctoml")" 1
printf 'model = "old"\nmodel_provider = "other"\n[other]\nx = 1\n' >"$work/codex.toml"
ctoml2=$(hd_codex_config_apply "$work/codex.toml" "https://model.nghodki.ai" twil-8b "$HD_HELPER")
check "codex: old top-level keys commented" bash -c 'grep -q "^# homelab-models was: model = \"old\"" <<<"$1"' _ "$ctoml2"
check "codex: foreign sections kept" bash -c 'grep -q "^\[other\]" <<<"$1"' _ "$ctoml2"
printf '%s\n' "$ctoml2" >"$work/codex2.toml"
removed=$(hd_codex_config_remove "$work/codex2.toml")
check "codex: remove restores" eq "$removed" "$(printf 'model = "old"\nmodel_provider = "other"\n[other]\nx = 1')"
check "codex: managed model read back" eq "$(hd_codex_managed_model "$work/codex2.toml")" twil-8b

# --- shell block and env.sh
zfile="$work/home/.bashrc"
printf 'export ANTHROPIC_AUTH_TOKEN=***\nalias ll="ls -l"\n' >"$zfile"
hd_zshrc_apply "$zfile" "$HD_ENV" >"$work/z.new"
check "shell: old exports removed" not bash -c 'grep -q "ANTHROPIC_AUTH_TOKEN" "$1"' _ "$work/z.new"
check "shell: other lines kept" bash -c 'grep -q "alias ll" "$1"' _ "$work/z.new"
check "shell: block present" bash -c 'grep -qF "$0" "$1"' "$HD_MARK_BEGIN" "$work/z.new"
zremoved=$(hd_zshrc_remove "$work/z.new")
check "shell: remove gives back the rest" bash -c 'grep -q "alias ll" <<<"$1"' _ "$zremoved"
env=$(hd_env_render https://model.nghodki.ai /ca /bundle a b c)
check "env: exports rendered" bash -c 'grep -q "export ANTHROPIC_BASE_URL=\"https://model.nghodki.ai\"" <<<"$0" && grep -q "export ANTHROPIC_DEFAULT_SONNET_MODEL=\"b\"" <<<"$0"' "$env"

# --- key helper renders and works
hd_helper_render | hd_write "$HD_HELPER" 755
mkdir -p "$HD_KEYS"; (umask 077; printf 'sk-test' >"$HD_KEYS/codex")
check "helper: prints the stored key" eq "$("$HD_HELPER" codex)" sk-test

# --- state
hd_state_set foo bar
check "state: get" eq "$(hd_state_get foo)" bar

if [ "$failed" -eq 0 ]; then
  printf 'all %d checks passed\n' "$pass"
else
  printf '%d passed, %d FAILED\n' "$pass" "$failed"
  exit 1
fi