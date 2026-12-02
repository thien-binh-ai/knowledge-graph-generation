"""Every threshold from analysis §2 is a setting (env var), read through this module so tests can patch it."""

import os
from pathlib import Path


def _load_dotenv_if_present() -> None:
    env_path = Path(".env")
    if env_path.exists():
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k, v = k.strip(), v.strip()
                        if k and k not in os.environ:
                            os.environ[k] = v
        except Exception:
            pass


_load_dotenv_if_present()


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql+psycopg:///kg")

MAX_ATTEMPTS = int(_f("KG_MAX_ATTEMPTS", 3))  # A1, A7
AUTO_APPROVE = os.environ.get("KG_AUTO_APPROVE", "false").lower() in ("true", "1", "yes")  # Auto approve held-out drafts without human review
GENERATE_CHUNK = int(_f("KG_GENERATE_CHUNK", 30))  # passages per Agent 1 call; one reply cannot cover a whole PDF
GENERATE_PARALLEL = int(_f("KG_GENERATE_PARALLEL", 6))  # Agent 1 calls in flight per batch after the first chunk
BERT_MIN_P = _f("KG_BERT_MIN_P", 0.90)  # A2
BERT_MIN_R = _f("KG_BERT_MIN_R", 0.90)  # A2
SPAN_MAX_SENTENCES = 3  # A3
SPAN_MIN_COSINE = _f("KG_SPAN_MIN_COSINE", 0.5)  # A3: best window below this → "unsupported"
MERGE_MIN_COSINE = _f("KG_MERGE_MIN_COSINE", 0.85)  # A4
JUDGE_PARALLEL = int(_f("KG_JUDGE_PARALLEL", 8))  # merge-judge calls in flight per commit, one per candidate node
# A candidate node with the very same name (qualifier included) is merged without a judge call
JUDGE_EXACT_NAME = os.environ.get("KG_JUDGE_EXACT_NAME", "true").lower() in ("true", "1", "yes")
REGRESSION_SAMPLE = int(_f("KG_REGRESSION_SAMPLE", 20))  # A5
REGRESSION_MAX_DROP = _f("KG_REGRESSION_MAX_DROP", 5.0)  # A5, in percentage points
MAP_K = int(_f("KG_MAP_K", 5))  # A6
MAP_MIN_SCORE = _f("KG_MAP_MIN_SCORE", 0.75)  # A6
PROMPT_TOKEN_BUDGET = int(_f("KG_PROMPT_TOKEN_BUDGET", 4000))  # A17
MAP_WEIGHTS = {  # A18: equal by default
    s: _f(f"KG_MAP_WEIGHT_{s.upper()}", 1.0) for s in ("facts", "keywords", "semantics", "invariants")
}

BERT_MODEL = os.environ.get("KG_BERT_MODEL", "microsoft/deberta-xlarge-mnli")  # A12
BERT_DEVICE = os.environ.get("KG_BERT_DEVICE", "auto")  # auto | cuda | mps | cpu
EMBED_MODEL = os.environ.get("KG_EMBED_MODEL", "intfloat/multilingual-e5-base")  # D8
EMBED_DIM = 768  # D8: the vector(768) columns depend on it
LLM_PROVIDER = os.environ.get("KG_LLM_PROVIDER", "anthropic")  # anthropic | openai (any compatible endpoint)
CLAUDE_MODEL = os.environ.get("KG_CLAUDE_MODEL", "claude-opus-5.5")
CLAUDE_EFFORT = os.environ.get("KG_CLAUDE_EFFORT", "low")  # low | medium | high | xhigh | max; low: ~30-100 s calls at medium
# Agent 2's contradiction and edge checks, prompt proposals and the merge judge: short judgements, so a faster model
CHECK_CLAUDE_MODEL = os.environ.get("KG_CHECK_CLAUDE_MODEL", "claude-sonnet-5.5")
# Agent 2's relation checks (round 1 and the review debate); separate from Agent 1's model
CRITIC_CLAUDE_MODEL = os.environ.get("KG_CRITIC_CLAUDE_MODEL", "claude-opus-5.5")
CRITIC_EFFORT = os.environ.get("KG_CRITIC_EFFORT", "low")
PAGE_PASSAGES = int(_f("KG_PAGE_PASSAGES", 15))  # passages per "page": passages carry no PDF page number
REVIEW_ROUNDS = int(_f("KG_REVIEW_ROUNDS", 3))  # critic turns in a relation review before it needs a person
REVIEW_TOOL_CALLS = int(_f("KG_REVIEW_TOOL_CALLS", 6))  # tool calls per review turn
# Passages either side of the relation's passage (and the critic's cited one) handed to both review agents up
# front; 0: off. Nearly every review turn spent its first LLM call reading them (read_passages, before/after 1-2).
REVIEW_PRELOAD = int(_f("KG_REVIEW_PRELOAD", 2))
# Review a high-risk relation (table row, level type, merged node) the critic accepted with high confidence on
# a quote that passes every evidence check. Off: in the builds measured such reviews accepted 171 of 174, dropped 0.
REVIEW_HIGH_RISK = os.environ.get("KG_REVIEW_HIGH_RISK", "false").lower() in ("true", "1", "yes")
# Review a relation the critic accepted with high confidence on a quote that checks out, only because its passage
# does not name both nodes. Off: in the build measured such reviews accepted 94 of 96 and dropped none.
REVIEW_UNNAMED = os.environ.get("KG_REVIEW_UNNAMED", "false").lower() in ("true", "1", "yes")
# OCR of scanned PDF pages only (pages with no text layer); text pages are read as they are
OCR_CLAUDE_MODEL = os.environ.get("KG_OCR_CLAUDE_MODEL", "claude-sonnet-5.5")
SCAN_MIN_CHARS = int(_f("KG_SCAN_MIN_CHARS", 20))  # a page with fewer text-layer characters is a scan
# Scanned pages of one PDF sent to OCR at once. Each lane parsing a scan holds this many requests open, so the
# provider sees up to KG_WORKER_CONCURRENCY x this; lower it when the quota or rate limit is tight. 1 = one by one.
OCR_PARALLEL = max(1, int(_f("KG_OCR_PARALLEL", 4)))
# Seconds one Claude request (LLM or OCR) may take before it is abandoned and the outbox retries the event
LLM_TIMEOUT = _f("KG_LLM_TIMEOUT", 180)
# A text layer whose embedded font has no Unicode map reads as garbage (replacement, private-use or control
# characters, or hardly any letters); such a page is OCR'd like a scan. Shares of the non-space characters.
GARBLED_MAX_BAD = _f("KG_GARBLED_MAX_BAD", 0.10)  # above this share of unreadable characters → garbled
GARBLED_MIN_ALNUM = _f("KG_GARBLED_MIN_ALNUM", 0.30)  # below this share of letters and digits → garbled
# (digits count: a table of scores is mostly digits and separators)
EXTRACTOR_CLAUDE_MODEL = os.environ.get("KG_EXTRACTOR_CLAUDE_MODEL", "claude-3-5-haiku-latest")
LLM_BASE_URL = os.environ.get("KG_LLM_BASE_URL", "http://localhost:11434/v1")
LLM_MODEL = os.environ.get("KG_LLM_MODEL", "qwen2.5:14b-instruct")
LLM_API_KEY = os.environ.get("KG_LLM_API_KEY", "")

OUTBOX_MAX_ATTEMPTS = int(_f("KG_OUTBOX_MAX_ATTEMPTS", 10))  # A15/D6: then the event is parked and logged
WORKER_CONCURRENCY = int(_f("KG_WORKER_CONCURRENCY", 16))  # outbox events delivered in parallel (LLM calls overlap)
MAPPING_CONCURRENCY = int(_f("KG_MAPPING_CONCURRENCY", 2))  # questions answered in parallel by the fast lane

# Agents that run as Deep Agents harnesses (tool calls) instead of one JSON call: generator,critic,judge,mapper
DEEP_AGENTS = {a.strip() for a in os.environ.get("KG_DEEP_AGENTS", "").split(",") if a.strip()}
# Rebuild graph communities (global search) when a document's batch settles; unchanged ones are reused
COMMUNITIES_AUTO = os.environ.get("KG_COMMUNITIES_AUTO", "true").lower() in ("true", "1", "yes")

# SILO (S3-compatible object storage): every uploaded document version is also put here. Empty endpoint: off.
SILO_ENDPOINT = os.environ.get("SILO_ENDPOINT", "")
SILO_USER = os.environ.get("SILO_USER", "")
SILO_PASSWORD = os.environ.get("SILO_PASSWORD", "")
SILO_BUCKET = os.environ.get("SILO_BUCKET", "documents")
