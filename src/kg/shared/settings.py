"""Every threshold from analysis §2 is a setting (env var), read through this module so tests can patch it."""

import os


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql+psycopg:///kg")

MAX_ATTEMPTS = int(_f("KG_MAX_ATTEMPTS", 3))  # A1, A7
BERT_MIN_P = _f("KG_BERT_MIN_P", 0.90)  # A2
BERT_MIN_R = _f("KG_BERT_MIN_R", 0.90)  # A2
SPAN_MAX_SENTENCES = 3  # A3
SPAN_MIN_COSINE = _f("KG_SPAN_MIN_COSINE", 0.5)  # A3: best window below this → "unsupported"
MERGE_MIN_COSINE = _f("KG_MERGE_MIN_COSINE", 0.85)  # A4
REGRESSION_SAMPLE = int(_f("KG_REGRESSION_SAMPLE", 20))  # A5
REGRESSION_MAX_DROP = _f("KG_REGRESSION_MAX_DROP", 5.0)  # A5, in percentage points
MAP_K = int(_f("KG_MAP_K", 5))  # A6
MAP_MIN_SCORE = _f("KG_MAP_MIN_SCORE", 0.75)  # A6
PROMPT_TOKEN_BUDGET = int(_f("KG_PROMPT_TOKEN_BUDGET", 4000))  # A17
MAP_WEIGHTS = {  # A18: equal by default
    s: _f(f"KG_MAP_WEIGHT_{s.upper()}", 1.0) for s in ("facts", "keywords", "semantics", "invariants")
}

BERT_MODEL = os.environ.get("KG_BERT_MODEL", "microsoft/deberta-xlarge-mnli")  # A12
EMBED_MODEL = os.environ.get("KG_EMBED_MODEL", "intfloat/multilingual-e5-base")  # D8
EMBED_DIM = 768  # D8: the vector(768) columns depend on it
LLM_PROVIDER = os.environ.get("KG_LLM_PROVIDER", "anthropic")  # anthropic | openai (any compatible endpoint)
CLAUDE_MODEL = os.environ.get("KG_CLAUDE_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.environ.get("KG_CLAUDE_EFFORT", "medium")  # low | medium | high | xhigh | max
EXTRACTOR_CLAUDE_MODEL = os.environ.get("KG_EXTRACTOR_CLAUDE_MODEL", "claude-3-5-haiku-latest")
LLM_BASE_URL = os.environ.get("KG_LLM_BASE_URL", "http://localhost:11434/v1")
LLM_MODEL = os.environ.get("KG_LLM_MODEL", "qwen2.5:14b-instruct")
LLM_API_KEY = os.environ.get("KG_LLM_API_KEY", "")

OUTBOX_MAX_ATTEMPTS = int(_f("KG_OUTBOX_MAX_ATTEMPTS", 10))  # A15/D6: then the event is parked and logged
