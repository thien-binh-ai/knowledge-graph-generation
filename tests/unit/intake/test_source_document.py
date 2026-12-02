import hashlib
import uuid

import pytest

from kg.intake.domain.source_document import Passage, SourceDocument
from kg.shared.errors import Rejected
from kg.shared.events import DomainEvent
from kg.shared.ids import new_id


def doc_in(state: str) -> SourceDocument:
    doc = SourceDocument.upload(new_id(), "a.txt", b"one. two.")
    if state in ("Parsed", "Building", "Built"):
        doc.parsed([Passage("p1", 0, "one."), Passage("p2", 1, "two.")], "m")
    if state in ("Building", "Built"):
        doc.mark_building(1)
    if state == "Built":
        doc.mark_built()
    if state == "Deleted":
        doc.delete()
    doc.events.clear()
    return doc


def names(doc):
    return [e.name for e in doc.events]


def test_upload_is_uploaded_and_raises_document_uploaded():  # case 1
    id = new_id()
    doc = SourceDocument.upload(id, "a.txt", b"hello")

    assert doc.state == "Uploaded"
    assert doc.current.number == 1
    assert doc.current.content_hash == hashlib.sha256(b"hello").hexdigest()
    assert doc.events == [DomainEvent("DocumentUploaded", {"document_id": id, "version": 1})]


def test_new_id_is_uuid7_and_time_ordered():
    ids = [uuid.UUID(new_id()) for _ in range(50)]
    assert all(i.version == 7 and i.variant == "specified in RFC 4122" for i in ids)
    assert [i.int >> 80 for i in ids] == sorted(i.int >> 80 for i in ids)


# §7.1 Parse column (case 5)
def test_parse_uploaded():
    doc = doc_in("Uploaded")
    doc.parsed([Passage("p1", 0, "one.")], "m")
    assert doc.state == "Parsed" and names(doc) == ["DocumentParsed"]


def test_parse_failed_stays_uploaded_and_can_retry():  # case 5
    doc = doc_in("Uploaded")
    doc.parse_failed("bad bytes")
    assert doc.state == "Uploaded" and names(doc) == ["ParseFailed"]
    doc.parsed([Passage("p1", 0, "one.")], "m")
    assert doc.state == "Parsed"


@pytest.mark.parametrize("state", ["Parsed", "Building", "Built", "Deleted"])
def test_parse_rejected(state):
    with pytest.raises(Rejected):
        doc_in(state).parsed([], "m")


# §7.1 Start batch column
def test_start_batch_parsed():
    doc = doc_in("Parsed")
    doc.mark_building(1)
    assert doc.state == "Building"


@pytest.mark.parametrize("state", ["Uploaded", "Building", "Built", "Deleted"])
def test_start_batch_rejected(state):
    with pytest.raises(Rejected):
        doc_in(state).mark_building(1)


# §7.1 Upload new version column
@pytest.mark.parametrize("state", ["Parsed", "Built"])
def test_new_version_from_parsed_or_built(state):
    doc = doc_in(state)
    doc.upload_new_version("a.txt", b"one. three.")
    assert (doc.state, doc.current.number, names(doc)) == ("Uploaded", 2, ["NewVersionUploaded"])


def test_new_version_while_building_is_queued_last_wins():  # case 7, A14
    doc = doc_in("Building")
    doc.upload_new_version("a.txt", b"v2")
    doc.upload_new_version("a.txt", b"v3")
    assert doc.state == "Building" and doc.events == [] and doc.pending.content == b"v3"
    doc.mark_built()
    assert (doc.state, doc.current.content, names(doc)) == ("Uploaded", b"v3", ["NewVersionUploaded"])


@pytest.mark.parametrize("state", ["Uploaded", "Deleted"])
def test_new_version_rejected(state):
    with pytest.raises(Rejected):
        doc_in(state).upload_new_version("a.txt", b"other")


def test_new_version_same_content_rejected():  # case 8
    with pytest.raises(Rejected, match="same content"):
        doc_in("Built").upload_new_version("a.txt", b"one. two.")


def test_new_version_parse_diffs_against_built_version():  # case 6 (domain part)
    doc = doc_in("Built")
    doc.upload_new_version("a.txt", b"one. three. four.")
    doc.parsed([Passage("p1", 0, "one."), Passage("p3", 1, "three."), Passage("p4", 2, "four.")], "m")
    # p2 was dropped, but the graph only grows: its nodes keep their provenance (no PassagesRemoved)
    assert [(e.name, e.data["passage_ids"]) for e in doc.events[1:]] == [
        ("ChangedPassagesDetected", ["p3", "p4"]),
    ]


# §7.1 Delete column: the graph only grows, so deleting never removes provenance
@pytest.mark.parametrize("state,events", [
    ("Uploaded", ["DocumentDeleted"]),
    ("Parsed", ["DocumentDeleted"]),
    ("Building", ["DocumentDeleted"]),
    ("Built", ["DocumentDeleted"]),
])
def test_delete(state, events):
    doc = doc_in(state)
    doc.delete()
    assert doc.state == "Deleted" and names(doc) == events


def test_delete_deleted_rejected():
    with pytest.raises(Rejected, match="already deleted"):
        doc_in("Deleted").delete()
