"""Intake's side of the batch lifecycle: BatchStarted → Building, BatchSettled → Built (+ queued version, A14)."""

import logging

from kg.intake.application.upload_document import IntakeUnitOfWork
from kg.shared.errors import NotFound, Rejected

log = logging.getLogger(__name__)


def mark_building(uow: IntakeUnitOfWork, document_id: str, version: int) -> None:
    with uow:
        doc = uow.documents.get(document_id)
        if doc is None:
            raise NotFound("document not found")
        doc.mark_building(version)
        uow.documents.save(doc)


def mark_built(uow: IntakeUnitOfWork, document_id: str) -> None:
    try:
        with uow:
            doc = uow.documents.get(document_id)
            if doc is None:
                raise NotFound("document not found")
            doc.mark_built()
            uow.documents.save(doc)
    except Rejected as e:
        if "duplicate" not in str(e):
            raise
        # The queued version now duplicates another document: drop it, still mark this one Built.
        log.warning("document %s: queued version dropped: %s", document_id, e)
        with uow:
            doc = uow.documents.get(document_id)
            doc.pending = None
            doc.mark_built()
            uow.documents.save(doc)
