#!/usr/bin/env bash
# Splits the ENV_PRODUCTION secret into what the deploy job needs, so every deploy setting fits in one secret.
#
# Usage: scripts/split_env_production.sh <env file> <output dir>
#
# The env file holds everything, as KEY=value lines, plus two multi-line blocks:
#   DEPLOY_SSH_KEY: the private key, from its -----BEGIN line to its -----END line (optional: the workflow
#                   can take the key from a separate DEPLOY_SSH_KEY secret instead)
#   DEPLOY_KNOWN_HOSTS: the host key lines, between KNOWN_HOSTS_BEGIN and KNOWN_HOSTS_END
# Writes to <output dir>:
#   ssh_key       the private key (empty when ENV_PRODUCTION has no key block)
#   known_hosts   the host keys
#   deploy.env    the connection settings (DEPLOY_HOST/USER/PORT/PATH, JUMP_*; TARGET_* also accepted)
#   app.env       every other line: the .env the app reads on the server
# Only app.env is sent to the server: the key and the connection settings never leave the runner.
set -euo pipefail

src="${1:?usage: $0 <env file> <output dir>}"
out="${2:?usage: $0 <env file> <output dir>}"
umask 077
mkdir -p "$out"
: > "$out/ssh_key"; : > "$out/known_hosts"; : > "$out/deploy.env"; : > "$out/app.env"

DEPLOY_KEYS="DEPLOY_HOST DEPLOY_USER DEPLOY_PORT DEPLOY_PATH TARGET_HOST TARGET_USER TARGET_PORT JUMP_HOST JUMP_USER JUMP_PORT JUMP_MODE JUMP_FORWARD_AGENT"
mode=app
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"  # a secret pasted from Windows keeps its CR
  case "$mode" in
    key)
      printf '%s\n' "$line" >> "$out/ssh_key"
      [[ "$line" == -----END* ]] && mode=app
      continue ;;
    hosts)
      if [ "$line" = "KNOWN_HOSTS_END" ]; then mode=app; else [ -n "$line" ] && printf '%s\n' "$line" >> "$out/known_hosts"; fi
      continue ;;
  esac
  case "$line" in
    "DEPLOY_SSH_KEY="*)
      rest="${line#DEPLOY_SSH_KEY=}"
      if [ -n "$rest" ]; then printf '%s\n' "$rest" >> "$out/ssh_key"; [[ "$rest" == -----END* ]] || mode=key; else mode=key; fi ;;
    -----BEGIN*PRIVATE\ KEY-----)  # the key pasted without its DEPLOY_SSH_KEY= label
      printf '%s\n' "$line" >> "$out/ssh_key"; mode=key ;;
    "KNOWN_HOSTS_BEGIN"|"DEPLOY_KNOWN_HOSTS="|"DEPLOY_KNOWN_HOSTS=KNOWN_HOSTS_BEGIN")
      mode=hosts ;;
    *)
      key="${line%%=*}"
      if [[ "$line" == *=* ]] && [[ " $DEPLOY_KEYS " == *" $key "* ]]; then
        printf '%s\n' "$line" >> "$out/deploy.env"
      else
        printf '%s\n' "$line" >> "$out/app.env"
      fi ;;
  esac
done < "$src"

[ "$mode" = app ] || { echo "split_env_production: an unterminated block ($mode): close it with -----END...----- or KNOWN_HOSTS_END" >&2; exit 1; }
[ -s "$out/known_hosts" ] || { echo "split_env_production: no host keys between KNOWN_HOSTS_BEGIN and KNOWN_HOSTS_END" >&2; exit 1; }
grep -qE "^(DEPLOY|TARGET)_HOST=." "$out/deploy.env" || { echo "split_env_production: DEPLOY_HOST is not set" >&2; exit 1; }
grep -qE "^(DEPLOY|TARGET)_USER=." "$out/deploy.env" || { echo "split_env_production: DEPLOY_USER is not set" >&2; exit 1; }
echo "split_env_production: key $([ -s "$out/ssh_key" ] && echo "$(wc -l < "$out/ssh_key" | tr -d ' ') lines" || echo "not in ENV_PRODUCTION"), $(wc -l < "$out/known_hosts" | tr -d ' ') host keys, $(wc -l < "$out/deploy.env" | tr -d ' ') connection settings, $(grep -c "=" "$out/app.env" || true) app settings"
