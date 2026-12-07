from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Config
from app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    cfg = Config(
        host="127.0.0.1",
        port=8080,
        data_dir=tmp_path,
        rp_id="localhost",
        origin="http://localhost",
        fiio_vid="2972",
    )
    app = create_app(cfg, start_background=False)
    return TestClient(app)


def test_auth_setup_login_logout_and_protected_routes(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # Unauthenticated check
        st = client.get("/api/auth/status")
        assert st.status_code == 200
        assert st.json()["needs_setup"] is True
        assert st.json()["authenticated"] is False

        # Protected routes rejected
        assert client.get("/api/status").status_code == 401

        # First-run setup
        res = client.post("/api/auth/setup", json={"username": "belladmin", "password": "secret-password"})
        assert res.status_code == 200
        assert res.json()["user"]["username"] == "belladmin"

        # Second setup blocked
        res2 = client.post("/api/auth/setup", json={"username": "other", "password": "secret-password"})
        assert res2.status_code == 409

        # Authenticated route works
        assert client.get("/api/status").status_code == 200

        # Passkey registration & login options generation
        reg_opts = client.post("/api/auth/passkey/register/options", json={"name": "Test Key"})
        assert reg_opts.status_code == 200
        reg_data = reg_opts.json()
        assert reg_data["options"]["rp"]["id"] == "localhost"
        assert "challenge" in reg_data["options"]

        # Logout clears access
        assert client.post("/api/auth/logout").status_code == 200
        assert client.get("/api/status").status_code == 401

        # Passkey login options available unauthenticated
        login_opts = client.post("/api/auth/passkey/login/options", json={"username": "belladmin"})
        assert login_opts.status_code == 200
        assert login_opts.json()["options"]["rpId"] == "localhost"

        # Wrong password rejected
        bad = client.post("/api/auth/login", json={"username": "belladmin", "password": "wrong"})
        assert bad.status_code == 401

        # Correct login succeeds
        ok = client.post("/api/auth/login", json={"username": "belladmin", "password": "secret-password"})
        assert ok.status_code == 200
        assert client.get("/api/status").status_code == 200


def test_admin_user_management(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        assert client.post("/api/auth/setup", json={"username": "rector", "password": "rector-password"}).status_code == 200

        # Admin lists users
        users = client.get("/api/auth/users")
        assert users.status_code == 200
        assert len(users.json()) == 1
        admin_id = users.json()[0]["id"]

        # Admin creates non-admin user
        cr = client.post(
            "/api/auth/users",
            json={"username": "organist", "password": "organist-password", "is_admin": False},
        )
        assert cr.status_code == 200
        org_id = cr.json()["id"]
        assert cr.json()["is_admin"] is False

        # Duplicate username rejected
        dup = client.post(
            "/api/auth/users",
            json={"username": "organist", "password": "other-password", "is_admin": False},
        )
        assert dup.status_code == 409

        # Admin cannot delete self or demote last admin
        assert client.delete(f"/api/auth/users/{admin_id}").status_code == 400
        assert client.patch(f"/api/auth/users/{admin_id}", json={"is_admin": False}).status_code == 400

        # Non-admin logs in, can use app, blocked from admin user management
        assert client.post("/api/auth/logout").status_code == 200
        assert client.post("/api/auth/login", json={"username": "organist", "password": "organist-password"}).status_code == 200
        assert client.get("/api/status").status_code == 200
        assert client.get("/api/auth/users").status_code == 403
        assert client.post("/api/auth/users", json={"username": "verger", "password": "verger-password"}).status_code == 403

        # Admin logs back in, resets organist password, promotes/demotes, and deletes organist
        assert client.post("/api/auth/login", json={"username": "rector", "password": "rector-password"}).status_code == 200
        assert client.patch(f"/api/auth/users/{org_id}", json={"password": "new-organist-password", "is_admin": True}).status_code == 200
        assert client.patch(f"/api/auth/users/{org_id}", json={"is_admin": False}).status_code == 200
        assert client.delete(f"/api/auth/users/{org_id}").status_code == 200
        assert len(client.get("/api/auth/users").json()) == 1
