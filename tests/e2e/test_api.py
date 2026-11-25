"""Through the HTTP API and the worker with fake agents; at most one test per command."""

from fastapi.testclient import TestClient

from kg.api.app import create_app
from tests.fakes import FakeJudge, Pipeline

LOGIN = "The login request timeout must be under 5 s."
BAD = "The login request timeout must be under 5 s except on Mondays when it is fifty minutes."


def client(db):
    return TestClient(create_app(db))


def upload(c, content: bytes, name="a.txt") -> str:
    r = c.post("/documents", files={"file": (name, content, "text/plain")})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_new_version(db):  # C3
    c, p = client(db), Pipeline(db)
    doc_id = upload(c, LOGIN.encode())
    p.run()
    r = c.put(f"/documents/{doc_id}", files={"file": ("a.txt", b"Something else entirely.", "text/plain")})
    assert (r.status_code, r.json()["state"]) == (202, "Uploaded")
    assert c.put(f"/documents/{doc_id}", files={"file": ("a.txt", b"x", "text/plain")}).status_code == 409  # parse pending
    assert c.put("/documents/not-a-uuid", files={"file": ("a.txt", b"x", "text/plain")}).status_code == 422


def test_review_held_out_and_approve(db):  # C9 (and the queue)
    c, p = client(db), Pipeline(db)
    bad = {"key": "t", "name": "Login timeout", "type": "requirement", "facts": [BAD], "keywords": [], "invariants": []}
    p.generator.nodes, p.generator.revisions = [bad], [bad, bad]
    upload(c, LOGIN.encode())
    p.run()
    queue = c.get("/review/held-out").json()
    assert len(queue["items"]) == 1 and queue["next"] is None
    draft_id = queue["items"][0]["draft_id"]

    r = c.post(f"/review/{draft_id}/approve", json={"reviewer": "ann", "edits": {"facts": [LOGIN]}})
    assert r.status_code == 202
    assert c.post(f"/review/{draft_id}/approve", json={"reviewer": "bob"}).status_code == 409  # first wins
    p.run()
    assert p.one("select verification from nodes") == "human"
    assert c.get("/review/held-out").json()["items"] == []


def test_delete_document(db):  # C4
    c, p = client(db), Pipeline(db)
    doc_id = upload(c, LOGIN.encode())
    p.run()
    assert c.delete(f"/documents/{doc_id}").status_code == 204
    p.run()
    assert p.one("select state from nodes") == "Retired"
    assert c.delete(f"/documents/{doc_id}").status_code == 409
    assert c.delete("/documents/01900000-0000-7000-8000-000000000000").status_code == 404


def test_map(db):  # C19
    c, p = client(db), Pipeline(db, judge=FakeJudge(False))
    upload(c, LOGIN.encode())
    p.run()
    assert c.post("/map", json={"text": "  "}).status_code == 409  # case 46
    r = c.post("/map", json={"text": "login request timeout under 5 s"})
    assert r.status_code == 202 and r.json()["state"] == "Received"
    p.run()
    result = c.get(f"/map/{r.json()['id']}").json()
    assert result["state"] in ("Mapped", "NoMatch") and result["candidates"][0]["name"]
