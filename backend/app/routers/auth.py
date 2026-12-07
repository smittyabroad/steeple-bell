from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import (
    base64url_to_bytes,
    bytes_to_base64url,
    generate_challenge,
    options_to_json_dict,
)
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from ..auth import (
    CHALLENGE_TTL_MINUTES,
    SESSION_COOKIE_NAME,
    clear_session_cookie,
    create_session,
    get_config,
    get_db,
    get_user_from_request,
    hash_password,
    hash_token,
    require_admin,
    require_user,
    resolve_rp_and_origin,
    set_session_cookie,
    verify_password,
)
from ..config import Config
from ..db import Database, utc_now_iso
from ..models import (
    ChangePasswordRequest,
    CreateUserRequest,
    LoginRequest,
    PasskeyLoginOptionsRequest,
    PasskeyLoginVerifyRequest,
    PasskeyRegisterOptionsRequest,
    PasskeyRegisterVerifyRequest,
    SetupRequest,
    UpdateUserRequest,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _store_challenge(db: Database, challenge: bytes, kind: str, user_id: int | None = None) -> str:
    challenge_id = secrets.token_urlsafe(16)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=CHALLENGE_TTL_MINUTES)
    with db.session() as conn:
        conn.execute("DELETE FROM webauthn_challenges WHERE expires_at < ?", (now.isoformat(),))
        conn.execute(
            "INSERT INTO webauthn_challenges (id, challenge, user_id, kind, expires_at) VALUES (?, ?, ?, ?, ?)",
            (challenge_id, bytes_to_base64url(challenge), user_id, kind, expires.isoformat()),
        )
    return challenge_id


def _pop_challenge(db: Database, challenge_id: str, expected_kind: str) -> tuple[bytes, int | None]:
    now_iso = utc_now_iso()
    with db.session() as conn:
        row = conn.execute(
            "SELECT challenge, user_id, kind, expires_at FROM webauthn_challenges WHERE id = ?",
            (challenge_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=400, detail="Challenge not found or expired")
        conn.execute("DELETE FROM webauthn_challenges WHERE id = ?", (challenge_id,))
    if row["kind"] != expected_kind or row["expires_at"] < now_iso:
        raise HTTPException(status_code=400, detail="Challenge expired or invalid")
    return base64url_to_bytes(row["challenge"]), row["user_id"]


@router.get("/status")
def auth_status(request: Request, db: Database = Depends(get_db)) -> dict[str, Any]:
    with db.session() as conn:
        user_count = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        passkey_count = conn.execute("SELECT COUNT(*) AS c FROM passkeys").fetchone()["c"]
    user = get_user_from_request(request, db)
    host = (request.headers.get("host") or "localhost").split(":")[0]
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    is_local = host in ("localhost", "127.0.0.1")
    return {
        "needs_setup": user_count == 0,
        "authenticated": user is not None,
        "user": user,
        "has_passkeys": passkey_count > 0,
        "webauthn_secure_context": is_https or is_local,
    }


@router.post("/setup")
def setup_admin(
    body: SetupRequest,
    request: Request,
    response: Response,
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    with db.session() as conn:
        existing = conn.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"]
        if existing > 0:
            raise HTTPException(status_code=409, detail="Admin account is already configured")
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, 1, ?)",
            (body.username.strip(), hash_password(body.password), utc_now_iso()),
        )
        user_id = cur.lastrowid
    assert user_id is not None
    token = create_session(db, user_id)
    set_session_cookie(response, request, token)
    return {"user": {"id": user_id, "username": body.username.strip(), "is_admin": True}}


@router.post("/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    with db.session() as conn:
        row = conn.execute(
            "SELECT id, username, password_hash, is_admin FROM users WHERE username = ?",
            (body.username.strip(),),
        ).fetchone()
    if not row or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid username or password")

    token = create_session(db, row["id"])
    set_session_cookie(response, request, token)
    return {"user": {"id": row["id"], "username": row["username"], "is_admin": bool(row["is_admin"])}}


@router.post("/logout")
def logout(request: Request, response: Response, db: Database = Depends(get_db)) -> dict[str, bool]:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if token:
        with db.session() as conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (hash_token(token),))
    clear_session_cookie(response)
    return {"ok": True}


@router.post("/password")
def change_password(
    body: ChangePasswordRequest,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_db),
) -> dict[str, bool]:
    with db.session() as conn:
        row = conn.execute("SELECT password_hash FROM users WHERE id = ?", (user["id"],)).fetchone()
        if not row or not verify_password(body.current_password, row["password_hash"]):
            raise HTTPException(status_code=400, detail="Current password is incorrect")
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(body.new_password), user["id"]),
        )
    return {"ok": True}


@router.get("/users")
def list_users(
    _admin: dict[str, Any] = Depends(require_admin),
    db: Database = Depends(get_db),
) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute(
            """
            SELECT u.id, u.username, u.is_admin, u.created_at, COUNT(p.id) AS passkey_count
            FROM users u
            LEFT JOIN passkeys p ON p.user_id = u.id
            GROUP BY u.id
            ORDER BY u.id ASC
            """
        ).fetchall()
    return [
        {
            "id": r["id"],
            "username": r["username"],
            "is_admin": bool(r["is_admin"]),
            "created_at": r["created_at"],
            "passkey_count": r["passkey_count"],
        }
        for r in rows
    ]


@router.post("/users")
def create_user(
    body: CreateUserRequest,
    _admin: dict[str, Any] = Depends(require_admin),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    uname = body.username.strip()
    if len(uname) < 2:
        raise HTTPException(status_code=400, detail="Username must be at least 2 characters")
    now = utc_now_iso()
    with db.session() as conn:
        existing = conn.execute("SELECT id FROM users WHERE username = ?", (uname,)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="Username already exists")
        cur = conn.execute(
            "INSERT INTO users (username, password_hash, is_admin, created_at) VALUES (?, ?, ?, ?)",
            (uname, hash_password(body.password), int(body.is_admin), now),
        )
        uid = cur.lastrowid
    return {
        "id": uid,
        "username": uname,
        "is_admin": body.is_admin,
        "created_at": now,
        "passkey_count": 0,
    }


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    body: UpdateUserRequest,
    _admin: dict[str, Any] = Depends(require_admin),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    with db.session() as conn:
        row = conn.execute("SELECT id, username, is_admin, created_at FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="User not found")

        new_is_admin = bool(row["is_admin"]) if body.is_admin is None else body.is_admin
        if bool(row["is_admin"]) and not new_is_admin:
            admin_count = conn.execute("SELECT COUNT(*) AS c FROM users WHERE is_admin = 1").fetchone()["c"]
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Cannot demote the last remaining administrator")

        if body.is_admin is not None:
            conn.execute("UPDATE users SET is_admin = ? WHERE id = ?", (int(new_is_admin), user_id))
        if body.password is not None:
            conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(body.password), user_id))

        pk_count = conn.execute("SELECT COUNT(*) AS c FROM passkeys WHERE user_id = ?", (user_id,)).fetchone()["c"]
    return {
        "id": row["id"],
        "username": row["username"],
        "is_admin": new_is_admin,
        "created_at": row["created_at"],
        "passkey_count": pk_count,
    }


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    admin: dict[str, Any] = Depends(require_admin),
    db: Database = Depends(get_db),
) -> dict[str, bool]:
    if user_id == admin["id"]:
        raise HTTPException(status_code=400, detail="You cannot delete your own account while signed in")
    with db.session() as conn:
        row = conn.execute("SELECT id, is_admin FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="User not found")
        if row["is_admin"]:
            admin_count = conn.execute("SELECT COUNT(*) AS c FROM users WHERE is_admin = 1").fetchone()["c"]
            if admin_count <= 1:
                raise HTTPException(status_code=400, detail="Cannot delete the last remaining administrator")
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    return {"ok": True}


@router.get("/passkeys")
def list_passkeys(
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_db),
) -> list[dict[str, Any]]:
    with db.session() as conn:
        rows = conn.execute(
            "SELECT id, name, created_at, last_used_at FROM passkeys WHERE user_id = ? ORDER BY id DESC",
            (user["id"],),
        ).fetchall()
    return [dict(r) for r in rows]


@router.delete("/passkeys/{passkey_id}")
def delete_passkey(
    passkey_id: int,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_db),
) -> dict[str, bool]:
    with db.session() as conn:
        cur = conn.execute(
            "DELETE FROM passkeys WHERE id = ? AND user_id = ?",
            (passkey_id, user["id"]),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Passkey not found")
    return {"ok": True}


@router.post("/passkey/register/options")
def passkey_register_options(
    body: PasskeyRegisterOptionsRequest,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
) -> dict[str, Any]:
    rp_id, _ = resolve_rp_and_origin(request, config)
    challenge = generate_challenge()
    with db.session() as conn:
        rows = conn.execute(
            "SELECT credential_id FROM passkeys WHERE user_id = ?",
            (user["id"],),
        ).fetchall()
    exclude = [
        PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"]))
        for r in rows
    ]

    options = generate_registration_options(
        rp_id=rp_id,
        rp_name="ChurchTower Bell Controller",
        user_id=str(user["id"]).encode("utf-8"),
        user_name=user["username"],
        user_display_name=user["username"],
        challenge=challenge,
        exclude_credentials=exclude,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )
    challenge_id = _store_challenge(db, challenge, "register", user_id=user["id"])
    return {
        "challenge_id": challenge_id,
        "name": body.name,
        "options": options_to_json_dict(options),
    }


@router.post("/passkey/register/verify")
def passkey_register_verify(
    body: PasskeyRegisterVerifyRequest,
    request: Request,
    user: dict[str, Any] = Depends(require_user),
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
) -> dict[str, Any]:
    expected_challenge, ch_user_id = _pop_challenge(db, body.challenge_id, "register")
    if ch_user_id != user["id"]:
        raise HTTPException(status_code=400, detail="Challenge user mismatch")

    rp_id, origins = resolve_rp_and_origin(request, config)
    try:
        verified = verify_registration_response(
            credential=body.credential,
            expected_challenge=expected_challenge,
            expected_rp_id=rp_id,
            expected_origin=origins,
            require_user_presence=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Passkey verification failed: {exc}") from exc

    cred_id_b64 = bytes_to_base64url(verified.credential_id)
    transports = body.credential.get("response", {}).get("transports", [])
    with db.session() as conn:
        cur = conn.execute(
            """
            INSERT INTO passkeys (user_id, credential_id, public_key, sign_count, name, transports, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                cred_id_b64,
                verified.credential_public_key,
                verified.sign_count,
                body.name.strip() or "Passkey",
                json.dumps(transports),
                utc_now_iso(),
            ),
        )
        pk_id = cur.lastrowid
    return {"id": pk_id, "name": body.name.strip() or "Passkey"}


@router.post("/passkey/login/options")
def passkey_login_options(
    body: PasskeyLoginOptionsRequest,
    request: Request,
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
) -> dict[str, Any]:
    rp_id, _ = resolve_rp_and_origin(request, config)
    challenge = generate_challenge()
    allow_credentials: list[PublicKeyCredentialDescriptor] | None = None

    if body.username:
        with db.session() as conn:
            rows = conn.execute(
                """
                SELECT p.credential_id
                FROM passkeys p
                JOIN users u ON u.id = p.user_id
                WHERE u.username = ?
                """,
                (body.username.strip(),),
            ).fetchall()
        if rows:
            allow_credentials = [
                PublicKeyCredentialDescriptor(id=base64url_to_bytes(r["credential_id"]))
                for r in rows
            ]

    options = generate_authentication_options(
        rp_id=rp_id,
        challenge=challenge,
        allow_credentials=allow_credentials,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    challenge_id = _store_challenge(db, challenge, "authenticate", user_id=None)
    return {
        "challenge_id": challenge_id,
        "options": options_to_json_dict(options),
    }


@router.post("/passkey/login/verify")
def passkey_login_verify(
    body: PasskeyLoginVerifyRequest,
    request: Request,
    response: Response,
    db: Database = Depends(get_db),
    config: Config = Depends(get_config),
) -> dict[str, Any]:
    expected_challenge, _ = _pop_challenge(db, body.challenge_id, "authenticate")
    cred_id = body.credential.get("id") or body.credential.get("rawId")
    if not cred_id or not isinstance(cred_id, str):
        raise HTTPException(status_code=400, detail="Missing credential id")

    with db.session() as conn:
        row = conn.execute(
            """
            SELECT p.id AS pk_id, p.user_id, p.public_key, p.sign_count, u.username, u.is_admin
            FROM passkeys p
            JOIN users u ON u.id = p.user_id
            WHERE p.credential_id = ?
            """,
            (cred_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Passkey not recognized")

    rp_id, origins = resolve_rp_and_origin(request, config)
    try:
        verified = verify_authentication_response(
            credential=body.credential,
            expected_challenge=expected_challenge,
            expected_rp_id=rp_id,
            expected_origin=origins,
            credential_public_key=bytes(row["public_key"]),
            credential_current_sign_count=row["sign_count"],
        )
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Passkey login failed: {exc}") from exc

    with db.session() as conn:
        conn.execute(
            "UPDATE passkeys SET sign_count = ?, last_used_at = ? WHERE id = ?",
            (verified.new_sign_count, utc_now_iso(), row["pk_id"]),
        )

    token = create_session(db, row["user_id"])
    set_session_cookie(response, request, token)
    return {
        "user": {
            "id": row["user_id"],
            "username": row["username"],
            "is_admin": bool(row["is_admin"]),
        }
    }
