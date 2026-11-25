# KG Test Frontend (Vite + React)

A test workbench UI for the Adversarial Three-Agent Knowledge Graph backend (`kg`).

## Features

- **Document Intake (`/documents`)**:
  - `POST /documents`: Upload new documents via file picker or raw text (preloaded sample from `samples/login_requirements.md`).
  - `PUT /documents/{id}`: Upload new document versions (triggers diff rebuild).
  - `DELETE /documents/{id}`: Mark documents deleted (204).
  - Local session tracking of document UUIDs and states (`Uploaded`, `Building`, `Built`, `Deleted`).
- **Curator Review Queue (`/review`)**:
  - `GET /review/held-out`: Fetch held-out candidate nodes with keyset pagination.
  - Inspect candidate name, type, facts (with provenance), keywords, invariants, and verifier critique logs.
  - In-place editing of node properties before decision.
  - `POST /review/{draft_id}/approve`: Approve candidate with reviewer identity and optional edits (`HumanApproved`).
  - `POST /review/{draft_id}/discard`: Discard candidate (`Discarded`).
- **Semantic Mapping (`/map`)**:
  - `POST /map`: Submit natural language requirements.
  - Auto-polling `GET /map/{id}` until worker resolves candidates (`Received` → `InProgress` → `Resolved`).
  - Score badge, cosine match, facts, keywords, and invariants inspection.
  - Query history.
- **HTTP Inspector**:
  - Real-time logging of all API calls with method, status code, duration, request body, and response JSON.
  - One-click copy JSON payload.

## Quick Start

### 1. Start Backend API
```bash
# Option A: Local uvicorn
uv run uvicorn --factory kg.api.app:create_app --reload --port 8000

# Option B: Docker compose
docker compose up api worker db
```

### 2. Start Frontend Dev Server
From repository root:
```bash
pnpm dev
# or
npm run dev
```

Or from `src/frontend`:
```bash
cd src/frontend
pnpm dev
```

Vite proxies `/documents`, `/review`, and `/map` to `http://localhost:8000`.
Open [http://localhost:5173](http://localhost:5173).
