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
