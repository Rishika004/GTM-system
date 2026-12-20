"""Sign-in: one password from .env; nothing but the page, its files and sign-in work without it."""
from starlette.testclient import TestClient

from bdagent.settings import Settings
from bdagent.web.app import create_app


def _client(tmp_path):
    s = Settings(_env_file=None, db_path=str(tmp_path / "t.db"), ui_password="open sesame")
    return TestClient(create_app(s, out_dir=tmp_path / "out", launch=lambda a, l: None))


def test_api_needs_sign_in_and_wrong_password_is_refused(tmp_path):
    c = _client(tmp_path)
    assert c.get("/").status_code == 200
    assert c.get("/static/app.js").status_code == 200
    assert c.get("/api/me").json() == {"signed_in": False}
    for path in ("/api/searches", "/api/lanes", "/api/funnel", "/api/jobs"):
        assert c.get(path).status_code == 401, path
    r = c.post("/api/login", json={"password": "nope"})
    assert r.status_code == 401 and "password" in r.json()["error"].lower()
    assert c.get("/api/searches").status_code == 401


def test_right_password_signs_in_until_sign_out(tmp_path):
    c = _client(tmp_path)
    assert c.post("/api/login", json={"password": "open sesame"}).status_code == 200
    assert c.get("/api/me").json() == {"signed_in": True}
    assert c.get("/api/searches").status_code == 200
    c.post("/api/logout")
    assert c.get("/api/searches").status_code == 401


def test_without_a_password_set_nobody_can_sign_in(tmp_path):
    s = Settings(_env_file=None, db_path=str(tmp_path / "t.db"))
    c = TestClient(create_app(s, out_dir=tmp_path / "out", launch=lambda a, l: None))
    assert c.post("/api/login", json={"password": ""}).status_code == 401
