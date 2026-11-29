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

from kg.api import documents
from kg.construction.domain.edge_checks import normalize
from kg.graph.public import GraphQueries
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


def language(text: str) -> str:
    """"vi" when the text has Vietnamese letters, else "en". shortcut: two languages, add a detector for more."""
    return "vi" if _VI_LETTERS & set(text.lower()) else "en"
MAP_WAIT_S = 30  # the worker usually answers in 1-3 s; past this the assistant reports the question as pending
HISTORY_TURNS = 10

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
- list_documents() and document_status(document_id): what has been uploaded and how far generation is.

Rules:
- Answer only from what the tools return. Never add facts of your own.
- NoMatch only means the question's wording matched no node well; it is not an answer. Open the candidates with
  get_node and get_neighbors first. Only when the facts you read still do not answer the question, set status
  not_found, leave points empty, and in message tell the user kindly, in one or two sentences and in their
  language, that you could not find this in the documents you have, and suggest asking another way or sending the
  related document. Do
  not mention near or related topics, and do not guess.
- When the user gives their own data and asks what it qualifies for, follow the skill check-user-data.
- When the question is about one level, type, grade or category of something, the answer is its own facts plus
  the general conditions of what it belongs to: open it with get_node, call get_neighbors, and follow incoming
  has-level / has-type / part-of up (through a table or set node too) to the parent, then get_node the parent.
  Also get_node every node it links to with requires or accepts-level (the levels of other quantities it needs):
  their facts give the range or criteria of that level. Give the level's own facts first, with each required
  level and its range in the same sentence ("<level> of <quantity>, that is <its range>"); when a required
  level's node gives no range, say only its name. Then the parent's general conditions that apply to every level
  (eligibility, exclusions, timing), leaving out the parts that are about other levels.
- Reply in the user's language.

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
    return {n for n in names if n}


def _known(node: str, seen: set[str]) -> bool:
    """A cited node matches a returned one despite case, accents or a dropped (qualifier)."""
    n = normalize(node)
    core = normalize(node.split("(")[0])
    return n in seen or any(n in s or s in n or (len(core) >= 4 and s.startswith(core)) for s in seen)


def compose(reply: Reply, actions: list[dict], question: str = "") -> dict:
    """The message shown to the user: the assistant's own words, unchanged. Its facts are checked against what the
    tools returned; when one cites a node no tool returned (it would be invented), the reply is not shown.
    not_found is only that: the assistant's own kind words, no sources; one that still cites nodes (near topics)
    or says nothing gets the FALLBACK text instead, in the question's language."""
    fallback = FALLBACK[language(question or reply.message)]
    if reply.status == "not_found":
        own = reply.message.strip()
        return {"reply": own if own and not reply.points else fallback["not_found"], "status": "not_found",
                "sources": [], "dropped_points": len(reply.points)}
    seen = {normalize(n) for n in _seen_nodes(actions)}
    invented = [p for p in reply.points if p.node and not _known(p.node, seen)]
    if invented:
        return {"reply": fallback["unsure"], "status": "unverified", "sources": [], "dropped_points": len(invented)}
    sources = sorted({p.node for p in reply.points if p.node})
    return {"reply": layout(reply), "status": reply.status, "sources": sources, "dropped_points": 0}


def _model():
    from kg.harness.chat_models import chat_model  # deepagents is heavy; load it on the first chat, not at import

    return chat_model(settings.CHECK_CLAUDE_MODEL, effort="low", timeout=120)


def _tools(request: Request, attachment: tuple[str, bytes] | None) -> list:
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

    return [ask_graph, get_node, get_neighbors, upload_document_, list_documents, document_status]


def _history(raw: str) -> str:
    try:
        turns = json.loads(raw or "[]")[-HISTORY_TURNS:]
        return "\n".join(f"{t['role']}: {t['text']}" for t in turns if t.get("text"))
    except (ValueError, TypeError, KeyError) as e:
        raise HTTPException(422, f"history must be a JSON list of {{role, text}}: {e}") from e


@router.post("/chat")
async def chat(request: Request, message: str = Form(...), history: str = Form("[]"),
               file: UploadFile | None = None) -> dict:
    """One assistant turn. `history`: earlier turns as JSON [{role, text}]; `file`: optional attachment."""
    if not message.strip():
        raise HTTPException(422, "empty message")
    attachment = (file.filename or "upload", await file.read()) if file else None
    past = _history(history)
    user = (f"Conversation so far:\n{past}\n\n" if past else "") + f"User: {message.strip()}"
    if attachment:
        user += f"\n(Attached file: {attachment[0]}, {len(attachment[1])} bytes)"
    from starlette.concurrency import run_in_threadpool

    from kg.harness.runner import Harness

    actions: list[dict] = []  # filled as the assistant calls tools; returned even when the run fails
    harness = Harness("assistant", _model(), SYSTEM, max_steps=12)  # checking user data walks several nodes
    try:
        reply = await run_in_threadpool(harness.run, user, Reply, _tools(request, attachment), trace=actions)
    except RuntimeError as e:  # step cap or no answer
        return {"reply": f"Sorry, I could not finish: {e}", "status": "error", "sources": [], "actions": actions}
    return {**compose(reply, actions, message), "actions": actions}
