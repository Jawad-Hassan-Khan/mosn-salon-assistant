"""Password hashing, JWT sessions and role-based access control (RBAC – SRS Section 4.3)."""
import base64
import hashlib
import hmac
import json
import os
import secrets
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Request

from . import config, db

try:                                  # bcrypt is in requirements.txt (NFR-SEC-02)
    import bcrypt as _bcrypt
except ImportError:                   # pragma: no cover – fallback keeps the app usable
    _bcrypt = None

_SECRET_FILE = config.DATA_DIR / "jwt_secret"


def _jwt_secret() -> str:
    if not _SECRET_FILE.exists():
        _SECRET_FILE.write_text(secrets.token_urlsafe(48))
    return _SECRET_FILE.read_text().strip()


def hash_password(password: str) -> str:
    if _bcrypt:
        return "bcrypt$" + _bcrypt.hashpw(password.encode(), _bcrypt.gensalt(12)).decode()
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 600_000)
    return "pbkdf2$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def verify_password(password: str, stored: str | None) -> bool:
    if not stored:
        return False
    if stored.startswith("bcrypt$"):
        if not _bcrypt:
            return False
        return _bcrypt.checkpw(password.encode(), stored[7:].encode())
    if stored.startswith("pbkdf2$"):
        _, salt, dk = stored.split("$")
        test = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), 600_000)
        return hmac.compare_digest(test, base64.b64decode(dk))
    return False


def make_token(user: dict) -> str:
    payload = {"sub": str(user["user_id"]), "role": user["role"],
               "exp": db.now() + timedelta(hours=config.SESSION_HOURS) - timedelta(hours=config.TIMEZONE_OFFSET_HOURS),
               "sv": user.get("password_hash", "")[-8:]}
    return jwt.encode(payload, _jwt_secret(), algorithm="HS256")


def public_user(u: dict) -> dict:
    out = {k: u[k] for k in ("user_id", "full_name", "email", "phone", "role", "status",
                             "preferred_language", "is_technician", "last_login", "created_at") if k in u}
    out["permissions"] = json.loads(u.get("permissions") or "[]")
    return out


def get_current_user(request: Request) -> dict:
    auth = request.headers.get("authorization", "")
    token = auth[7:] if auth.lower().startswith("bearer ") else request.query_params.get("token")
    if not token:
        raise HTTPException(401, "Please log in.")
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Your session has expired. Please log in again.")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid session.")
    user = db.q("SELECT * FROM users WHERE user_id=?", (int(payload["sub"]),), one=True)
    if not user or user["status"] != "ACTIVE":
        raise HTTPException(401, "Account is not active.")
    if (user.get("password_hash") or "")[-8:] != payload.get("sv"):
        raise HTTPException(401, "Password changed. Please log in again.")
    return user


# ---- role / permission checks -------------------------------------------------------
# Staff can be given extra permissions by the owner on the Users page (FR-USR-03 wireframe).
STAFF_DEFAULT = ["view_schedule", "view_clients", "add_notes"]
ALL_PERMS = ["view_schedule", "view_clients", "add_notes", "verify_deposits", "reports"]


def has_perm(user: dict, perm: str) -> bool:
    if user["role"] == "OWNER":
        return True
    if user["role"] == "STAFF":
        return perm in (json.loads(user.get("permissions") or "[]") or STAFF_DEFAULT)
    return False


def require(*roles: str, perm: str | None = None):
    """Dependency: allow the listed roles, or any user holding `perm`."""
    def checker(user: dict = Depends(get_current_user)) -> dict:
        if user["role"] in roles or (perm and has_perm(user, perm)):
            return user
        raise HTTPException(403, "You do not have permission to do this.")
    return checker


CLIENT = require("CLIENT")
STAFF_OR_OWNER = require("STAFF", "OWNER")
OWNER = require("OWNER")
OWNER_OR_ADMIN = require("OWNER", "ADMIN")
ADMIN = require("ADMIN")
ANY = get_current_user


def new_token() -> str:
    return secrets.token_urlsafe(32)
