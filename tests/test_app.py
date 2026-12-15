import importlib
import io
import sys

import pytest
from werkzeug.security import generate_password_hash


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "s" * 64)
    monkeypatch.setenv("PASSWORD_HASH", generate_password_hash("test password longer than 16"))
    monkeypatch.setenv("INSECURE_LOCAL_HTTP", "1")
    monkeypatch.setenv("PAGES_ORIGIN", "https://owner.github.io")
    sys.modules.pop("app", None)
    app = importlib.import_module("app").app
    app.config.update(TESTING=True)
    return app.test_client()


def token(client):
    return client.get("/api/session").get_json()["csrf"]


def login(client):
    response = client.post("/api/login", json={"password": "test password longer than 16"},
                           headers={"X-CSRF-Token": token(client)})
    assert response.status_code == 200
    return response.get_json()["csrf"]


def test_authentication_and_csrf(client):
    assert client.get("/api/library").status_code == 401
    assert client.post("/api/login", json={"password": "test password longer than 16"}).status_code == 403
    csrf = login(client)
    assert client.post("/api/projects", json={"name": "A"}).status_code == 403
    assert client.post("/api/projects", json={"name": "A"}, headers={"X-CSRF-Token": csrf}).status_code == 201
    assert client.post("/api/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert client.get("/api/library").status_code == 401


def test_login_rate_limit(client):
    csrf = token(client)
    for _ in range(8):
        response = client.post("/api/login", json={"password": "wrong"}, headers={"X-CSRF-Token": csrf})
        assert response.status_code == 401
    assert client.post("/api/login", json={"password": "test password longer than 16"},
                       headers={"X-CSRF-Token": csrf}).status_code == 429


def test_upload_group_download_and_delete(client):
    csrf = login(client)
    headers = {"X-CSRF-Token": csrf}
    first = client.post("/api/projects", json={"name": "Prints"}, headers=headers).get_json()["id"]
    second = client.post("/api/projects", json={"name": "Other"}, headers=headers).get_json()["id"]
    group = client.post("/api/groups", json={"name": "Parts", "project_id": first},
                        headers=headers).get_json()["id"]
    wrong = client.post("/api/files", data={"file": (io.BytesIO(b"model"), "../part.stl"),
                                           "project_id": str(second), "group_id": str(group)}, headers=headers)
    assert wrong.status_code == 400
    response = client.post("/api/files", data={"file": (io.BytesIO(b"model"), "../part.stl"),
                                              "project_id": str(first), "group_id": str(group)}, headers=headers)
    assert response.status_code == 201
    file_id = response.get_json()["id"]
    listing = client.get("/api/library").get_json()
    assert listing["files"][0]["name"] == "part.stl"
    assert listing["files"][0]["group_id"] == group
    download = client.get(f"/api/files/{file_id}")
    assert download.data == b"model"
    assert "attachment" in download.headers["Content-Disposition"]
    download.close()
    assert client.patch(f"/api/files/{file_id}", json={"group_id": None}, headers=headers).status_code == 204
    assert client.get("/api/library").get_json()["files"][0]["group_id"] is None
    assert client.patch(f"/api/files/{file_id}", json={"group_id": 999}, headers=headers).status_code == 400
    assert client.delete(f"/api/files/{file_id}", headers=headers).status_code == 204
    assert client.get(f"/api/files/{file_id}").status_code == 404


def test_security_headers_and_local_preview_assets(client):
    response = client.get("/")
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    for path in ["build/three.module.js", "examples/jsm/loaders/STLLoader.js",
                 "examples/jsm/loaders/OBJLoader.js", "examples/jsm/loaders/3MFLoader.js",
                 "examples/jsm/controls/OrbitControls.js", "examples/jsm/libs/fflate.module.js"]:
        assert client.get("/static/vendor/" + path).status_code == 200


def test_pages_cross_origin_auth_and_one_use_download(client):
    origin = "https://owner.github.io"
    preflight = client.options("/api/login", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    })
    assert preflight.status_code == 204
    assert preflight.headers["Access-Control-Allow-Origin"] == origin
    assert client.options("/api/login", headers={"Origin": "https://evil.example"}).status_code == 403
    response = client.post("/api/login", json={"password": "test password longer than 16"},
                           headers={"Origin": origin})
    assert response.status_code == 200
    headers = {"Origin": origin, "Authorization": "Bearer " + response.get_json()["token"]}
    assert client.get("/api/library").status_code == 401
    assert client.get("/api/library", headers={**headers, "Origin": "https://evil.example"}).status_code == 401
    project = client.post("/api/projects", json={"name": "Pages"}, headers=headers).get_json()["id"]
    upload = client.post("/api/files", data={"file": (io.BytesIO(b"model"), "part.stl"),
                                             "project_id": str(project)}, headers=headers)
    file_id = upload.get_json()["id"]
    ticket = client.post(f"/api/files/{file_id}/ticket", headers=headers).get_json()["ticket"]
    download = client.get(f"/api/download/{ticket}")
    assert download.data == b"model"
    download.close()
    assert client.get(f"/api/download/{ticket}").status_code == 404
    assert client.post("/api/logout", headers=headers).status_code == 204
    assert client.get("/api/library", headers=headers).status_code == 401
