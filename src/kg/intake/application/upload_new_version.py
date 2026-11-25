import hashlib

from kg.intake.application.upload_document import IntakeUnitOfWork
from kg.shared.errors import NotFound, Rejected


def upload_new_version(uow: IntakeUnitOfWork, document_id: str, filename: str, content: bytes) -> str:
    """C3. Returns the document state after the upload (Uploaded, or Building when queued, A14)."""
    with uow:
        doc = uow.documents.get(document_id)
        if doc is None:
            raise NotFound("document not found")
        other = uow.documents.live_with_hash(hashlib.sha256(content).hexdigest())
        if other and other != document_id:  # also guards a queued upload, which the unique index cannot see yet
            raise Rejected(f"duplicate of document {other}")
        doc.upload_new_version(filename, content)
        uow.documents.save(doc)
        return doc.state
