"""Every threshold from analysis §2 is a setting (env var), read through this module so tests can patch it."""

import os
import re
from pathlib import Path


def _dotenv_value(raw: str) -> str:
    """A quoted value is taken as written; an unquoted one ends at ` #` (an inline comment), as in bash and compose."""
    raw = raw.strip()
    if raw[:1] in ("'", '"') and raw.find(raw[0], 1) > 0:
        return raw[1:raw.index(raw[0], 1)]
    if raw.startswith("#"):  # `KEY=   # hint`: an empty value with a hint
        return ""
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


def _load_dotenv_if_present() -> None:
    env_path = Path(".env")
    if env_path.exists():
        try:
            with open(env_path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k, v = k.strip(), _dotenv_value(v)
                        if k and k not in os.environ:
                            os.environ[k] = v
        except Exception:
            pass


_load_dotenv_if_present()
# Docker Compose reads `KEY=   # hint` as the value "# hint": no KG_* setting starts with #, so it is an empty one
for _k in [k for k, v in os.environ.items() if k.startswith("KG_") and v.lstrip().startswith("#")]:
    os.environ[_k] = ""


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
# --- LLM providers and models -------------------------------------------------------------------------------
# Every LLM role takes a model written `provider:model`, e.g. `anthropic:claude-opus-5.5`, `gemini:gemini-2.5-flash`,
# `ollama:qwen2.5:14b-instruct`, `openrouter:meta-llama/llama-3.3-70b-instruct`. A bare name uses KG_LLM_PROVIDER.
LLM_PROVIDER = os.environ.get("KG_LLM_PROVIDER", "anthropic").strip().lower()
# Provider `openai`: ChatGPT (api.openai.com) with OPENAI_API_KEY, unless KG_LLM_BASE_URL points it elsewhere
LLM_BASE_URL = os.environ.get("KG_LLM_BASE_URL", "").strip() or "https://api.openai.com/v1"
LLM_API_KEY = os.environ.get("KG_LLM_API_KEY", "").strip() or os.environ.get("OPENAI_API_KEY", "").strip()
# The one model of every role when KG_LLM_PROVIDER is not anthropic and a role sets no KG_*_MODEL of its own
LLM_MODEL = os.environ.get("KG_LLM_MODEL", "qwen2.5:14b-instruct")
# Seconds one LLM or OCR request may take before it is abandoned and the outbox retries the event
LLM_TIMEOUT = _f("KG_LLM_TIMEOUT", 180)
# Retries of one OpenAI-compatible request on 429 / 5xx (free tiers rate-limit hard); the Anthropic SDK retries itself
LLM_RETRIES = int(_f("KG_LLM_RETRIES", 4))

# Built-in providers: (type, base URL, API key). Type `anthropic` speaks the Messages API, `openai` the
# OpenAI-compatible /chat/completions. `anthropic` with an empty URL and key reads ANTHROPIC_* like the SDK.
_PROVIDER_PRESETS = {
    "anthropic": ("anthropic", "", ""),
    "openai": ("openai", LLM_BASE_URL, LLM_API_KEY),
    "ollama": ("openai", "http://localhost:11434/v1", ""),
    "gemini": ("openai", "https://generativelanguage.googleapis.com/v1beta/openai", os.environ.get("GEMINI_API_KEY", "")),
    "openrouter": ("openai", "https://openrouter.ai/api/v1", os.environ.get("OPENROUTER_API_KEY", "")),
    "groq": ("openai", "https://api.groq.com/openai/v1", os.environ.get("GROQ_API_KEY", "")),
    "deepseek": ("openai", "https://api.deepseek.com/v1", os.environ.get("DEEPSEEK_API_KEY", "")),
}


def _providers() -> dict[str, dict[str, str]]:
    """The presets, each overridable, plus any provider declared with KG_PROVIDER_<NAME>_BASE_URL
    (and optionally _API_KEY, _TYPE=openai|anthropic)."""
    names = set(_PROVIDER_PRESETS) | {
        k[len("KG_PROVIDER_"):-len("_BASE_URL")].lower()
        for k in os.environ if k.startswith("KG_PROVIDER_") and k.endswith("_BASE_URL")}
    out = {}
    for name in names:
        kind, url, key = _PROVIDER_PRESETS.get(name, ("openai", "", ""))
        env = f"KG_PROVIDER_{name.upper()}_"
        out[name] = {"type": os.environ.get(env + "TYPE", kind).strip().lower(),
                     "base_url": os.environ.get(env + "BASE_URL", url).strip(),
                     "api_key": os.environ.get(env + "API_KEY", key).strip()}
    return out


PROVIDERS = _providers()


def _model(env: str, legacy: str, claude_default: str) -> str:
    """A role's model: its own variable, else (Anthropic) the older KG_*_CLAUDE_MODEL name or the Claude default,
    else (any other default provider) KG_LLM_MODEL, so one model serves every role."""
    if os.environ.get(env, "").strip():
        return os.environ[env].strip()
    if LLM_PROVIDER == "anthropic":
        return os.environ.get(legacy, "").strip() or claude_default
    return LLM_MODEL


# Agent 1, the generator. Effort (low | medium | high | xhigh | max) applies to Anthropic models only
GENERATOR_MODEL = _model("KG_GENERATOR_MODEL", "KG_CLAUDE_MODEL", "claude-opus-5.5")
GENERATOR_EFFORT = os.environ.get("KG_GENERATOR_EFFORT", os.environ.get("KG_CLAUDE_EFFORT", "low"))
# Agent 2's contradiction and edge checks, prompt proposals, the merge judge and community summaries
CHECK_MODEL = _model("KG_CHECK_MODEL", "KG_CHECK_CLAUDE_MODEL", "claude-sonnet-5.5")
# Agent 2's relation checks (round 1 and the review debate); separate from Agent 1's model
CRITIC_MODEL = _model("KG_CRITIC_MODEL", "KG_CRITIC_CLAUDE_MODEL", "claude-opus-5.5")
CRITIC_EFFORT = os.environ.get("KG_CRITIC_EFFORT", "low")
# Mapping questions to nodes (signal extraction)
EXTRACTOR_MODEL = _model("KG_EXTRACTOR_MODEL", "KG_EXTRACTOR_CLAUDE_MODEL", "claude-3-5-haiku-latest")
# OCR of scanned or garbled PDF pages: needs a vision model. `off`: such a page yields no passage
OCR_MODEL = _model("KG_OCR_MODEL", "KG_OCR_CLAUDE_MODEL", "claude-sonnet-5.5")
# The assistant chat and condition verification
CHAT_MODEL = os.environ.get("KG_CHAT_MODEL", "").strip() or CHECK_MODEL
# The stronger second grader of scripts/eval_graph_ocr.py --regrade
REGRADE_MODEL = os.environ.get("KG_REGRADE_MODEL", "").strip() or GENERATOR_MODEL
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
SCAN_MIN_CHARS = int(_f("KG_SCAN_MIN_CHARS", 20))  # a page with fewer text-layer characters is a scan
# Scanned pages of one PDF sent to OCR at once. Each lane parsing a scan holds this many requests open, so the
# provider sees up to KG_WORKER_CONCURRENCY x this; lower it when the quota or rate limit is tight. 1 = one by one.
OCR_PARALLEL = max(1, int(_f("KG_OCR_PARALLEL", 4)))
# A text layer whose embedded font has no Unicode map reads as garbage (replacement, private-use or control
# characters, or hardly any letters); such a page is OCR'd like a scan. Shares of the non-space characters.
GARBLED_MAX_BAD = _f("KG_GARBLED_MAX_BAD", 0.10)  # above this share of unreadable characters → garbled
GARBLED_MIN_ALNUM = _f("KG_GARBLED_MIN_ALNUM", 0.30)  # below this share of letters and digits → garbled
# (digits count: a table of scores is mostly digits and separators)


def _prices(raw: str) -> dict[str, tuple[float, float, float, float]]:
    """`model=in/out/cache_read/cache_write,...` in USD per 1M tokens; a malformed entry is skipped."""
    out = {}
    for item in raw.split(","):
        name, _, nums = item.partition("=")
        parts = nums.split("/")
        try:
            if name.strip() and len(parts) == 4:
                out[name.strip().lower().replace(".", "-")] = tuple(float(p) for p in parts)
        except ValueError:
            pass
    return out


# Token prices for models missing from (or priced differently than) kg.shared.usage.PRICES, for the token meter
MODEL_PRICES = _prices(os.environ.get("KG_MODEL_PRICES", ""))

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
