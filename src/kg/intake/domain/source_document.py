import hashlib
from dataclasses import dataclass, field, replace

from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent


@dataclass(frozen=True)
class Passage:
    """A sentence. Its id is derived from (document, text), so an unchanged sentence keeps its id across versions."""

    id: str
    position: int
    text: str
    embedding: list[float] | None = field(default=None, repr=False, compare=False)


@dataclass(frozen=True)
class DocumentVersion:
    number: int
    filename: str
    content: bytes = field(repr=False)
    content_hash: str
    passages: tuple[Passage, ...] | None = None  # None until parsed


def _hash(content: bytes) -> str:
    if not content:
        raise Rejected("empty file")  # case 3
    return hashlib.sha256(content).hexdigest()


@dataclass
class SourceDocument:
    """§5.1, states and commands per §7.1."""

    id: str
    state: str  # Uploaded | Parsed | Building | Built | Deleted
    versions: list[DocumentVersion]
    built_version: int | None = None  # last version a batch finished; passage diffs are taken against it
    pending: DocumentVersion | None = None  # A14: upload received while Building, applied after BatchSettled
    embedding_model: str | None = None
    version: int = 0  # optimistic lock (D4)
    events: list[DomainEvent] = field(default_factory=list, repr=False)

    @property
    def current(self) -> DocumentVersion:
        return self.versions[-1]

    def _emit(self, name: str, /, **data) -> None:
        self.events.append(DomainEvent(name, {"document_id": self.id, **data}))

    def _live(self, reason: str) -> None:
        if self.state == "Deleted":
            raise Rejected(reason)

    # C1
    @classmethod
    def upload(cls, id: str, filename: str, content: bytes) -> "SourceDocument":
        doc = cls(id=id, state="Uploaded", versions=[DocumentVersion(1, filename, content, _hash(content))])
        doc._emit("DocumentUploaded", version=1)
        return doc

    # C2
    def check_parse(self) -> None:
        self._live("deleted")
        if self.state != "Uploaded":
            raise Rejected("already parsed")

    def parsed(self, passages: list[Passage], embedding_model: str) -> None:
        self.check_parse()
        self.versions[-1] = replace(self.current, passages=tuple(passages))
        self.embedding_model = embedding_model
        self.state = "Parsed"
        ids = [p.id for p in passages]
        built = next((v for v in self.versions if v.number == self.built_version), None)
        if built is None:
            self._emit("DocumentParsed", version=self.current.number, passage_ids=ids)  # P1: all passages
            return
        old = {p.id for p in built.passages}
        removed = [p.id for p in built.passages if p.id not in set(ids)]
        self._emit("ChangedPassagesDetected", version=self.current.number, passage_ids=[i for i in ids if i not in old])
        if removed:
            self._emit("PassagesRemoved", passage_ids=removed)  # P3

    def parse_failed(self, reason: str) -> None:
        self.check_parse()
        self._emit("ParseFailed", version=self.current.number, reason=reason)  # stays Uploaded; retry allowed (case 5)

    # C5, from the Intake side: the batch for the current version started
    def mark_building(self, version: int) -> None:
        self._live("deleted")
        if self.state != "Parsed":
            raise Rejected({"Uploaded": "not parsed", "Building": "batch already running", "Built": "nothing pending"}[self.state])
        if version != self.current.number:
            raise Rejected("batch is for an older version")
        self.state = "Building"

    # BatchSettled → Built, then apply a queued version (A14)
    def mark_built(self) -> None:
        if self.state != "Building":
            raise Rejected("no batch running")
        self.state, self.built_version = "Built", self.current.number
        if self.pending:
            pending, self.pending = self.pending, None
            self._apply(pending.filename, pending.content)

    # C3
    def upload_new_version(self, filename: str, content: bytes) -> None:
        self._live("upload it as a new document (A19)")
        h = _hash(content)
        if h == self.current.content_hash:
            raise Rejected("same content as the current version")  # case 8
        if self.state == "Uploaded":
            raise Rejected("parse in progress; retry after it ends")
        if self.state == "Building":
            self.pending = DocumentVersion(0, filename, content, h)  # last one wins (C3 concurrency)
            return
        self._apply(filename, content)

    def _apply(self, filename: str, content: bytes) -> None:
        n = self.current.number + 1
        self.versions.append(DocumentVersion(n, filename, content, _hash(content)))
        self.state = "Uploaded"
        self._emit("NewVersionUploaded", version=n)

    # C4
    def delete(self) -> None:
        self._live("already deleted")
        was = self.state
        self.state, self.pending = "Deleted", None
        self._emit("DocumentDeleted", was=was)  # P14 cancels a running batch
        live = next((v.passages for v in reversed(self.versions) if v.passages), None)
        if live:
            self._emit("PassagesRemoved", passage_ids=[p.id for p in live])  # P3
