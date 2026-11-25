from kg.construction.domain.batch import ConstructionBatch
from kg.construction.domain.repositories import ConstructionUnitOfWork
from kg.shared.errors import Rejected
from kg.shared.ids import new_id


def start_batch(uow: ConstructionUnitOfWork, intake, document_id: str, version: int, passage_ids: list[str]) -> None:
    """C5 (P1 on DocumentParsed: all passages; P2 on ChangedPassagesDetected: only the changed ones).

    Uses the prompt version that is Active right now, for the whole batch (§5.2). Intake moves the
    document to Building when it sees BatchStarted.
    """
    doc = intake.document(document_id)
    if doc is None or doc["state"] != "Parsed" or doc["version"] != version:
        raise Rejected("document is not waiting for a batch")
    with uow:
        if uow.batches.running_for(document_id):  # the partial unique index also guards a race
            raise Rejected("a batch is already running for this document")
        batch = ConstructionBatch.start(new_id(), document_id, version, passage_ids, uow.prompt.get().active.number)
        uow.batches.save(batch)
