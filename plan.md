# Plan: Adversarial three-agent knowledge graph (Builder, Verifier, Mapper)

Date: 2026-11-25 · Source: `analysis.md` (updated the same day: A1–A11 confirmed, A2 changed to "critique can veto", A5 baseline = same sample under the Active prompt, knowledge page out of this release, new case 48)

## 1. Summary

This is a green-field Python 3.11 / FastAPI service on PostgreSQL + pgvector with five modules, one per bounded context in analysis §4.

- Curators upload documents. Agent 1 (Generator) drafts nodes and edges. Agent 2 (Critic) retrieves its own supporting span and scores each draft with a local BERTScore model; its critique can veto a passing score. Agent 1 revises up to 3 times, then the draft is held out for a human reviewer.
- Accepted drafts are committed to the knowledge graph through one serialised writer, which merges duplicates with union-find.
- Agent 2 turns each batch's critiques into a candidate system prompt for Agent 1. The candidate goes live only if it passes a regression check on the same 20 nodes against the Active prompt.
- Agent 3 (Mapper) maps natural-language input to up to 5 Active root nodes, or returns "no match".

All agent work runs in a background worker driven by domain events, so the HTTP API never waits on an LLM or BERT model.

## 2. Risks (carried from analysis §2, non-blocking)

| Risk | From | Impact | Mitigation in the plan |
|---|---|---|---|
| The 0.90 BERTScore bar may not separate good from bad drafts with the chosen model | A12, §10 Q1 | Too many held-out nodes, or bad nodes accepted | The thresholds are settings, not constants (T5). Calibrate on ~50 labelled node/span pairs before T5 is ticked. |
| `microsoft/deberta-xlarge-mnli` is about 1.5 GB and slow on a CPU | A12 | Verification throughput | It runs in the worker only (decision D7). The model name is a setting. |
| Duplicate upload rejected by content hash | A13 | A changed file with identical text is refused | Unique index; the error message names the existing document |
| Upload of a new version while a batch runs is queued | A14 | Edits appear late | `pending_version` on SourceDocument (T13) |
| Retry without consuming an attempt when a model is down | A15 | Endless retries if a model never comes back | Backoff with a maximum retry count on outbox delivery (D6). The draft stays in its state and is visible in logs. |
| Human-approved nodes left out of the regression sample | A16 | The sample may be smaller than 20 | Case C18 sweep: use all of them; with 0, activate without a check (T12) |
| Prompt token budget | A17 | Prompt grows without bound | Size check in `PromptVersion` (T12) |
| Agent 3 signal weights are equal | A18 | Ranking quality | Weights are a setting (T15) |
| Deleted document uploaded again = new document | A19 | none | n/a |

## 3. Gaps in the analysis

| # | Gap | Question asked | Answer | Where applied | Blocks |
|---|---|---|---|---|---|
| G1 | A5 said "drops by more than 5 points" but not against what baseline | Baseline for the regression check? | Same 20 nodes run under both the Active and the Candidate prompt | analysis A5, cases 38 and 39, C18 sweep | none (resolved) |
| G2 | "Knowledge page" is defined, but no command or case produces it | Build it now? | Not now | analysis glossary: "not built in this release" | none (nothing is planned for it) |
| G3 | A2 changed by the user: the critique can veto | Confirm A2 | Veto | analysis A2, §5.3, §7.3, case 48 | none (resolved) |
| G4 | Does a HeldOut draft count as terminal when settling a batch? | (build) | No, read literally from §5.3/§7.3: the batch and document wait for the review, and new versions queue meanwhile | `batch.py`, `node_draft.TERMINAL` | none (confirm, analysis §10 Q7) |
| G5 | C19 returns a result, but D7 says the API loads no model | (build) | `POST /map` stores a Received request (202); the worker resolves it; `GET /map/{id}` reads it | `api/mapping.py`, `map_input.py` | none (confirm, §10 Q8) |
| G6 | How is a passage "changed" between versions? | (build) | Passage id = uuid5(document, sentence text); the diff is against the last *built* version | `parser.py`, `source_document.parsed` | none (§10 Q9) |
| G7 | A fact verified against a 2–3 sentence span loses which provenance? | (build) | All span sentences are its provenance; it is removed when any of them is removed | `knowledge_node.remove_provenance` | none (§10 Q10) |
| G8 | Approving a held-out draft whose attempts never found a span | (build) | Rejected: the node would have no provenance (§5.6); the reviewer discards it | `node_draft.approve` | none (§10 Q11) |

Gaps G4–G8 were decided while building and are listed in `analysis.md` §10 for confirmation.

## 4. Structure

```
kg/                                   # repo root (green field)
├─ pyproject.toml                     # deps: fastapi, sqlalchemy 2, psycopg 3, pgvector, alembic, bert-score, transformers, sentence-transformers, httpx, pytest
├─ docker-compose.yml                 # postgres 16 + pgvector, api, worker
├─ alembic/                           # migrations, one per task that changes tables
├─ src/kg/
│  ├─ shared/                         # no domain rules
│  │  ├─ ids.py                       # new_id() -> UUIDv7 (D3)
│  │  ├─ events.py                    # DomainEvent base, EventBus interface
│  │  ├─ outbox.py                    # transactional outbox write + polling dispatcher (D6)
│  │  ├─ uow.py                       # UnitOfWork: one transaction per use case (D2)
│  │  ├─ settings.py                  # thresholds A1, A4, A5, A6, A12, A17, A18 as settings
│  │  └─ errors.py                    # Rejected(reason) raised by aggregates
│  ├─ semantic/                       # Semantic Services (generic, §4): plain ports + adapters, no layers
│  │  ├─ ports.py                     # Embedder, BertScorer, LlmGateway (signatures only)
│  │  ├─ embedder_st.py               # local sentence-transformers embedder (D8)
│  │  ├─ bertscore_local.py           # local HF BERTScore, raw P/R (A12)
│  │  ├─ llm_openai_compat.py         # LLM gateway for any OpenAI-compatible endpoint
│  │  └─ fakes.py                     # deterministic fakes for tests
│  ├─ intake/                         # Document Intake (supporting, §4)
│  │  ├─ domain/
│  │  │  ├─ source_document.py        # SourceDocument, DocumentVersion, Passage (§5.1); states Uploaded/Parsed/Building/Built/Deleted (§7.1)
│  │  │  ├─ events.py                 # DocumentUploaded, DocumentParsed, ParseFailed, NewVersionUploaded, ChangedPassagesDetected, PassagesRemoved, DocumentDeleted (§6)
│  │  │  └─ repository.py             # SourceDocumentRepository interface
│  │  ├─ application/
│  │  │  ├─ upload_document.py        # C1
│  │  │  ├─ parse_document.py         # C2
│  │  │  ├─ upload_new_version.py     # C3
│  │  │  └─ delete_document.py        # C4
│  │  ├─ infrastructure/
│  │  │  ├─ sql_repository.py         # tables documents, document_versions, passages (+ passage embedding)
│  │  │  └─ parser.py                 # file → sentence passages (parsing quality out of scope, §1)
│  │  └─ public.py                    # IntakeQueries.search_passages(version_id, vector, k) — the only cross-module read (§4 map)
│  ├─ construction/                   # Graph Construction (core, §4)
│  │  ├─ domain/
│  │  │  ├─ batch.py                  # ConstructionBatch (§5.2): one prompt version per batch, settle only when all drafts terminal
│  │  │  ├─ node_draft.py             # NodeDraft + Attempt (§5.3): ≤3 attempts, one open attempt, accept ⇔ span ∧ P,R≥0.90 ∧ no contradiction, HumanApproved only from HeldOut
│  │  │  ├─ edge_draft.py             # EdgeDraft (§5.4): verify only when endpoints committed, ≤3 attempts, Dropped
│  │  │  ├─ agent1_prompt.py          # Agent1Prompt + PromptVersion (§5.5): one Active, ≤1 Candidate, activate only after regression
│  │  │  ├─ critique.py               # value objects Critique(kind ∈ unsupported|low precision|low recall|contradiction), Score(P,R), SupportingSpan (§3)
│  │  │  ├─ ports.py                  # Generator (Agent 1), Critic (Agent 2) interfaces
│  │  │  ├─ events.py                 # BatchStarted … PromptVersionRolledBack (§6)
│  │  │  └─ repositories.py           # interfaces for the four aggregates
│  │  ├─ application/
│  │  │  ├─ start_batch.py            # C5 (+ P1, P2 handlers)
│  │  │  ├─ generate_drafts.py        # C6
│  │  │  ├─ verify_node_draft.py      # C7 (+ P4 handler)
│  │  │  ├─ revise_node_draft.py      # C8 (+ P5 handler)
│  │  │  ├─ review_held_out.py        # C9, C10
│  │  │  ├─ verify_edge_draft.py      # C11 (+ P7 handler)
│  │  │  ├─ revise_edge_draft.py      # C12 (+ P8 handler)
│  │  │  ├─ settle_batch.py           # C16 (+ P11 handler)
│  │  │  ├─ propose_prompt.py         # C17
│  │  │  ├─ run_regression.py         # C18 (+ P12 handler)
│  │  │  └─ cancel_batch.py           # C20 (+ P14 handler)
│  │  ├─ infrastructure/
│  │  │  ├─ sql_repositories.py
│  │  │  ├─ generator_llm.py          # Agent 1 adapter: system prompt = Active PromptVersion, critique in user message (§5.2)
│  │  │  └─ critic.py                 # Agent 2 adapter: span retrieval via IntakeQueries, BertScorer, LLM contradiction check
│  │  └─ public.py                    # read: held-out queue (paginated, D9)
│  ├─ graph/                          # Knowledge Graph (core, §4)
│  │  ├─ domain/
│  │  │  ├─ knowledge_node.py         # KnowledgeNode (§5.6): Active/Merged/Retired, ≥1 provenance when Active, Merged holds no facts, no split
│  │  │  ├─ relation.py               # Relation (§5.7): unique root triple, self-loop → Retired, ≥1 provenance
│  │  │  ├─ union_find.py             # find() with path compression over mergedInto (§3 Root node)
│  │  │  ├─ ports.py                  # SameNodeJudge (LLM merge confirmation, A4)
│  │  │  ├─ events.py                 # NodeCreated, NodesMerged, FactsAbsorbed, NodeRevived, RelationLinked, RelationProvenanceAdded, ProvenanceRemoved, NodeRetired, RelationRetired
│  │  │  └─ repositories.py
│  │  ├─ application/
│  │  │  ├─ commit_node.py            # C13 (+ P6, P10 handlers), under the graph lock (D5)
│  │  │  ├─ link_relation.py          # C14 (+ P9 handler)
│  │  │  └─ remove_provenance.py      # C15 (+ P3, P13 handlers)
│  │  ├─ infrastructure/
│  │  │  └─ sql_repositories.py       # nodes (HNSW on embedding, D9), relations, provenance
│  │  └─ public.py                    # GraphQueries: nearest_active_roots(vector, k), keyword_match, get_root, sample_agent_verified(n)
│  ├─ mapping/                        # Node Mapping (core, §4)
│  │  ├─ domain/
│  │  │  ├─ mapping_request.py        # MappingRequest (§5.8): ≤k candidates, Active roots only, Mapped ⇔ best ≥ 0.75, immutable
│  │  │  ├─ ports.py                  # SignalExtractor (facts, keywords, invariants = variables/requirements)
│  │  │  └─ repository.py
│  │  ├─ application/map_input.py     # C19
│  │  └─ infrastructure/              # SQL repo, LLM signal extractor
│  ├─ api/                            # Interface layer: routes only, no rules
│  │  ├─ app.py
│  │  ├─ documents.py                 # POST/PUT/DELETE /documents
│  │  ├─ review.py                    # GET /review/held-out, POST /review/{draft_id}/approve|discard
│  │  └─ mapping.py                   # POST /map
│  └─ worker.py                       # runs the outbox dispatcher → policy handlers (D7)
└─ tests/
   ├─ unit/<module>/                  # aggregate invariants and state × command cells
   ├─ integration/<module>/           # use cases + SQL repos against a real Postgres
   └─ e2e/                            # at most one per command, through the API and worker with fake agents
```

Dependency rule: `domain` imports only `shared` (ids, events, errors). `application` imports domain and ports. `infrastructure` implements ports. `api` calls use cases. Modules talk only through `public.py` or events. An import-linter contract enforces this (T1).

## 5. Decisions

| # | Decision | Reason (analysis.md) | Alternative rejected and why |
|---|---|---|---|
| D1 | Five modules matching the bounded contexts. Intake owns documents, versions, passages and passage embeddings; Construction owns drafts, attempts, batches and prompts; Graph owns nodes, relations and provenance; Mapping owns mapping requests. `semantic` is a plain adapter package with no layers. | §4 contexts and context map | One flat package: Construction and Graph would read each other's tables, breaking the §4 boundary |
| D2 | One use case = one aggregate = one DB transaction, with outbox rows written in the same transaction. Cross-aggregate rules (merge, provenance fan-out, regression read) run as policies. | §5 "Cross-aggregate rules", P1–P14 | Multi-aggregate transactions: they couple Graph and Construction writes |
| D3 | Ids are UUIDv7, generated in the application layer. | Every aggregate in §5 needs an identity; drafts and events need ordering for history (§8 History) | DB sequences: the id would be unknown before save, so the outbox events would lack it |
| D4 | Optimistic locking (`version` column) on NodeDraft, SourceDocument, ConstructionBatch and Agent1Prompt. A stale write raises `Rejected("concurrent change")`. | C9/C10 "two reviewers → first wins" (case 24); C3 "last one wins in the queue"; one Running batch per document (§5.2), plus a partial unique index on `batches(document_id) where state='Running'`; one Candidate (§5.5), plus a partial unique index | Row locks held across LLM calls: long transactions |
| D5 | Serialised graph writer: C13, C14 and C15 take `pg_advisory_xact_lock(GRAPH)` for their transaction. | A9 [confirmed], case 28 | A dedicated single-thread writer process: state lives in a process, so it's harder to run and restart |
| D6 | Idempotency keys: C7 per attempt id (result stored once); C13 per draft id (`committed_drafts` unique); C14 per edge-draft id; C1/C3 by content hash (unique). Outbox delivery is at-least-once with backoff, and every handler is idempotent. | A13, A15; C7/C13/C14 Failure column (§8); case 17 | Exactly-once messaging: needs a broker (deferred) |
| D7 | Contexts talk by events through the outbox, handled asynchronously by `worker.py`. The only synchronous cross-module calls are reads through `public.py`. The API process loads no models. | §4 map (events cross boundaries); A12 model size; C7 Failure | Synchronous calls inside the API: an upload request would wait on LLM/BERT for minutes |
| D8 | Embeddings come from a local sentence-transformers model, stored as `vector(768)`, with the model name stored next to each vector. The default model is `intfloat/multilingual-e5-base`. | A4 cosine on node embeddings, A3 passage search, C19 semantics. The column width is expensive to change later. | A hosted embedding API: adds an external dependency; a local HF model is already in use for BERTScore |
| D9 | Indexes and pagination: HNSW on `nodes.embedding` filtered to Active roots (C13 match, C19 search); B-tree on `passages(version_id)` with an exact scan inside one version (A3); `(content_hash)` unique; keyset pagination on the held-out queue by id. | A3, A4, A6, C9 review queue | Paginating with OFFSET: slow on a growing queue |
| D10 | All state is in Postgres; API and worker are stateless. Prompt versions are rows, not files. | §5.5 "every version kept"; D5 | Prompt kept in a file: no history or rollback |
| D11 | History is append-only: attempts, prompt versions, merge parent pointers, reviewer and time on C9/C10, mapping requests. There is no separate audit-log table. | §8 History column | A generic audit log: duplicates what the aggregates already keep |

## 6. Deferred (no tasks; add when the trigger fires)

| Item | Trigger |
|---|---|
| Message broker (Redis/RabbitMQ) in place of outbox polling | Outbox lag p95 > 5 s, or > 50 events/s sustained |
| Separate GPU worker for BERTScore and embeddings | Verification p95 > 30 s per attempt, or a GPU becomes available |
| HNSW on passage embeddings | Any single document version > 20 000 passages, or span retrieval p95 > 500 ms |
| Caching Agent 3 results | Repeated identical inputs > 30% of mapping traffic |
| Read model for the review queue | Held-out list query > 200 ms at its normal page size |
| Re-embedding job when the embedding model changes | The D8 model setting changes |
| Splitting modules into services | Separate deploy cadence or team ownership is needed |
| Rate limiting on `/map` | External callers beyond the FRAME pipeline |

## 7. Tasks

Test levels: **U** = domain unit, **I** = integration (use case + Postgres), **E** = end-to-end through API and worker with fake agents (at most one per command).

- [x] **T1 Walking skeleton: upload a document**
  - Goal: C1 end to end through every layer, with one passing test.
  - Cases: 1
  - Files:
    - repo scaffolding, docker-compose, alembic base, `shared/*`
    - `intake/domain/source_document.py` (Uploaded only), `intake/domain/events.py` (DocumentUploaded)
    - `intake/application/upload_document.py`, `intake/infrastructure/sql_repository.py`
    - `api/app.py`, `api/documents.py`, import-linter config
  - Tests: U `SourceDocument.upload` → Uploaded + DocumentUploaded; I repository round-trip + outbox row in the same transaction; E `POST /documents` → 201, case 1
  - Depends on: none
  - Done when: `docker compose up` and `pytest` pass; import-linter passes; the outbox row exists after the upload

- [x] **T2 Upload rules**
  - Goal: reject duplicate and empty uploads.
  - Cases: 2, 3
  - Files: `source_document.py` (content hash value object), migration (unique hash index)
  - Tests: U empty file → Rejected; I same hash twice → Rejected (unique index, including a concurrent double submit)
  - Depends on: T1
  - Done when: cases 2 and 3 pass

- [x] **T3 Parse document, plus outbox dispatcher**
  - Goal: C2 with passages and passage embeddings, driven by the worker.
  - Cases: 4 (the Parsed part; batch start is in T4), 5
  - Files: `intake/application/parse_document.py`, `intake/infrastructure/parser.py`, `semantic/ports.py`, `semantic/embedder_st.py`, `semantic/fakes.py`, `shared/outbox.py` (dispatcher), `worker.py`, `intake/public.py` (`search_passages`)
  - Tests:
    - U §7.1 Parse column: Uploaded → Parsed / ParseFailed stays Uploaded; Parsed, Building, Built and Deleted → Rejected
    - I passages stored with embeddings; `search_passages` returns hits only from the given version
    - I a handler that fails is redelivered with backoff
  - Depends on: T1
  - Done when: an uploaded document becomes Parsed through the worker; an unreadable file yields ParseFailed and can be retried

- [x] **T4 Start batch and generate drafts**
  - Goal: C5 and C6 (P1): a parsed document starts a batch under the Active prompt, and Agent 1 produces node and edge drafts.
  - Cases: 4 (batch start). Covers the §7.1 Start batch column, and the §8 C5/C6 rows: one Running batch per document, 0 drafts → settles at once.
  - Files:
    - `construction/domain/batch.py`, `node_draft.py` (Generated only), `edge_draft.py` (Proposed only), `agent1_prompt.py` (seed version 1 Active)
    - `construction/domain/ports.py`, `construction/application/start_batch.py`, `generate_drafts.py`
    - `construction/infrastructure/generator_llm.py`, `sql_repositories.py`, migrations
    - `semantic/llm_openai_compat.py`
  - Tests:
    - U batch records exactly one prompt version
    - U §7.1 Start batch cells: Parsed → Building; Uploaded, Building, Built and Deleted → Rejected
    - I second Running batch for the same document → rejected by the partial unique index
    - I fake Generator with 0 drafts → batch settles at once
  - Depends on: T3
  - Done when: a parsed document ends with a Running batch and Generated drafts

- [ ] **T5 Verify node draft: span retrieval and BERTScore** (highest-risk task) — code and tests done; open: calibration on ~50 labelled pairs with the real model (`KG_REAL_MODELS=1 pytest -m models`)
  - Goal: C7 (P4): Agent 2 retrieves its own span, scores raw P/R, and the aggregate decides.
  - Cases: 12, 13, 14, 15, 17, 18
  - Files: `construction/domain/critique.py`, `node_draft.py` (`record_verification`), `construction/infrastructure/critic.py`, `semantic/bertscore_local.py`, `construction/application/verify_node_draft.py`
  - Tests:
    - U invariant: accept ⇔ span ∧ P ≥ 0.90 ∧ R ≥ 0.90
    - U kinds: *low recall* (case 13), *low precision* (case 14), *unsupported* (case 15); a span supplied by Agent 1 is ignored (case 18)
    - U §7.3 Verify column: every cell for Generated, Rejected, Accepted, HeldOut, HumanApproved and Discarded
    - I a model outage leaves the attempt unconsumed, and redelivery is idempotent per attempt id (case 17)
    - I the real local scorer on 3 fixture pairs gives P/R in the expected order
  - Depends on: T4
  - Done when: all listed cases pass; the calibration note (Risk 1) is recorded with the measured separation

- [x] **T6 Contradiction veto**
  - Goal: the A2 veto: an LLM critique that finds a contradiction rejects a draft whose score passes.
  - Cases: 48
  - Files: `critic.py` (contradiction check), `node_draft.py` (veto in the accept rule)
  - Tests: U P = 0.94, R = 0.93 plus a contradiction critique → Rejected *contradiction* (case 48); U no contradiction → Accepted (re-run of case 12)
  - Depends on: T5
  - Done when: case 48 passes

- [x] **T7 Revise node draft and hold out**
  - Goal: C8 (P5): retries with the critique in the attempt input, and HeldOut after attempt 3.
  - Cases: 16, 19, 20
  - Files: `revise_node_draft.py`, `generator_llm.py` (revision prompt), `node_draft.py`
  - Tests:
    - U ≤ 3 attempts; one open attempt; attempt 3 failing → HeldOut (case 16)
    - U §7.3 Revise column, all cells (case 20: Generated → Rejected)
    - I revision uses the same system prompt version and carries the critique (case 19)
  - Depends on: T6
  - Done when: a draft that keeps failing ends HeldOut after 3 attempts

- [x] **T8 Commit node: create**
  - Goal: C13 create path (P6) under the graph lock.
  - Cases: 25
  - Files: `graph/domain/knowledge_node.py`, `union_find.py`, `ports.py`, `events.py`, `graph/application/commit_node.py`, `graph/infrastructure/sql_repositories.py` (HNSW), `graph/public.py`, migrations
  - Tests:
    - U an Active node needs ≥ 1 provenance; each fact carries its provenance (A11)
    - I no root with cosine ≥ 0.85 → NodeCreated (case 25)
    - I a second delivery of the same draft id → no second node (D6)
  - Depends on: T7
  - Done when: accepted drafts appear as Active nodes with embeddings

- [x] **T9 Commit node: merge (union)**
  - Goal: C13 merge path (P6, P10): candidates at cosine ≥ 0.85, LLM confirmation, union-find.
  - Cases: 26, 27, 28, 30
  - Files: `commit_node.py`, `knowledge_node.py` (merge, absorb), `union_find.py`, `graph/infrastructure/same_node_judge_llm.py`
  - Tests:
    - U §7.6 Absorb and Merge columns for Active and Merged; Merged holds no facts; Split rejected in every state (A8)
    - U `find()` with path compression (case 30)
    - I merge confirmed (case 26); LLM says the nodes differ (case 27); several confirmed matches → highest-cosine root (C13 sweep)
    - I two concurrent commits under the advisory lock → one node plus one merge (case 28)
  - Depends on: T8
  - Done when: cases 26–28 and 30 pass, including the concurrency test

- [x] **T10 Review held-out nodes**
  - Goal: C9 and C10: the reviewer approves (with optional edits) or discards; first action wins.
  - Cases: 21, 22 (the Discarded part; the edge drop is in T11), 23, 24
  - Files: `review_held_out.py`, `construction/public.py` (paginated queue), `api/review.py`
  - Tests:
    - U §7.3 Approve and Discard columns, all cells
    - I approve → committed with human-verified tag (case 21)
    - I two reviewers → second gets "concurrent change" (case 24, D4)
    - E `POST /review/{id}/approve`
  - Depends on: T8
  - Done when: cases 21, 23 and 24 pass; discard leaves the draft Discarded

- [x] **T11 Edges: verify, revise, link**
  - Goal: C11, C12 and C14 (P7, P8, P9), plus the relation rules on merge (P10).
  - Cases: 22 (edges dropped), 31, 32, 33, 34, 35
  - Files: `edge_draft.py`, `verify_edge_draft.py`, `revise_edge_draft.py`, `critic.py` (edge critique), `graph/domain/relation.py`, `link_relation.py`
  - Tests:
    - U §7.4 every cell; ≤ 3 attempts → Dropped (case 32)
    - U §7.7 Link column and "endpoints merged" column (self-loop → Retired, case 35)
    - I edge to a discarded endpoint → Dropped (cases 22, 33)
    - I duplicate triple → provenance added (case 34); linked (case 31); idempotent per edge-draft id
  - Depends on: T9, T10
  - Done when: listed cases pass

- [x] **T12 Settle batch, propose prompt, regression check**
  - Goal: C16, C17 and C18 (P11, P12): one candidate per closed batch, activated only if it is no more than 5 points below the Active prompt on the same sample.
  - Cases: 36, 37, 38, 39, 40, 41
  - Files: `settle_batch.py`, `propose_prompt.py`, `run_regression.py`, `agent1_prompt.py`, `batch.py`, `graph/public.py` (`sample_agent_verified`)
  - Tests:
    - U §7.2 Settle and Propose columns, all cells
    - U §7.5 every cell: one Active, ≤ 1 Candidate; token-budget check (A17)
    - U regression rule: 95 vs 97 → Active (case 38); 85 vs 97 → RolledBack (case 39)
    - I 0 critiques → NoRevisionNeeded (case 37); candidate exists → next proposal waits (case 40)
    - I activation does not rebuild nodes (case 41); sample excludes human-verified nodes (A16); fewer than 20 → use all; 0 → activate
  - Depends on: T11
  - Done when: listed cases pass; the next batch picks up the newly Active version

- [x] **T13 Upload new version and remove provenance**
  - Goal: C3 and C15 (P2, P3, P13): passage diff, a rebuild of only the changed passages, retirement and revival.
  - Cases: 6, 7, 8, 29
  - Files: `upload_new_version.py`, `source_document.py` (versions, `pending_version`), `remove_provenance.py`, `knowledge_node.py` (retire, revive), `relation.py` (retire), `start_batch.py` (changed passages only)
  - Tests:
    - U §7.1 Upload new version column, all cells
    - U §7.6 Remove provenance column and Retired row (revive, case 29); §7.7 Remove provenance and "endpoint retired" columns
    - I 2 changed + 1 removed passage → batch over 2, provenance removed (case 6)
    - I upload while Building → queued, then processed after settle (case 7); same hash → rejected (case 8)
  - Depends on: T12
  - Done when: listed cases pass

- [x] **T14 Delete document and cancel batch**
  - Goal: C4 and C20 (P14).
  - Cases: 9, 10, 11
  - Files: `delete_document.py`, `cancel_batch.py`, `batch.py`, `node_draft.py`, `edge_draft.py` (discard on cancel)
  - Tests:
    - U §7.1 Delete column; §7.2 Cancel column; §7.3 "Batch cancelled" column
    - I sole-provenance node → Retired along with its relations (case 9); shared node stays Active (case 10); delete while Building → Cancelled and open drafts Discarded (case 11)
    - E `DELETE /documents/{id}`
  - Depends on: T13
  - Done when: listed cases pass

- [x] **T15 Map input (Agent 3)**
  - Goal: C19: up to 5 Active roots ranked by facts, keywords, semantics and invariants, or NoMatch below 0.75.
  - Cases: 42, 43, 44, 45, 46, 47
  - Files: `mapping/domain/mapping_request.py`, `ports.py`, `mapping/application/map_input.py`, `mapping/infrastructure/*`, `graph/public.py` (`nearest_active_roots`, `keyword_match`), `api/mapping.py`
  - Tests:
    - U ≤ k candidates; Mapped ⇔ best ≥ 0.75 (cases 42, 43); immutable after resolve (§7.8 all cells); empty input rejected (case 46)
    - I merged node → root returned (case 44); retired never returned (case 45); empty graph → NoMatch with no candidates (case 47)
    - E `POST /map`
  - Depends on: T9 (needs merged roots; T13 is needed for the retired-node case 45)
  - Done when: listed cases pass

T15 is placed last only because case 45 needs retirement (T13). Its other cases can start right after T9.

## 8. Traceability

| Case | Task | Test |
|---|---|---|
| 1 | T1 | unit/intake/test_source_document, integration/intake/test_upload_document, e2e/test_upload |
| 2, 3 | T2 | integration/intake/test_upload_rules |
| 4 | T3, T4 | integration/intake/test_parse, integration/construction/test_construction_flow |
| 5 | T3 | unit/intake/test_source_document (Parse column), integration/intake/test_parse |
| 6, 7, 8 | T13 | unit/intake/test_source_document, integration/intake/test_versions_and_delete |
| 9, 10, 11 | T14 | integration/intake/test_versions_and_delete, e2e/test_api (delete) |
| 12–15, 18 | T5 | unit/construction/test_node_draft, integration/construction/test_construction_flow |
| 17 | T5 | integration/construction/test_construction_flow (outage) |
| 16, 19, 20 | T7 | unit/construction/test_node_draft, integration/construction/test_construction_flow |
| 21, 23, 24 | T10 | unit/construction/test_node_draft, integration/construction/test_review_edges_prompt, e2e/test_api |
| 22 | T10, T11 | integration/construction/test_review_edges_prompt (discard drops edges) |
| 25 | T8 | integration/graph/test_commit_and_link |
| 26, 27, 28, 30 | T9 | unit/graph/test_graph_domain, integration/graph/test_commit_and_link |
| 29 | T13 | unit/graph/test_graph_domain, integration/intake/test_versions_and_delete |
| 31–35 | T11 | unit/construction/test_edge_draft, unit/graph/test_graph_domain, integration/construction/test_review_edges_prompt, integration/graph/test_commit_and_link |
| 36–41 | T12 | unit/construction/test_batch_and_prompt, integration/construction/test_review_edges_prompt |
| 42–47 | T15 | unit/mapping/test_mapping_request, integration/mapping/test_map_input, e2e/test_api (map) |
| 48 | T6 | unit/construction/test_node_draft (veto), integration/construction/test_construction_flow |

**State × command coverage:** §7.1 → T3, T4, T13, T14 · §7.2 → T12, T14 · §7.3 → T5, T7, T10, T14 · §7.4 → T11 · §7.5 → T12 · §7.6 → T8, T9, T13 · §7.7 → T11, T13 · §7.8 → T15

**Invariant homes:**
- §5.1 → `source_document.py`
- §5.2 → `batch.py`
- §5.3 → `node_draft.py`
- §5.4 → `edge_draft.py`
- §5.5 → `agent1_prompt.py`
- §5.6 → `knowledge_node.py` and `union_find.py`
- §5.7 → `relation.py`
- §5.8 → `mapping_request.py`
- Each has unit tests in the task listed above.
