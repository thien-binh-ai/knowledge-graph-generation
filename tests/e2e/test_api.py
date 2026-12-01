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


def test_a_draft_merged_into_a_node_is_not_listed_again(db):  # GET /graph/nodes
    c, p = client(db), Pipeline(db)  # the judge says "same": the second draft merges into the first node
    p.generator.nodes = [{"key": "a", "name": "Plan A", "type": "level", "facts": ["Plan A costs 10."],
                          "keywords": [], "invariants": ["price = 10"]},
                         {"key": "b", "name": "Plan A (top tier)", "type": "level", "facts": ["Plan A costs 10."],
                          "keywords": [], "invariants": []}]
    upload(c, b"Plan A costs 10.")
    p.run()
    nodes = c.get("/graph/nodes").json()["nodes"]
    assert p.one("select count(*) from nodes where state = 'Active'") == 1
    assert [n["is_draft"] for n in nodes] == [False]  # one node, no second copy from the merged draft


class ScriptedLlm:
    """The fast path's model: a reply per system prompt, in order; records each call."""

    def __init__(self, **by_prompt):
        self.by_prompt, self.calls = {k: list(v) for k, v in by_prompt.items()}, []

    def complete_json(self, system, user):
        from kg.api import chat, verify

        name = {chat.GOAL: "goal", chat.PICK: "pick", verify.SYSTEM: "verify", chat.REPLY: "reply"}[system]
        self.calls.append(name)
        return self.by_prompt[name].pop(0)


def _fast_setup(db, monkeypatch, llm):
    import threading
    import time

    from kg.api import chat

    c, p = client(db), Pipeline(db, judge=FakeJudge(False))
    upload(c, LOGIN.encode())
    p.run()
    monkeypatch.setattr(chat, "_fast_llm", lambda: llm)
    done = threading.Event()

    def worker_loop():  # stands in for the worker: answers the MappingRequested the fast path writes
        while not done.is_set():
            p.run()
            time.sleep(0.05)

    worker = threading.Thread(target=worker_loop)
    worker.start()
    return c, p, done, worker


def test_chat_fast_path_verifies_the_users_data(db, monkeypatch):  # POST /chat, a user-data turn
    llm = ScriptedLlm(goal=[{"goal": "login limit"}], pick=[], verify=[], reply=[])
    c, p, done, worker = _fast_setup(db, monkeypatch, llm)
    try:
        node = p.one("select id::text from nodes where state = 'Active' limit 1")
        llm.by_prompt["pick"] = [{"user_data": True, "targets": ["n1"]}]  # short ids; the only candidate
        llm.by_prompt["verify"] = [{"r": "t", "tree": {"op": "and", "r": "t", "children": [
            {"c": 1, "var": "login time", "v": "3 s", "r": "t"}]}}]
        llm.by_prompt["reply"] = [{"verdict": "true", "message": "Yes, 3 s is within the limit."}]
        body = c.post("/chat", data={"message": "My login took 3 s. Is that within the limit?"}).json()
    finally:
        done.set()
        worker.join()
    assert llm.calls == ["goal", "pick", "verify", "reply"]
    assert [a["tool"] for a in body["actions"]] == ["ask_graph", "pick_targets", "verify", "write_reply"]
    verified = body["actions"][2]["result"][0]
    assert verified["result"] == "true" and verified["tree"]["children"][0]["user_value"] == "3 s"
    assert body["status"] == "answered" and body["reply"] == "Yes, 3 s is within the limit."


def test_chat_fast_path_reply_that_contradicts_verify_is_not_shown(db, monkeypatch):
    llm = ScriptedLlm(goal=[{"goal": "login limit"}], pick=[], verify=[], reply=[])
    c, p, done, worker = _fast_setup(db, monkeypatch, llm)
    try:
        node = p.one("select id::text from nodes where state = 'Active' limit 1")
        llm.by_prompt["pick"] = [{"user_data": True, "targets": ["n1"]}]  # short ids; the only candidate
        llm.by_prompt["verify"] = [{"r": "u", "tree": {"op": "and", "r": "u", "children": [
            {"c": 1, "var": "login time", "v": "", "r": "u"}]}}]
        llm.by_prompt["reply"] = [{"verdict": "true", "message": "Yes, you are within it."}]  # verify said unknown
        body = c.post("/chat", data={"message": "Am I within the login limit?"}).json()
    finally:
        done.set()
        worker.join()
    assert body["status"] == "unverified" and "Yes" not in body["reply"]


def test_chat_plain_question_skips_the_fast_path(db, monkeypatch):  # no user data: the assistant agent answers
    from kg.api import chat
    from tests.fakes import ScriptedChatModel

    llm = ScriptedLlm(goal=[{"goal": ""}], pick=[{"user_data": False, "targets": []}], verify=[], reply=[])
    c, p, done, worker = _fast_setup(db, monkeypatch, llm)
    model = ScriptedChatModel([("Reply", {"status": "answered", "message": "Under 5 seconds."})])
    monkeypatch.setattr(chat, "_model", lambda: model)
    try:
        body = c.post("/chat", data={"message": "What is the login timeout?"}).json()
    finally:
        done.set()
        worker.join()
    assert "verify" not in llm.calls and body["reply"] == "Under 5 seconds."


def test_graph_pages_search_detail_and_neighbors(db):  # GET /graph/nodes paging, /search, /{id}, /neighbors
    c, p = client(db), Pipeline(db, judge=FakeJudge(False))
    p.generator.nodes = [
        {"key": k, "name": name, "type": "requirement", "facts": [fact], "keywords": [], "invariants": []}
        for k, name, fact in [("a", "Login timeout", LOGIN), ("b", "Auth limit", "Authentication limits are strict."),
                              ("c", "Report cycle", "Reports are filed monthly.")]]
    upload(c, (LOGIN + " Authentication limits are strict. Reports are filed monthly.").encode())
    p.run()

    first = c.get("/graph/nodes?limit=2&detail=false").json()
    assert first["total"] == 3 and len(first["nodes"]) == 2 and first["next_cursor"]
    assert "facts" not in first["nodes"][0]  # lightweight
    rest = c.get(f"/graph/nodes?limit=2&detail=false&after={first['next_cursor']}").json()
    assert len(rest["nodes"]) == 1 and rest["next_cursor"] is None
    assert len({n["id"] for n in first["nodes"] + rest["nodes"]}) == 3

    hits = c.get("/graph/nodes/search?q=login").json()["nodes"]
    assert [h["name"] for h in hits] == ["Login timeout"]
    detail = c.get(f"/graph/nodes/{hits[0]['id']}").json()
    assert detail["facts"] == [LOGIN] and "trace" in detail
    assert c.get("/graph/nodes/01900000-0000-7000-8000-000000000000").status_code == 404

    hood = c.get(f"/graph/nodes/{hits[0]['id']}/neighbors").json()
    assert [n["id"] for n in hood["nodes"]] == [hits[0]["id"]] and hood["relations"] == []
    rels = c.get("/graph/relations").json()
    assert set(rels) >= {"relations", "total", "next_cursor"}
