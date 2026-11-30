from fastapi.testclient import TestClient

from app.main import app


def test_health_and_score_spec():
    with TestClient(app) as client:
        health = client.get("/api/health")
        assert health.status_code == 200
        body = health.json()
        assert body["status"] == "ok"
        assert body["app"] == "shengying"

        spec = client.get("/api/score/spec")
        assert spec.status_code == 200
        payload = spec.json()
        assert payload["ok"] is True
        assert payload["data"]["version"] == "sy-adapt-1"
        text = "".join(section["body"] for section in payload["data"]["sections"])
        assert "不拿个股绝对涨幅充数" in text
        assert "20 日" in text
