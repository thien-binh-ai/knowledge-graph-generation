"""Through the HTTP API and the worker with fake agents; at most one test per command."""

from fastapi.testclient import TestClient

from kg.api.app import create_app
from tests.fakes import FakeJudge, Pipeline

LOGIN = "The login request timeout must be under 5 s."
BAD = "The login request timeout must be under 5 s except on Mondays when it is fifty minutes."


def raw_client(db):
    return TestClient(create_app(db))


def client(db):
    c = TestClient(create_app(db))
    r = c.post("/auth/login", json={"username": "admin", "password": "cse123456"})
    assert r.status_code == 200, r.text
    c.headers.update({"Authorization": f"Bearer {r.json()['token']}"})
    return c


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
    assert p.one("select state from nodes") == "Active"  # the graph only grows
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


def test_conversations_persisted_per_user(db, monkeypatch):
    from kg.api import chat
    from tests.fakes import ScriptedChatModel

    c = client(db)
    models = iter([
        ScriptedChatModel([("Reply", {"status": "answered", "message": "First answer."})]),
        ScriptedChatModel([("Reply", {"status": "answered", "message": "Second answer."})]),
    ])
    monkeypatch.setattr(chat, "_model", lambda: next(models))

    r1 = c.post("/chat", data={"message": "Hello world", "user_id": "alice"})
    assert r1.status_code == 200
    body1 = r1.json()
    conv_id = body1["conversation_id"]
    assert conv_id and body1["reply"] == "First answer."

    r2 = c.post("/chat", data={"message": "Follow up", "user_id": "alice", "conversation_id": conv_id})
    assert r2.status_code == 200 and r2.json()["conversation_id"] == conv_id

    # Isolated per user_id
    alice_list = c.get("/conversations?user_id=alice").json()
    assert len(alice_list) == 1 and alice_list[0]["id"] == conv_id and alice_list[0]["title"] == "Hello world"
    assert c.get("/conversations?user_id=bob").json() == []
    assert c.get(f"/conversations/{conv_id}?user_id=bob").status_code == 404

    # Strict message order preserved
    detail = c.get(f"/conversations/{conv_id}?user_id=alice").json()
    assert [(t["role"], t["text"]) for t in detail["turns"]] == [
        ("user", "Hello world"),
        ("assistant", "First answer."),
        ("user", "Follow up"),
        ("assistant", "Second answer."),
    ]

    # Rename and delete
    renamed = c.patch(f"/conversations/{conv_id}", json={"user_id": "alice", "title": "Renamed chat"})
    assert renamed.status_code == 200 and renamed.json()["title"] == "Renamed chat"
    assert c.delete(f"/conversations/{conv_id}?user_id=bob").status_code == 404
    assert c.delete(f"/conversations/{conv_id}?user_id=alice").status_code == 204
    assert c.get("/conversations?user_id=alice").json() == []


def test_auth_and_role_authorization(db):
    anon = raw_client(db)
    # Public health endpoint works without auth
    assert anon.get("/health").status_code == 200

    # Protected endpoints reject unauthenticated requests with 401
    for path in ("/documents", "/review/held-out", "/graph/nodes", "/auth/me", "/auth/users"):
        assert anon.get(path).status_code == 401

    # Wrong password rejected
    assert anon.post("/auth/login", json={"username": "admin", "password": "wrong"}).status_code == 401

    # Seeded ADMIN logs in and accesses admin endpoints
    admin_res = anon.post("/auth/login", json={"username": "admin", "password": "cse123456"})
    assert admin_res.status_code == 200
    admin_body = admin_res.json()
    assert admin_body["user"]["username"] == "admin" and admin_body["user"]["role"] == "ADMIN"
    admin_headers = {"Authorization": f"Bearer {admin_body['token']}"}
    assert anon.get("/documents", headers=admin_headers).status_code == 200
    assert anon.get("/review/held-out", headers=admin_headers).status_code == 200
    assert anon.get("/graph/nodes", headers=admin_headers).status_code == 200
    assert anon.get("/auth/users", headers=admin_headers).status_code == 200

    # Self-registered USER gets role USER and is forbidden from ADMIN endpoints (403)
    user_res = anon.post("/auth/register", json={"username": "student1", "password": "password123"})
    assert user_res.status_code == 201
    user_body = user_res.json()
    assert user_body["user"]["role"] == "USER"
    user_headers = {"Authorization": f"Bearer {user_body['token']}"}
    assert anon.get("/auth/me", headers=user_headers).json()["role"] == "USER"
    for path in ("/documents", "/review/held-out", "/graph/nodes", "/auth/users"):
        assert anon.get(path, headers=user_headers).status_code == 403

    # USER conversations are scoped to authenticated user's id (cannot spoof another user_id)
    conv = anon.post("/conversations", json={"user_id": "someone-else", "title": "My chat"}, headers=user_headers)
    assert conv.status_code == 201
    assert conv.json()["user_id"] == user_body["user"]["id"]
    assert len(anon.get("/conversations?user_id=someone-else", headers=user_headers).json()) == 1

    # Logout revokes session token
    assert anon.post("/auth/logout", headers=user_headers).status_code == 204
    assert anon.get("/auth/me", headers=user_headers).status_code == 401


def test_chat_persists_user_and_error_reply_on_llm_failure(db, monkeypatch):
    from kg.api import chat
    from kg.harness.runner import Harness

    def failing_run(self, *args, **kwargs):
        err = Exception("quota exceeded")
        err.status_code = 402
        err.body = {"error": {"type": "quota_exceeded_error", "message": "Monthly quota reached"}}
        raise err

    anon = raw_client(db)
    reg = anon.post("/auth/register", json={"username": "student_err", "password": "password123"}).json()
    headers = {"Authorization": f"Bearer {reg['token']}"}
    monkeypatch.setattr(chat, "_model", lambda: object())
    monkeypatch.setattr(Harness, "run", failing_run)

    res = anon.post("/chat", data={"message": "Học bổng loại 1 cần GPA bao nhiêu?"}, headers=headers)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "error" and "402" in body["reply"] and body["conversation_id"]

    # Reloading history from DB returns BOTH the user's question and the assistant error reply
    conv = anon.get(f"/conversations/{body['conversation_id']}", headers=headers).json()
    assert [(t["role"], t["status"]) for t in conv["turns"]] == [("user", None), ("assistant", "error")]
    assert conv["turns"][0]["text"] == "Học bổng loại 1 cần GPA bao nhiêu?"
    assert "Monthly quota reached" in conv["turns"][1]["text"]


def test_view_document_file_and_text(db):  # the viewer: original file inline, extracted passages
    c, p = client(db), Pipeline(db)
    doc_id = upload(c, LOGIN.encode(), "rules.txt")
    p.run()
    f = c.get(f"/documents/{doc_id}/file")
    assert f.status_code == 200 and f.content == LOGIN.encode()
    assert f.headers["content-disposition"].startswith("inline") and "text/plain" in f.headers["content-type"]
    assert f.headers["x-content-type-options"] == "nosniff"
    body = c.get(f"/documents/{doc_id}/passages").json()
    assert body["filename"] == "rules.txt" and body["version"] == 1 and body["passages"] == [LOGIN]


def test_word_file_is_downloaded_not_shown(db):
    c = client(db)
    doc_id = upload(c, LOGIN.encode(), "rules.docx")
    assert c.get(f"/documents/{doc_id}/file").headers["content-disposition"].startswith("attachment")


def test_viewer_needs_admin_and_a_live_document(db):
    assert raw_client(db).get("/documents/01900000-0000-7000-8000-000000000000/file").status_code == 401
    c = client(db)
    assert c.get("/documents/01900000-0000-7000-8000-000000000000/file").status_code == 404
    doc_id = upload(c, LOGIN.encode())
    c.delete(f"/documents/{doc_id}")
    assert c.get(f"/documents/{doc_id}/passages").status_code == 404


def test_prompt_tracking_and_excel_export(db):
    from io import BytesIO

    from openpyxl import load_workbook

    from kg.api.conversations import append_message, ensure_conversation

    conv, _ = ensure_conversation(db, "alice", None, "What is the login timeout?")
    append_message(db, conv, "user", "What is the login timeout?")
    append_message(db, conv, "assistant", "Under 5 s.", status="answered")
    append_message(db, conv, "user", "And on Mondays?")
    other, _ = ensure_conversation(db, "bob", None, "Upload rules")
    append_message(db, other, "user", "Upload rules")

    anon = raw_client(db)
    assert anon.get("/prompts").status_code == 401
    user = anon.post("/auth/register", json={"username": "student2", "password": "password123"}).json()
    assert anon.get("/prompts", headers={"Authorization": f"Bearer {user['token']}"}).status_code == 403

    c = client(db)
    page = c.get("/prompts").json()
    assert page["total"] == 3
    assert [p["text"] for p in page["prompts"]] == ["Upload rules", "And on Mondays?", "What is the login timeout?"]
    first = page["prompts"][2]
    assert (first["reply_status"], first["reply_text"]) == ("answered", "Under 5 s.")
    assert page["prompts"][1]["reply_status"] is None
    assert {u["user_id"]: u["prompts"] for u in page["users"]} == {"alice": 2, "bob": 1}

    assert c.get("/prompts?user_id=alice&q=monday").json()["total"] == 1
    assert c.get("/prompts?date_from=2000-01-01&date_to=2000-01-02").json()["total"] == 0
    assert len(c.get("/prompts?limit=1&offset=1").json()["prompts"]) == 1

    r = c.get("/prompts/export.xlsx?user_id=alice")
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    ws = load_workbook(BytesIO(r.content)).active
    rows = list(ws.iter_rows(values_only=True))
    assert rows[0][4] == "Prompt" and [row[4] for row in rows[1:]] == ["And on Mondays?", "What is the login timeout?"]
