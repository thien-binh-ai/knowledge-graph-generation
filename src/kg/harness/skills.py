"""Agent Skills on disk: src/kg/harness/agent_skills/{shared,<agent>}/<skill>/SKILL.md. No deepagents import (the API uses it)."""

import re
from functools import cache
from pathlib import Path

SKILLS_ROOT = Path(__file__).resolve().parent / "agent_skills"


@cache
def skill_texts() -> dict[str, str]:
    """{"/<folder>/<skill>/SKILL.md": text}, read once."""
    return {"/" + p.relative_to(SKILLS_ROOT).as_posix(): p.read_text("utf-8") for p in SKILLS_ROOT.glob("*/*/SKILL.md")}


def frontmatter(text: str) -> dict[str, str]:
    head = text.split("---", 2)[1] if text.startswith("---") else ""
    return {k.strip(): v.strip() for k, _, v in (line.partition(":") for line in head.splitlines()) if v.strip()}


def list_skills(agent: str) -> list[dict]:
    """Skills `agent` can load: shared/ then its own folder; its own wins on a name clash, as in deepagents."""
    found = {}
    for folder in ("shared", agent):
        for path, text in sorted(skill_texts().items()):
            if path.startswith(f"/{folder}/"):
                meta = frontmatter(text)
                found[meta.get("name", "")] = {"name": meta.get("name", ""), "description": meta.get("description", "")}
    return list(found.values())


def split_command(text: str) -> tuple[str | None, str]:
    """"/query-reading học bổng" → ("query-reading", "học bổng"); text without a leading /name → (None, text)."""
    m = re.match(r"^/([a-z0-9-]{1,64})(?:\s+|$)", text.strip())
    return (m.group(1), text.strip()[m.end():].strip()) if m else (None, text.strip())
