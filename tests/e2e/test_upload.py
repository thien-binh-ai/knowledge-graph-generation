from fastapi.testclient import TestClient
from sqlalchemy import text

from kg.api.app import create_app


def test_post_documents_returns_201_and_writes_outbox(db):  # case 1
    client = TestClient(create_app(db))

    r = client.post("/documents", files={"file": ("a.txt", b"hello world", "text/plain")})

    assert r.status_code == 201
    assert r.json()["state"] == "Uploaded"
    with db.connect() as conn:
        assert conn.execute(text("select name from outbox")).scalar_one() == "DocumentUploaded"


def test_batch_upload_saves_good_files_and_reports_rejected_ones(db):
    client = TestClient(create_app(db))
    files = [("a.txt", b"alpha"), ("copy.txt", b"alpha"), ("empty.txt", b""), ("b.txt", b"beta")]

    r = client.post("/documents/batch", files=[("files", (n, c, "text/plain")) for n, c in files])

    assert r.status_code == 200
    a, copy, empty, b = r.json()
    assert [x["filename"] for x in (a, copy, empty, b)] == [n for n, _ in files]
    assert a["state"] == b["state"] == "Uploaded"
    assert copy["error"] == f"duplicate of document {a['id']}" and empty["error"] == "empty file"
    with db.connect() as conn:
        assert conn.execute(text("select count(*) from documents")).scalar_one() == 2
        assert conn.execute(text("select count(*) from outbox where name = 'DocumentUploaded'")).scalar_one() == 2


def test_list_documents_counts_draft_progress_per_document(db):
    client = TestClient(create_app(db))
    a = client.post("/documents", files={"file": ("a.txt", b"alpha", "text/plain")}).json()["id"]
    b = client.post("/documents", files={"file": ("b.txt", b"beta", "text/plain")}).json()["id"]
    with db.begin() as conn:
        batch = "00000000-0000-0000-0000-000000000001"
        conn.execute(text("insert into batches values (:b, :d, 1, 'Running', 1, '{}', 1)"), {"b": batch, "d": a})
        for table, state in [("node_drafts", "Accepted"), ("node_drafts", "HeldOut"), ("node_drafts", "Rejected"),
                             ("edge_drafts", "Dropped"), ("edge_drafts", "Proposed"), ("edge_drafts", "Accepted")]:
            conn.execute(text(f"insert into {table} (id, batch_id, state, data, version) "
                              "values (gen_random_uuid(), :b, :s, '{}', 1)"), {"b": batch, "s": state})

    docs = {d["id"]: d for d in client.get("/documents").json()}

    counts = lambda d: (d["drafts_total"], d["drafts_done"], d["drafts_held_out"])  # noqa: E731
    assert counts(docs[a]) == (6, 3, 1)
    assert counts(docs[b]) == (0, 0, 0)
