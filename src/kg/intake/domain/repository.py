from typing import Protocol

from kg.intake.domain.source_document import SourceDocument


class SourceDocumentRepository(Protocol):
    def get(self, id: str) -> SourceDocument | None: ...

    def save(self, doc: SourceDocument) -> None:
        """Insert or update (optimistic lock), store new versions and passages, and write pending events to the outbox."""

    def live_with_hash(self, content_hash: str) -> str | None:
        """Id of a non-deleted document whose current content has this hash (A13)."""
