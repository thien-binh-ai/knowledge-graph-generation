from typing import Protocol

from kg.intake.domain.repository import SourceDocumentRepository
from kg.intake.domain.source_document import SourceDocument
from kg.shared.ids import new_id


class IntakeUnitOfWork(Protocol):
    documents: SourceDocumentRepository

    def __enter__(self) -> "IntakeUnitOfWork": ...
    def __exit__(self, *exc) -> bool | None: ...


def upload_document(uow: IntakeUnitOfWork, filename: str, content: bytes) -> SourceDocument:
    """C1."""
    doc = SourceDocument.upload(new_id(), filename, content)
    with uow:
        uow.documents.save(doc)
    return doc
