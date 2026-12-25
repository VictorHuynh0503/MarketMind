"""Minimal HS256 JWT implemented with stdlib (dependency-light). Use RS256 + key rotation in prod."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid

from fastapi import Header, HTTPException

from . import db
from .billing.service import effective_tier
from .config import settings


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def sign(payload: dict) -> str:
    h = _b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    p = _b64(json.dumps(payload).encode())
    sig = hmac.new(settings.jwt_secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
    return f"{h}.{p}.{_b64(sig)}"


def verify(token: str) -> dict:
    try:
        h, p, s = token.split(".")
        good = hmac.new(settings.jwt_secret.encode(), f"{h}.{p}".encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(good, _unb64(s)):
            raise ValueError("bad signature")
        payload = json.loads(_unb64(p))
        if payload.get("exp", 0) < time.time():
            raise ValueError("expired")
        return payload
    except Exception as e:  # noqa: BLE001
        raise HTTPException(401, f"invalid token: {e}")


def create_demo_user() -> tuple[str, str]:
    uid = "u_" + uuid.uuid4().hex[:16]
    db.q("INSERT INTO users(id,created_at,is_demo) VALUES(?,?,1)", (uid, time.time()))
    tok = sign({"sub": uid, "exp": time.time() + settings.demo_token_ttl_s})
    return uid, tok


class Principal:
    def __init__(self, uid: str) -> None:
        self.uid = uid
        self.tier = effective_tier(uid)   # derived from subscription state, never from the token


async def current_user(authorization: str | None = Header(default=None)) -> Principal:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "missing bearer token")
    payload = verify(authorization.split(None, 1)[1])
    uid = payload["sub"]
    if not db.one("SELECT 1 FROM users WHERE id=?", (uid,)):
        raise HTTPException(401, "unknown user")
    return Principal(uid)
