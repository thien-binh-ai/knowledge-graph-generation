import mimetypes
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, UploadFile
from sqlalchemy import text

from kg.api.auth import require_admin
from kg.construction.domain import edge_draft, node_draft
from kg.intake.application.delete_document import delete_document
from kg.intake.application.upload_document import upload_document
from kg.intake.application.upload_new_version import upload_new_version
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork
from kg.shared.errors import Rejected

router = APIRouter(dependencies=[Depends(require_admin)])


@router.get("/documents")
def list_documents(request: Request) -> list[dict]:
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(
            text("""
                select d.id, d.state, d.built_version,
                       v.filename, v.number as version, v.parsed,
                       (select count(*) from passages p where p.document_id = d.id) as passage_count,
                       progress.total, progress.done, progress.held_out
                from documents d
                left join document_versions v on v.document_id = d.id and v.number = (
                    select max(v2.number) from document_versions v2 where v2.document_id = d.id
                )
                left join lateral (  -- the drafts of the current version's batch
                    select count(*) as total,
                           count(*) filter (where (x.kind = 'node' and x.state = any(:node_done))
                                               or (x.kind = 'edge' and x.state = any(:edge_done))) as done,
                           count(*) filter (where x.state = 'HeldOut') as held_out
                    from batches b
                    join lateral (
                        select 'node' as kind, state from node_drafts where batch_id = b.id
                        union all
                        select 'edge', state from edge_drafts where batch_id = b.id
                    ) x on true
                    where b.document_id = d.id and b.version_number = v.number and b.state <> 'Cancelled'
                ) progress on true
                where d.state <> 'Deleted'
                order by d.id desc
            """),
            {"node_done": list(node_draft.TERMINAL), "edge_done": list(edge_draft.TERMINAL)},
        ).all()
        return [
            {
                "id": str(r.id),
                "state": r.state,
                "filename": r.filename or "unknown",
                "version": r.version or 1,
                "built_version": r.built_version,
                "parsed": bool(r.parsed),
                "passage_count": r.passage_count or 0,
                "drafts_total": r.total or 0,
                "drafts_done": r.done or 0,
                "drafts_held_out": r.held_out or 0,
            }
            for r in rows
        ]


@router.post("/documents", status_code=201)
async def post_document(file: UploadFile, request: Request) -> dict:  # C1
    doc = upload_document(SqlIntakeUnitOfWork(request.app.state.engine), file.filename or "", await file.read())
    return {"id": doc.id, "state": doc.state}


@router.post("/documents/batch")
async def post_documents(files: list[UploadFile], request: Request) -> list[dict]:  # C1, once per file
    """One result per file, in order. Each file commits on its own: a rejected one does not undo the others."""
    results = []
    for file in files:
        name = file.filename or ""
        try:
            doc = upload_document(SqlIntakeUnitOfWork(request.app.state.engine), name, await file.read())
            results.append({"filename": name, "id": doc.id, "state": doc.state})
        except Rejected as e:
            results.append({"filename": name, "error": str(e)})
    return results


def _current_version(conn, document_id: UUID):
    row = conn.execute(
        text("select v.number, v.filename, v.content from documents d join document_versions v on v.document_id = d.id "
             "where d.id = :id and d.state <> 'Deleted' order by v.number desc limit 1"),
        {"id": document_id},
    ).first()
    if row is None:
        raise HTTPException(404, "document not found")
    return row


_VIEWABLE = {".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8", ".md": "text/plain; charset=utf-8"}


@router.get("/documents/{document_id}/file")
def get_document_file(document_id: UUID, request: Request) -> Response:
    """The original file of the current version. PDF and text open inline in the viewer; any other type (Word) is
    sent as a download, so the browser never renders an uploaded file it cannot show safely."""
    with request.app.state.engine.connect() as conn:
        v = _current_version(conn, document_id)
    ext = "." + v.filename.rsplit(".", 1)[-1].lower() if "." in v.filename else ""
    media = _VIEWABLE.get(ext) or mimetypes.guess_type(v.filename)[0] or "application/octet-stream"
    disposition = "inline" if ext in _VIEWABLE else "attachment"
    return Response(bytes(v.content), media_type=media, headers={
        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(v.filename)}",
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store",
    })


@router.get("/documents/{document_id}/passages")
def get_document_passages(document_id: UUID, request: Request) -> dict:
    """The text the parser extracted from the current version, in reading order: what the graph was built from."""
    with request.app.state.engine.connect() as conn:
        v = _current_version(conn, document_id)
        rows = conn.execute(
            text("select text from passages where document_id = :d and version_number = :n order by position"),
            {"d": document_id, "n": v.number},
        ).all()
    return {"filename": v.filename, "version": v.number, "passages": [r.text for r in rows]}


@router.put("/documents/{document_id}", status_code=202)
async def put_document(document_id: UUID, file: UploadFile, request: Request) -> dict:  # C3
    state = upload_new_version(SqlIntakeUnitOfWork(request.app.state.engine), str(document_id),
                               file.filename or "", await file.read())
    return {"id": str(document_id), "state": state, "queued": state == "Building"}


@router.delete("/documents/{document_id}", status_code=204)
def remove_document(document_id: UUID, request: Request) -> None:  # C4
    delete_document(SqlIntakeUnitOfWork(request.app.state.engine), str(document_id))
