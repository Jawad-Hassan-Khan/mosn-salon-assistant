"""Accounts: registration with PDPA consent, login with lockout, activation, password reset, user management (FR-USR-01..06)."""
import json
import re
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, field_validator

from . import config, db
from .common import audit, body, send_email
from .security import (ALL_PERMS, ANY, OWNER_OR_ADMIN, STAFF_DEFAULT, get_current_user, hash_password, make_token, new_token,
                       public_user, verify_password)

router = APIRouter(prefix="/api")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def norm_phone(p: str | None) -> str | None:
    if not p:
        return None
    digits = re.sub(r"[^\d+]", "", p)
    if digits.startswith("0"):
        digits = "+6" + digits
    if digits.startswith("6") and not digits.startswith("+"):
        digits = "+" + digits
    return digits


class RegisterIn(BaseModel):
    full_name: str
    phone: str
    email: str
    password: str
    preferred_language: str = "en"
    allergy_notes: str = ""
    pdpa_consent: bool
    marketing_consent: bool = False

    @field_validator("full_name")
    @classmethod
    def _n(cls, v):
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Please enter your full name")
        return v[:80]

    @field_validator("email")
    @classmethod
    def _e(cls, v):
        v = v.strip().lower()
        if not EMAIL_RE.match(v):
            raise ValueError("Please enter a valid email")
        return v

    @field_validator("password")
    @classmethod
    def _p(cls, v):
        if len(v) < 8:
            raise ValueError("Password must have at least 8 characters")
        return v

    @field_validator("preferred_language")
    @classmethod
    def _l(cls, v):
        return v if v in ("en", "ms", "zh") else "en"


@router.post("/auth/register")
async def register(request: Request):
    data = await body(request, RegisterIn)
    if not data.pdpa_consent:                                  # FR-USR-02
        raise HTTPException(422, "Please accept the PDPA privacy notice to create an account.")
    phone = norm_phone(data.phone)
    if db.q("SELECT 1 FROM users WHERE email=? OR phone=?", (data.email, phone), one=True):
        raise HTTPException(409, "This email or mobile number is already registered. Try logging in or resetting your password.")
    ts = db.iso(db.now())
    with db.tx() as c:
        uid = c.execute("""INSERT INTO users(full_name,email,phone,password_hash,role,status,preferred_language,created_at)
                           VALUES(?,?,?,?,?,?,?,?)""",
                        (data.full_name, data.email, phone, hash_password(data.password), "CLIENT", "ACTIVE",
                         data.preferred_language, ts)).lastrowid
        c.execute("INSERT INTO client_profiles(user_id,allergy_notes,marketing_consent,pdpa_consent_at) VALUES(?,?,?,?)",
                  (uid, data.allergy_notes.strip()[:300], int(data.marketing_consent), ts))
    user = db.q("SELECT * FROM users WHERE user_id=?", (uid,), one=True)
    audit(uid, "REGISTER", "client self-registration with PDPA consent")
    return {"token": make_token(user), "user": public_user(user)}


class LoginIn(BaseModel):
    login: str
    password: str


@router.post("/auth/login")
async def login(request: Request):
    data = await body(request, LoginIn)
    ident = data.login.strip().lower()
    user = db.q("SELECT * FROM users WHERE lower(email)=? OR phone=?", (ident, norm_phone(ident)), one=True)
    now = db.now()
    if not user:
        raise HTTPException(401, "Wrong email/phone or password.")
    if user["locked_until"] and db.parse_dt(user["locked_until"]) > now:          # FR-USR-05
        mins = int((db.parse_dt(user["locked_until"]) - now).total_seconds() // 60) + 1
        raise HTTPException(423, f"Too many failed attempts. Your account is locked for {mins} more minute(s).")
    if not verify_password(data.password, user["password_hash"]):
        fails = user["failed_logins"] + 1
        locked = db.iso(now + timedelta(minutes=config.LOCK_MINUTES)) if fails >= config.LOCK_AFTER_FAILS else None
        db.x("UPDATE users SET failed_logins=?, locked_until=? WHERE user_id=?", (0 if locked else fails, locked, user["user_id"]))
        audit(user["user_id"], "LOGIN_FAILED", "account locked" if locked else f"attempt {fails}")
        if locked:
            raise HTTPException(423, f"Too many failed attempts. Your account is locked for {config.LOCK_MINUTES} minutes.")
        raise HTTPException(401, "Wrong email/phone or password.")
    if user["status"] == "PENDING":
        raise HTTPException(403, "Your account is not activated yet. Please use the activation link from the salon owner.")
    if user["status"] == "DISABLED":
        raise HTTPException(403, "This account has been disabled. Please contact the salon.")
    db.x("UPDATE users SET failed_logins=0, locked_until=NULL, last_login=? WHERE user_id=?", (db.iso(now), user["user_id"]))
    audit(user["user_id"], "LOGIN", user["role"])
    return {"token": make_token(user), "user": public_user(user)}


@router.post("/auth/logout")
async def logout(user=Depends(ANY)):
    audit(user["user_id"], "LOGOUT")
    return {"ok": True}


@router.get("/auth/me")
async def me(user=Depends(ANY)):
    out = public_user(user)
    if user["role"] == "CLIENT":
        prof = db.q("SELECT * FROM client_profiles WHERE user_id=?", (user["user_id"],), one=True)
        out["profile"] = prof
    return out


class MeIn(BaseModel):
    full_name: str | None = None
    phone: str | None = None
    email: str | None = None
    preferred_language: str | None = None
    allergy_notes: str | None = None
    marketing_consent: bool | None = None
    current_password: str | None = None
    new_password: str | None = None


@router.patch("/auth/me")
async def update_me(request: Request, user=Depends(ANY)):
    """FR-USR-06: users update their own contact details, language and password."""
    data = await body(request, MeIn)
    sets, params = [], []
    if data.full_name:
        sets.append("full_name=?"); params.append(data.full_name.strip()[:80])
    if data.email:
        e = data.email.strip().lower()
        if not EMAIL_RE.match(e):
            raise HTTPException(422, "Please enter a valid email")
        if db.q("SELECT 1 FROM users WHERE email=? AND user_id<>?", (e, user["user_id"]), one=True):
            raise HTTPException(409, "That email is already used.")
        sets.append("email=?"); params.append(e)
    if data.phone:
        p = norm_phone(data.phone)
        if db.q("SELECT 1 FROM users WHERE phone=? AND user_id<>?", (p, user["user_id"]), one=True):
            raise HTTPException(409, "That mobile number is already used.")
        sets.append("phone=?"); params.append(p)
    if data.preferred_language in ("en", "ms", "zh"):
        sets.append("preferred_language=?"); params.append(data.preferred_language)
    if data.new_password:
        if not verify_password(data.current_password or "", user["password_hash"]):
            raise HTTPException(403, "Your current password is not correct.")
        if len(data.new_password) < 8:
            raise HTTPException(422, "Password must have at least 8 characters")
        sets.append("password_hash=?"); params.append(hash_password(data.new_password))
    if sets:
        db.x(f"UPDATE users SET {', '.join(sets)} WHERE user_id=?", (*params, user["user_id"]))
    if user["role"] == "CLIENT" and (data.allergy_notes is not None or data.marketing_consent is not None):
        if data.allergy_notes is not None:
            db.x("UPDATE client_profiles SET allergy_notes=? WHERE user_id=?", (data.allergy_notes.strip()[:300], user["user_id"]))
        if data.marketing_consent is not None:
            db.x("UPDATE client_profiles SET marketing_consent=? WHERE user_id=?", (int(data.marketing_consent), user["user_id"]))
    audit(user["user_id"], "PROFILE_UPDATED", "password changed" if data.new_password else "details")
    fresh = db.q("SELECT * FROM users WHERE user_id=?", (user["user_id"],), one=True)
    return {"user": public_user(fresh), "token": make_token(fresh)}


# ---------------------------------------------------------------- activation / reset
class TokenPasswordIn(BaseModel):
    token: str
    password: str


@router.get("/auth/token-info")
async def token_info(request: Request):
    tok = request.query_params.get("token", "")
    u = db.q("SELECT full_name, email, activation_expires, reset_expires, activation_token FROM users WHERE activation_token=? OR reset_token=?",
             (tok, tok), one=True)
    if not u:
        raise HTTPException(404, "This link is not valid.")
    kind = "activate" if u["activation_token"] == tok else "reset"
    exp = db.parse_dt(u["activation_expires"] if kind == "activate" else u["reset_expires"])
    return {"full_name": u["full_name"], "email": u["email"], "kind": kind, "expired": exp < db.now()}


@router.post("/auth/activate")
async def activate(request: Request):
    """FR-USR-04: link valid for 48 h; user sets a password and becomes ACTIVE."""
    data = await body(request, TokenPasswordIn)
    u = db.q("SELECT * FROM users WHERE activation_token=?", (data.token,), one=True)
    if not u:
        raise HTTPException(404, "This activation link is not valid.")
    if db.parse_dt(u["activation_expires"]) < db.now():
        raise HTTPException(410, "This activation link has expired. Ask the salon owner to resend it.")
    if len(data.password) < 8:
        raise HTTPException(422, "Password must have at least 8 characters")
    db.x("UPDATE users SET password_hash=?, status='ACTIVE', activation_token=NULL, activation_expires=NULL WHERE user_id=?",
         (hash_password(data.password), u["user_id"]))
    audit(u["user_id"], "ACCOUNT_ACTIVATED")
    return {"ok": True}


class ForgotIn(BaseModel):
    login: str


@router.post("/auth/forgot")
async def forgot(request: Request):
    data = await body(request, ForgotIn)
    ident = data.login.strip().lower()
    u = db.q("SELECT * FROM users WHERE lower(email)=? OR phone=?", (ident, norm_phone(ident)), one=True)
    if u and u["status"] == "ACTIVE":
        tok = new_token()
        db.x("UPDATE users SET reset_token=?, reset_expires=? WHERE user_id=?",
             (tok, db.iso(db.now() + timedelta(hours=2)), u["user_id"]))
        link = f"{request.base_url}#/reset?token={tok}"
        status = send_email(u["email"], "Reset your MOSN password", f"Use this link within 2 hours to set a new password: {link}")
        audit(u["user_id"], "PASSWORD_RESET_REQUESTED", f"email {status}")
    # Same answer whether or not the account exists (no account enumeration).
    return {"ok": True, "message": "If the account exists, a reset link has been emailed. If the salon has no email set up, ask the owner for a reset link."}


@router.post("/auth/reset")
async def reset(request: Request):
    data = await body(request, TokenPasswordIn)
    u = db.q("SELECT * FROM users WHERE reset_token=?", (data.token,), one=True)
    if not u or db.parse_dt(u["reset_expires"]) < db.now():
        raise HTTPException(410, "This reset link is not valid or has expired.")
    if len(data.password) < 8:
        raise HTTPException(422, "Password must have at least 8 characters")
    db.x("UPDATE users SET password_hash=?, reset_token=NULL, reset_expires=NULL, failed_logins=0, locked_until=NULL WHERE user_id=?",
         (hash_password(data.password), u["user_id"]))
    audit(u["user_id"], "PASSWORD_RESET")
    return {"ok": True}


# ---------------------------------------------------------------- user management (UC-19)
def require_user_admin(user=Depends(get_current_user)):
    """Owner holds the ADMIN permission and can change users; System Admin can view (access matrix)."""
    if user["role"] not in ("OWNER", "ADMIN"):
        raise HTTPException(403, "You do not have permission to do this.")
    return user


class UserIn(BaseModel):
    full_name: str
    email: str
    phone: str | None = None
    role: str = "STAFF"
    permissions: list[str] = []
    is_technician: bool = True

    @field_validator("role")
    @classmethod
    def _r(cls, v):
        if v not in ("STAFF", "OWNER", "ADMIN"):
            raise ValueError("Role must be Staff, Owner or System Admin")
        return v


@router.get("/users")
async def list_users(user=Depends(require_user_admin)):
    rows = db.q("SELECT * FROM users WHERE role<>'CLIENT' ORDER BY CASE role WHEN 'OWNER' THEN 0 WHEN 'STAFF' THEN 1 ELSE 2 END, full_name")
    out = []
    for r in rows:
        p = public_user(r)
        p["activation_pending"] = r["status"] == "PENDING"
        out.append(p)
    return {"users": out, "can_edit": user["role"] == "OWNER", "all_permissions": ALL_PERMS, "default_permissions": STAFF_DEFAULT}


def _activation_link(request: Request, token: str) -> str:
    return f"{str(request.base_url).rstrip('/')}/#/activate?token={token}"


@router.post("/users")
async def create_user(request: Request, user=Depends(require_user_admin)):
    if user["role"] != "OWNER":                                   # FR-USR-03
        raise HTTPException(403, "Only the owner (Admin) can add users.")
    data = await body(request, UserIn)
    email = data.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Please enter a valid email")
    phone = norm_phone(data.phone)
    if db.q("SELECT 1 FROM users WHERE email=? OR (phone IS NOT NULL AND phone=?)", (email, phone), one=True):
        raise HTTPException(409, "That email or phone is already used.")
    tok = new_token()
    perms = [p for p in data.permissions if p in ALL_PERMS] or STAFF_DEFAULT
    uid = db.x("""INSERT INTO users(full_name,email,phone,role,status,is_technician,permissions,activation_token,activation_expires,created_at)
                  VALUES(?,?,?,?,?,?,?,?,?,?)""",
               (data.full_name.strip(), email, phone, data.role, "PENDING", int(data.is_technician and data.role != "ADMIN"),
                json.dumps(perms if data.role == "STAFF" else []), tok,
                db.iso(db.now() + timedelta(hours=config.ACTIVATION_HOURS)), db.iso(db.now())))
    link = _activation_link(request, tok)
    status = send_email(email, "Activate your MOSN account", f"Hi {data.full_name}, set your password within 48 hours: {link}")
    audit(user["user_id"], "USER_CREATED", f"user {uid} role {data.role}; email {status}")
    return {"user_id": uid, "activation_link": link, "email_status": status}


class UserPatch(BaseModel):
    full_name: str | None = None
    role: str | None = None
    status: str | None = None
    permissions: list[str] | None = None
    is_technician: bool | None = None


@router.patch("/users/{user_id}")
async def update_user(user_id: int, request: Request, user=Depends(require_user_admin)):
    if user["role"] != "OWNER":
        raise HTTPException(403, "Only the owner (Admin) can change users.")
    data = await body(request, UserPatch)
    target = db.q("SELECT * FROM users WHERE user_id=? AND role<>'CLIENT'", (user_id,), one=True)
    if not target:
        raise HTTPException(404, "User not found")
    if target["user_id"] == user["user_id"] and (data.status == "DISABLED" or (data.role and data.role != "OWNER")):
        raise HTTPException(422, "You cannot disable or demote your own account.")
    sets, params = [], []
    if data.full_name:
        sets.append("full_name=?"); params.append(data.full_name.strip())
    if data.role in ("STAFF", "OWNER", "ADMIN"):
        sets.append("role=?"); params.append(data.role)
    if data.status in ("ACTIVE", "DISABLED") and target["status"] != "PENDING":
        sets.append("status=?"); params.append(data.status)
    if data.permissions is not None:
        sets.append("permissions=?"); params.append(json.dumps([p for p in data.permissions if p in ALL_PERMS]))
    if data.is_technician is not None:
        sets.append("is_technician=?"); params.append(int(data.is_technician))
    if sets:
        db.x(f"UPDATE users SET {', '.join(sets)} WHERE user_id=?", (*params, user_id))
    audit(user["user_id"], "USER_UPDATED", f"user {user_id}: {', '.join(s.split('=')[0] for s in sets)}")
    return {"ok": True}


@router.post("/users/{user_id}/resend")
async def resend(user_id: int, request: Request, user=Depends(require_user_admin)):
    if user["role"] != "OWNER":
        raise HTTPException(403, "Only the owner can resend activation links.")
    target = db.q("SELECT * FROM users WHERE user_id=? AND status='PENDING'", (user_id,), one=True)
    if not target:
        raise HTTPException(404, "No pending user found.")
    tok = new_token()
    db.x("UPDATE users SET activation_token=?, activation_expires=? WHERE user_id=?",
         (tok, db.iso(db.now() + timedelta(hours=config.ACTIVATION_HOURS)), user_id))
    link = _activation_link(request, tok)
    status = send_email(target["email"], "Activate your MOSN account", f"Set your password within 48 hours: {link}")
    audit(user["user_id"], "ACTIVATION_RESENT", f"user {user_id}")
    return {"activation_link": link, "email_status": status}


@router.post("/users/{user_id}/reset-link")
async def reset_link(user_id: int, request: Request, user=Depends(require_user_admin)):
    """Owner can issue a reset link for any active user or client (used when the salon has no email set up)."""
    if user["role"] != "OWNER":
        raise HTTPException(403, "Only the owner can do this.")
    target = db.q("SELECT * FROM users WHERE user_id=? AND status='ACTIVE'", (user_id,), one=True)
    if not target:
        raise HTTPException(404, "User not found")
    tok = new_token()
    db.x("UPDATE users SET reset_token=?, reset_expires=? WHERE user_id=?", (tok, db.iso(db.now() + timedelta(hours=2)), user_id))
    audit(user["user_id"], "RESET_LINK_ISSUED", f"user {user_id}")
    return {"reset_link": f"{str(request.base_url).rstrip('/')}/#/reset?token={tok}"}
