# Analysis: Adversarial three-agent knowledge graph (Builder, Verifier, Mapper)

Date: 2026-11-25 (updated after the planning round: A1–A11 confirmed, A2 changed, A5 baseline added)

Context `[confirmed]`: a green-field project. It is the document/knowledge layer planned for FRAME (it replaces chunk+FAISS RAG).

Tags: `[source]` = in the original request · `[confirmed]` = answered in the clarification rounds · `[assumed]` = default, not yet confirmed.

---

## 1. Goal and scope

**Goal.** Turn every source document into a verified knowledge graph and map any natural-language input to the right nodes in it.

- **Agent 1 (Generator).** Extracts knowledge as nodes and links them to nodes already in the graph, merging duplicates with a union algorithm. `[source]`
- **Agent 2 (Critic).** Checks every node against the original document, using BERTScore from a local Hugging Face model. It rejects drafts that don't match and improves Agent 1 by updating its system prompt. The two agents work adversarially. `[source]` `[confirmed]`
- **Agent 3 (Mapper).** Maps a natural-language input to existing nodes through facts, keywords, semantics (pgvector) and invariants. `[source]`

**In scope**
- Document intake and versioning, as far as it affects nodes
- Node and edge drafting, verification, retry and human review
- Versioning of the Agent 1 system prompt, with a regression guard
- Merging nodes (union-find) and linking relations
- Mapping natural-language input to nodes

**Out of scope** `[assumed]`
- UPPAAL / timed-automata generation and verification (FRAME's IR → UPPAAL path consumes Agent 3's output)
- Parsing and OCR quality of the source files
- UI, authentication and authorisation (one trusted curator/reviewer role)
- Training or fine-tuning any model `[confirmed]`
- Verifying Agent 3's mappings adversarially

---

## 2. Assumptions awaiting confirmation

### Blocking-level (all confirmed 2026-11-25)
| # | Rule | Value |
|---|---|---|
| A1 | Maximum attempts per node draft before it is held out | **3** `[confirmed]` |
| A2 | Acceptance rule | A node draft is accepted only if BERTScore passes (raw P ≥ 0.90 and R ≥ 0.90) **and** Agent 2's LLM critique finds no contradiction (e.g. a flipped number or negation). The critique **can veto** a passing score. `[confirmed, changed]` |
| A3 | Where Agent 2 searches for the supporting span | Only inside the **same document version**; best contiguous window of 1–3 sentences; none found → rejected as *unsupported* `[confirmed]` |
| A4 | Merge threshold | pgvector cosine **≥ 0.85** against existing root nodes, then LLM confirmation `[confirmed]` |
| A5 | Regression guard for a new prompt version | Re-run the **same 20** accepted (agent-verified) nodes under **both** the Active and the Candidate prompt; roll back if the Candidate's pass rate is more than **5 points** below the Active one's `[confirmed]` |
| A6 | Agent 3 parameters | **k = 5** candidates; **No match** when the best combined score is **< 0.75** `[confirmed]` |
| A7 | Edge drafts that still fail after 3 attempts | **Dropped** and logged; no human review for edges `[confirmed]` |
| A8 | Undoing a merge (split) | **Not supported** `[confirmed]` |
| A9 | Commits to the graph | **Serialised** through one writer `[confirmed]` |
| A10 | Retired node gets a new accepted draft that matches it | **Revived** (Retired → Active) `[confirmed]` |
| A11 | Facts on a node | Each fact is tied to its provenance; removed with its last provenance `[confirmed]` |

### Non-blocking
| # | Assumption | Default |
|---|---|---|
| A12 | BERTScore model | Local `microsoft/deberta-xlarge-mnli`. The 0.90 bar is model-dependent and needs calibrating on a labelled sample. |
| A13 | Uploading identical content again (same hash) | Rejected as a duplicate |
| A14 | Re-upload while a batch is still running | Queued until the current batch settles |
| A15 | LLM, embedding or BERT model unavailable | The attempt is not consumed. Retry with backoff. Each verification is idempotent per attempt id. |
| A16 | Human-approved nodes | Excluded from the regression sample, because they never passed the score |
| A17 | Prompt size | A candidate prompt over the token budget must consolidate its rules before activation |
| A18 | How Agent 3 weights its four signals | Equal weights (design detail, decided later) |
| A19 | Uploading a deleted document again | Treated as a new document |

---

## 3. Ubiquitous language

| Term | Definition | Source | Problem |
|---|---|---|---|
| Source document | A file the curator ingests. It has one or more versions. | source | none |
| Document version | One immutable snapshot of a document's content, split into passages | assumed | none |
| Passage | A sentence-level segment of a document version, the unit Agent 2 searches when retrieving a span | assumed | none |
| Knowledge node (node) | A concept or entity that holds facts, keywords and invariants, with provenance | source + confirmed | resolved: a node is an entity that holds facts, not a single fact |
| Fact | One statement about a node, tied to one provenance | source | none |
| Keyword | A lexical term that identifies a node | source | none |
| Invariant | The **variables or requirements** a node defines, or that an input references. Used as a matching signal by Agent 3. Not the timed-automata meaning. | confirmed | resolved |
| Relation (edge) | A typed, directed link between two root nodes, with provenance | source | none |
| Provenance | (document version, passage) that supports a fact or relation | assumed | none |
| Knowledge page | The rendered markdown view of one node and its relations. A derived read model that is not verified itself. **Not built in this release** `[confirmed]`. | source | resolved: the "page" ambiguity. Agent 2 verifies nodes, not pages. |
| Node draft | Agent 1's proposed node from one batch, before acceptance | confirmed | none |
| Edge draft | Agent 1's proposed relation, before acceptance | confirmed | none |
| Attempt | One generation of a draft plus its verification result | confirmed | none |
| Supporting span | The passage window that **Agent 2 retrieves itself** to grade a draft | confirmed | none |
| Verification score | BERTScore precision (P) and recall (R), raw, of the draft's facts against the supporting span | confirmed | none |
| Acceptance threshold | P ≥ 0.90 **and** R ≥ 0.90, and no *contradiction* critique | confirmed | none |
| Critique | Agent 2's natural-language reason for a rejection. Kinds: *unsupported*, *low precision* (invented content), *low recall* (omitted content), *contradiction* (a number, negation or condition differs from the span; vetoes a passing score). | source + confirmed | none |
| Held-out | A node draft that failed every attempt. It is not in the graph and waits for review. | confirmed | none |
| Human-verified | A node a reviewer force-approved without passing the score | confirmed | none |
| Construction batch | All drafting for one document version, run under one prompt version | confirmed | none |
| Agent 1 prompt version | A versioned system prompt for Agent 1. Updated from the critiques of a batch. | confirmed | none |
| Regression check | Re-running a sample of accepted nodes with a candidate prompt before activating it | confirmed | none |
| Merge (union) | Declaring two nodes the same. The absorbed node points to a root (union-find). | source + confirmed | resolved: merge (same) and link (related) are separate operations |
| Root node | The representative of a merged set (`find(x)`) | assumed | none |
| Retired node | A node with no remaining provenance. Kept for history, never returned by Agent 3. | confirmed | none |
| Mapping request | One natural-language input sent to Agent 3, and its result | source | none |
| Candidate | A root node Agent 3 ranks for a request, with its score breakdown | confirmed | none |
| No match | The result when the best candidate is below the mapping threshold. The nearest candidates are still returned. | confirmed | none |

**Actors:**
- Curator (human, uploads and deletes documents)
- Reviewer (human, handles held-out nodes)
- Generator (Agent 1)
- Critic (Agent 2)
- Mapper (Agent 3)
- Caller (a user or the FRAME pipeline sending input to Agent 3)
- System (policies and schedules)

---

## 4. Bounded contexts and context map

| Context | Type | Responsibility |
|---|---|---|
| **Document Intake** | supporting | Holds documents, versions and passages. Detects which passages changed between versions. |
| **Graph Construction** | core | The adversarial Generator ↔ Critic loop: drafts, attempts, critiques, batches, prompt versions, review |
| **Knowledge Graph** | core | The committed nodes and relations, union-find merges, provenance, retirement |
| **Node Mapping** | core | Turns natural-language input into ranked candidate nodes |
| **Semantic Services** | generic | Embeddings and pgvector search, BERTScore (local Hugging Face model), LLM gateway. Behind interfaces. |

**Context map**
- **Intake → Construction** (upstream → downstream). Events cross the boundary: `DocumentParsed` and `NewVersionUploaded(changed passages)`. The passages are read by retrieving spans.
- **Intake → Knowledge Graph.** Event `PassagesRemoved` (when a document is re-uploaded or deleted) → provenance is removed.
- **Construction → Knowledge Graph.** Events `NodeDraftAccepted`, `NodeDraftHumanApproved` and `EdgeDraftAccepted` cross the boundary, carrying the draft data. The Graph decides whether to create or merge.
- **Knowledge Graph → Construction.** Construction reads root nodes to propose edges to existing nodes and to sample nodes for the regression check.
- **Knowledge Graph → Node Mapping.** Mapping reads Active root nodes and their embeddings. It never writes.
- **Semantic Services** is used by Construction, Knowledge Graph and Mapping (shared kernel interface, open host).

---

## 5. Aggregates: structure, states, invariants

### 5.1 SourceDocument (Document Intake)
- **Root:** SourceDocument (id)
- **Inside:** DocumentVersion (number, content hash), with Passage entities (id, text, position)
- **States:** Uploaded → Parsed → Building → Built; any state → Deleted
- **Invariants**
  - Exactly one current version
  - A new version's hash differs from the current one (A13)
  - Passage ids are stable within a version
  - A Deleted document accepts no command (A19)

### 5.2 ConstructionBatch (Graph Construction)
- **Root:** ConstructionBatch (id)
- **Holds:** document version, the passages in scope (all of them, or only the changed ones), the prompt version used, the ids of its node and edge drafts, and the critiques collected
- **States:** Running → Settled → Closed; also Cancelled
- **Invariants**
  - The whole batch runs under **one** prompt version `[confirmed]`. Critiques reach retries through the attempt input, not the system prompt.
  - Settled only when every draft is in a terminal state
  - At most one Running batch per document (A14)

### 5.3 NodeDraft (Graph Construction)
- **Root:** NodeDraft (id)
- **Holds:** batch id and a candidate (name, type, facts, keywords, invariants)
- **Attempts[]:** each attempt stores its number, candidate content, retrieved supporting span, P, R, and critique
- **States:**
  - Generated → Accepted
  - Generated → Rejected → Generated (next attempt)
  - On the last attempt: Generated → HeldOut → HumanApproved or Discarded
  - From Generated or Rejected: Discarded (batch cancelled)
- **Invariants**
  - At most 3 attempts (A1)
  - Only one attempt is open at a time
  - Accepted ⇔ the latest attempt has a retrieved span **and** P ≥ 0.90 **and** R ≥ 0.90 **and** no *contradiction* critique `[confirmed]`
  - The span is retrieved by Agent 2, never supplied by Agent 1 `[confirmed]`
  - HumanApproved only from HeldOut `[confirmed]`

### 5.4 EdgeDraft (Graph Construction)
- **Root:** EdgeDraft (id)
- **Holds:**
  - source and target, each either a NodeDraft or an existing root node
  - relation type
  - attempts[], each with the retrieved span, the critique and a verdict
- **States:** Proposed (waiting for endpoints) → Ready → Accepted. Ready → Rejected → Ready. Proposed or Rejected → Dropped.
- **Invariants**
  - Verified only when both endpoints are accepted, human-approved or existing nodes
  - Verdict comes from Agent 2's LLM critique against a span it retrieved itself (no BERTScore) `[confirmed]`
  - At most 3 attempts. After that, Dropped (A7).
  - An endpoint is Discarded → Dropped

### 5.5 Agent1Prompt (Graph Construction)
- **Root:** Agent1Prompt (singleton id)
- **Inside:** PromptVersion (number, text, rules[], originating batch, regression result)
- **Version states:** Candidate → Active → Superseded; Candidate → RolledBack
- **Invariants**
  - Exactly one Active version
  - At most one Candidate at a time
  - A Candidate becomes Active only after passing the regression check (A5) `[confirmed]`
  - A new Candidate is proposed only when its batch closes `[confirmed]`

### 5.6 KnowledgeNode (Knowledge Graph)
- **Root:** KnowledgeNode (id)
- **Holds:**
  - canonical name, type, aliases[]
  - facts[], each with its provenance
  - keywords[], invariants[]
  - embedding
  - verification kind (agent-verified or human-verified)
  - `mergedInto` (parent pointer)
- **States:** Active, Merged, Retired
- **Invariants**
  - An Active node has ≥ 1 live provenance
  - A Merged node's `find()` resolves to an Active root
  - A Merged node holds no facts of its own (all moved to the root)
  - Its embedding reflects its current facts
  - A Retired node is never a mapping candidate
  - Splitting a merge is not supported (A8)

### 5.7 Relation (Knowledge Graph)
- **Root:** Relation (id)
- **Holds:** (source, type, target), stored as ids and resolved through `find()`; provenance[]
- **States:** Active, Retired
- **Invariants**
  - No two Active relations share the same (find(source), type, find(target))
  - Both endpoints resolve to Active roots
  - If a merge turns a relation into a self-loop, the relation is Retired `[assumed]`
  - An Active relation has ≥ 1 provenance

### 5.8 MappingRequest (Node Mapping)
- **Root:** MappingRequest (id)
- **Holds:**
  - input text
  - extracted signals (facts, keywords, invariants = variables and requirements, embedding)
  - candidates[] (root node, combined score, per-signal scores)
  - result
- **States:** Received → Mapped | NoMatch
- **Invariants**
  - At most k = 5 candidates (A6)
  - Every candidate is an Active root at the time of mapping
  - Mapped ⇔ the best combined score ≥ 0.75
  - NoMatch still lists the nearest candidates `[confirmed]`
  - Immutable once resolved

### Cross-aggregate rules (policies, eventually consistent)
| Rule | Why it is a policy |
|---|---|
| **Merge (union)** touches two KnowledgeNodes: the absorbed node becomes Merged and the root absorbs its facts and provenance. | Two aggregates. Kept safe by serialised graph commits (A9). |
| Prompt regression check reads nodes from the Graph and writes to Agent1Prompt. | Reads another context |
| Removing passages removes provenance across many nodes and relations | One event fans out to many aggregates |

---

## 6. Commands, events and policies

| # | Actor | Command | Aggregate | Event(s) |
|---|---|---|---|---|
| C1 | Curator | Upload document | SourceDocument | DocumentUploaded |
| C2 | System | Parse document | SourceDocument | DocumentParsed · ParseFailed |
| C3 | Curator | Upload new version | SourceDocument | NewVersionUploaded, ChangedPassagesDetected, PassagesRemoved |
| C4 | Curator | Delete document | SourceDocument | DocumentDeleted, PassagesRemoved |
| C5 | System | Start batch | ConstructionBatch | BatchStarted (with prompt version) |
| C6 | Agent 1 | Generate drafts | NodeDraft, EdgeDraft | NodeDraftGenerated, EdgeDraftProposed |
| C7 | Agent 2 | Verify node draft | NodeDraft | NodeDraftAccepted · NodeDraftRejected(critique) · NodeDraftHeldOut |
| C8 | Agent 1 | Revise node draft | NodeDraft | NodeDraftRevised (back to Generated) |
| C9 | Reviewer | Approve held-out node | NodeDraft | NodeDraftHumanApproved |
| C10 | Reviewer | Discard held-out node | NodeDraft | NodeDraftDiscarded |
| C11 | Agent 2 | Verify edge draft | EdgeDraft | EdgeDraftAccepted · EdgeDraftRejected · EdgeDraftDropped |
| C12 | Agent 1 | Revise edge draft | EdgeDraft | EdgeDraftRevised |
| C13 | System | Commit node | KnowledgeNode | NodeCreated · NodesMerged + FactsAbsorbed · NodeRevived |
| C14 | System | Link relation | Relation | RelationLinked · RelationProvenanceAdded |
| C15 | System | Remove provenance | KnowledgeNode, Relation | ProvenanceRemoved · NodeRetired · RelationRetired |
| C16 | System | Settle batch | ConstructionBatch | BatchSettled |
| C17 | Agent 2 | Propose prompt revision | Agent1Prompt | PromptRevisionProposed · NoRevisionNeeded |
| C18 | System | Run regression check | Agent1Prompt | PromptVersionActivated · PromptVersionRolledBack |
| C19 | Caller | Map input | MappingRequest | InputMapped · NoMatchFound |
| C20 | System | Cancel batch | ConstructionBatch, drafts | BatchCancelled, NodeDraftDiscarded… |

**Policies**
- P1. Whenever **DocumentParsed** → Start batch over all passages (C5).
- P2. Whenever **ChangedPassagesDetected** → once no batch is running, start a batch over only the changed passages (C5).
- P3. Whenever **PassagesRemoved** → remove that provenance from every node and relation (C15).
- P4. Whenever **NodeDraftGenerated / NodeDraftRevised** → Agent 2 verifies it (C7).
- P5. Whenever **NodeDraftRejected** and attempts < 3 → Agent 1 revises with the critique (C8).
- P6. Whenever **NodeDraftAccepted / NodeDraftHumanApproved** → Commit node (C13): query pgvector for roots with cosine ≥ 0.85, ask the LLM to confirm each, then merge into the confirmed root or create a node.
- P7. Whenever both endpoints of an **EdgeDraft** are committed → Agent 2 verifies the edge (C11). If an endpoint is discarded → the edge is dropped.
- P8. Whenever **EdgeDraftRejected** and attempts < 3 → Agent 1 revises it (C12).
- P9. Whenever **EdgeDraftAccepted** → Link relation (C14).
- P10. Whenever **NodesMerged** → re-embed the root. Relations follow lazily through `find()`. A duplicate triple keeps one relation and gains provenance; a self-loop is retired.
- P11. Whenever every draft in a batch is terminal → Settle batch (C16) → Agent 2 merges the batch's critiques into a candidate prompt (C17).
- P12. Whenever **PromptRevisionProposed** → Run regression check (C18). It takes effect from the next batch.
- P13. Whenever the last provenance of a node is removed → NodeRetired → its relations are retired.
- P14. Whenever **DocumentDeleted** while a batch is running → Cancel batch (C20).

---

## 7. State × command tables

✔ = allowed → new state, event · ✗ = rejected → reason

### 7.1 SourceDocument
| State | Parse (C2) | Start batch (C5) | Upload new version (C3) | Delete (C4) |
|---|---|---|---|---|
| Uploaded | ✔ → Parsed, DocumentParsed / stay Uploaded, ParseFailed (retry allowed) | ✗ not parsed | ✗ parse in progress; the curator retries after it ends | ✔ → Deleted, DocumentDeleted |
| Parsed | ✗ already parsed | ✔ → Building, BatchStarted | ✔ → Uploaded (v+1), NewVersionUploaded | ✔ → Deleted |
| Building | ✗ | ✗ batch already running | ✔ queued; v+1 is processed after BatchSettled (A14) | ✔ → Deleted, batch cancelled (P14) |
| Built | ✗ | ✗ nothing pending | ✔ → Uploaded (v+1), changed-passage diff | ✔ → Deleted, PassagesRemoved |
| Deleted | ✗ deleted | ✗ deleted | ✗ upload as a new document (A19) | ✗ already deleted |

### 7.2 ConstructionBatch
| State | Settle (C16) | Propose prompt revision (C17) | Cancel (C20) |
|---|---|---|---|
| Running | ✔ → Settled, only when every draft is terminal; otherwise ✗ drafts open | ✗ batch not settled | ✔ → Cancelled, open drafts discarded |
| Settled | ✗ already settled | ✔ → Closed, PromptRevisionProposed / NoRevisionNeeded | ✗ results already committed |
| Closed | ✗ | ✗ one proposal per batch | ✗ |
| Cancelled | ✗ | ✗ cancelled batches propose nothing | ✗ already cancelled |

### 7.3 NodeDraft
| State | Verify (C7) | Revise (C8) | Approve (C9) | Discard (C10) | Batch cancelled (C20) |
|---|---|---|---|---|---|
| Generated | ✔ → Accepted (span found, P,R ≥ 0.90, no contradiction) / → Rejected (attempt < 3) / → HeldOut (attempt = 3) | ✗ not verified yet | ✗ only held-out drafts | ✗ only held-out drafts | ✔ → Discarded |
| Rejected | ✗ waiting for revision | ✔ → Generated (attempt+1), NodeDraftRevised | ✗ | ✗ | ✔ → Discarded |
| Accepted | ✗ final | ✗ final | ✗ | ✗ | ✗ already committed |
| HeldOut | ✗ attempts exhausted | ✗ attempts exhausted | ✔ → HumanApproved | ✔ → Discarded | ✔ → Discarded |
| HumanApproved | ✗ final | ✗ | ✗ already approved | ✗ already committed | ✗ |
| Discarded | ✗ | ✗ | ✗ | ✗ | ✗ |

### 7.4 EdgeDraft
| State | Endpoints committed (P7) | Verify (C11) | Revise (C12) | Endpoint discarded |
|---|---|---|---|---|
| Proposed | ✔ → Ready | ✗ endpoints not committed | ✗ | ✔ → Dropped |
| Ready | ✗ already ready | ✔ → Accepted / → Rejected (attempt < 3) / → Dropped (attempt = 3) | ✗ not verified | ✔ → Dropped |
| Rejected | ✗ | ✗ waiting for revision | ✔ → Ready (attempt+1) | ✔ → Dropped |
| Accepted | ✗ | ✗ final | ✗ | ✗ already linked; the graph handles retirement |
| Dropped | ✗ | ✗ | ✗ | ✗ |

### 7.5 Agent1Prompt (per version)
| Version state | Propose (C17) | Regression check (C18) |
|---|---|---|
| (none Candidate) | ✔ creates a Candidate | ✗ no candidate |
| Candidate | ✗ a candidate already exists | ✔ → Active (previous → Superseded) if the drop is ≤ 5 points / → RolledBack |
| Active | ✔ creates a new Candidate alongside it | ✗ already active |
| Superseded | ✗ | ✗ |
| RolledBack | ✗ | ✗ |

### 7.6 KnowledgeNode
| State | Absorb facts (C13) | Merge into root (C13) | Remove provenance (C15) | Split (undo merge) | Be a mapping candidate |
|---|---|---|---|---|---|
| Active | ✔ stays Active, FactsAbsorbed, re-embedded | ✔ → Merged, NodesMerged (facts and provenance move to the root) | ✔ stays Active / → Retired if it was the last, NodeRetired | ✗ not supported (A8) | ✔ |
| Merged | ✔ redirected to `find()` root | ✗ operate on the root | ✔ redirected to root (provenance moved on merge) | ✗ not supported | ✗ the root is returned instead |
| Retired | ✔ → Active, NodeRevived (A10) | ✗ retired | ✗ no provenance left | ✗ | ✗ |

### 7.7 Relation
| State | Link same triple (C14) | Remove provenance (C15) | Endpoint retired | Endpoints merged into one |
|---|---|---|---|---|
| Active | ✔ stays Active, RelationProvenanceAdded | ✔ stays Active / → Retired if last | ✔ → Retired | ✔ → Retired (self-loop) |
| Retired | ✔ → Active (re-linked with new provenance) | ✗ | ✗ already retired | ✗ already retired |

### 7.8 MappingRequest
| State | Map (C19) |
|---|---|
| Received | ✔ → Mapped (best ≥ 0.75), InputMapped / → NoMatch, NoMatchFound |
| Mapped | ✗ immutable; send a new request |
| NoMatch | ✗ immutable; send a new request |

---

## 8. Dimension sweep (per command)

| Command | Actor | Preconditions | Input | Quantity | Time | Concurrency | Failure | Reversal | Side effects | History |
|---|---|---|---|---|---|---|---|---|---|---|
| C1 Upload | Curator only | none | empty file → rejected; same hash as an existing doc → rejected (A13) | 1 per call | n/a | double submit → second one rejected as duplicate | storage down → not created | delete (C4) | parse triggered | upload kept |
| C2 Parse | System | Uploaded | unreadable → ParseFailed | n/a | n/a | one parse per version | ParseFailed, retry allowed | n/a | P1 | n/a |
| C3 New version | Curator | not Deleted; no parse in progress | same hash → rejected | 1 | queued while Building (A14) | two uploads in a row → the last one wins in the queue | as C1 | upload the previous content again | diff → P2, P3 | all versions kept |
| C4 Delete | Curator | not Deleted | n/a | 1 | any time | while Building → batch cancelled | retried until done | ✗ (upload again as a new doc) | P3, P14 | document kept as Deleted |
| C5 Start batch | System | Parsed, or a version is queued | passages in scope | all, or only changed | uses the Active prompt at start | one Running batch per doc | n/a | cancel (C20) | C6 | batch record kept |
| C6 Generate | Agent 1 | batch Running | passages in scope | 0 drafts → batch settles at once | n/a | drafts from different batches may describe the same concept → resolved at commit (A9) | LLM down → retry, no attempt consumed (A15) | n/a | P4 | each attempt stored |
| C7 Verify node | Agent 2 | draft Generated | facts must not be empty → rejected *unsupported* | 1 draft | n/a | one open attempt per draft | scorer or LLM down → retry, idempotent per attempt id | n/a | P5 / P6 / review queue | span, P, R and critique stored per attempt |
| C8 Revise | Agent 1 | Rejected, attempt < 3 | critique attached | attempt ≤ 3 | n/a | n/a | as C6 | n/a | P4 | stored |
| C9 Approve | Reviewer | HeldOut | the reviewer may edit before approving | 1 | no deadline `[assumed]` | two reviewers → first wins, second rejected | n/a | ✗ (the node can later lose provenance and retire) | P6, tagged human-verified | reviewer and time stored |
| C10 Discard | Reviewer | HeldOut | n/a | 1 | no deadline | first wins | n/a | ✗ | edges dropped (P7) | stored |
| C11 Verify edge | Agent 2 | Ready | both endpoints committed | 1 | n/a | one open attempt | as C7 | n/a | P8 / P9 | stored |
| C12 Revise edge | Agent 1 | Rejected, attempt < 3 | critique | ≤ 3 | n/a | n/a | as C6 | n/a | C11 | stored |
| C13 Commit node | System | draft Accepted or HumanApproved | candidate content | 0..n confirmed matches; with more than one, merge into the highest-cosine root `[assumed]` | n/a | serialised writer (A9) | DB down → retry, idempotent per draft id | ✗ split not supported | P10, re-embed | merge history kept (parent pointers) |
| C14 Link relation | System | EdgeDraft Accepted | endpoints resolved through `find()` | duplicate triple → provenance added | n/a | serialised | retry, idempotent | retired through C15 | n/a | provenance kept |
| C15 Remove provenance | System | PassagesRemoved | passage ids | many nodes at once | n/a | serialised | retry | a new version can bring it back (C13 revive) | P13 | node kept as Retired |
| C16 Settle | System | all drafts terminal | n/a | n/a | n/a | n/a | n/a | n/a | P11 | stored |
| C17 Propose prompt | Agent 2 | batch Settled | the batch's critiques | 0 critiques → NoRevisionNeeded | n/a | one Candidate at a time; a later batch waits | LLM down → retry | rollback (C18) | P12 | every version kept |
| C18 Regression | System | a Candidate exists | the same 20 agent-verified nodes run under Active and Candidate (A5, A16) | fewer than 20 available → use all; 0 → activate without a check `[assumed]` | effective from the next batch | n/a | scorer down → stays Candidate, retry | RolledBack | n/a | result stored on the version |
| C19 Map | Caller | ≥ 1 Active node, otherwise NoMatch | empty input → rejected | k ≤ 5 | reads the graph as it is at that moment | read-only, no conflict | embedder down → request fails, retry safe | n/a (immutable) | none | request and candidates logged |
| C20 Cancel | System | batch Running | n/a | n/a | n/a | n/a | n/a | ✗ | open drafts discarded | stored |

---

## 9. Case list (given / when / then)

### C1 Upload document
1. **Given** no document with hash H. **When** the curator uploads a file with hash H. **Then** DocumentUploaded and the document is Uploaded.
2. **Given** a document with hash H exists. **When** the curator uploads hash H again. **Then** it is rejected as a duplicate.
3. **Given** an empty file. **When** it is uploaded. **Then** it is rejected.

### C2 Parse
4. **Given** an Uploaded document. **When** parsing succeeds. **Then** it becomes Parsed with passages, and a batch starts (P1).
5. **Given** an Uploaded document. **When** parsing fails. **Then** ParseFailed, the document stays Uploaded, and a retry is allowed.

### C3 Upload new version
6. **Given** a Built document. **When** a version with 2 changed passages and 1 removed passage is uploaded. **Then** a batch runs over only the 2 changed passages, and the provenance on the removed passage is removed.
7. **Given** a document that is Building. **When** a new version is uploaded. **Then** it is queued and processed after BatchSettled.
8. **Given** a Built document. **When** content identical to the current version is uploaded. **Then** it is rejected.

### C4 Delete document
9. **Given** a Built document whose node N has provenance only from this document. **When** the document is deleted. **Then** N is Retired and N's relations are Retired.
10. **Given** node M has provenance from this document and from another document. **When** this document is deleted. **Then** M stays Active and only that provenance is removed.
11. **Given** a document that is Building. **When** it is deleted. **Then** the batch is Cancelled and its open drafts are Discarded.

### C7 Verify node draft
12. **Given** draft D on attempt 1. **When** Agent 2 retrieves a span and scores P = 0.93, R = 0.91. **Then** D is Accepted.
13. **Given** draft D on attempt 1. **When** P = 0.95 and R = 0.86. **Then** D is Rejected with critique *low recall*.
14. **Given** draft D on attempt 1. **When** P = 0.84 and R = 0.92. **Then** D is Rejected with critique *low precision*.
15. **Given** draft D. **When** Agent 2 finds no supporting passage in the document version. **Then** D is Rejected with critique *unsupported*.
16. **Given** draft D on attempt 3. **When** it scores below the threshold. **Then** D is HeldOut and enters the review queue, and it is not committed.
17. **Given** draft D. **When** the BERTScore model is unavailable. **Then** the attempt is not consumed and verification is retried.
18. **Given** draft D on attempt 1. **When** Agent 1 proposes a span itself. **Then** the span is ignored, and Agent 2 grades against the span it retrieved.
48. **Given** draft D with P = 0.94, R = 0.93 whose fact says "timeout ≥ 5 s" while the span says "timeout ≤ 5 s". **When** Agent 2 verifies it. **Then** D is Rejected with critique *contradiction* (the veto overrides the passing score).

### C8 Revise
19. **Given** D Rejected on attempt 1 with a critique. **When** Agent 1 revises. **Then** attempt 2 is Generated under the same system prompt, with the critique in its input.
20. **Given** D is Generated. **When** a revise is requested. **Then** it is rejected (not verified yet).

### C9 / C10 Review
21. **Given** D is HeldOut. **When** the reviewer approves it. **Then** D is HumanApproved and the node is committed tagged human-verified.
22. **Given** D is HeldOut. **When** the reviewer discards it. **Then** D is Discarded and edges to D are Dropped.
23. **Given** D is Accepted. **When** the reviewer tries to approve it. **Then** it is rejected (only held-out drafts can be approved).
24. **Given** two reviewers act on D at the same time. **When** both act. **Then** the first action wins and the second is rejected.

### C13 Commit node (union)
25. **Given** an accepted draft "User session" and no root with cosine ≥ 0.85. **When** it is committed. **Then** NodeCreated.
26. **Given** a root "Session" with cosine 0.91 and the LLM confirms they are the same. **When** the draft is committed. **Then** NodesMerged: the facts and provenance join "Session" and the root is re-embedded.
27. **Given** cosine 0.91 but the LLM says they differ. **When** the draft is committed. **Then** NodeCreated (no merge).
28. **Given** two batches commit drafts of the same new concept at the same time. **When** both are committed. **Then** the serialised writer creates one node and merges the second into it.
29. **Given** a Retired node R and a new accepted draft matching R. **When** it is committed. **Then** R is revived as Active.
30. **Given** node A was merged into B. **When** a relation points to A. **Then** it resolves to B through `find()`.

### C11 / C14 Edges
31. **Given** an edge draft whose endpoints are both committed. **When** Agent 2's critique supports it against a span it retrieved. **Then** RelationLinked.
32. **Given** an edge draft rejected 3 times. **When** the third attempt fails. **Then** it is Dropped and logged.
33. **Given** an edge draft whose target draft is Discarded. **When** the discard happens. **Then** the edge is Dropped.
34. **Given** relation (A, uses, B) exists. **When** the same triple is linked from another document. **Then** provenance is added and no duplicate is created.
35. **Given** relation (A, uses, B). **When** A is merged into B. **Then** the relation is Retired as a self-loop.

### C17 / C18 Prompt evolution
36. **Given** a batch Settled with 4 critiques. **When** Agent 2 proposes a revision. **Then** a Candidate version exists, and the Active prompt is unchanged during the batch.
37. **Given** a batch Settled with 0 critiques. **When** it closes. **Then** NoRevisionNeeded.
38. **Given** a Candidate where 20 sampled accepted nodes pass at 95%. **When** the regression check runs (the Active prompt scores 97% on the same sample). **Then** it becomes Active (a 2-point drop is within 5).
39. **Given** a Candidate where the sample passes at 85%, against 97% for the Active prompt on the same sample. **When** the regression check runs. **Then** it is RolledBack and the old version stays Active.
40. **Given** a Candidate exists. **When** another batch settles. **Then** that batch's proposal waits until the current Candidate is resolved.
41. **Given** a new version is activated. **When** it is activated. **Then** nodes that were already accepted are not rebuilt.

### C19 Map input
42. **Given** Active nodes. **When** the input "the timeout of the login request must be under 5 s" is mapped. **Then** up to 5 candidates are ranked with per-signal scores (facts, keywords, semantics, invariants = variables like `timeout` and requirements), with status Mapped if the best ≥ 0.75.
43. **Given** the best candidate scores 0.62. **When** the input is mapped. **Then** NoMatch, returned with the nearest candidates.
44. **Given** node A was merged into B. **When** the input matches A's former facts. **Then** B is returned, never A.
45. **Given** a Retired node. **When** the input matches it exactly. **Then** the node is not returned.
46. **Given** an empty input. **When** it is mapped. **Then** it is rejected.
47. **Given** the graph has no Active nodes. **When** an input is mapped. **Then** NoMatch with no candidates.

---

## 10. Open non-blocking questions

1. **Calibrating BERTScore:** the 0.90 bar is not portable across models. Label about 50 node/span pairs as correct or incorrect and check that 0.90 separates them with the chosen local model (A12).
2. **"Invariants":** the definition recorded is "variables or requirements" that a node defines or an input references. Should they be extracted as their own node types (Variable, Requirement) so FRAME's timed-automata step can consume them directly?
3. **Signal weights in Agent 3:** equal for now (A18). Could be tuned from a labelled set of mappings later.
4. **Review queue SLA:** is there a deadline, or any escalation, for held-out nodes?
5. **Relation types:** is there a fixed vocabulary (e.g. *uses*, *part-of*, *triggers*, *constrains*), or are types free text?
6. **Agent 3 feedback:** should a caller be able to confirm or correct a mapping, so the mapping thresholds improve over time?

Decided while building (plan §3 G4–G8), to confirm:

7. **HeldOut and settling:** a held-out draft is not terminal, so its batch settles (and the document becomes Built) only after review. The alternative is to settle without it.
8. **Mapping is asynchronous:** `POST /map` returns a Received request and the worker resolves it, because the API loads no model (plan D7).
9. **Changed passages:** a passage is the same across versions when its sentence text is identical; diffs are taken against the last built version.
10. **Fact provenance:** a fact verified against a multi-sentence span is removed when any sentence of that span is removed.
11. **Approve without a span:** approval is refused when no attempt found a supporting span, since the node would have no provenance.
