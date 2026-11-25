from uuid import UUID

from fastapi import APIRouter, Request, UploadFile
from sqlalchemy import text

from kg.intake.application.delete_document import delete_document
from kg.intake.application.upload_document import upload_document
from kg.intake.application.upload_new_version import upload_new_version
from kg.intake.infrastructure.sql_repository import SqlIntakeUnitOfWork

router = APIRouter()


@router.get("/documents")
def list_documents(request: Request) -> list[dict]:
    with request.app.state.engine.connect() as conn:
        rows = conn.execute(
            text("""
                select d.id, d.state, d.built_version,
                       v.filename, v.number as version, v.parsed,
                       (select count(*) from passages p where p.document_id = d.id) as passage_count
                from documents d
                left join document_versions v on v.document_id = d.id and v.number = (
                    select max(v2.number) from document_versions v2 where v2.document_id = d.id
                )
                where d.state <> 'Deleted'
                order by d.id desc
            """)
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
            }
            for r in rows
        ]


@router.post("/documents", status_code=201)
async def post_document(file: UploadFile, request: Request) -> dict:  # C1
    doc = upload_document(SqlIntakeUnitOfWork(request.app.state.engine), file.filename or "", await file.read())
    return {"id": doc.id, "state": doc.state}


@router.put("/documents/{document_id}", status_code=202)
async def put_document(document_id: UUID, file: UploadFile, request: Request) -> dict:  # C3
    state = upload_new_version(SqlIntakeUnitOfWork(request.app.state.engine), str(document_id),
                               file.filename or "", await file.read())
    return {"id": str(document_id), "state": state, "queued": state == "Building"}


@router.delete("/documents/{document_id}", status_code=204)
def remove_document(document_id: UUID, request: Request) -> None:  # C4
    delete_document(SqlIntakeUnitOfWork(request.app.state.engine), str(document_id))
