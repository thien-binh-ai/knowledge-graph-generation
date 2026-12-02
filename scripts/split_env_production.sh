#!/usr/bin/env bash
# Splits the ENV_PRODUCTION secret into what the deploy job needs, so every deploy setting fits in one secret.
#
# Usage: scripts/split_env_production.sh <env file> <output dir>
#
# The env file holds KEY=value lines:
#   connection settings   JUMP_HOST, JUMP_USER, JUMP_PORT, JUMP_PASSWORD     login 1: GitHub -> jump host
#                         DEPLOY_HOST, DEPLOY_USER, DEPLOY_PORT, DEPLOY_PASSWORD, DEPLOY_PATH
#                                                                            login 2: jump host -> server
#                         (TARGET_HOST/USER/PORT/PASSWORD are accepted for DEPLOY_*)
#   everything else       the app's .env, written to the server
# and optionally the host keys, between KNOWN_HOSTS_BEGIN and KNOWN_HOSTS_END. Without them the jump host's key
# is trusted on first connection. No SSH key is needed: both logins use the passwords above.
# Writes to <output dir>:
#   deploy.env    the connection settings (passwords included), kept on the GitHub runner
#   known_hosts   the host keys (empty when none were given)
#   app.env       every other line: the .env the app reads on the server
set -euo pipefail

src="${1:?usage: $0 <env file> <output dir>}"
out="${2:?usage: $0 <env file> <output dir>}"
umask 077
mkdir -p "$out"
: > "$out/known_hosts"; : > "$out/deploy.env"; : > "$out/app.env"

DEPLOY_KEYS=" JUMP_HOST JUMP_USER JUMP_PORT JUMP_PASSWORD DEPLOY_HOST DEPLOY_USER DEPLOY_PORT DEPLOY_PASSWORD DEPLOY_PATH TARGET_HOST TARGET_USER TARGET_PORT TARGET_PASSWORD "
mode=app
while IFS= read -r line || [ -n "$line" ]; do
  line="${line%$'\r'}"  # a secret pasted from Windows keeps its CR
  if [ "$mode" = hosts ]; then
    if [ "$line" = "KNOWN_HOSTS_END" ]; then mode=app; else [ -n "$line" ] && printf '%s\n' "$line" >> "$out/known_hosts"; fi
    continue
  fi
  if [ "$line" = "KNOWN_HOSTS_BEGIN" ]; then mode=hosts; continue; fi
  key="${line%%=*}"
  if [[ "$line" == *=* ]] && [[ "$DEPLOY_KEYS" == *" $key "* ]]; then
    printf '%s\n' "$line" >> "$out/deploy.env"
  else
    printf '%s\n' "$line" >> "$out/app.env"
  fi
done < "$src"

fail() { echo "split_env_production: $*" >&2; exit 1; }
set_in() { grep -qE "^($1)=." "$out/deploy.env"; }
[ "$mode" = app ] || fail "KNOWN_HOSTS_BEGIN has no matching KNOWN_HOSTS_END"
set_in "DEPLOY_HOST|TARGET_HOST" || fail "DEPLOY_HOST is not set"
set_in "DEPLOY_USER|TARGET_USER" || fail "DEPLOY_USER is not set"
if set_in JUMP_HOST; then
  set_in JUMP_USER || fail "JUMP_HOST is set but JUMP_USER is not"
  set_in JUMP_PASSWORD || fail "JUMP_PASSWORD is not set (login 1, GitHub -> jump host, uses it)"
fi
echo "split_env_production: $(grep -c . "$out/deploy.env" || true) connection settings," \
     "$(grep -c . "$out/known_hosts" || true) host keys, $(grep -c "=" "$out/app.env" || true) app settings"
