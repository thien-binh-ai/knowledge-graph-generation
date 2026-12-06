# Text-to-Model (Knowledge Graph Workbench)

A domain-driven knowledge graph workbench that transforms unstructured regulatory documents and academic text into verifiable Knowledge Graphs with entity resolution, semantic mapping, and multi-turn chat assistance.

Full setup, usage, configuration and troubleshooting guide: [docs/DEVELOPER_GUIDE.md](docs/DEVELOPER_GUIDE.md).

---

## 1. Quick Start & Dev Shell

All core services can be managed via `./dev.sh` (or `make`):

```bash
# Start full stack in background (DB, API, Worker, UI)
./dev.sh start         # or: make start

# Check status of ports and running processes
./dev.sh status        # or: make status

# Tail logs (supports: api, worker, frontend, all)
./dev.sh logs [service]

# Stop all background services and database container
./dev.sh stop          # or: make stop

# Restart entire stack
./dev.sh restart
```

### Individual Service Commands

| Component | Command | Port / Target |
|---|---|---|
| **Database** | `./dev.sh db` (or `docker compose up -d postgres-certabot2.0`) | `localhost:5433` (Postgres 16 + pgvector) |
| **Migrations** | `./dev.sh migrate` (`uv run alembic upgrade head`) | Alembic migrations |
| **Backend API** | `./dev.sh api` | `http://localhost:8000` (FastAPI + Swagger docs at `/docs`) |
| **Worker** | `./dev.sh worker` (`uv run python -m kg.worker`) | Async event-driven outbox processor |
| **Frontend** | `./dev.sh frontend` (`pnpm --prefix src/frontend dev`) | `http://localhost:5173` (Vite UI) |
| **Tests** | `./dev.sh test` (`uv run pytest`) | Pytest test suite |
| **Architecture Lint** | `uv run lint-imports` | Validates layer contracts |

### Platforms

- **macOS / Linux**: `./dev.sh` works as is. Install poppler for scanned-PDF OCR (`pdftoppm`): `brew install poppler` or `sudo apt install poppler-utils`. `dev.sh start` warns when it is missing.
- **Windows**: run everything inside WSL2 (Ubuntu) with Docker Desktop's WSL integration on, then follow the Linux steps. Native Windows shells cannot run `dev.sh`.
- **Docker only** (any OS): `docker compose up --build`. The image installs poppler, and `api`/`worker` read `.env`; compose overrides `DATABASE_URL` and `SILO_ENDPOINT` to the in-network `postgres-certabot2.0` and `silo` hosts.

---

## 2. Environment Configuration (`.env`)

Never commit `.env` to version control. Configuration is loaded automatically by `src/kg/shared/settings.py` and `dev.sh`:

```bash
# PostgreSQL connection (defaults to port 5433 to prevent local macOS conflicts)
DATABASE_URL=postgresql+psycopg://kg:kg@localhost:5433/kg

# LLM provider keys (fill the ones you use) and one model per role, written provider:model
ANTHROPIC_API_KEY=sk-...
OPENAI_API_KEY=
GEMINI_API_KEY=
KG_GENERATOR_MODEL=anthropic:claude-opus-5.5
KG_CHECK_MODEL=gemini:gemini-2.5-flash
KG_OCR_MODEL=openai:gpt-4o-mini

# Auto approve held-out drafts without human review
KG_AUTO_APPROVE=true

# Outbox worker concurrency
KG_WORKER_CONCURRENCY=16
KG_MAPPING_CONCURRENCY=2
```

---

## 3. Architecture & Layering Rules

The backend adheres strictly to Hexagonal / Clean Architecture (Domain-Driven Design). Contracts are enforced by `import-linter` (`pyproject.toml`):

```
kg.api / kg.worker
       │
kg.mapping / kg.construction
       │
   kg.graph
       │
   kg.intake
       │
   kg.harness
       │
  kg.semantic
       │
   kg.shared
```

### Module Structure
Inside each module (`intake`, `construction`, `graph`, `mapping`):
- `domain/`: Pure business logic, entities, value objects, domain errors, and interfaces (Protocols). **Zero IO or third-party dependencies** (no SQLAlchemy, FastAPI, or HTTP clients).
- `application/`: Application use cases, orchestrations, and Unit of Work interfaces.
- `infrastructure/`: Implementations of repository ports, database adapters (SQLAlchemy), LLM clients, and external tools.
- `public.py`: Public API of the module. Cross-module communication MUST only go through `public.py`.

### Enforcement
Run `uv run lint-imports` before pushing changes to verify layer isolation.

---

## 4. Key Subsystems

### Intake (`src/kg/intake`)
- Extracts text passages, structural tables (`src/kg/intake/infrastructure/tables.py`), and scanned PDF pages via Claude Vision OCR (`ocr_anthropic.py`).
- Creates `SourceDocument` and emits `DocumentParsed` event to outbox.

### Construction (`src/kg/construction`)
- **Generator**: Generates candidate node and edge drafts from passages.
- **Critic**: Evaluates candidate facts against cited source spans (computes precision $P$ and recall $R$ with semantic BERTScore).
- **Review Pipeline**: If $P$ and $R$ meet thresholds, draft is `Accepted`. If failures exceed `MAX_ATTEMPTS`, drafts transition to `HeldOut` (or `HumanApproved` when `KG_AUTO_APPROVE=true`).

### Graph Core (`src/kg/graph`)
- Stores active nodes and directed edges in Postgres with pgvector embeddings.
- **Entity Resolution / Same-Node Judge**: When committing a node, compares against candidate nodes using cosine similarity, LLM judge (`same_node_judge_llm.py`), and domain abbreviation dictionaries (`abbreviations.py`).

### Worker & Outbox (`src/kg/worker.py`, `src/kg/shared/outbox.py`)
- Background daemon executing tasks from the transactional `outbox` table.
- Dispatches parallel jobs (`KG_WORKER_CONCURRENCY`) with thread safety locks around PyTorch models.

### Chat & Agent Harness (`src/kg/harness`, `src/kg/api/chat.py`)
- Deep Agents harness powering the multi-turn Assistant chat.
- Reads user questions, calls domain tools (`check-user-data`, `answer-from-graph`), and streams reasoning steps to the frontend.

---

## 5. Testing Guidelines

- **Unit Tests**: `uv run pytest tests/unit`
  - Fast, isolated, pure logic. No live DB or network access.
  - `tests/conftest.py` isolates `KG_AUTO_APPROVE` and stubs fast-path LLM calls.
- **Integration Tests**: `uv run pytest tests/integration`
  - Requires PostgreSQL running on port 5433 (`./dev.sh db`).
  - Cleans up database tables between test runs automatically.
- **End-to-End Tests**: `uv run pytest tests/e2e`
  - Tests API routes using FastAPI `TestClient`.

---

## 6. Frontend Conventions (`src/frontend`)

- React 19 + TypeScript + Vite.
- Package manager: `pnpm`.
- HiDPI/Retina display handling: Canvas elements (such as `GraphExplorer.tsx` and `MappingVisualGraph.tsx`) account for `window.devicePixelRatio` to prevent blurry text and graph rendering.
