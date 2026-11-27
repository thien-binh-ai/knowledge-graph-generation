"""POST /chat: the assistant agent behind the chat window (a Deep Agents harness, kg.harness).

It answers by orchestrating the existing processes through tools: Agent 3 mapping for questions, document upload
(which starts parsing and node generation in the worker) and status reads. Every tool call it makes is returned
as `actions`, so the chat can show what the assistant did and what each process answered.
"""

import json
import time
from uuid import UUID

from fastapi import APIRouter, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import text

from kg.api import documents
from kg.intake.application.upload_document import upload_document
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.mapping.application.map_input import receive_input
from kg.mapping.infrastructure.sql_repository import SqlMappingUnitOfWork
from kg.shared import settings
from kg.shared.errors import Rejected

router = APIRouter()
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
- list_documents() and document_status(document_id): what has been uploaded and how far generation is.

Rules:
- Answer only from what the tools return. Name the node each statement comes from. Never add facts of your own.
- If the best match is weak (state NoMatch) or the facts do not answer the question, say so plainly and show
  the nearest nodes instead of guessing.
- Reply in the user's language, briefly."""


class Reply(BaseModel):
    text: str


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

    return [ask_graph, upload_document_, list_documents, document_status]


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
    harness = Harness("assistant", _model(), SYSTEM, max_steps=8)
    try:
        reply = await run_in_threadpool(harness.run, user, Reply, _tools(request, attachment), trace=actions)
    except RuntimeError as e:  # step cap or no answer
        return {"reply": f"Sorry, I could not finish: {e}", "actions": actions}
    return {"reply": reply.text, "actions": actions}
