from kg.intake.application.upload_document import IntakeUnitOfWork
from kg.shared.errors import NotFound


def delete_document(uow: IntakeUnitOfWork, document_id: str) -> None:
    """C4. P3 (provenance removal) and P14 (cancel a running batch) follow from its events."""
    with uow:
        doc = uow.documents.get(document_id)
        if doc is None:
            raise NotFound("document not found")
        doc.delete()
        uow.documents.save(doc)
