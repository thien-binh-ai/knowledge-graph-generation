from dataclasses import replace
from collections.abc import Callable

from kg.intake.application.upload_document import IntakeUnitOfWork
from kg.intake.domain.source_document import Passage
from kg.semantic.ports import Embedder
from kg.shared.errors import NotFound

Parser = Callable[[str, bytes], list[Passage]]


def parse_document(uow: IntakeUnitOfWork, parse: Parser, embedder: Embedder, document_id: str) -> None:
    """C2 (on DocumentUploaded / NewVersionUploaded). Parsing and embedding run outside the transaction."""
    with uow:
        doc = uow.documents.get(document_id)
    if doc is None:
        raise NotFound("document not found")
    doc.check_parse()  # a redelivered event stops here instead of re-embedding
    try:
        passages = parse(doc.id, doc.current.content)
    except ValueError as e:
        with uow:
            doc = uow.documents.get(document_id)
            doc.parse_failed(str(e))
            uow.documents.save(doc)
        return
    vectors = embedder.embed([p.text for p in passages])  # embedder down → raises → outbox retries
    with uow:
        doc = uow.documents.get(document_id)
        doc.parsed([replace(p, embedding=v) for p, v in zip(passages, vectors)], embedder.model_name)
        uow.documents.save(doc)
