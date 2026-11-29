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


def test_map_skill_command(db):  # /skill-name pins a skill for the mapper harness
    c, p = client(db), Pipeline(db, judge=FakeJudge(False))
    upload(c, LOGIN.encode())
    p.run()
    assert "query-reading" in [s["name"] for s in c.get("/map/skills").json()]
    bad = c.post("/map", json={"text": "/nope login timeout"})
    assert bad.status_code == 422 and "/query-reading" in bad.json()["detail"]
    assert c.post("/map", json={"text": "/query-reading"}).status_code == 422
    r = c.post("/map", json={"text": "/query-reading login request timeout under 5 s"})
    assert r.status_code == 202
    p.run()
    assert p.extractor.pinned[-1] == ["query-reading"]
    assert c.get(f"/map/{r.json()['id']}").json()["candidates"][0]["name"]


def test_chat_assistant_orchestrates_tools(db, monkeypatch):  # POST /chat
    from kg.api import chat
    from tests.fakes import ScriptedChatModel

    c, p = client(db), Pipeline(db, judge=FakeJudge(False))
    upload(c, LOGIN.encode())
    p.run()
    import threading
    import time
    done = threading.Event()

    def worker_loop():  # stands in for the worker: answers the MappingRequested that ask_graph writes
        while not done.is_set():
            p.run()
            time.sleep(0.05)

    worker = threading.Thread(target=worker_loop)
    model = ScriptedChatModel(
        [("ask_graph", {"question": "login timeout"})],
        [("list_documents", {})],
        [("Reply", {"status": "answered", "message": "It must finish in under 5 seconds.",
                    "points": [{"text": "The login request must complete in under 5 s."}]})])
    monkeypatch.setattr(chat, "_model", lambda: model)
    worker.start()
    try:
        r = c.post("/chat", data={"message": "What is the login timeout?",
                                  "history": '[{"role": "user", "text": "hi"}, {"role": "assistant", "text": "hello"}]'})
    finally:
        done.set()
        worker.join()
    assert r.status_code == 200, r.text
    body = r.json()
    assert [a["tool"] for a in body["actions"]] == ["ask_graph", "list_documents"]
    assert body["status"] == "answered" and body["reply"] == "It must finish in under 5 seconds."
    asked = body["actions"][0]["result"]
    assert asked["state"] in ("Mapped", "NoMatch") and asked["candidates"][0]["name"]
    assert body["actions"][1]["result"][0]["filename"] == "a.txt"


def test_chat_upload_needs_an_attachment_and_uploads_once(db, monkeypatch):
    from kg.api import chat
    from tests.fakes import ScriptedChatModel

    c = client(db)
    model = ScriptedChatModel([("upload_document", {})], [("upload_document", {})],
                              [("Reply", {"status": "action", "message": "Uploaded."})])
    monkeypatch.setattr(chat, "_model", lambda: model)
    r = c.post("/chat", data={"message": "add this"}, files={"file": ("rules.txt", LOGIN.encode(), "text/plain")})
    first, second = (a["result"] for a in r.json()["actions"])
    assert first["filename"] == "rules.txt" and second == first  # a repeated call does not upload twice
    assert c.get("/documents").json()[0]["filename"] == "rules.txt"

    model = ScriptedChatModel([("upload_document", {})], [("Reply", {"status": "action", "message": "No file."})])
    monkeypatch.setattr(chat, "_model", lambda: model)
    r = c.post("/chat", data={"message": "add this"})
    assert "error" in r.json()["actions"][0]["result"]
    assert c.post("/chat", data={"message": "  "}).status_code == 422
    assert c.post("/chat", data={"message": "x", "history": "not json"}).status_code == 422
