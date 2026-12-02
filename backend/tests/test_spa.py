from fastapi.testclient import TestClient

from app.main import app


def test_spa_serves_index_and_leaves_api_alone(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>牧股人 · 短线盘面</title>", encoding="utf-8")
    (dist / "favicon.svg").write_text("<svg></svg>", encoding="utf-8")
    monkeypatch.setenv("STATIC_DIR", str(dist))

    with TestClient(app) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "牧股人 · 短线盘面" in page.text
        assert "text/html" in page.headers["content-type"]

        fallback = client.get("/industry/electron")
        assert fallback.status_code == 200
        assert "牧股人 · 短线盘面" in fallback.text

        icon = client.get("/favicon.svg")
        assert icon.status_code == 200
        assert icon.text.startswith("<svg")

        missing_api = client.get("/api/does-not-exist")
        assert missing_api.status_code == 404
        assert missing_api.json()["ok"] is False

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"


def test_missing_frontend_build_is_honest(monkeypatch, tmp_path):
    monkeypatch.setenv("STATIC_DIR", str(tmp_path / "absent"))
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 404
        assert response.json()["error"] == "前端尚未构建"
