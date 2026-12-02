"""POST /chat: the assistant agent behind the chat window (a Deep Agents harness, kg.harness).

It answers by orchestrating the existing processes through tools: Agent 3 mapping for questions, document upload
(which starts parsing and node generation in the worker) and status reads. Every tool call it makes is returned
as `actions`, so the chat can show what the assistant did and what each process answered.
"""

import json
import re
import time
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import text

from kg.api import auth as auth_mod
from kg.api import conversations as conv_store
from kg.api import documents
from kg.api.verify_result import Branch, Leaf, VerifyResult, quote_problems  # noqa: F401  (tests import them here)
from kg.construction.domain.edge_checks import normalize
from kg.graph.public import CommunityQueries, GraphQueries
from kg.intake.application.upload_document import upload_document
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.mapping.application.map_input import receive_input
from kg.mapping.infrastructure.sql_repository import SqlMappingUnitOfWork
from kg.shared import settings
from kg.shared.errors import Rejected

router = APIRouter()
# Used only when the assistant gives no message of its own (or one that cannot be shown), in the question's
# language when it is known, else English.
FALLBACK = {
    "en": {"not_found": "I couldn't find anything about this in the documents I have. You could ask it another way, "
                        "or upload a document that covers it and I'll look again.",
           "unsure": "I'm not sure enough to answer this one without risking a wrong answer. "
                     "Could you ask it a little more specifically?"},
    "vi": {"not_found": "Tiếc quá, mình chưa tìm thấy thông tin về câu này trong các tài liệu hiện có. "
                        "Bạn thử hỏi theo cách khác, hoặc nếu có văn bản liên quan thì gửi lên để mình tìm giúp nhé!",
           "unsure": "Câu này mình chưa dám trả lời chắc chắn, sợ nói sai cho bạn. "
                     "Bạn hỏi lại cụ thể hơn một chút giúp mình nhé!"},
}
# Words that frame a sentence without adding a fact, per language (accents removed); a language without an
# entry still has repeats caught, only less tolerant of rewording.
FILLER = {
    "en": {"the", "a", "an", "is", "are", "and", "or", "of", "to", "in", "for", "this", "that", "it", "you", "your",
           "must", "need", "needs", "condition", "other", "also", "be", "has", "have", "with", "only", "at", "on"},
    "vi": {"dieu", "kien", "la", "va", "con", "lai", "nay", "loai", "can", "phai", "co", "duoc", "ban", "em", "cua",
           "thi", "cung", "deu", "dat", "chi", "toi", "da", "mot", "cac", "nhung", "ve", "cho"},
}
_VI_LETTERS = set("ăâđêôơưàảãáạằẳẵắặầẩẫấậèẻẽéẹềểễếệìỉĩíịòỏõóọồổỗốộờởỡớợùủũúụừửữứựỳỷỹýỵ")
# Vietnamese typed without accents ("tai sao bi loi"): words that are Vietnamese and not English. Words shared
# with English ("the", "can", "do", "a", "em", "an") are left out so an English question never matches.
_VI_WORDS = {
    "khong", "ko", "duoc", "dc", "gi", "nao", "sao", "vay", "roi", "chua", "dang", "nhe", "nha", "oi",
    "toi", "minh", "ban", "anh", "chi", "cua", "cho", "voi", "nhu", "nhung", "va", "hay", "hoac", "thi", "la",
    "co", "phai", "muon", "hoi", "giup", "lam", "bao", "nhieu", "het", "bi", "se", "da", "nay", "kia",
    "hoc", "bong", "sinh", "vien", "diem", "truong", "quy", "dinh", "dieu", "kien", "ky", "nam", "lop", "mon",
    "tai", "lieu", "van", "luat", "nghi", "che", "xet", "cap", "dat", "loai", "muc", "tieu", "chuan",
}
LANGUAGE_NAMES = {"vi": "Vietnamese", "en": "English"}


def language(text: str) -> str:
    """"vi" when the text has Vietnamese letters, or reads as Vietnamese typed without accents; else "en".
    shortcut: two languages, add a detector for more."""
    lowered = text.lower()
    if _VI_LETTERS & set(lowered):
        return "vi"
    words = re.findall(r"[a-z]+", lowered)
    hits = sum(w in _VI_WORDS for w in words)
    return "vi" if hits >= 2 and hits >= 0.3 * len(words) else "en"


def reply_in(text: str) -> str:
    """The instruction that fixes the reply language to that of the user's latest message, whatever the history,
    the documents or the node names are written in."""
    name = LANGUAGE_NAMES[language(text)]
    return (f"Write every user-facing field of your reply in {name}, the language of the user's latest message, "
            f"even when earlier turns, the documents or node names use another language.")
MAP_WAIT_S = 30  # the worker usually answers in 1-3 s; past this the assistant reports the question as pending
HISTORY_TURNS = 10
VERIFY_TARGETS = 4  # targets checked per verify call, in parallel; each is one model call

# The fast path for a turn where the user gives their own data: one model call per step, no agent loop. An agent
# run spent ~45 s, most of it in round trips between steps; here mapping, picking, verifying and writing take one
# call each. Any other turn, or a pick that finds no target, goes to the assistant agent as before.
GOAL = """Does the user give values of their own (a score, an amount, a count, a status they have) and ask whether
those reach, qualify for or allow something? If so, write what they want to reach as a short search phrase in their
own words, without the values. Reply with JSON only: {"goal": str}; "" when the message is anything else (a plain
question, a request about documents, a greeting)."""

PICK = """Does the user's message give values of their own (a score, an amount, a count, a status they have) and ask
whether those reach, qualify for or allow something? If so, pick the targets: what the user asks to reach, that is the
level or category of a scheme they name (one target), or, when they ask which one they reach, every level of that
scheme. A target is a thing to obtain, never a quantity the user gave (a score, an average, a rating): those are
values to check, not targets. Choose only from the listed nodes, by id. Reply with JSON only:
{"user_data": true|false, "targets": [id, ...]} with at most 4 targets, best first, and [] when none fits."""

REPLY = """You talk with someone who asked whether their own data reaches something the documents describe. The
check is already done; you put it into words, as a helpful person who knows the rules well. Use only what the check
gives, and never change a result.

The check gives the options the user could reach, numbered, each with its result (true, false, unknown) and its
checklist: the conditions still to meet on the closest way to reach it, in order (empty when it is reached).

Write:
- message: the assessment, one or two short sentences. For an unknown result use careful words ("you may be able
  to", "the highest you could reach is"), never a promise; for true or false be plain and sure. When several
  options are open, say which is the highest the user could reach and what decides between them.
- lead: the number of the option the checklist is for: the one the user asked about, or else the highest they
  could still reach.
- checklist_title: one short line introducing the lead option's checklist ("To get <option>, you need:"); "" when
  its checklist is empty.
- checklist: one item per entry of the lead option's checklist, same order and same count. Each item restates that
  condition as a plain instruction, keeping every number, level and unit it has. Add nothing, drop nothing.
- others: one short sentence on the other open options and the value that decides them; "" when there are none.
- question: one short closing sentence asking for the missing values, only when something is unknown; else "".

Name each option by its descriptive name only: the word that says what it is (often in its aliases, inside the
brackets after a number or type label), joined to the scheme's name, as a person would say it. Never write its
type, class or number label ("Type II", "Level 3"), in any language, a node name, a bracketed code, an abbreviation
the user did not use, or an id. When the user named it, use their words. Leave out amounts, quotas, dates and
procedure unless the user asked. No headings, no bold, no emoji, never mention a graph, nodes, a check or tools.
Match the user's language and how they address themselves and you.

Reply with JSON only: {"verdict": "true"|"false"|"unknown", "message": str, "lead": int, "checklist_title": str,
"checklist": [str], "others": str, "question": str}. verdict: the lead option's result, exactly as the check gives
it; your message must say that and nothing else about it."""

SYSTEM = """You are the assistant of a knowledge-graph workbench. Users upload regulation and requirement documents;
background agents turn them into a knowledge graph (Agent 1 drafts nodes, Agent 2 verifies them, a judge merges
duplicates), and Agent 3 maps questions to graph nodes.

You work through tools:
- ask_graph(question): Agent 3 maps a question to the closest graph nodes and returns them with their facts.
  Use it for every question about the content of the documents. Ask in the user's words; you may ask again
  with a rephrased or narrower question when the first answer is weak.
- upload_document(): uploads the file attached to the current message. Only when the user asks to add a document.
  Parsing and node generation then run in the background; do not wait for them.
- get_node(node_id): all facts of one node; ask_graph shows only the first 5, so open a node before saying
  it lacks something.
- get_neighbors(node_id): the relations of a node, to walk to its levels, conditions, tables and definitions.
- verify(target_ids): Agent 4 checks the user's data against each target node and returns, per target, a tree
  of its conditions with the user's values and the result true (reached), false (not reached) or unknown.
- global_search(question): summaries of groups of related nodes across all documents. Use it instead of
  ask_graph for questions about the documents as a whole: main themes, an overview, what they cover, how topics
  compare. Answer from its summaries and findings; cite in points the node names a finding lists. For one
  specific rule, amount or condition, use ask_graph.
- list_documents() and document_status(document_id): what has been uploaded and how far generation is.

Rules:
- Answer only from what the tools return. Never add facts of your own.
- NoMatch only means the question's wording matched no node well; it is not an answer. Open the candidates with
  get_node and get_neighbors first. Only when the facts you read still do not answer the question, set status
  not_found, leave points empty, and in message tell the user kindly, in one or two sentences and in their
  language, that you could not find this in the documents you have, and suggest asking another way or sending the
  related document. Do
  not mention near or related topics, and do not guess.
- When the user gives their own data and asks what it qualifies for, reaches or is allowed to do, follow the
  skill check-user-data: ask_graph for the targets, then verify. Never compare conditions yourself, and never
  change a result verify returns. Set status from verify's result: answered when a target the user asked about
  is true, needs_info when it is unknown, answered when it is false (the reply then says it is not reached).
- When you write from a verify result, name the target the way the user did; when the user did not name it, use
  the parent's name with its abbreviation spelled out as the documents define it, plus the level's own words
  (its name or aliases), and the document's label for the level in brackets on first mention. Never show a raw
  node name.
- When the question is about one level, type, grade or category of something, the answer is its own facts plus
  the general conditions of what it belongs to: open it with get_node, call get_neighbors, and follow incoming
  has-level / has-type / part-of up (through a table or set node too) to the parent, then get_node the parent.
  Also get_node every node it links to with requires or accepts-level (the levels of other quantities it needs):
  their facts give the range or criteria of that level. Give the level's own facts first, with each required
  level and its range in the same sentence ("<level> of <quantity>, that is <its range>"); when a required
  level's node gives no range, say only its name. Then the parent's general conditions that apply to every level
  (eligibility, exclusions, timing), leaving out the parts that are about other levels.
- Reply in the language of the user's latest message (Vietnamese or English), even when the documents, node
  names or earlier turns use the other one; translate the facts you use, keeping numbers, units and the names of
  regulations as written.

How to write the reply: talk like a friendly person who knows these documents well, answering a colleague or a
member of the public in chat. The chat lays it out for you, so give each part in its own field and never write
lists, numbering or line breaks:
- message: one short sentence that names what the answer is about, or says yes or no for a yes/no question. It
  carries no condition, amount, range or rule: every one of those goes in details, even the first.
- details: every fact, condition, amount, range, option or step the user needs, one short sentence each, in the
  order the user needs them: what qualifies first (with its range), then what it gives, then limits and timing.
  Split them: a condition, an amount and a quota are three details, not one sentence. Set steps true when they
  must be done in order. Leave details empty only when the answer is a single fact the message already says.
- question: one short question back, only when the answer depends on data the user did not give. Never a generic
  "anything else?".
- Match the user's register and the forms of address they use for themselves and for you, as a speaker of their
  language would. Warm but not gushing: no emoji, no stock greetings or closing wishes.
- No headings, no bold, no repeating the answer in the details, never "the first case ... the second case".
- Answer what was asked. Add other conditions to details only when they could change the answer.
- Use everyday words. Keep the abbreviations the documents and the user use, but spell one out the first time if
  the user did not use it. Round numbers off the way people say them ("about 110% of the base").
- Never mention the graph, nodes, tools, searching, scores, ids, "according to the data" or "the document says".
  Name a regulation only when the user needs it (where to apply, which rule decides).
- When the answer depends on something the user did not say, put the outcome of each case in details and ask
  about it in question.

The other fields:
- status: answered, not_found (the documents do not hold the answer), action (you uploaded or checked status),
  or needs_info (the answer depends on data the user did not give).
- points: every fact your message relies on, each with the exact name of the node it comes from. They are
  checked against what the tools returned and never shown, so be complete and exact here."""


class Point(BaseModel):
    text: str  # one fact the message relies on
    node: str = ""  # the name of the node it comes from; checked, never shown


class Reply(BaseModel):
    """What the assistant concluded; the API lays the message out from it (compose)."""
    status: str = "answered"  # answered | not_found | action (upload or status only) | needs_info
    message: str  # the direct answer, one or two sentences as a person would say them
    details: list[str] = []  # separate facts or options that back it up, one short sentence each
    steps: bool = False  # details are steps to follow in order
    question: str = ""  # one question back, only when the answer depends on data the user did not give
    points: list[Point] = []  # the facts the message relies on, each with its node (hidden, for the check)


LIST_FROM = 3  # this many details or more are shown as a list; fewer read better as sentences after the answer
LEAD_MAX = 120  # a message this short is a lead line: its details are always a list


REPEAT_SHARE = 0.8  # a detail whose content words were this much said already adds nothing


def _words(s: str, filler: set[str]) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9%]+", normalize(s)) if w not in filler}


def _repeats(detail: str, said: list[str], filler: set[str]) -> bool:
    """The detail adds nothing: its content words were already said in the answer or the earlier details."""
    w = _words(detail, filler)
    before = set().union(*(_words(s, filler) for s in said)) if said else set()
    return not w or len(w & before) >= REPEAT_SHARE * len(w)


def layout(reply: Reply) -> str:
    """The message as the user sees it: the answer, then its new details as a list when there are LIST_FROM or
    more (numbered when they are steps), otherwise as sentences after the answer; the question only when the
    answer really waits on the user (needs_info)."""
    text = reply.message.strip()
    filler = FILLER.get(language(text), set())
    details: list[str] = []
    for d in (d.strip() for d in reply.details):
        if not _repeats(d, [text, *details], filler):
            details.append(d)
    if len(details) >= LIST_FROM or (details and len(text) <= LEAD_MAX):  # a short lead line introduces a list
        text += "\n" + "\n".join(f"{i}. {d}" if reply.steps else f"- {d}" for i, d in enumerate(details, 1))
    elif details:
        text += " " + " ".join(d if d.endswith((".", "!", "?")) else d + "." for d in details)
    if reply.status == "needs_info" and reply.question.strip():
        text += "\n\n" + reply.question.strip()
    return text


def checklist_items(leaves, written) -> list[str]:
    """The checklist as shown: the writer's wording for each condition when it kept the condition's numbers, else the
    condition itself. Count and order always follow the conditions, so no step is dropped, added or reordered."""
    written = written if isinstance(written, list) and len(written) == len(leaves) else [None] * len(leaves)
    out = []
    for leaf, wording in zip(leaves, written):  # not `text`: that name is sqlalchemy's text() in this module
        numbers = re.findall(r"\d+(?:[.,]\d+)?", leaf.condition)
        ok = isinstance(wording, str) and wording.strip() and all(n in wording for n in numbers)
        out.append(wording.strip() if ok else f"{leaf.var}: {leaf.condition}".strip(": "))
    return out


def _seen_nodes(actions: list[dict]) -> set[str]:
    """Node names the tools actually returned in this turn; a point may cite only these."""
    names: set[str] = set()
    for a in actions:
        r = a.get("result")
        if a.get("tool") == "ask_graph" and isinstance(r, dict):
            names |= {c.get("name", "") for c in r.get("candidates") or []}
        elif a.get("tool") == "get_node" and isinstance(r, dict):
            names.add(r.get("name", ""))
        elif a.get("tool") == "get_neighbors" and isinstance(r, list):
            names |= {x.get("name", "") for x in r if isinstance(x, dict)}
        elif a.get("tool") == "global_search" and isinstance(r, dict):
            names |= {n for c in r.get("communities") or [] for f in c.get("findings") or []
                      for n in f.get("nodes") or []}
    return {n for n in names if n}


def _known(node: str, seen: set[str]) -> bool:
    """A cited node matches a returned one despite case, accents or a dropped (qualifier)."""
    n = normalize(node)
    core = normalize(node.split("(")[0])
    return n in seen or any(n in s or s in n or (len(core) >= 4 and s.startswith(core)) for s in seen)


def verify_mismatch(reply: Reply, verified: list[VerifyResult]) -> bool:
    """The reply contradicts verify: it says answered while every target is unknown, or asks for more data while
    no target is unknown. False when verify did not run."""
    if not verified:
        return False
    results = {v.result for v in verified}
    return (reply.status == "answered" and results == {"unknown"}) or \
        (reply.status == "needs_info" and "unknown" not in results)


def compose(reply: Reply, actions: list[dict], question: str = "", verified: list | None = None) -> dict:
    """The message shown to the user: the assistant's own words, unchanged. Its facts are checked against what the
    tools returned; when one cites a node no tool returned (it would be invented), the reply is not shown.
    not_found is only that: the assistant's own kind words, no sources; one that still cites nodes (near topics)
    or says nothing gets the FALLBACK text instead, in the question's language."""
    fallback = FALLBACK[language(question or reply.message)]
    if reply.status == "not_found":
        own = reply.message.strip()
        return {"reply": own if own and not reply.points else fallback["not_found"], "status": "not_found",
                "sources": [], "dropped_points": len(reply.points)}
    if verify_mismatch(reply, verified or []):  # the reply would not say what verify decided
        return {"reply": fallback["unsure"], "status": "unverified", "sources": [], "dropped_points": 0}
    seen = {normalize(n) for n in _seen_nodes(actions)}
    invented = [p for p in reply.points if p.node and not _known(p.node, seen)]
    if invented:
        return {"reply": fallback["unsure"], "status": "unverified", "sources": [], "dropped_points": len(invented)}
    sources = sorted({p.node for p in reply.points if p.node})
    return {"reply": layout(reply), "status": reply.status, "sources": sources, "dropped_points": 0}


def _fast_llm():
    from kg.semantic.llm_anthropic import AnthropicLlm

    return AnthropicLlm(model=settings.CHECK_CLAUDE_MODEL, effort=None)


def _model():
    from kg.harness.chat_models import chat_model  # deepagents is heavy; load it on the first chat, not at import

    return chat_model(settings.CHECK_CLAUDE_MODEL, effort="low", timeout=120)


def _tools(request: Request, attachment: tuple[str, bytes] | None, message: str = "",
           verified: list | None = None) -> list:
    engine = request.app.state.engine
    uploaded: dict = {}

    def ask_graph(question: str) -> dict:
        """Map a question to the closest knowledge-graph nodes (Agent 3). Returns the request state
        (Mapped, NoMatch, or Received if still running) and up to 5 candidates with score and facts."""
        try:
            r = receive_input(SqlMappingUnitOfWork(engine), question)
        except Rejected as e:
            return {"error": str(e)}
        deadline = time.monotonic() + MAP_WAIT_S
        while True:
            with SqlMappingUnitOfWork(engine) as uow:
                r = uow.requests.get(r.id)
            if r.state != "Received" or time.monotonic() > deadline:
                return {"id": r.id, "state": r.state, "input": r.input, "candidates": r.candidates}
            time.sleep(0.2)

    graph = GraphQueries(engine)

    def get_node(node_id: str) -> dict:
        """One graph node with ALL its facts and invariants (ask_graph shows only the first 5 facts).
        Pass a node_id from ask_graph or get_neighbors."""
        try:
            UUID(node_id)
        except ValueError:
            return {"error": "node_id must be an id from ask_graph or get_neighbors"}
        node = graph.get_root(node_id)
        if node is None:
            return {"error": "no such node"}
        return {k: node[k] for k in ("id", "name", "type", "aliases", "facts", "invariants")}

    def get_neighbors(node_id: str) -> list[dict]:
        """The relations into and out of a node (direction, type, the node at the other end with its id).
        Use it to walk from a node to the levels, conditions, tables or definitions it is linked to."""
        try:
            UUID(node_id)
        except ValueError:
            return [{"error": "node_id must be an id from ask_graph or get_neighbors"}]
        root = graph.get_root(node_id)
        return graph.relations_of(root["id"]) if root else [{"error": "no such node"}]

    def node_texts(node_id: str) -> list[str] | None:
        try:
            node = graph.get_root(str(UUID(node_id)))
        except ValueError:
            return None
        return None if node is None else [*node["facts"], *node["invariants"]]

    def verify(target_ids: list[str]) -> list[dict]:
        """Check the user's data against each target node from ask_graph (Agent 4, verify). For each target it
        returns a tree of the target's conditions, each compared with the user's value, and the result: true
        (reached), false (not reached) or unknown (a value is missing). Use it whenever the user gives their own
        data and asks what it reaches; never compare the conditions yourself."""
        from concurrent.futures import ThreadPoolExecutor

        from kg.api import verify as agent4

        def one(target: str) -> dict:
            try:
                result = agent4.verify(graph, target, message)
                if verified is not None:
                    verified.append(result)
                return agent4.compact(result)
            except Exception as e:  # noqa: BLE001 - the model down or an unreadable reply: this target stays unknown
                return {"target_id": target, "result": "unknown", "error": str(e)[:300]}

        targets = target_ids[:VERIFY_TARGETS]
        unknown = [{"target_id": t, "result": "unknown", "error": "no such node: pass an id from ask_graph"}
                   for t in targets if node_texts(t) is None]
        targets = [t for t in targets if node_texts(t) is not None]
        with ThreadPoolExecutor(max_workers=max(1, len(targets))) as pool:  # targets are checked in parallel
            return [*pool.map(one, targets), *unknown]

    def upload_document_() -> dict:
        """Upload the file attached to the current message. Parsing and node generation start in the background."""
        if attachment is None:
            return {"error": "no file is attached to this message"}
        if not uploaded:
            try:
                doc = upload_document(SqlIntakeUnitOfWork(engine), *attachment)
            except Rejected as e:
                return {"error": str(e)}
            uploaded.update(document_id=doc.id, filename=attachment[0], state=doc.state)
        return uploaded

    upload_document_.__name__ = "upload_document"

    def list_documents() -> list[dict]:
        """Uploaded documents with their state (Uploaded, Parsed, Building, Built) and passage count."""
        return documents.list_documents(request)

    def document_status(document_id: str) -> dict:
        """How far one document is: its state, and its node drafts per state (Generated, Accepted, HeldOut, ...)."""
        try:
            UUID(document_id)
        except ValueError:
            return {"error": "document_id must be an id from list_documents or upload_document"}
        with engine.connect() as conn:
            doc = conn.execute(text("select state, built_version from documents where id = :d"),
                               {"d": document_id}).first()
            if doc is None:
                return {"error": "no such document"}
            drafts = conn.execute(text("select state, count(*) from node_drafts where data ->> 'document_id' = :d "
                                       "group by state"), {"d": document_id}).all()
        return {"document_id": document_id, "state": doc.state, "built_version": doc.built_version,
                "node_drafts": {s: n for s, n in drafts}}

    def global_search(question: str) -> dict:
        """For questions about the documents as a whole (main themes, an overview, what they cover, how topics
        compare): the summarised communities of related nodes, most relevant first, each with a title, a summary
        and findings that name the nodes they come from. Not for one specific rule: use ask_graph for that."""
        return {"question": question, "communities": rank_communities(CommunityQueries(engine).all(), question)}

    return [ask_graph, get_node, get_neighbors, verify, global_search, upload_document_, list_documents,
            document_status]


GLOBAL_TOP = 6  # communities returned by global_search


def rank_communities(communities: list[dict], question: str, top: int = GLOBAL_TOP) -> list[dict]:
    """The communities that share the most words with the question (accents and case ignored), larger ones first
    on a tie; a question about everything shares no word, so it gets the largest ones."""
    words = set(normalize(question).split())

    def score(c):
        body = " ".join([c["title"], c["summary"], *(f["text"] for f in c["findings"])])
        return (len(words & set(normalize(body).split())), c["size"])
    ranked = sorted(communities, key=score, reverse=True)[:top]
    return [{"title": c["title"], "summary": c["summary"], "findings": c["findings"], "size": c["size"]}
            for c in ranked]


def _options(graph, candidates: list[dict]) -> list[dict]:
    """The mapper's candidates and the levels or types under them (one step more through a table or set node),
    so a level the search ranked low is still offered: [{id, name, aliases}]."""
    seen: set[str] = set()
    out: list[dict] = []

    def add(node: dict | None) -> None:
        if node and node["id"] not in seen:
            seen.add(node["id"])
            out.append({"id": node["id"], "name": node["name"], "aliases": node["aliases"][:3]})

    for c in candidates:
        node = graph.get_root(c["node_id"])
        add(node)
        for rel in graph.relations_of(node["id"]) if node else []:
            if rel["direction"] == "out" and rel["type"] in ("has-level", "has-type"):
                below = graph.get_root(rel["node_id"])
                add(below)
                for rel2 in graph.relations_of(below["id"]) if below else []:
                    if rel2["direction"] == "out" and rel2["type"] in ("has-level", "has-type"):
                        add(graph.get_root(rel2["node_id"]))
    return out


def _pick(llm, said: str, candidates: list[dict], graph) -> list[str]:
    """The target node ids for a user-data turn, from the candidates and the levels under them; [] when the turn
    is not about the user's own data or nothing fits."""
    options = _options(graph, candidates)
    if not options:
        return []
    # short ids ("n1"): a model copying a uuid back sometimes changed a character, and the target was lost
    listed = [{"id": f"n{k}", **{f: o[f] for f in ("name", "aliases")}} for k, o in enumerate(options, 1)]
    pick = llm.complete_json(PICK, f"User's messages:\n{said}\n\nNodes:\n{json.dumps(listed, ensure_ascii=False)}")
    if not pick.get("user_data"):
        return []
    by_short = {f"n{k}": o["id"] for k, o in enumerate(options, 1)}
    return list(dict.fromkeys(by_short[i] for i in pick.get("targets") or [] if i in by_short))[:VERIFY_TARGETS]


def fast_check(engine, message: str, said: str, llm=None) -> dict | None:
    """The user-data turn in four calls: map, pick, verify (in parallel), reply. None when the turn is not about the
    user's own data, the mapping is not ready, or no target fits: the assistant agent then takes the turn."""
    from concurrent.futures import ThreadPoolExecutor

    from kg.api import verify as agent4

    llm = llm or _fast_llm()
    graph, actions = GraphQueries(engine), []
    started = time.monotonic()
    # `said` is every user turn so far: a follow-up that gives the missing values is mapped, picked and verified
    # together with the question it answers. The user's goal alone is mapped too, in parallel: in a message full of
    # values the thing they want to reach is a few words, and the full message ranks the values' nodes above it.
    goal = str(llm.complete_json(GOAL, said).get("goal", "")).strip()
    if not goal:  # no goal to reach: not a user-data turn, the assistant answers
        return None
    requests = [receive_input(SqlMappingUnitOfWork(engine), q) for q in dict.fromkeys([said, goal])]
    deadline = time.monotonic() + MAP_WAIT_S
    while any(r.state == "Received" for r in requests) and time.monotonic() < deadline:
        time.sleep(0.1)
        with SqlMappingUnitOfWork(engine) as uow:
            requests = [uow.requests.get(r.id) for r in requests]
    candidates = [c for r in reversed(requests) if r.state != "Received" for c in r.candidates]  # the goal's first
    if not candidates:
        return None
    actions.append({"step": 1, "tool": "ask_graph", "args": {"question": goal or said},
                    "result": {"state": requests[-1].state, "candidates": candidates},
                    "ms": int((time.monotonic() - started) * 1000)})
    t = time.monotonic()
    targets = _pick(llm, said, candidates, graph)
    if not targets:
        return None
    actions.append({"step": 2, "tool": "pick_targets", "args": {}, "result": targets,
                    "ms": int((time.monotonic() - t) * 1000)})
    t = time.monotonic()
    with ThreadPoolExecutor(max_workers=len(targets)) as pool:
        results = list(pool.map(lambda i: agent4.verify(graph, i, said, llm=llm), targets))
    actions.append({"step": 3, "tool": "verify", "args": {"target_ids": targets},
                    "result": [agent4.compact(v) for v in results], "ms": int((time.monotonic() - t) * 1000)})
    t = time.monotonic()
    options = [{"n": k, **d, "checklist": [{"quantity": x.var, "condition": x.condition, "user_value": x.user_value,
                                             "status": "not met" if x.result == "false" else "missing"}
                                            for x in agent4.checklist(v)]}
               for k, (d, v) in enumerate(zip(agent4.digest(graph, results)["targets"], results), 1)]
    for o in options:
        o.pop("met", None), o.pop("not_met", None), o.pop("missing", None)
    out = llm.complete_json(REPLY, f"User's messages:\n{said}\n\nThe check:\n{json.dumps(options, ensure_ascii=False)}"
                                   f"\n\n{reply_in(message)}")
    actions.append({"step": 4, "tool": "write_reply", "args": {}, "result": out.get("status"),
                    "ms": int((time.monotonic() - t) * 1000)})
    lead = out.get("lead") if isinstance(out.get("lead"), int) and 1 <= out.get("lead") <= len(results) else 1
    items = checklist_items(agent4.checklist(results[lead - 1]), out.get("checklist"))
    reply = Reply(status="needs_info" if results[lead - 1].result == "unknown" else "answered",
                  message=str(out.get("message", "")), question=str(out.get("question", "")))
    if str(out.get("verdict", "")).strip().lower() != results[lead - 1].result:  # the words would not match verify
        return {"reply": FALLBACK[language(message)]["unsure"], "status": "unverified", "sources": [],
                "dropped_points": 0, "actions": actions}
    composed = compose(reply, actions, message, results)
    if composed["status"] in ("answered", "needs_info"):
        composed["reply"] = "\n\n".join(part for part in (
            reply.message.strip(),
            "\n".join([str(out.get("checklist_title", "")).strip(), *(f"{i}. {x}" for i, x in enumerate(items, 1))]).strip()
            if items else "",
            str(out.get("others", "")).strip(),
            reply.question.strip() if reply.status == "needs_info" else "") if part)
    return {**composed, "actions": actions}


def _turns(raw: str) -> list[dict]:
    try:
        turns = json.loads(raw or "[]")[-HISTORY_TURNS:]
        return [t for t in turns if t.get("text")] if isinstance(turns, list) else []
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(422, f"history must be a JSON list of {{role, text}}: {e}") from e


def _format_llm_error(exc: Exception) -> str:
    body = getattr(exc, "body", None)
    status_code = getattr(exc, "status_code", None)
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict) and err.get("message"):
            prefix = f"LLM provider error ({status_code})" if status_code else "LLM provider error"
            return f"{prefix}: {err['message']}"
    return f"Sorry, I could not finish: {exc}"


@router.post("/chat")
async def chat(
    request: Request,
    message: str = Form(...),
    history: str = Form("[]"),
    file: UploadFile | None = None,
    user_id: str | None = Form(None),
    conversation_id: str | None = Form(None),
) -> dict:
    """One assistant turn. `history`: earlier turns as JSON [{role, text}]; `file`: optional attachment.
    When `user_id` or an authenticated session is present, both the user message and assistant reply
    (including provider errors) are persisted in PostgreSQL."""
    cleaned = message.strip()
    if not cleaned:
        raise HTTPException(422, "empty message")
    attachment = (file.filename or "upload", await file.read()) if file else None

    persisted_conv_id: str | None = None
    persisted_title: str | None = None
    user_msg_id: str | None = None
    turns: list[dict]
    auth_user = auth_mod.get_optional_user(request)
    if auth_user is not None:
        effective_uid = auth_user.id if auth_user.role == "USER" else ((user_id or "").strip() or auth_user.id)
    else:
        effective_uid = (user_id or "").strip() or None

    if effective_uid:
        persisted_conv_id, persisted_title = conv_store.ensure_conversation(
            request.app.state.engine, effective_uid, conversation_id, cleaned
        )
        db_turns = conv_store.load_turns(request.app.state.engine, persisted_conv_id, effective_uid)
        if persisted_title == "New conversation" and not db_turns:
            persisted_title = conv_store.make_title(cleaned)
        if db_turns:
            turns = [{"role": t["role"], "text": t["text"]} for t in db_turns[-HISTORY_TURNS:]]
        else:
            turns = _turns(history)
        # Save the user's message immediately so conversation history is never lost even if the LLM call fails
        saved_user = conv_store.append_message(request.app.state.engine, persisted_conv_id, "user", cleaned)
        user_msg_id = saved_user["id"]
    else:
        turns = _turns(history)

    try:
        past = "\n".join(f"{t['role']}: {t['text']}" for t in turns)
    except KeyError as e:
        raise HTTPException(422, f"history must be a JSON list of {{role, text}}: {e}") from e
    user = (f"Conversation so far:\n{past}\n\n" if past else "") + f"User: {cleaned}"
    if attachment:
        user += f"\n(Attached file: {attachment[0]}, {len(attachment[1])} bytes)"
    user += f"\n\n{reply_in(cleaned)}"  # the latest message decides, not the history or the documents
    from starlette.concurrency import run_in_threadpool

    from kg.harness.runner import Harness

    actions: list[dict] = []  # filled as the assistant calls tools; returned even when the run fails
    verified: list[VerifyResult] = []  # verify results of this turn, to check the reply against
    harness = Harness("assistant", _model(), SYSTEM, max_steps=12)  # checking user data walks several nodes
    # verify reads the user's own words of the whole conversation: answers to its questions come in later turns
    said = "\n".join([*(t["text"] for t in turns if t.get("role") == "user"), cleaned])

    def _finish(result: dict) -> dict:
        if persisted_conv_id is not None:
            saved_bot = conv_store.append_message(
                request.app.state.engine,
                persisted_conv_id,
                "assistant",
                str(result.get("reply", "")),
                status=result.get("status"),
                sources=result.get("sources") or [],
                actions=result.get("actions") or [],
            )
            return {
                **result,
                "conversation_id": persisted_conv_id,
                "title": persisted_title,
                "user_message_id": user_msg_id,
                "assistant_message_id": saved_bot["id"],
            }
        return result

    if not attachment:
        try:
            fast = await run_in_threadpool(fast_check, request.app.state.engine, cleaned, said)
        except Exception:  # noqa: BLE001 - the fast path is an optimisation: on any failure the agent answers
            fast = None
        if fast is not None:
            return _finish(fast)
    try:
        reply = await run_in_threadpool(harness.run, user, Reply, _tools(request, attachment, said, verified),
                                        trace=actions)
    except Exception as e:  # noqa: BLE001 - RuntimeError, provider quota/auth errors (401/402/429), network errors
        return _finish({"reply": _format_llm_error(e), "status": "error", "sources": [], "actions": actions})
    return _finish({**compose(reply, actions, message, verified), "actions": actions})
