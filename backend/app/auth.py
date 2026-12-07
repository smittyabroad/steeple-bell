from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import Depends, HTTPException, Request, Response, status

from .config import Config
from .db import Database, utc_now_iso

SESSION_COOKIE_NAME = "ecarillon_session"
SESSION_TTL_DAYS = 30
CHALLENGE_TTL_MINUTES = 5


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, salt_hex, digest_hex = stored_hash.split("$", 2)
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(digest_hex)
    except ValueError:
        return False

    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session(db: Database, user_id: int) -> str:
    raw_token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    expires = now + timedelta(days=SESSION_TTL_DAYS)
    with db.session() as conn:
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now.isoformat(),))
        conn.execute(
            "INSERT INTO sessions (token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
            (hash_token(raw_token), user_id, expires.isoformat(), now.isoformat()),
        )
    return raw_token


def set_session_cookie(response: Response, request: Request, token: str) -> None:
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=is_https,
        max_age=SESSION_TTL_DAYS * 86400,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def get_user_from_request(request: Request, db: Database) -> dict[str, Any] | None:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        return None
    token_hash = hash_token(token)
    now_iso = utc_now_iso()
    with db.session() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.is_admin, s.expires_at
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token_hash = ?
            """,
            (token_hash,),
        ).fetchone()
        if not row:
            return None
        if row["expires_at"] < now_iso:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            return None
        return {
            "id": row["id"],
            "username": row["username"],
            "is_admin": bool(row["is_admin"]),
        }


def resolve_rp_and_origin(request: Request, config: Config) -> tuple[str, list[str]]:
    host_header = request.headers.get("x-forwarded-host") or request.headers.get("host") or "localhost"
    # Strip port unless IPv6 bracketed
    if host_header.startswith("["):
        hostname = host_header.split("]")[0].lstrip("[")
    else:
        hostname = host_header.split(":")[0]

    rp_id = config.rp_id or hostname

    origins: list[str] = []
    if config.origin:
        origins.append(config.origin.rstrip("/"))
    req_origin = request.headers.get("origin")
    if req_origin:
        origins.append(req_origin.rstrip("/"))
    proto = request.headers.get("x-forwarded-proto") or request.url.scheme
    fallback_origin = f"{proto}://{host_header}".rstrip("/")
    if fallback_origin not in origins:
        origins.append(fallback_origin)

    # Allow both http/https localhost origins during dev
    if hostname in ("localhost", "127.0.0.1"):
        for port_suffix in (":5173", ":8080", ""):
            for scheme in ("http", "https"):
                cand = f"{scheme}://{hostname}{port_suffix}"
                if cand not in origins:
                    origins.append(cand)

    return rp_id, origins


def get_db(request: Request) -> Database:
    return request.app.state.db


def get_config(request: Request) -> Config:
    return request.app.state.config


def require_user(
    request: Request,
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user = get_user_from_request(request, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return user


def require_admin(user: dict[str, Any] = Depends(require_user)) -> dict[str, Any]:
    if not user.get("is_admin"):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required",
        )
    return user
