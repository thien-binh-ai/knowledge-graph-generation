#!/usr/bin/env bash
# ==============================================================================
# dev.sh - Development Runner for Text-to-Model
# ==============================================================================

set -eo pipefail

# Ensure standard tools (Homebrew, Docker, uv, pnpm) are on PATH
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"

# Project root
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

RUN_DIR="$ROOT_DIR/.run"
mkdir -p "$RUN_DIR"

API_PID_FILE="$RUN_DIR/api.pid"
WORKER_PID_FILE="$RUN_DIR/worker.pid"
FRONTEND_PID_FILE="$RUN_DIR/frontend.pid"

API_LOG="$ROOT_DIR/api.log"
WORKER_LOG="$ROOT_DIR/worker.log"
FRONTEND_LOG="$ROOT_DIR/frontend.log"

# Color helpers
GREEN="\033[0;32m"
RED="\033[0;31m"
YELLOW="\033[0;33m"
CYAN="\033[0;36m"
BOLD="\033[1m"
RESET="\033[0m"

# Load .env
if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck source=/dev/null
  source "$ROOT_DIR/.env"
  set +a
fi

# Ensure DATABASE_URL defaults to docker port 5433 if unset
export DATABASE_URL="${DATABASE_URL:-postgresql+psycopg://kg:kg@localhost:5433/kg}"

# ------------------------------------------------------------------------------
# Helpers
# ------------------------------------------------------------------------------

is_pid_running() {
  local pid="$1"
  [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null
}

OS="$(uname -s)"  # Darwin | Linux (also WSL2); native Windows is not supported, use WSL2

# PIDs listening on a TCP port: lsof (macOS, most Linux), else fuser or ss (minimal Linux / WSL)
port_pids() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1; then
    lsof -ti "tcp:$port" -sTCP:LISTEN 2>/dev/null || true
  elif command -v fuser >/dev/null 2>&1; then
    fuser "$port/tcp" 2>/dev/null | tr -s ' ' '\n' | grep -E '^[0-9]+$' || true
  elif command -v ss >/dev/null 2>&1; then
    ss -ltnpH "sport = :$port" 2>/dev/null | grep -oE 'pid=[0-9]+' | cut -d= -f2 | sort -u || true
  fi
}

is_port_in_use() {
  local port="$1"
  if command -v lsof >/dev/null 2>&1 || command -v fuser >/dev/null 2>&1; then
    [ -n "$(port_pids "$port")" ] && return 0
  fi
  # a port held by Docker or another user shows no PID here: try to connect instead
  (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null
}

kill_port() {
  local pids
  pids=$(port_pids "$1")
  [ -n "$pids" ] && kill -9 $pids 2>/dev/null || true
}

# pdftoppm (poppler) renders scanned PDF pages for OCR; without it every scanned upload fails
check_poppler() {
  if ! command -v pdftoppm >/dev/null 2>&1; then
    echo -e "${YELLOW}Warning: pdftoppm not found, scanned PDFs will fail OCR. Install poppler:${RESET}"
    case "$OS" in
      Darwin) echo "  brew install poppler" ;;
      *) echo "  sudo apt install poppler-utils   (Fedora: sudo dnf install poppler-utils)" ;;
    esac
  fi
}

wait_for_port() {
  local port="$1"
  local name="$2"
  local max_wait="${3:-20}"
  local count=0

  printf "Waiting for %s on port %s..." "$name" "$port"
  while ! is_port_in_use "$port"; do
    sleep 0.5
    count=$((count + 1))
    if [ "$count" -ge $((max_wait * 2)) ]; then
      printf " %bTIMEOUT%b\n" "$RED" "$RESET"
      return 1
    fi
  done
  printf " %bREADY%b\n" "$GREEN" "$RESET"
  return 0
}

# ------------------------------------------------------------------------------
# Services
# ------------------------------------------------------------------------------

start_db() {
  echo -e "${CYAN}==> Starting PostgreSQL (Docker)...${RESET}"
  if ! docker info >/dev/null 2>&1; then
    echo -e "${YELLOW}Docker daemon not responding. Attempting to start it...${RESET}"
    if [ "$OS" = "Darwin" ]; then
      open -a Docker >/dev/null 2>&1 || true
    elif command -v systemctl >/dev/null 2>&1; then
      sudo -n systemctl start docker >/dev/null 2>&1 || true  # WSL2: start Docker Desktop on Windows instead
    fi
    local retry=0
    while ! docker info >/dev/null 2>&1; do
      sleep 2
      retry=$((retry + 1))
      if [ "$retry" -ge 15 ]; then
        echo -e "${RED}Error: Docker daemon is not running. Start Docker Desktop (macOS, Windows/WSL2) or: sudo systemctl start docker${RESET}"
        return 1
      fi
    done
  fi

  docker compose up -d postgres-certabot2.0 silo silo-init
  wait_for_port 5433 "Postgres" 15
}

stop_db() {
  echo -e "${CYAN}==> Stopping PostgreSQL container...${RESET}"
  docker compose stop postgres-certabot2.0 silo 2>/dev/null || true
}

reset_db() {
  echo -e "${YELLOW}==> Resetting database (wiping volume and recreating)...${RESET}"
  docker compose down -v postgres-certabot2.0 2>/dev/null || true
  docker compose up -d postgres-certabot2.0
  wait_for_port 5433 "Postgres" 15
  run_migrations
}

run_migrations() {
  echo -e "${CYAN}==> Running Alembic migrations...${RESET}"
  uv run alembic upgrade head
}

start_api_fg() {
  echo -e "${CYAN}==> Starting API (FastAPI) in foreground on http://localhost:8000...${RESET}"
  exec uv run uvicorn --factory kg.api.app:create_app --host 0.0.0.0 --port 8000 --reload
}

start_worker_fg() {
  echo -e "${CYAN}==> Starting Worker in foreground...${RESET}"
  exec uv run python -m kg.worker
}

ensure_frontend_deps() {
  local fe_dir="$ROOT_DIR/src/frontend"
  if command -v pnpm >/dev/null 2>&1; then
    if [ ! -f "$fe_dir/node_modules/.modules.yaml" ] || [ "$fe_dir/pnpm-lock.yaml" -nt "$fe_dir/node_modules/.modules.yaml" ] || [ "$fe_dir/package.json" -nt "$fe_dir/node_modules/.modules.yaml" ]; then
      echo -e "${CYAN}==> Syncing frontend dependencies (pnpm)...${RESET}"
      (cd "$fe_dir" && CI=true pnpm install --prefer-offline)
    fi
  elif [ ! -d "$fe_dir/node_modules" ]; then
    echo -e "${CYAN}==> Installing frontend dependencies (npm)...${RESET}"
    (cd "$fe_dir" && npm install)
  fi
}

start_frontend_fg() {
  ensure_frontend_deps
  echo -e "${CYAN}==> Starting Frontend in foreground on http://localhost:5173...${RESET}"
  cd "$ROOT_DIR/src/frontend"
  if command -v pnpm >/dev/null 2>&1; then
    exec pnpm dev
  else
    exec npm run dev
  fi
}

start_all_bg() {
  echo -e "${BOLD}==> Starting all Text-to-Model services...${RESET}"

  check_poppler

  # 1. Start DB
  start_db
  run_migrations

  # 2. Start API in bg
  if is_port_in_use 8000; then
    echo -e "${YELLOW}API already running on port 8000.${RESET}"
  else
    echo -e "${CYAN}==> Starting API in background (log: api.log)...${RESET}"
    nohup uv run uvicorn --factory kg.api.app:create_app --host 0.0.0.0 --port 8000 --reload > "$API_LOG" 2>&1 &
    echo $! > "$API_PID_FILE"
    wait_for_port 8000 "FastAPI" 15
  fi

  # 3. Start Worker in bg
  local existing_worker
  existing_worker=$(pgrep -f "kg\.worker" || true)
  if [ -n "$existing_worker" ]; then
    echo -e "${YELLOW}Worker already running (PID: $existing_worker).${RESET}"
  else
    echo -e "${CYAN}==> Starting Worker in background (log: worker.log)...${RESET}"
    nohup uv run python -m kg.worker > "$WORKER_LOG" 2>&1 &
    echo $! > "$WORKER_PID_FILE"
    sleep 1
  fi

  # 4. Start Frontend in bg
  if is_port_in_use 5173; then
    echo -e "${YELLOW}Frontend already running on port 5173.${RESET}"
  else
    ensure_frontend_deps
    echo -e "${CYAN}==> Starting Frontend in background (log: frontend.log)...${RESET}"
    if command -v pnpm >/dev/null 2>&1; then
      (cd "$ROOT_DIR/src/frontend" && nohup pnpm dev </dev/null > "$FRONTEND_LOG" 2>&1 & echo $! > "$FRONTEND_PID_FILE")
    else
      (cd "$ROOT_DIR/src/frontend" && nohup npm run dev </dev/null > "$FRONTEND_LOG" 2>&1 & echo $! > "$FRONTEND_PID_FILE")
    fi
    wait_for_port 5173 "Vite Frontend" 15
  fi

  echo ""
  print_status
}

stop_all() {
  echo -e "${BOLD}==> Stopping services...${RESET}"

  # Stop Frontend
  if [ -f "$FRONTEND_PID_FILE" ]; then
    local f_pid
    f_pid=$(cat "$FRONTEND_PID_FILE")
    if is_pid_running "$f_pid"; then
      echo -e "Stopping Frontend (PID: $f_pid)..."
      kill "$f_pid" 2>/dev/null || true
    fi
    rm -f "$FRONTEND_PID_FILE"
  fi
  # Catch any lingering process on 5173
  kill_port 5173

  # Stop Worker
  if [ -f "$WORKER_PID_FILE" ]; then
    local w_pid
    w_pid=$(cat "$WORKER_PID_FILE")
    if is_pid_running "$w_pid"; then
      echo -e "Stopping Worker (PID: $w_pid)..."
      kill "$w_pid" 2>/dev/null || true
    fi
    rm -f "$WORKER_PID_FILE"
  fi
  # Catch any lingering kg.worker
  pkill -f "kg\.worker" 2>/dev/null || true

  # Stop API
  if [ -f "$API_PID_FILE" ]; then
    local a_pid
    a_pid=$(cat "$API_PID_FILE")
    if is_pid_running "$a_pid"; then
      echo -e "Stopping API (PID: $a_pid)..."
      kill "$a_pid" 2>/dev/null || true
    fi
    rm -f "$API_PID_FILE"
  fi
  # Catch any lingering process on 8000
  kill_port 8000

  # Stop Docker DB
  stop_db

  echo -e "${GREEN}All services stopped.${RESET}"
}

print_status() {
  echo -e "${BOLD}=== Service Status ===${RESET}"

  # DB (port 5433)
  if is_port_in_use 5433; then
    echo -e "  Database:   [${GREEN}RUNNING${RESET}]  localhost:5433 (Postgres)"
  else
    echo -e "  Database:   [${RED}STOPPED${RESET}]  localhost:5433"
  fi

  # API (port 8000)
  if is_port_in_use 8000; then
    echo -e "  API:        [${GREEN}RUNNING${RESET}]  http://localhost:8000 (Docs: http://localhost:8000/docs)"
  else
    echo -e "  API:        [${RED}STOPPED${RESET}]  http://localhost:8000"
  fi

  # Worker
  local worker_pids
  worker_pids=$(pgrep -f "kg\.worker" || true)
  if [ -n "$worker_pids" ]; then
    echo -e "  Worker:     [${GREEN}RUNNING${RESET}]  PID(s): $(echo $worker_pids | tr '\n' ' ')"
  else
    echo -e "  Worker:     [${RED}STOPPED${RESET}]"
  fi

  # Frontend (port 5173)
  if is_port_in_use 5173; then
    echo -e "  Frontend:   [${GREEN}RUNNING${RESET}]  http://localhost:5173"
  else
    echo -e "  Frontend:   [${RED}STOPPED${RESET}]  http://localhost:5173"
  fi
  echo ""
}

show_logs() {
  local target="${1:-all}"
  case "$target" in
    api)
      tail -f "$API_LOG"
      ;;
    worker)
      tail -f "$WORKER_LOG"
      ;;
    frontend|ui)
      tail -f "$FRONTEND_LOG"
      ;;
    all)
      tail -f "$API_LOG" "$WORKER_LOG" "$FRONTEND_LOG"
      ;;
    *)
      echo "Unknown log target: $target. Choose from: api, worker, frontend, all"
      exit 1
      ;;
  esac
}

run_tests() {
  echo -e "${CYAN}==> Running test suite...${RESET}"
  uv run pytest tests/ "$@"
}

show_help() {
  echo -e "${BOLD}Text-to-Model Dev Shell Runner${RESET}

Usage: ./dev.sh <command>

${BOLD}Commands:${RESET}
  ${GREEN}all | start${RESET}       Start all services in background (DB, API, Worker, UI)
  ${GREEN}stop | down${RESET}       Stop all running services
  ${GREEN}restart${RESET}           Restart all services
  ${GREEN}status${RESET}            Display current running status of all services
  ${GREEN}logs [name]${RESET}       Tail service logs (api, worker, frontend, or all)

  ${CYAN}db${RESET}                Start PostgreSQL container (port 5433)
  ${CYAN}db:stop${RESET}           Stop PostgreSQL container
  ${CYAN}db:reset${RESET}          Reset PostgreSQL database volume and re-run migrations
  ${CYAN}migrate${RESET}           Run Alembic database migrations

  ${CYAN}api${RESET}               Run FastAPI server in foreground (http://localhost:8000)
  ${CYAN}worker${RESET}            Run background task worker in foreground
  ${CYAN}frontend | ui${RESET}     Run Vite UI server in foreground (http://localhost:5173)

  ${CYAN}test [args]${RESET}       Run pytest test suite with optional args
  ${CYAN}help${RESET}              Show this help message

Examples:
  ./dev.sh start          # Launch full stack
  ./dev.sh status         # Check what's alive
  ./dev.sh logs api       # Watch API log
  ./dev.sh stop           # Shutdown everything"
}

# ------------------------------------------------------------------------------
# Dispatcher
# ------------------------------------------------------------------------------

CMD="${1:-help}"
shift || true

case "$CMD" in
  all|start|up)
    start_all_bg
    ;;
  stop|down)
    stop_all
    ;;
  restart)
    stop_all
    sleep 1
    start_all_bg
    ;;
  status)
    print_status
    ;;
  db)
    start_db
    ;;
  db:stop)
    stop_db
    ;;
  db:reset)
    reset_db
    ;;
  migrate)
    run_migrations
    ;;
  api)
    start_api_fg
    ;;
  worker)
    start_worker_fg
    ;;
  frontend|ui)
    start_frontend_fg
    ;;
  logs)
    show_logs "$@"
    ;;
  test)
    run_tests "$@"
    ;;
  help|--help|-h)
    show_help
    ;;
  *)
    echo -e "${RED}Unknown command: $CMD${RESET}\n"
    show_help
    exit 1
    ;;
esac
