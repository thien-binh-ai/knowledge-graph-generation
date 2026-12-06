#!/usr/bin/env bash
# Deploy GHCR images to a Docker Compose server through an optional jump host.
#
# ANTHROPIC_API_KEY is supplied directly by GitHub Actions Secrets.
# It is NOT written to the server's .env file.
# It is passed to Docker Compose through SSH stdin when Compose commands run.
#
# Other application secrets remain in ENV_FILE and are uploaded to the server.
#
# On the server, in DEPLOY_PATH: write docker-compose.yml and .env, docker login ghcr.io, docker compose pull,
# back up the database and run the migrations when the new image has some, docker compose up -d, wait until
# every service is healthy.
#
# Usage: ./deploy.sh
# Reads from the environment:
#   JUMP_HOST, JUMP_USER, JUMP_PASSWORD, JUMP_PORT (22)        login 1 (leave JUMP_HOST empty for none)
#   DEPLOY_HOST, DEPLOY_USER, DEPLOY_PASSWORD, DEPLOY_PORT (22) login 2
#   DEPLOY_PATH                                                folder on the server (relative = under ~)
#   GHCR_USER, GHCR_TOKEN                                      registry login (token with read:packages)
#   ENV_FILE                                                   the app's .env for the server (default .env.production)
#   KNOWN_HOSTS                                                pinned host keys (hosts not listed: trust on first use)
#   MIGRATION_BACKUPS                                          database backups kept on the server (default 5)
#   HEALTH_TIMEOUT                                             seconds to wait for healthy services (default 900;
#                                                              the worker downloads its models on first start)
# Needs sshpass. Passwords are handed to sshpass through files (mode 600), never on a command line.

set -euo pipefail

cd "$(dirname "$0")"

ENV_FILE="${ENV_FILE:-.env.production}"
HEALTH_TIMEOUT="${HEALTH_TIMEOUT:-900}"
JUMP_PORT="${JUMP_PORT:-22}"
DEPLOY_PORT="${DEPLOY_PORT:-22}"

# These values must exist in the uploaded .env file.
REQUIRED_ENV_KEYS=(POSTGRES_PASSWORD SILO_USER SILO_PASSWORD)

fail() {
  echo "deploy: $*" >&2
  exit 1
}

# --- 1. Checks ----------------------------------------------------------------

required=(
  DEPLOY_HOST
  DEPLOY_USER
  DEPLOY_PASSWORD
  DEPLOY_PATH
  GHCR_USER
  GHCR_TOKEN
  ANTHROPIC_API_KEY
)

[ -n "${JUMP_HOST:-}" ] && required+=(JUMP_USER JUMP_PASSWORD)

missing=()
for v in "${required[@]}"; do
  [ -n "${!v:-}" ] || missing+=("$v")
done

[ ${#missing[@]} -eq 0 ] || fail "missing settings: ${missing[*]}"

command -v sshpass >/dev/null ||
  fail "sshpass is not installed"

[ -f "$ENV_FILE" ] ||
  fail "env file not found: $ENV_FILE"

[ -f docker-compose.yml ] ||
  fail "docker-compose.yml not found"

empty=()
for k in "${REQUIRED_ENV_KEYS[@]}"; do
  val="$(
    grep -E "^${k}=" "$ENV_FILE" |
      tail -n1 |
      cut -d= -f2- || true
  )"

  [ -n "$val" ] || empty+=("$k")
done

unset val

[ ${#empty[@]} -eq 0 ] ||
  fail "empty required values in $ENV_FILE: ${empty[*]}"

# --- 2. SSH setup ------------------------------------------------------------

WORK="$(mktemp -d)"
umask 077

printf '%s' "$DEPLOY_PASSWORD" > "$WORK/deploy.pass"

if [ -n "${JUMP_HOST:-}" ]; then
  printf '%s' "$JUMP_PASSWORD" > "$WORK/jump.pass"
fi

: > "$WORK/known_hosts"

if [ -n "${KNOWN_HOSTS:-}" ] && [ -s "$KNOWN_HOSTS" ]; then
  cp "$KNOWN_HOSTS" "$WORK/known_hosts"
fi

HOSTKEY=(
  -o "UserKnownHostsFile=$WORK/known_hosts"
  -o StrictHostKeyChecking=accept-new
)

AUTH=(
  -o PreferredAuthentications=password,keyboard-interactive
  -o PubkeyAuthentication=no
  -o NumberOfPasswordPrompts=1
  -o ConnectTimeout=20
  -o ServerAliveInterval=30
  -o ServerAliveCountMax=3
)

MUX=(
  -o ControlMaster=auto
  -o "ControlPath=$WORK/cm-%C"
  -o ControlPersist=15m
)

TARGET="${DEPLOY_USER}@${DEPLOY_HOST}"

TUNNEL=()

if [ -n "${JUMP_HOST:-}" ]; then
  JUMP="${JUMP_USER}@${JUMP_HOST}"

  q() {
    printf '%q ' "$@"
  }

  PROXY="$(
    q sshpass -f "$WORK/jump.pass" \
      ssh "${HOSTKEY[@]}" "${AUTH[@]}" \
      -p "$JUMP_PORT" -W
  ) %h:%p $(q "$JUMP")"

  TUNNEL=(-o "ProxyCommand=$PROXY")

  echo "==> SSH: runner -> jump host -> deploy server"
else
  echo "==> SSH: runner -> deploy server"
fi

on_server() {
  sshpass -f "$WORK/deploy.pass" \
    ssh "${HOSTKEY[@]}" "${AUTH[@]}" "${MUX[@]}" \
    ${TUNNEL[@]+"${TUNNEL[@]}"} \
    -p "$DEPLOY_PORT" "$TARGET" "$1"
}

RPATH="$(printf '%q' "$DEPLOY_PATH")"

remote() {
  on_server "cd $RPATH && $*"
}

# Run a remote Docker Compose command with ANTHROPIC_API_KEY.
#
# The key is sent through SSH stdin, read by the remote shell,
# exported for the Compose process, and never written to .env.
remote_compose() {
  local command="$1"

  printf '%s\n' "$ANTHROPIC_API_KEY" |
    on_server "
      IFS= read -r ANTHROPIC_API_KEY
      export ANTHROPIC_API_KEY
      cd $RPATH
      $command
    "
}

# --- Cleanup ------------------------------------------------------------------

LOGGED_IN=false

cleanup() {
  if [ "$LOGGED_IN" = true ]; then
    remote "docker logout ghcr.io >/dev/null 2>&1 || true" \
      >/dev/null 2>&1 || true
  fi

  ssh -o "ControlPath=$WORK/cm-%C" \
    -O exit \
    -p "$DEPLOY_PORT" \
    "$TARGET" >/dev/null 2>&1 || true

  rm -rf "$WORK"
}

trap cleanup EXIT

# --- 3. Connect ---------------------------------------------------------------

if [ -n "${JUMP_HOST:-}" ]; then
  sshpass -f "$WORK/jump.pass" \
    ssh "${HOSTKEY[@]}" "${AUTH[@]}" \
    -p "$JUMP_PORT" "$JUMP" true ||
      fail "login 1 failed: jump host unreachable or password incorrect"

  echo "login 1 (jump host): ok"
fi

on_server true ||
  fail "login 2 failed: deploy server unreachable or password incorrect"

echo "login 2 (server): ok"

on_server "docker compose version >/dev/null" ||
  fail "docker compose is not available on $DEPLOY_HOST"

COMMIT="${GITHUB_SHA:-$(git rev-parse HEAD 2>/dev/null || echo unknown)}"

echo "==> Deploying $COMMIT to $TARGET:$DEPLOY_PATH"

# --- 4. Upload Compose and non-Anthropic environment --------------------------

on_server "mkdir -p $RPATH"

on_server "cat > $RPATH/docker-compose.yml" < docker-compose.yml

# Remove ANTHROPIC_API_KEY defensively from the source env file.
# The key is provided directly from GitHub Actions instead.
grep -v '^ANTHROPIC_API_KEY=' "$ENV_FILE" |
  on_server "
    umask 077
    cat > $RPATH/.env.tmp
    mv $RPATH/.env.tmp $RPATH/.env
    chmod 600 $RPATH/.env
  "

# --- Failure diagnostics -------------------------------------------------------

show_failure() {
  echo "deploy: FAILED ($1)" >&2

  remote_compose "docker compose ps -a" >&2 || true

  for svc in $(
    remote_compose \
      "docker compose ps -a --format '{{.Service}} {{.State}} {{.ExitCode}} {{.Health}}'" \
      2>/dev/null |
      awk '!($4=="healthy" || ($2=="exited" && $3=="0")) {print $1}' |
      sort -u
  ); do
    echo "---- last log lines: $svc" >&2

    remote_compose \
      "docker compose logs --no-color --tail 60 $svc" >&2 || true
  done

  exit 1
}

# --- 5. GHCR login -----------------------------------------------------------

LOGGED_IN=true

printf '%s' "$GHCR_TOKEN" |
  on_server \
    "docker login ghcr.io -u $(printf '%q' "$GHCR_USER") --password-stdin" \
    >/dev/null ||
      fail "docker login to ghcr.io failed"

# --- 6. Pull images -----------------------------------------------------------

echo "==> Pulling images"

remote_compose "docker compose pull --quiet" ||
  show_failure "pull"

# --- 7. Database and migrations, before anything restarts; on failure the old containers keep running ------
# The new api image carries the Alembic scripts. When the database is behind them, it is backed up first
# (pg_dump into DEPLOY_PATH/backups, the last MIGRATION_BACKUPS kept), then upgraded to head.
echo "==> Database migrations"
# The database service was renamed from db (container certabot2.0-db) to postgres-certabot2.0. The old container
# holds the pgdata volume and port 5433, so it is stopped cleanly (shutdown checkpoint) before the new one
# starts on the same volume. The alias `db` keeps the old api and worker connected until step 8 replaces them.
remote "if docker container inspect certabot2.0-db >/dev/null 2>&1; then docker stop -t 60 certabot2.0-db >/dev/null && docker rm certabot2.0-db >/dev/null && echo 'stopped the old certabot2.0-db container'; fi" \
  || show_failure "cannot stop the old certabot2.0-db container"
remote_compose "docker compose up -d --wait postgres-certabot2.0" || show_failure "database did not become healthy"
alembic_rev() {  # the revision ids printed by `alembic <cmd>`, e.g. "0010"; empty on a fresh database
  local out
  out="$(remote_compose "docker compose run --rm --no-deps -T migrate alembic $1 2>/dev/null")" || return 1
  printf '%s\n' "$out" | awk '/^[0-9A-Za-z_]+( \([a-z, ]+\))?$/ {print $1}' | sort | tr '\n' ' ' | sed 's/ $//'
}
current="$(alembic_rev current)" || show_failure "cannot read the database revision (alembic current)"
head="$(alembic_rev heads)" || show_failure "cannot read the migration head (alembic heads)"
[ -n "$head" ] || show_failure "no migration head found in the api image"
echo "database at: ${current:-none (empty database)}, image head: $head"
backup=""
if [ "$current" = "$head" ]; then
  echo "database is up to date: no migration to run"
else
  if [ -n "$current" ]; then
    backup="backups/kg-$(date -u +%Y%m%dT%H%M%SZ)-${current// /_}.dump"
    echo "backing up the database to $DEPLOY_PATH/$backup"
    remote_compose "mkdir -p backups && umask 077 && docker compose exec -T postgres-certabot2.0 pg_dump -U kg -d kg -Fc > $backup.tmp && mv $backup.tmp $backup" \
      || { remote "rm -f $backup.tmp" || true; show_failure "database backup failed; no migration was run"; }
    keep="${MIGRATION_BACKUPS:-5}"
    remote "ls -1t backups/kg-*.dump | tail -n +$(( keep + 1 )) | xargs -r rm -f" || true
  fi
  remote_compose "docker compose run --rm -T migrate" \
    || show_failure "migration failed; nothing was restarted${backup:+ (backup: $DEPLOY_PATH/$backup)}"
  after="$(alembic_rev current)" || true
  [ "$after" = "$head" ] || show_failure "database at ${after:-none} after the migration, expected $head"
  echo "database migrated: ${current:-none} -> $after"
fi

# --- 8. Start services --------------------------------------------------------

echo "==> Starting services"

remote_compose "docker compose up -d --remove-orphans" ||
  show_failure "compose up"

# --- 9. Health check ----------------------------------------------------------

echo "==> Waiting for services to be healthy (timeout ${HEALTH_TIMEOUT}s)"

deadline=$(( $(date +%s) + HEALTH_TIMEOUT ))

while :; do
  states="$(
    remote_compose "docker compose ps --format '{{.Service}} {{.Health}}'"
  )"

  not_ready="$(
    echo "$states" |
      awk '$2!="healthy" {print $1}'
  )"

  [ -z "$not_ready" ] && break

  [ "$(date +%s)" -lt "$deadline" ] ||
    show_failure "not healthy after ${HEALTH_TIMEOUT}s: $(echo "$not_ready")"

  sleep 5
done

# --- 10. Cleanup old images ---------------------------------------------------

remote "docker image prune -f >/dev/null" || true

# --- 11. Report ---------------------------------------------------------------

echo "==> Deployed $COMMIT"

remote_compose "docker compose ps"
