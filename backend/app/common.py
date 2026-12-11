"""Shared helpers: request parsing, audit log, notifications/email, booking references."""
import json
import secrets
import smtplib
import string
from email.message import EmailMessage

from fastapi import HTTPException, Request
from pydantic import BaseModel, ValidationError

from . import config, db


async def body(request: Request, model: type[BaseModel]):
    """Validate a JSON body with pydantic; return 422 with a readable message on error."""
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(422, "Request body must be JSON.")
    try:
        return model.model_validate(data)
    except ValidationError as e:
        first = e.errors()[0]
        field = ".".join(str(p) for p in first.get("loc", []))
        raise HTTPException(422, f"{field}: {first.get('msg')}" if field else first.get("msg"))


def qp(request: Request, name: str, default=None, cast=str):
    v = request.query_params.get(name)
    if v in (None, ""):
        return default
    try:
        return cast(v)
    except (TypeError, ValueError):
        raise HTTPException(422, f"Invalid value for {name}")


def audit(user_id, action: str, detail: str = "", query_id: str | None = None):
    """FR-ADM-02 / FR-ADM-03. Never store AI answer data – only ids and counts."""
    db.x("INSERT INTO audit_logs(user_id,action,query_id,detail,created_at) VALUES(?,?,?,?,?)",
         (user_id, action, query_id, detail[:500], db.iso(db.now())))


def new_reference() -> str:
    while True:
        ref = "MS-" + "".join(secrets.choice(string.digits) for _ in range(4))
        if not db.q("SELECT 1 FROM appointments WHERE reference=?", (ref,), one=True):
            return ref


def owners() -> list[dict]:
    return db.q("SELECT * FROM users WHERE role='OWNER' AND status='ACTIVE'")


def smtp_configured() -> bool:
    return bool(config.SMTP_HOST)


def send_email(to: str | None, subject: str, text: str) -> str:
    """Send minimal email text (first name, service, date, time only – SRS 6.2). Returns a status string."""
    if not to:
        return "no email address"
    if not smtp_configured():
        return "not configured"
    try:
        msg = EmailMessage()
        msg["From"], msg["To"], msg["Subject"] = config.SMTP_FROM, to, subject
        msg.set_content(text)
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=15) as s:
            s.starttls()
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.send_message(msg)
        return "sent"
    except Exception as e:  # noqa: BLE001
        return f"failed: {type(e).__name__}"


def notify(recipient_id: int, subject: str, body_text: str, appointment_id=None, email=True, sender_id=None):
    """FR-MSG-05: automatic notification, in-app plus an email copy."""
    user = db.q("SELECT email FROM users WHERE user_id=?", (recipient_id,), one=True)
    email_status = send_email(user and user["email"], subject, body_text) if email else None
    status = "FAILED" if email_status and email_status.startswith("failed") else "SENT"
    ts = db.iso(db.now())
    return db.x("""INSERT INTO messages(sender_id,recipient_id,appointment_id,kind,channel,subject,body,status,email_status,created_at,sent_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (sender_id, recipient_id, appointment_id, "NOTIFICATION", "IN_APP+EMAIL" if email else "IN_APP",
                 subject, body_text, status, email_status, ts, ts))


def notify_owners(subject: str, body_text: str, appointment_id=None):
    for o in owners():
        notify(o["user_id"], subject, body_text, appointment_id, email=False)


def first_name(full: str) -> str:
    return (full or "").split(" ")[0]


def fmt_when(start_iso: str) -> str:
    dt = db.parse_dt(start_iso)
    return dt.strftime("%a %d %b, %I:%M %p").replace(" 0", " ")


def jsonify_row(r: dict) -> dict:
    return {k: (json.loads(v) if k in ("permissions",) and isinstance(v, str) else v) for k, v in r.items()}
