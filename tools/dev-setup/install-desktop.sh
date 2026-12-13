#!/usr/bin/env bash
# Connect Claude Code, Codex CLI and the Claude Code extension in Cursor on Linux or Windows (Git Bash) to the
# homelab's LiteLLM (https://model.nghodki.ai). The macOS sibling is install-mac.sh (Keychain + LaunchAgent);
# this is the same design with the platform parts swapped: keys in 0600 files under ~/.config/homelab-models,
# a systemd user timer on Linux, a Scheduled Task on Windows.
#
#   install-desktop.sh [--claude] [--cursor] [--codex] [--check | --repair | --uninstall] [--yes]
#                      [--base-url URL] [--default-model NAME]
#
# Without a tool flag it sets up every tool that is installed. It is idempotent: run it again to repair. Every
# file it changes is copied to ~/.local/share/homelab-models/backups/<time>/ first. The model list is kept in
# sync by a timer (systemd user unit on Linux, schtasks on Windows) that runs this script with --sync every
# 5 minutes, so model updates on the gateway land without re-running anything. Needs bash, jq, curl.
set -u -o pipefail

HD_VERSION=1
HD_BASE_URL_DEFAULT=https://model.nghodki.ai
HD_DEFAULT_MODEL_DEFAULT=default
# SHA-256 fingerprint of the homelab web CA (homelab repo hosts/files/web-ca/nghodki-web-ca.crt)
HD_CA_SHA256=D05AE29351C50101CFBCEEC7270EE42B80AAD4DC37EA73B9B6548D5D077F32C5
HD_CA_URLS="https://raw.githubusercontent.com/nikghodki/homelab/main/hosts/files/web-ca/nghodki-web-ca.crt http://ca.nghodki.ai/nghodki-web-ca.crt"
HD_UNIT=homelab-models-sync
HD_MARK_BEGIN='# >>> homelab models >>>'
HD_MARK_END='# <<< homelab models <<<'
HD_PICKER_TAG='homelab LiteLLM'
HD_WINDOW_MIN=100000
HD_NON_CHAT_MODES='embedding image_generation image_edit audio_transcription audio_speech rerank moderation ocr search video_generation'

hd_os() { case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) echo windows ;; Linux) echo linux ;; *) echo other ;; esac; }

hd_init_paths() {
  HD_CONF="$HOME/.config/homelab-models"
  HD_SHARE="$HOME/.local/share/homelab-models"
  HD_HELPER="$HOME/.local/bin/homelab-model-key"
  [ -n "${ZDOTDIR:-}" ] || ZDOTDIR="$HOME"
  HD_ZSHRC="$ZDOTDIR/.bashrc"
  HD_CLAUDE_SETTINGS="$HOME/.claude/settings.json"
  HD_CODEX_CONFIG="${CODEX_HOME:-$HOME/.codex}/config.toml"
  if [ "$(hd_os)" = windows ]; then
    HD_CURSOR_SETTINGS="$APPDATA/Cursor/User/settings.json"
  else
    HD_CURSOR_SETTINGS="$HOME/.config/Cursor/User/settings.json"
  fi
  HD_CA="$HD_CONF/web-ca.crt"
  HD_CA_BUNDLE="$HD_CONF/ca-bundle.pem"
  HD_ENV="$HD_CONF/env.sh"
  HD_STATE="$HD_CONF/state"
  HD_KEYS="$HD_CONF/keys"
  HD_MODELS_CACHE="$HD_CONF/models.txt"
  HD_BACKUP_DIR=""
}

# ---------------------------------------------------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------------------------------------------------
HD_PROBLEMS=0
hd_say() { printf '%s\n' "$*"; }
hd_ok() { printf '  ok    %s\n' "$*"; }
hd_warn() { printf '  WARN  %s\n' "$*"; HD_PROBLEMS=$((HD_PROBLEMS + 1)); }
hd_fail() { printf '  FAIL  %s\n' "$*"; HD_PROBLEMS=$((HD_PROBLEMS + 1)); }
hd_fix() { printf '  fix   %s\n' "$*"; }
hd_die() { printf 'error: %s\n' "$*" >&2; exit 1; }
hd_log() { printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*"; }

hd_have_tty() { { : </dev/tty; } 2>/dev/null; }
hd_confirm() {
  local answer
  [ "${HD_YES:-0}" = 1 ] && return 0
  hd_have_tty || return 1
  printf '%s [y/N] ' "$1" >/dev/tty
  IFS= read -r answer </dev/tty || return 1
  case "$answer" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

# ---------------------------------------------------------------------------------------------------------------------
# Pure logic (no network): tested by tests/run.sh
# ---------------------------------------------------------------------------------------------------------------------

# Chat model names from /v1/models JSON ($1) and /model/info JSON ($2, may be empty): one per line, sorted.
hd_filter_models() {
  local models_json=$1 info_json=${2:-}
  [ -n "$info_json" ] || info_json='{"data":[]}'
  jq -r --argjson info "$info_json" --arg nonchat "$HD_NON_CHAT_MODES" '
    ($nonchat | split(" ")) as $bad
    | ([$info.data[]? | select((.model_info.mode // "chat") as $m | $bad | index($m)) | .model_name]) as $drop
    | [.data[]?.id | select(type == "string" and . != "" and (contains("*") | not))]
    | map(select(. as $id | $drop | index($id) | not))
    | unique[]' <<<"$models_json"
}

# {model: auto-compact window} for the chat models ($2, lines) from /model/info JSON ($1).
hd_model_windows() {
  local info_json=${1:-} models=$2
  [ -n "$info_json" ] || info_json='{"data":[]}'
  jq -c --arg models "$models" --argjson min "$HD_WINDOW_MIN" '
    ($models | split("\n") | map(select(. != ""))) as $m
    | [.data[]? | select(.model_name as $n | $m | index($n))
       | select((.model_info.max_input_tokens | type) == "number")
       | {key: .model_name, value: (.model_info.max_input_tokens | floor)}
       | select(.value >= $min)]
    | from_entries' <<<"$info_json"
}

hd_in_list() {
  local needle=$1 list=$2 line
  while IFS= read -r line; do [ "$line" = "$needle" ] && return 0; done <<<"$list"
  return 1
}

# The model to use: $1 if it is in the list $3, else $2 if it is, else the first in the list.
hd_pick_model() {
  local want=$1 fallback=$2 list=$3
  if [ -n "$want" ] && hd_in_list "$want" "$list"; then printf '%s\n' "$want"
  elif hd_in_list "$fallback" "$list"; then printf '%s\n' "$fallback"
  else printf '%s\n' "$list" | head -n 1
  fi
}

# Claude Code settings ($1, JSON text) with our auto-compact windows in modelSettings: the ones we wrote before
# ($2, {model: window}; "" = none) removed unless the user changed them since, then the new ones ($3) set where the
# model has no window of its own. $3 "": windows unknown (LiteLLM didn't answer), nothing touched. Claude Code
# assumes 1M tokens for a model it doesn't know, so without these it would send prompts past what a homelab model
# accepts.
hd_claude_windows_apply() {
  local settings=$1 prev=${2:-} windows=${3:-}
  [ -n "$settings" ] || settings='{}'
  [ -n "$prev" ] || prev='{}'
  if [ -z "$windows" ]; then jq . <<<"$settings"; return; fi
  jq --argjson p "$prev" --argjson w "$windows" '
    ((.modelSettings // {})
       | reduce ($p | keys[]) as $k (.;
           if (.[$k].autoCompactWindow // null) == $p[$k]
           then (.[$k] |= del(.autoCompactWindow)) | (if .[$k] == {} then del(.[$k]) else . end) else . end)
       | reduce ($w | keys[]) as $k (.;
           if (.[$k].autoCompactWindow // null) == null then .[$k].autoCompactWindow = $w[$k] else . end)) as $ms
    | if $ms == {} then del(.modelSettings) else .modelSettings = $ms end' <<<"$settings"
}

# The windows the settings ($1) now hold as written: what the next sync may change or remove. $2 "": $3 (the
# windows written before) stays the record.
hd_claude_windows_owned() {
  if [ -z "${2:-}" ]; then printf '%s\n' "${3:-}"; return; fi
  jq -c --argjson w "$2" '(.modelSettings // {}) as $ms
    | $w | with_entries(select(($ms[.key].autoCompactWindow // null) == .value))' <<<"$1"
}

# Claude Code settings ($1) with our apiKeyHelper and /model picker rows for the models ($3, lines), and the
# models' auto-compact windows ($5, {model: window}; $6 the ones written before: hd_claude_windows_apply).
# Every other key is kept as it is.
hd_claude_settings_apply() {
  local settings=$1 helper=$2 models=$3 default=$4 windows=${5:-} prev=${6:-}
  [ -n "$settings" ] || settings='{}'
  settings=$(hd_claude_windows_apply "$settings" "$prev" "$windows") || return 1
  jq --arg helper "$helper" --arg models "$models" --arg default "$default" --arg tag "$HD_PICKER_TAG" '
    ($models | split("\n") | map(select(. != ""))) as $m
    | ([$default | select(. as $d | $m | index($d))] + ($m - [$default])) as $ordered
    | .apiKeyHelper = $helper
    | .modelPicker = {
        replaceBuiltInOptions: true,
        options: [$ordered[] | {model: ., label: ., description:
          ($tag + (if . == $default then " (default)" else "" end) + ": an on-demand model wakes in about 5 min")}]
      }' <<<"$settings"
}

# Is the picker in these settings ours (every row carries our tag), or absent?
hd_claude_picker_owner() {
  jq -r --arg tag "$HD_PICKER_TAG" '
    if .modelPicker == null then "none"
    elif ([.modelPicker.options[]? | (.description // "") | startswith($tag)] | all) then "ours"
    else "foreign" end' <<<"$1"
}

# Claude Code settings without what hd_claude_settings_apply added.
hd_claude_settings_remove() {
  jq --arg tag "$HD_PICKER_TAG" '
    (if (.apiKeyHelper // "" | test("homelab-model-key")) then del(.apiKeyHelper) else . end)
    | (if .modelPicker != null and ([.modelPicker.options[]? | (.description // "") | startswith($tag)] | all)
       then del(.modelPicker) else . end)' <<<"$1"
}

# Cursor's settings.json ($1) with the Claude Code extension's environment pointed at LiteLLM.
hd_cursor_env_apply() {
  local settings=$1 base=$2 ca=$3 models=$4 default=$5
  jq --arg base "$base" --arg ca "$ca" --arg models "$models" --arg default "$default" '
    ($models | split("\n") | map(select(. != ""))) as $m
    | (.["claudeCode.environmentVariables"] // []) as $env
    | ($env | map({key: .name, value: .value}) | from_entries) as $e
    | if ($e.CLAUDE_CODE_USE_BEDROCK // $e.CLAUDE_CODE_USE_VERTEX // "") != "" then .
      elif ($e.ANTHROPIC_BASE_URL // "") == "" then .
      else
        def model($k): ($e[$k] // "") as $v | if ($m | index($v)) then $v else $default end;
        ["ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL"] as $mk
        | ["ANTHROPIC_BASE_URL", "NODE_EXTRA_CA_CERTS", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN",
           "ANTHROPIC_SMALL_FAST_MODEL", "ANTHROPIC_CUSTOM_MODEL_OPTION"] as $drop
        | .["claudeCode.environmentVariables"] =
            ([$env[] | select(.name as $n | ($drop + $mk) | index($n) | not)]
             + [{name: "ANTHROPIC_BASE_URL", value: $base}, {name: "NODE_EXTRA_CA_CERTS", value: $ca}]
             + [$mk[] | select(. == "ANTHROPIC_MODEL" | not) | {name: ., value: model(.)}]
             + (if ($e.ANTHROPIC_MODEL // "") != "" then [{name: "ANTHROPIC_MODEL", value: model("ANTHROPIC_MODEL")}] else [] end))
      end' <<<"$settings"
}

# Codex config.toml (file $1) with our provider block.
hd_codex_config_apply() {
  local file=$1 base=$2 model=$3 helper=$4
  hd_codex_config_remove "$file" | awk -v base="$base" -v model="$model" -v helper="$helper" \
    -v b="$HD_MARK_BEGIN" -v e="$HD_MARK_END" '
    BEGIN {
      print b " (managed by homelab install-desktop.sh; the key is read from ~/.config/homelab-models/keys)"
      print "model = \"" model "\""
      print "model_provider = \"homelab\""
      print e
      top = 1
    }
    /^[[:space:]]*\[/ { top = 0 }
    top && /^[[:space:]]*(model|model_provider)[[:space:]]*=/ { print "# homelab-models was: " $0; next }
    { print }
    END {
      print ""
      print b " providers"
      print "[model_providers.homelab]"
      print "name = \"Homelab LiteLLM\""
      print "base_url = \"" base "/v1\""
      print "wire_api = \"responses\""
      print ""
      print "[model_providers.homelab.auth]"
      print "command = \"" helper "\""
      print "args = [\"codex\"]"
      print e
    }' | hd_squeeze_blank_tail
}

hd_codex_config_remove() {
  [ -f "$1" ] || return 0
  awk -v b="$HD_MARK_BEGIN" -v e="$HD_MARK_END" '
    index($0, b) == 1 { skip = 1; next }
    skip && index($0, e) == 1 { skip = 0; next }
    skip { next }
    /^# homelab-models was: / { sub(/^# homelab-models was: /, ""); print; next }
    { print }' "$1" | hd_squeeze_blank_tail
}

hd_codex_managed_model() {
  [ -f "$1" ] || return 0
  awk -v b="$HD_MARK_BEGIN" -v e="$HD_MARK_END" '
    index($0, b) == 1 { inb = 1; next } inb && index($0, e) == 1 { exit }
    inb && /^model[[:space:]]*=/ { v = $0; sub(/^[^"]*"/, "", v); sub(/".*$/, "", v); print v; exit }' "$1"
}

hd_codex_foreign_provider() {
  [ -f "$1" ] || return 1
  hd_codex_config_remove "$1" | grep -qE '^[[:space:]]*\[model_providers\.homelab(\.auth)?\]'
}

hd_squeeze_blank_tail() {
  awk '{ lines[NR] = $0 } END { n = NR; while (n > 0 && lines[n] == "") n--; for (i = 1; i <= n; i++) print lines[i] }'
}

# Shell startup file ($1): our block appended (sourcing env.sh).
hd_zshrc_apply() {
  local file=$1 envfile=$2
  hd_zshrc_remove "$file" | awk '
    /^[[:space:]]*export[[:space:]]+ANTHROPIC_(AUTH_TOKEN|API_KEY|BASE_URL|MODEL|SMALL_FAST_MODEL|DEFAULT_(OPUS|SONNET|HAIKU|FABLE)_MODEL|CUSTOM_MODEL_OPTION[A-Z_]*)=/ { next }
    { print }' | hd_squeeze_blank_tail
  printf '\n%s\n' "$HD_MARK_BEGIN"
  printf '%s\n' "# Claude Code and Codex use the homelab LiteLLM: install-desktop.sh (homelab repo, tools/dev-setup). Keys are in ~/.config/homelab-models/keys."
  printf '[ -r "%s" ] && . "%s"\n' "$envfile" "$envfile"
  printf '%s\n' "$HD_MARK_END"
}

hd_zshrc_remove() {
  [ -f "$1" ] || return 0
  awk -v b="$HD_MARK_BEGIN" -v e="$HD_MARK_END" '
    index($0, b) == 1 { skip = 1; next }
    skip && index($0, e) == 1 { skip = 0; next }
    !skip { print }' "$1" | hd_squeeze_blank_tail
}

# env.sh: POSIX sh, sourced by the shell block. No secrets in it.
hd_env_render() {
  local base=$1 ca=$2 bundle=$3 opus=$4 sonnet=$5 haiku=$6
  cat <<ENV
# Written by homelab install-desktop.sh (and its sync timer). Do not edit: run install-desktop.sh --repair instead.
export ANTHROPIC_BASE_URL="$base"
export NODE_EXTRA_CA_CERTS="$ca"
export CODEX_CA_CERTIFICATE="$bundle"
export ANTHROPIC_DEFAULT_OPUS_MODEL="$opus"
export ANTHROPIC_DEFAULT_SONNET_MODEL="$sonnet"
export ANTHROPIC_DEFAULT_HAIKU_MODEL="$haiku"
ENV
}

hd_env_value() {
  [ -f "$1" ] || return 0
  sed -nE "s/^export $2=\"([^\"]*)\"\$/\\1/p" "$1" | tail -n 1
}

# The Keychain-equivalent helper: prints the key for one tool from the 0600 key files.
hd_helper_render() {
  cat <<HELPER
#!/bin/sh
# Prints the homelab LiteLLM key for one tool (claude-code, cursor, codex) from the 0600 files under
# ~/.config/homelab-models/keys (homelab install-desktop.sh). Usage: homelab-model-key claude-code|cursor|codex
exec cat "\$HOME/.config/homelab-models/keys/\${1:-claude-code}"
HELPER
}

# ---------------------------------------------------------------------------------------------------------------------
# Files: atomic writes with a backup
# ---------------------------------------------------------------------------------------------------------------------
hd_backup() {
  local file=$1 dest
  [ -e "$file" ] || return 0
  if [ -z "$HD_BACKUP_DIR" ]; then
    HD_BACKUP_DIR="$HD_SHARE/backups/$(date +%Y%m%d-%H%M%S)-$$"
    mkdir -p "$HD_BACKUP_DIR" && chmod 700 "$HD_SHARE/backups" "$HD_BACKUP_DIR"
  fi
  dest="$HD_BACKUP_DIR/$(printf '%s' "${file#"$HOME"/}" | tr '/ ' '__')"
  cp -p "$file" "$dest"
}

# Write stdin to $1 if it differs: backup, temporary file in the same folder, then rename. 0 written, 1 unchanged.
hd_write() {
  local file=$1 mode=${2:-} dir tmp
  dir=$(dirname "$file")
  mkdir -p "$dir" || return 2
  tmp=$(mktemp "$dir/.homelab-models.XXXXXX") || return 2
  cat >"$tmp" || { rm -f "$tmp"; return 2; }
  if [ -f "$file" ] && cmp -s "$tmp" "$file"; then rm -f "$tmp"; return 1; fi
  if [ -f "$file" ]; then
    hd_backup "$file" || { rm -f "$tmp"; return 2; }
    [ -n "$mode" ] || mode=$(stat -c '%a' "$file" 2>/dev/null || echo 644)
  fi
  chmod "${mode:-644}" "$tmp" && mv -f "$tmp" "$file" || { rm -f "$tmp"; return 2; }
  return 0
}

hd_state_get() { [ -f "$HD_STATE" ] && sed -n "s/^$1=//p" "$HD_STATE" | tail -n 1; }
hd_state_set() {
  local key=$1 value=$2
  { [ -f "$HD_STATE" ] && grep -v "^$key=" "$HD_STATE"; printf '%s=%s\n' "$key" "$value"; } | hd_write "$HD_STATE" 600
  return 0
}

# ---------------------------------------------------------------------------------------------------------------------
# Keys and LiteLLM (keys in 0600 files; never printed)
# ---------------------------------------------------------------------------------------------------------------------
hd_key_get() { cat "$HD_KEYS/$1" 2>/dev/null; }

hd_key_put() {
  case "$2" in *[!A-Za-z0-9._-]*|"") hd_say "  that doesn't look like a LiteLLM key (letters, digits, . _ - only)"; return 1 ;; esac
  mkdir -p "$HD_KEYS" && chmod 700 "$HD_KEYS" || return 1
  (umask 077; printf '%s' "$2" >"$HD_KEYS/$1")
}

hd_key_delete() { rm -f "$HD_KEYS/$1"; }

# GET $HD_BASE$1 with key $2; body on stdout, HTTP status in HD_HTTP.
hd_get() {
  local path=$1 key=$2 out
  out=$(printf 'header = "Authorization: Bearer %s"\n' "$key" \
    | curl -sS -m "${3:-20}" -K - -w '\n%{http_code}' "$HD_BASE$path" 2>/dev/null) || { HD_HTTP=000; return 1; }
  HD_HTTP=${out##*$'\n'}
  printf '%s' "${out%$'\n'*}"
  [ "$HD_HTTP" = 200 ]
}

hd_key_valid() { hd_get /v1/models "$1" >/dev/null; }

hd_key_alias() { hd_get /key/info "$1" 10 | jq -r '.info.key_alias // empty' 2>/dev/null; }

hd_any_key() {
  local acct key
  for acct in claude-code codex cursor; do
    key=$(hd_key_get "$acct") || continue
    [ -n "$key" ] && { printf '%s' "$key"; return 0; }
  done
  return 1
}

hd_fetch_models() {
  local key=$1 models info
  models=$(hd_get /v1/models "$key") || return 1
  info=$(hd_get /v1/model/info "$key") || info=''
  printf '%s' "$info" | jq -e . >/dev/null 2>&1 || info=''
  hd_filter_models "$models" "$info"
}

hd_fetch_windows() {
  local key=$1 list=$2 info
  info=$(hd_get /v1/model/info "$key") || return 1
  printf '%s' "$info" | jq -e '.data' >/dev/null 2>&1 || return 1
  hd_model_windows "$info" "$list"
}

# ---------------------------------------------------------------------------------------------------------------------
# Steps
# ---------------------------------------------------------------------------------------------------------------------
hd_detect_tools() {
  local t=""
  { command -v claude >/dev/null 2>&1 || [ -d "$HOME/.claude" ]; } && t="$t claude"
  { [ -d "$HOME/.config/Cursor" ] || [ -d "$HOME/AppData/Roaming/Cursor" ] || [ -f "$HD_CURSOR_SETTINGS" ]; } && t="$t cursor"
  { command -v codex >/dev/null 2>&1 || [ -d "$HOME/.codex" ]; } && t="$t codex"
  printf '%s' "${t# }"
}

hd_want() { case " $HD_TOOLS " in *" $1 "*) return 0 ;; *) return 1 ;; esac; }

hd_accounts() {
  local a=""
  { hd_want claude || hd_want cursor; } && a="claude-code"
  hd_want codex && a="$a codex"
  printf '%s' "${a# }"
}

hd_step_reach() {
  local host code
  hd_say "Endpoint $HD_BASE"
  case "$HD_BASE" in
    https://*) ;;
    http://*) hd_warn "plain http: keys and prompts cross the network unencrypted; use --base-url https://${HD_BASE#http://}" ;;
    *) hd_die "--base-url must start with https:// or http://" ;;
  esac
  host=${HD_BASE#*://}; host=${host%%/*}
  code=$(curl -s -o /dev/null -m 10 -w '%{http_code}' "http://$host/health/liveliness")
  if [ "$code" = 200 ]; then hd_ok "$host answers"; else hd_fail "$host: http://$host/health/liveliness gave $code"; return 1; fi
}

# The web CA: downloaded, checked against the pinned fingerprint, kept for Node (NODE_EXTRA_CA_CERTS) and Codex.
hd_step_ca() {
  local url tmp fp have=0
  hd_say "Homelab web CA"
  if [ -f "$HD_CA" ] && [ "$(hd_ca_fp "$HD_CA")" = "$HD_CA_SHA256" ]; then have=1; hd_ok "$HD_CA (fingerprint checked)"; fi
  if [ "$have" = 0 ]; then
    if [ "$HD_MODE" = check ]; then hd_warn "$HD_CA missing or wrong"; else
      tmp=$(mktemp) || return 1
      for url in $HD_CA_URLS; do
        curl -fsS -m 20 -o "$tmp" "$url" 2>/dev/null || continue
        fp=$(hd_ca_fp "$tmp")
        if [ "$fp" = "$HD_CA_SHA256" ]; then hd_write "$HD_CA" 644 <"$tmp"; have=1; hd_fix "downloaded from $url, fingerprint matches"; break; fi
        hd_warn "$url: fingerprint $fp is not the pinned one; ignored"
      done
      rm -f "$tmp"
      [ "$have" = 1 ] || { hd_fail "could not get the web CA"; return 1; }
    fi
  fi
  if [ "$have" = 1 ] && [ "$HD_MODE" != check ]; then
    { cat /etc/ssl/certs/ca-certificates.crt 2>/dev/null || cat /etc/pki/tls/certs/ca-bundle.crt 2>/dev/null; cat "$HD_CA"; } \
      | hd_write "$HD_CA_BUNDLE" 644
  fi
}

hd_ca_fp() { openssl x509 -in "$1" -noout -fingerprint -sha256 2>/dev/null | sed 's/.*=//; s/://g' | tr 'a-f' 'A-F'; }

# One key per account, in 0600 files.
hd_step_keys() {
  local acct key alias
  hd_say "API keys ($HD_KEYS)"
  for acct in $(hd_accounts); do
    key=$(hd_key_get "$acct")
    if [ -n "$key" ] && hd_key_valid "$key"; then
      alias=$(hd_key_alias "$key"); hd_ok "$acct: works${alias:+ (LiteLLM key alias $alias)}"; continue
    fi
    if [ -n "$key" ]; then hd_warn "$acct: the stored key is refused (HTTP $HD_HTTP)"; else hd_warn "$acct: no key stored"; fi
    [ "$HD_MODE" = check ] && continue
    key=""
    while [ -z "$key" ]; do
      if ! hd_have_tty; then hd_fail "$acct: no terminal to ask for a key"; break; fi
      hd_say "  Create a key with alias \"$acct\" at https://litellm-admin.nghodki.ai (Virtual Keys, + Create New Key)."
      if [ "$acct" != claude-code ] && [ -n "$(hd_key_get claude-code)" ]; then
        printf '  Paste the %s key (hidden), or press Enter to reuse the claude-code key: ' "$acct" >/dev/tty
      else
        printf '  Paste the %s key (hidden), or press Enter to skip: ' "$acct" >/dev/tty
      fi
      IFS= read -r -s key </dev/tty; printf '\n' >/dev/tty
      if [ -z "$key" ]; then
        [ "$acct" != claude-code ] && key=$(hd_key_get claude-code)
        [ -n "$key" ] || break
      fi
      if ! hd_key_valid "$key"; then hd_say "  LiteLLM refused it (HTTP $HD_HTTP); try again"; key=""; fi
    done
    [ -n "$key" ] || { hd_fail "$acct: no key; this tool is not configured"; continue; }
    if hd_key_put "$acct" "$key"; then hd_fix "$acct: stored (0600)"; HD_PROBLEMS=$((HD_PROBLEMS - 1)); else hd_fail "could not write the key file"; fi
  done
}

hd_step_helper() {
  hd_say "Key helper $HD_HELPER"
  if [ "$HD_MODE" = check ]; then
    if [ -x "$HD_HELPER" ] && hd_helper_render | cmp -s - "$HD_HELPER"; then hd_ok "installed"; else hd_warn "missing or changed"; fi
    return
  fi
  hd_helper_render | hd_write "$HD_HELPER" 755; case $? in 0) hd_fix "installed" ;; 1) hd_ok "installed" ;; *) hd_fail "could not write it" ;; esac
}

# The models, from LiteLLM when it answers, else the last list we saw.
hd_step_models() {
  local key list
  hd_say "Models"
  key=$(hd_any_key) || key=""
  if [ -n "$key" ] && list=$(hd_fetch_models "$key") && [ -n "$list" ]; then
    HD_MODELS=$list
    HD_WINDOWS=$(hd_fetch_windows "$key" "$list") || HD_WINDOWS=""
    printf '%s\n' "$list" | hd_write "$HD_MODELS_CACHE" 644
    hd_ok "$(printf '%s' "$list" | tr '\n' ' ')"
  elif [ -f "$HD_MODELS_CACHE" ]; then
    HD_MODELS=$(cat "$HD_MODELS_CACHE"); hd_warn "LiteLLM didn't list models; using the last list"
  else
    HD_MODELS=$HD_DEFAULT_MODEL; hd_warn "LiteLLM didn't list models; assuming $HD_DEFAULT_MODEL"
  fi
  key=""
  hd_in_list "$HD_DEFAULT_MODEL" "$HD_MODELS" || hd_warn "the default model $HD_DEFAULT_MODEL is not in the list"
}

hd_step_env() {
  local opus sonnet haiku
  opus=$(hd_pick_model "$(hd_env_value "$HD_ENV" ANTHROPIC_DEFAULT_OPUS_MODEL)" "$HD_DEFAULT_MODEL" "$HD_MODELS")
  sonnet=$(hd_pick_model "$(hd_env_value "$HD_ENV" ANTHROPIC_DEFAULT_SONNET_MODEL)" "$HD_DEFAULT_MODEL" "$HD_MODELS")
  haiku=$(hd_pick_model "$(hd_env_value "$HD_ENV" ANTHROPIC_DEFAULT_HAIKU_MODEL)" "$HD_DEFAULT_MODEL" "$HD_MODELS")
  hd_env_render "$HD_BASE" "$HD_CA" "$HD_CA_BUNDLE" "$opus" "$sonnet" "$haiku" | hd_write "$HD_ENV" 644
}

hd_step_shell() {
  hd_say "Shell ($HD_ZSHRC)"
  if [ "$HD_MODE" = check ]; then
    if [ -f "$HD_ZSHRC" ] && grep -qF "$HD_MARK_BEGIN" "$HD_ZSHRC"; then hd_ok "homelab block present"; else hd_warn "no homelab block"; fi
    return
  fi
  hd_step_env
  hd_zshrc_apply "$HD_ZSHRC" "$HD_ENV" | hd_write "$HD_ZSHRC"
  case $? in
    0) hd_fix "block written" ;; 1) hd_ok "block present" ;; *) hd_fail "could not write $HD_ZSHRC" ;;
  esac
}

hd_step_claude() {
  local cur owner new
  hd_say "Claude Code ($HD_CLAUDE_SETTINGS)"
  cur='{}'
  if [ -f "$HD_CLAUDE_SETTINGS" ]; then
    cur=$(cat "$HD_CLAUDE_SETTINGS")
    jq -e . >/dev/null 2>&1 <<<"$cur" || { hd_fail "not valid JSON; fix it by hand (left as it is)"; return; }
  fi
  owner=$(hd_claude_picker_owner "$cur")
  if [ "$owner" = foreign ] && [ "$HD_MODE" != repair ]; then
    hd_say "  settings.json already has its own /model picker."
    hd_confirm "  Replace it (a backup is kept)?" || { hd_warn "left as it is"; return; }
  fi
  new=$(hd_claude_settings_apply "$cur" "$HD_HELPER claude-code" "$HD_MODELS" "$HD_DEFAULT_MODEL" \
        "${HD_WINDOWS:-}" "$(hd_state_get claude_windows)") \
    || { hd_fail "jq failed"; return; }
  jq . <<<"$new" | hd_write "$HD_CLAUDE_SETTINGS"
  case $? in 0) hd_fix "apiKeyHelper, /model picker and context windows written (other keys untouched)" ;; 1) hd_ok "up to date" ;; *) hd_fail "could not write" ;; esac
  hd_state_set claude managed
  hd_state_set claude_windows "$(hd_claude_windows_owned "$new" "${HD_WINDOWS:-}" "$(hd_state_get claude_windows)")"
}

hd_step_cursor() {
  local cur new
  hd_say "Cursor ($HD_CURSOR_SETTINGS)"
  if [ ! -f "$HD_CURSOR_SETTINGS" ]; then hd_ok "no settings.json yet (nothing to change)"; return; fi
  cur=$(cat "$HD_CURSOR_SETTINGS")
  if ! jq -e . >/dev/null 2>&1 <<<"$cur"; then
    hd_warn "settings.json has comments or isn't plain JSON: set the Claude Code extension by hand"; return
  fi
  new=$(hd_cursor_env_apply "$cur" "$HD_BASE" "$HD_CA" "$HD_MODELS" "$HD_DEFAULT_MODEL") || { hd_fail "jq failed"; return; }
  jq . <<<"$new" | hd_write "$HD_CURSOR_SETTINGS"
  case $? in 0) hd_fix "Claude Code extension pointed at the gateway" ;; 1) hd_ok "up to date" ;; *) hd_fail "could not write" ;; esac
  hd_state_set cursor managed
}

hd_step_codex() {
  local new managed
  hd_say "Codex ($HD_CODEX_CONFIG)"
  managed=$(hd_codex_managed_model "$HD_CODEX_CONFIG")
  if [ "$HD_MODE" = check ]; then
    if [ -n "$managed" ]; then
      if hd_in_list "$managed" "$HD_MODELS"; then hd_ok "provider homelab, model $managed"; else hd_warn "model $managed is no longer served"; fi
    else hd_warn "no homelab provider"; fi
    return
  fi
  if hd_codex_foreign_provider "$HD_CODEX_CONFIG"; then
    hd_fail "config.toml already has its own [model_providers.homelab]; rename it, then run again"; return
  fi
  mkdir -p "$(dirname "$HD_CODEX_CONFIG")"
  [ -f "$HD_CODEX_CONFIG" ] || : >"$HD_CODEX_CONFIG"
  new=$(hd_codex_config_apply "$HD_CODEX_CONFIG" "$HD_BASE" "$(hd_pick_model "$managed" "$HD_DEFAULT_MODEL" "$HD_MODELS")" "$HD_HELPER")
  printf '%s\n' "$new" | hd_write "$HD_CODEX_CONFIG"
  case $? in 0) hd_fix "provider homelab is the default" ;; 1) hd_ok "up to date" ;; *) hd_fail "could not write" ;; esac
  hd_state_set codex managed
}

# ---------------------------------------------------------------------------------------------------------------------
# The sync timer
# ---------------------------------------------------------------------------------------------------------------------
hd_agent_render() {
  local script=$1
  if [ "$(hd_os)" = linux ]; then
    cat <<UNIT
[Unit]
Description=homelab model list sync (Claude Code / Codex / Cursor)

[Service]
Type=oneshot
ExecStart=/bin/bash $script --sync

[Install]
WantedBy=default.target
UNIT
  fi
}

hd_timer_render() {
  cat <<TIMER
[Unit]
Description=run the homelab model list sync every 5 minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
AccuracySec=30s

[Install]
WantedBy=timers.target
TIMER
}

hd_step_agent() {
  local self dest
  hd_say "Sync agent"
  dest="$HD_SHARE/install-desktop.sh"
  case "$(hd_os)" in
    linux)
      local unit="$HOME/.config/systemd/user/$HD_UNIT.service" timer="$HOME/.config/systemd/user/$HD_UNIT.timer"
      if [ "$HD_MODE" = check ]; then
        systemctl --user is-enabled "$HD_UNIT.timer" >/dev/null 2>&1 && hd_ok "timer enabled" || hd_warn "timer not enabled"
        return
      fi
      self=${HD_SELF:-}
      if [ -n "$self" ] && [ -f "$self" ]; then hd_write "$dest" 755 <"$self"; else hd_fail "can't copy this script for the agent (run it from a file, not a pipe)"; return; fi
      mkdir -p "$HOME/.config/systemd/user"
      hd_agent_render "$dest" | hd_write "$unit" 644
      hd_timer_render | hd_write "$timer" 644
      systemctl --user daemon-reload
      if systemctl --user enable --now "$HD_UNIT.timer" 2>/dev/null; then hd_ok "systemd user timer $HD_UNIT.timer enabled (every 5 min)"
      else hd_warn "written but the timer could not be enabled (systemd user session?)"; fi
      ;;
    windows)
      if [ "$HD_MODE" = check ]; then
        schtasks //Query //TN "$HD_UNIT" >/dev/null 2>&1 && hd_ok "scheduled task present" || hd_warn "scheduled task missing"
        return
      fi
      self=${HD_SELF:-}
      if [ -n "$self" ] && [ -f "$self" ]; then hd_write "$dest" 755 <"$self"; else hd_fail "can't copy this script for the agent"; return; fi
      # Git Bash's schtasks needs // for Windows switches; run every 5 minutes as the current user
      if schtasks //Create //TN "$HD_UNIT" //TR "bash.exe -lc '$dest --sync'" //SC MINUTE //MO 5 //F >/dev/null 2>&1; then
        hd_ok "scheduled task $HD_UNIT created (every 5 min)"
      else
        hd_warn "the scheduled task could not be created (run from Git Bash as the desktop user)"
      fi
      ;;
    *) hd_warn "unknown platform: no sync agent installed" ;;
  esac
}

# --sync: what the timer runs. Quiet, never asks, never touches a file that isn't ours or didn't change.
hd_sync() {
  local key list windows
  HD_LOCK="$HD_CONF/.sync.lock"
  mkdir -p "$HD_CONF"
  mkdir "$HD_LOCK" 2>/dev/null || { [ -n "$(find "$HD_LOCK" -maxdepth 0 -mmin +10 2>/dev/null)" ] && rmdir "$HD_LOCK" && mkdir "$HD_LOCK"; } \
    || { hd_log "another sync is running"; return 0; }
  trap 'rmdir "$HD_LOCK" 2>/dev/null' EXIT
  key=$(hd_any_key) || { hd_log "no key"; return 0; }
  list=$(hd_fetch_models "$key") || { hd_log "LiteLLM unreachable (HTTP ${HD_HTTP:-000}); nothing changed"; return 0; }
  windows=$(hd_fetch_windows "$key" "$list") || windows=""
  key=""
  [ -n "$list" ] || { hd_log "LiteLLM listed no chat models; nothing changed"; return 0; }
  HD_MODELS=$list
  printf '%s\n' "$list" | hd_write "$HD_MODELS_CACHE" 644 && hd_log "models now: $(printf '%s' "$list" | tr '\n' ' ')"
  [ -f "$HD_ENV" ] && { HD_BASE=$(hd_env_value "$HD_ENV" ANTHROPIC_BASE_URL); HD_BASE=${HD_BASE:-$HD_BASE_URL_DEFAULT}; hd_step_env; }
  if [ "$(hd_state_get claude)" = managed ] && [ -f "$HD_CLAUDE_SETTINGS" ]; then
    local cur; cur=$(cat "$HD_CLAUDE_SETTINGS")
    if jq -e . >/dev/null 2>&1 <<<"$cur" && [ "$(hd_claude_picker_owner "$cur")" != foreign ]; then
      local prev new; prev=$(hd_state_get claude_windows)
      if new=$(hd_claude_settings_apply "$cur" "$(jq -r '.apiKeyHelper // empty' <<<"$cur")" "$list" "$HD_DEFAULT_MODEL" \
                 "$windows" "$prev"); then
        jq . <<<"$new" | hd_write "$HD_CLAUDE_SETTINGS" && hd_log "Claude Code /model picker and context windows updated"
        hd_state_set claude_windows "$(hd_claude_windows_owned "$new" "$windows" "$prev")"
      fi
    fi
  fi
  if [ "$(hd_state_get cursor)" = managed ] && [ -f "$HD_CURSOR_SETTINGS" ]; then
    local cs; cs=$(cat "$HD_CURSOR_SETTINGS")
    jq -e . >/dev/null 2>&1 <<<"$cs" && { HD_BASE=${HD_BASE:-$HD_BASE_URL_DEFAULT}; hd_cursor_env_apply "$cs" "$HD_BASE" "$HD_CA" "$list" "$HD_DEFAULT_MODEL" | jq . \
      | hd_write "$HD_CURSOR_SETTINGS" >/dev/null && hd_log "Cursor's Claude Code extension: model names updated"; }
  fi
  if [ "$(hd_state_get codex)" = managed ]; then
    local m; m=$(hd_codex_managed_model "$HD_CODEX_CONFIG")
    if [ -n "$m" ] && ! hd_in_list "$m" "$list"; then
      hd_codex_config_apply "$HD_CODEX_CONFIG" "$(hd_codex_base)" "$(hd_pick_model "" "$HD_DEFAULT_MODEL" "$list")" "$HD_HELPER" \
        | hd_write "$HD_CODEX_CONFIG" >/dev/null && hd_log "Codex: $m is gone, default model reset"
    fi
  fi
  hd_prune_backups
  return 0
}

hd_codex_base() { sed -nE 's#^base_url = "(.*)/v1"$#\1#p' "$HD_CODEX_CONFIG" | tail -n 1; }

# Keep 30 days of backups, and always the oldest (the state before the first install)
hd_prune_backups() {
  local first
  [ -d "$HD_SHARE/backups" ] || return 0
  first=$(find "$HD_SHARE/backups" -mindepth 1 -maxdepth 1 -type d | sort | head -n 1)
  find "$HD_SHARE/backups" -mindepth 1 -maxdepth 1 -type d -mtime +30 | while IFS= read -r d; do
    [ "$d" = "$first" ] || rm -rf "$d"
  done
}

hd_uninstall() {
  hd_say "Removing the homelab model setup (backups of every file are kept in $HD_SHARE/backups)"
  case "$(hd_os)" in
    linux) systemctl --user disable --now "$HD_UNIT.timer" 2>/dev/null; rm -f "$HOME/.config/systemd/user/$HD_UNIT."{service,timer}; systemctl --user daemon-reload 2>/dev/null ;;
    windows) schtasks //Delete //TN "$HD_UNIT" //F >/dev/null 2>&1 ;;
  esac
  if [ -f "$HD_ZSHRC" ] && grep -qF "$HD_MARK_BEGIN" "$HD_ZSHRC"; then
    hd_zshrc_remove "$HD_ZSHRC" | hd_write "$HD_ZSHRC" && hd_fix "shell block removed"
  fi
  if [ -f "$HD_CLAUDE_SETTINGS" ] && jq -e . "$HD_CLAUDE_SETTINGS" >/dev/null 2>&1; then
    hd_claude_settings_remove "$(cat "$HD_CLAUDE_SETTINGS")" | jq . | hd_write "$HD_CLAUDE_SETTINGS" \
      && hd_fix "Claude Code: apiKeyHelper and /model picker removed"
  fi
  if [ -n "$(hd_codex_managed_model "$HD_CODEX_CONFIG")" ]; then
    printf '%s\n' "$(hd_codex_config_remove "$HD_CODEX_CONFIG")" | hd_write "$HD_CODEX_CONFIG" && hd_fix "Codex: provider removed"
  fi
  [ -f "$HD_HELPER" ] && hd_backup "$HD_HELPER" && rm -f "$HD_HELPER" && hd_fix "key helper removed"
  [ -d "$HD_KEYS" ] && hd_confirm "  Delete the keys under $HD_KEYS?" && rm -rf "$HD_KEYS"
  rm -f "$HD_ENV" "$HD_STATE" "$HD_MODELS_CACHE"
  hd_say "Done."
}

hd_usage() { sed -n '2,14p' "${HD_SELF:-$0}" 2>/dev/null | sed 's/^# \{0,1\}//'; }

hd_main() {
  HD_MODE=install; HD_TOOLS=""; HD_YES=0
  HD_BASE=$HD_BASE_URL_DEFAULT; HD_DEFAULT_MODEL=$HD_DEFAULT_MODEL_DEFAULT
  while [ $# -gt 0 ]; do
    case "$1" in
      --claude) HD_TOOLS="$HD_TOOLS claude" ;;
      --cursor) HD_TOOLS="$HD_TOOLS cursor" ;;
      --codex) HD_TOOLS="$HD_TOOLS codex" ;;
      --check) HD_MODE=check ;;
      --repair) HD_MODE=repair ;;
      --uninstall) HD_MODE=uninstall ;;
      --sync) HD_MODE=sync ;;
      --yes|-y) HD_YES=1 ;;
      --base-url) HD_BASE=${2:?--base-url needs a URL}; shift ;;
      --default-model) HD_DEFAULT_MODEL=${2:?--default-model needs a name}; shift ;;
      -h|--help) hd_usage; return 0 ;;
      *) hd_die "unknown option $1 (see --help)" ;;
    esac
    shift
  done
  HD_BASE=${HD_BASE%/}; HD_BASE=${HD_BASE%/v1}
  case "$(hd_os)" in other) hd_die "this script is for Linux or Windows (Git Bash); on macOS use install-mac.sh" ;; esac
  command -v jq >/dev/null 2>&1 || hd_die "jq not found (install it: apt install jq / brew install jq / choco install jq)"
  hd_init_paths
  umask 022
  if [ "$HD_MODE" = sync ]; then
    HD_DEFAULT_MODEL=$(hd_state_get default_model); HD_DEFAULT_MODEL=${HD_DEFAULT_MODEL:-$HD_DEFAULT_MODEL_DEFAULT}
    hd_sync; return 0
  fi
  [ "$HD_MODE" = uninstall ] && { hd_uninstall; return 0; }
  HD_TOOLS=${HD_TOOLS# }
  [ -n "$HD_TOOLS" ] || HD_TOOLS=$(hd_detect_tools)
  [ -n "$HD_TOOLS" ] || hd_die "none of Claude Code, Cursor or Codex found; pick with --claude/--cursor/--codex"
  hd_say "homelab models (install-desktop.sh v$HD_VERSION): $HD_MODE for: $HD_TOOLS"
  if [ "$HD_MODE" != check ]; then
    mkdir -p "$HD_CONF" "$HD_SHARE" "$HOME/.local/bin" "$HOME/.local/state"; chmod 700 "$HD_CONF" "$HD_SHARE"
    local f
    for f in "$HD_ZSHRC" "$HD_CLAUDE_SETTINGS" "$HD_CODEX_CONFIG" "$HD_CURSOR_SETTINGS"; do hd_backup "$f"; done
    [ -n "$HD_BACKUP_DIR" ] && hd_say "Backup of the current files: $HD_BACKUP_DIR"
    hd_state_set default_model "$HD_DEFAULT_MODEL"
  fi
  hd_step_reach || [ "$HD_MODE" = check ] || hd_die "fix the connection first (is the gateway up?)"
  hd_step_ca
  hd_step_keys
  hd_step_helper
  hd_step_models
  { hd_want claude || hd_want codex || hd_want cursor; } && hd_step_shell
  { hd_want claude || hd_want cursor; } && hd_step_claude
  hd_want cursor && hd_step_cursor
  hd_want codex && hd_step_codex
  hd_step_agent
  if [ "$HD_MODE" = check ]; then
    hd_say ""; [ "$HD_PROBLEMS" -eq 0 ] && hd_say "All good." || hd_say "$HD_PROBLEMS thing(s) to fix: run install-desktop.sh --repair"
    [ "$HD_PROBLEMS" -eq 0 ]; return
  fi
  hd_say ""
  hd_say "Done. Open a new terminal (or: . \"$HD_ENV\"), then run claude and /model."
}

# Sourced by the tests with HD_SOURCE_ONLY=1: functions only
if [ "${HD_SOURCE_ONLY:-0}" != 1 ]; then
  case "${BASH_SOURCE[0]:-}" in */*|*.sh) HD_SELF=$(cd "$(dirname "${BASH_SOURCE[0]}")" 2>/dev/null && pwd)/$(basename "${BASH_SOURCE[0]}") ;; *) HD_SELF="" ;; esac
  hd_main "$@"
fi