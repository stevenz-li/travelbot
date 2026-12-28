import os

import pytest

from travelbot.web import _env_quote, create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(db_path=str(tmp_path / "t.db"))
    app.testing = True
    return app.test_client()


def test_cross_site_post_is_rejected(client):
    r = client.post("/approvals/1/approve", headers={"Sec-Fetch-Site": "cross-site"})
    assert r.status_code == 403
    r = client.post("/approvals/1/approve", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_same_origin_and_cli_posts_pass(client):
    r = client.post("/approvals/1/skip", headers={"Sec-Fetch-Site": "same-origin", "Origin": "http://localhost"})
    assert r.status_code in (302, 200)
    r = client.post("/approvals/1/skip")  # no browser headers (curl) is fine
    assert r.status_code in (302, 200)


def test_get_cannot_decide(client):
    assert client.get("/approvals/1/approve").status_code == 405


def test_env_quote():
    assert _env_quote("plain") == "plain"
    assert _env_quote("has space") == '"has space"'
    assert _env_quote("a#b") == '"a#b"'
    assert _env_quote('q"x') == '"q\\"x"'


def test_dashboard_password_gate(monkeypatch, tmp_path):
    from travelbot.web import create_app
    monkeypatch.setenv("DASHBOARD_PASSWORD", "s3cret")
    app = create_app(db_path=str(tmp_path / "t.db"))
    c = app.test_client()
    assert c.get("/?skip=1").status_code == 401
    import base64
    hdr = {"Authorization": "Basic " + base64.b64encode(b"x:s3cret").decode()}
    assert c.get("/?skip=1", headers=hdr).status_code == 200
    bad = {"Authorization": "Basic " + base64.b64encode(b"x:nope").decode()}
    assert c.get("/?skip=1", headers=bad).status_code == 401
