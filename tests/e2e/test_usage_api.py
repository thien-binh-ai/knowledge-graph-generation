from kg.shared import usage
from tests.e2e.test_api import client, raw_client


def test_usage_summary(db):
    c = client(db)  # create_app configures recording on this engine
    usage.record("generator", "claude-opus-5-5", 1000, 200, 5000, 0)
    usage.record("generator", "claude-opus-5-5", 1000, 200, 0, 0)
    usage.record("mapper", "qwen2.5:14b-instruct", 50, 10)
    body = c.get("/usage?hours=24").json()
    t = body["total"]
    assert (t["input_tokens"], t["output_tokens"], t["cache_read"], t["calls"]) == (2050, 410, 5000, 3)
    assert t["unpriced_tokens"] == 60
    assert [a["agent"] for a in body["by_agent"]] == ["generator", "mapper"]
    assert abs(t["cost_usd"] - (2000 * 4 + 400 * 20 + 5000 * 0.2) / 1e6) < 1e-9
    usage.configure(None)


def test_usage_needs_admin(db):
    assert raw_client(db).get("/usage").status_code == 401
    usage.configure(None)
