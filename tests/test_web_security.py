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


def test_same_site_other_port_is_rejected(client):
    # Another local app on 127.0.0.1:<other port> is "same-site" but must not be able to approve purchases.
    r = client.post("/approvals/1/skip", headers={"Sec-Fetch-Site": "same-site"})
    assert r.status_code == 403
    r = client.post("/approvals/1/skip", headers={"Origin": "http://localhost:9999"})
    assert r.status_code == 403


def test_security_headers_and_csp_nonce(client):
    r = client.get("/?skip=1")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert r.headers["X-Content-Type-Options"] == "nosniff"
    csp = r.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in csp and "script-src 'nonce-" in csp
    nonce = csp.split("'nonce-")[1].split("'")[0]
    r2 = client.get("/fares")
    body = r2.get_data(as_text=True)
    n2 = r2.headers["Content-Security-Policy"].split("'nonce-")[1].split("'")[0]
    assert f'nonce="{n2}"' in body and n2 != nonce  # fresh nonce per response, applied to inline scripts


def test_password_gate_covers_api(monkeypatch, tmp_path):
    from travelbot.web import create_app
    monkeypatch.setenv("DASHBOARD_PASSWORD", "pw")
    c = create_app(db_path=str(tmp_path / "a.db")).test_client()
    assert c.get("/api/stats").status_code == 401
    assert c.post("/scan").status_code == 401


def test_env_values_cannot_inject_keys(tmp_path, monkeypatch):
    import travelbot.web as web
    monkeypatch.setattr(web, "ENV_PATH", tmp_path / ".env")
    web.write_env_file({"NTFY_TOPIC": "topic\nDUFFEL_ACCESS_TOKEN=duffel_live_evil", "PAX_GIVEN_NAME": "A\rB"})
    text = (tmp_path / ".env").read_text()
    assert "duffel_live_evil" not in text.split("NTFY_TOPIC=")[0]
    assert text.count("\n") == len([l for l in text.splitlines()])
    vals = web.read_env_file()
    assert vals["NTFY_TOPIC"] == "topicDUFFEL_ACCESS_TOKEN=duffel_live_evil" and "DUFFEL_ACCESS_TOKEN" not in vals
    assert vals["PAX_GIVEN_NAME"] == "AB"
    assert oct(os.stat(tmp_path / ".env").st_mode & 0o777) == "0o600"


def test_setup_page_masks_secrets(tmp_path, monkeypatch):
    import travelbot.web as web
    monkeypatch.setattr(web, "ENV_PATH", tmp_path / ".env")
    web.write_env_file({"DUFFEL_ACCESS_TOKEN": "duffel_test_SECRETVALUE1234"})
    c = web.create_app(db_path=str(tmp_path / "b.db")).test_client()
    body = c.get("/setup").get_data(as_text=True)
    assert "SECRETVALUE" not in body and "1234" in body


def test_null_origin_same_origin_form_allowed_but_cross_site_blocked(tmp_path):
    from travelbot.web import create_app
    app = create_app(db_path=str(tmp_path / "t.db"))
    c = app.test_client()
    ok = c.post("/points/wallet", data={"chase_ur": "1"}, headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"})
    assert ok.status_code in (302, 200)
    bad = c.post("/points/wallet", data={"chase_ur": "1"}, headers={"Origin": "null", "Sec-Fetch-Site": "cross-site"})
    assert bad.status_code == 403
    bad2 = c.post("/points/wallet", data={"chase_ur": "1"}, headers={"Origin": "null"})
    assert bad2.status_code == 403
    r = c.get("/?skip=1")
    assert r.headers.get("Referrer-Policy") == "same-origin"
