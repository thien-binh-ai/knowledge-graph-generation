#!/usr/bin/env bash
# Deploy the `latest` GHCR images to one server running Docker Compose.
#
# Usage: ./deploy.sh            (no arguments)
# Reads from the environment:
#   DEPLOY_HOST, DEPLOY_USER, DEPLOY_PATH   where to deploy (DEPLOY_PORT, default 22)
#   JUMP_HOST, JUMP_USER, JUMP_PORT         optional jump host / bastion in front of the target
#   JUMP_MODE                               nested (default): SSH to the jump host, then from there to the target,
#                                           with the jump host's own key, as you would by hand (2 SSH logins);
#                                           proxy: one tunnelled connection (ssh -J), the deploy key on both hosts
#   JUMP_FORWARD_AGENT                      true: nested mode lends the deploy key to the second hop (ssh -A)
#   GHCR_USER, GHCR_TOKEN                   registry login (token with read:packages)
#   ENV_FILE                                production env file (default .env.production)
#   HEALTH_TIMEOUT                          seconds to wait for healthy services (default 900;
#                                           the worker downloads its models on first start)
# Contains no secret and asks for no password: SSH uses your agent/key, the token goes over stdin.
set -euo pipefail

cd "$(dirname "$0")"
ENV_FILE="${ENV_FILE:-.env.production}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-900}"
# Values in the env file that must not be empty
REQUIRED_ENV_KEYS=(POSTGRES_PASSWORD SILO_USER SILO_PASSWORD ANTHROPIC_API_KEY)

fail() { echo "deploy: $*" >&2; exit 1; }

# --- 1. checks --------------------------------------------------------------------------------------------
missing=()
for v in DEPLOY_HOST DEPLOY_USER DEPLOY_PATH GHCR_USER GHCR_TOKEN; do
  [ -n "${!v:-}" ] || missing+=("$v")
done
[ ${#missing[@]} -eq 0 ] || fail "missing environment variables: ${missing[*]}"
[ -f "$ENV_FILE" ] || fail "env file not found: $ENV_FILE"
[ -f docker-compose.yml ] || fail "docker-compose.yml not found"

empty=()
for k in "${REQUIRED_ENV_KEYS[@]}"; do
  val="$(grep -E "^${k}=" "$ENV_FILE" | tail -n1 | cut -d= -f2- || true)"
  [ -n "$val" ] || empty+=("$k")
done
unset val
[ ${#empty[@]} -eq 0 ] || fail "empty required values in $ENV_FILE: ${empty[*]}"

TARGET="${DEPLOY_USER}@${DEPLOY_HOST}"
OPTS=(-o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=3)
# Quotes a string for the shell on the far side (POSIX sh, not only bash)
shq() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

if [ -z "${JUMP_HOST:-}" ]; then
  on_server() { ssh "${OPTS[@]}" -p "${DEPLOY_PORT:-22}" "$TARGET" "$1"; }
else
  [ -n "${JUMP_USER:-}" ] || fail "JUMP_HOST is set but JUMP_USER is not"
  JUMP="${JUMP_USER}@${JUMP_HOST}"
  case "${JUMP_MODE:-nested}" in
    nested)
      # 2 SSH logins, as by hand: runner -> jump host, then jump host -> target. The second login uses the jump
      # host's own key and known_hosts; the runner only needs the jump host's host key and its key on the jump host.
      FWD=(); [ "${JUMP_FORWARD_AGENT:-false}" = true ] && FWD=(-A)
      INNER="ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -p ${DEPLOY_PORT:-22} $(shq "$TARGET")"
      on_server() { ssh "${OPTS[@]}" ${FWD[@]+"${FWD[@]}"} -p "${JUMP_PORT:-22}" "$JUMP" "$INNER $(shq "$1")"; }
      echo "==> SSH: runner -> $JUMP:${JUMP_PORT:-22} -> $TARGET:${DEPLOY_PORT:-22} (2 logins)" ;;
    proxy)
      # one connection tunnelled through the jump host: the deploy key and both host keys are checked on the runner
      on_server() { ssh "${OPTS[@]}" -J "$JUMP:${JUMP_PORT:-22}" -p "${DEPLOY_PORT:-22}" "$TARGET" "$1"; }
      echo "==> SSH: runner -> $TARGET:${DEPLOY_PORT:-22} through $JUMP:${JUMP_PORT:-22} (ssh -J)" ;;
    *) fail "JUMP_MODE must be nested or proxy, not ${JUMP_MODE}" ;;
  esac
fi
RPATH="$(printf '%q' "$DEPLOY_PATH")"
if [ -n "${JUMP_HOST:-}" ]; then
  ssh "${OPTS[@]}" -p "${JUMP_PORT:-22}" "$JUMP" true || fail "cannot reach the jump host $JUMP:${JUMP_PORT:-22} over SSH"
fi
on_server true || fail "cannot reach $TARGET over SSH${JUMP_HOST:+ from the jump host}"
on_server "docker compose version >/dev/null" || fail "docker compose is not available on $DEPLOY_HOST"

COMMIT="${GITHUB_SHA:-$(git rev-parse HEAD 2>/dev/null || echo unknown)}"
echo "==> Deploying $COMMIT to $TARGET:$DEPLOY_PATH"

# --- 2. upload compose file and env file --------------------------------------------------------------------
on_server "mkdir -p $RPATH"
on_server "cat > $RPATH/docker-compose.yml" < docker-compose.yml
on_server "umask 077 && cat > $RPATH/.env.tmp && mv $RPATH/.env.tmp $RPATH/.env && chmod 600 $RPATH/.env" < "$ENV_FILE"

remote() { on_server "cd $RPATH && $*"; }

# --- 8. always log out of the registry on the server, also on failure ----------------------------------------
cleanup() { remote "docker logout ghcr.io >/dev/null 2>&1 || true" || true; }
trap cleanup EXIT

show_failure() {
  echo "deploy: FAILED ($1)" >&2
  remote "docker compose ps -a" >&2 || true
  # every service that is neither healthy nor a one-shot that exited 0
  for svc in $(remote "docker compose ps -a --format '{{.Service}} {{.State}} {{.ExitCode}} {{.Health}}'" 2>/dev/null \
                | awk '!($4=="healthy" || ($2=="exited" && $3=="0")) {print $1}' | sort -u); do
    echo "---- last log lines: $svc" >&2
    remote "docker compose logs --no-color --tail 60 $svc" >&2 || true
  done
  exit 1
}

# --- 3. registry login (token over stdin) ---------------------------------------------------------------------
printf '%s' "$GHCR_TOKEN" | on_server "docker login ghcr.io -u $(printf '%q' "$GHCR_USER") --password-stdin" >/dev/null \
  || fail "docker login to ghcr.io failed on the server"

# --- 4. pull the new images (without this the server keeps its old local `latest`) ----------------------------
remote "docker compose pull --quiet" || show_failure "pull"

# --- 5. migrations, before anything restarts; on failure the old containers keep running ----------------------
echo "==> Running database migrations"
remote "docker compose up -d --wait db" || show_failure "database did not become healthy"
remote "docker compose run --rm migrate" || show_failure "migration failed; nothing was restarted"

# --- 6. start the new version -------------------------------------------------------------------------------
echo "==> Starting services"
remote "docker compose up -d --remove-orphans" || show_failure "compose up"

# --- 7. wait until every running service is healthy -----------------------------------------------------------
echo "==> Waiting for services to be healthy (timeout ${HEALTH_TIMEOUT}s)"
deadline=$(( $(date +%s) + HEALTH_TIMEOUT ))
while :; do
  states="$(remote "docker compose ps --format '{{.Service}} {{.Health}}'")"
  not_ready="$(echo "$states" | awk '$2!="healthy" {print $1}')"
  [ -z "$not_ready" ] && break
  [ "$(date +%s)" -lt "$deadline" ] || show_failure "not healthy after ${HEALTH_TIMEOUT}s: $(echo $not_ready)"
  sleep 5
done

# --- 9. drop the images the overwritten `latest` tag left behind ---------------------------------------------
remote "docker image prune -f >/dev/null" || true

# --- 10. report ------------------------------------------------------------------------------------------------
echo "==> Deployed $COMMIT"
remote "docker compose ps"
