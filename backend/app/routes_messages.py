"""In-system messages, notifications and AI-drafted reminders (FR-MSG-01..06, UC-09, UC-16)."""
import urllib.parse
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import ai, db
from .common import audit, body, first_name, fmt_when, owners, qp, send_email
from .security import ANY, OWNER

router = APIRouter(prefix="/api")


def wa_link(phone: str | None, text: str) -> str | None:
    if not phone:
        return None
    return "https://wa.me/" + "".join(ch for ch in phone if ch.isdigit()) + "?text=" + urllib.parse.quote(text)


def msg_out(m: dict) -> dict:
    s = db.q("SELECT full_name, role FROM users WHERE user_id=?", (m["sender_id"],), one=True) if m["sender_id"] else None
    r = db.q("SELECT full_name, role, phone, email, preferred_language FROM users WHERE user_id=?", (m["recipient_id"],), one=True)
    m = dict(m)
    m["sender_name"] = s["full_name"] if s else "MOSN Nails"
    m["recipient_name"] = r["full_name"] if r else ""
    m["recipient_email"] = r["email"] if r else None
    if m["status"] == "FAILED" and r:
        m["whatsapp_link"] = wa_link(r["phone"], m["body"])          # FR-MSG-06
    if m.get("appointment_id"):
        a = db.q("SELECT reference, start_time FROM appointments WHERE appointment_id=?", (m["appointment_id"],), one=True)
        m["appointment"] = a
    return m


@router.get("/messages")
async def list_messages(request: Request, user=Depends(ANY)):
    box = qp(request, "box", "inbox")
    uid = user["user_id"]
    if box == "inbox":
        rows = db.q("SELECT * FROM messages WHERE recipient_id=? AND status IN ('SENT','FAILED') ORDER BY created_at DESC LIMIT 200", (uid,))
    elif box == "sent":
        if user["role"] == "OWNER":
            rows = db.q("""SELECT * FROM messages WHERE (sender_id=? OR (kind='REMINDER' AND sender_id IN (SELECT user_id FROM users WHERE role='OWNER')))
                           AND status IN ('SENT','FAILED') ORDER BY COALESCE(sent_at, created_at) DESC LIMIT 200""", (uid,))
        else:
            rows = db.q("SELECT * FROM messages WHERE sender_id=? ORDER BY created_at DESC LIMIT 200", (uid,))
    elif box == "drafts":
        if user["role"] != "OWNER":
            raise HTTPException(403, "Only the owner reviews reminder drafts.")
        rows = db.q("SELECT * FROM messages WHERE status IN ('DRAFT','APPROVED') ORDER BY created_at LIMIT 200")
    else:
        raise HTTPException(422, "Unknown box")
    return [msg_out(m) for m in rows]


@router.get("/messages/unread")
async def unread(user=Depends(ANY)):
    n = db.q("SELECT COUNT(*) n FROM messages WHERE recipient_id=? AND status IN ('SENT','FAILED') AND read_at IS NULL", (user["user_id"],), one=True)["n"]
    drafts = db.q("SELECT COUNT(*) n FROM messages WHERE status='DRAFT'", one=True)["n"] if user["role"] == "OWNER" else 0
    return {"unread": n, "drafts": drafts}


@router.post("/messages/{message_id}/read")
async def mark_read(message_id: int, user=Depends(ANY)):
    db.x("UPDATE messages SET read_at=? WHERE message_id=? AND recipient_id=? AND read_at IS NULL", (db.iso(db.now()), message_id, user["user_id"]))
    return {"ok": True}


@router.get("/messages/recipients")
async def recipients(request: Request, user=Depends(ANY)):
    if user["role"] == "OWNER":
        t = f"%{(qp(request, 'q') or '').lower()}%"
        return db.q("""SELECT user_id, full_name, role FROM users WHERE status='ACTIVE' AND user_id<>? AND role IN ('CLIENT','STAFF')
                       AND lower(full_name) LIKE ? ORDER BY full_name LIMIT 20""", (user["user_id"], t))
    return [{"user_id": o["user_id"], "full_name": "MOSN Nails (salon)", "role": "OWNER"} for o in owners()[:1]]


class NewMessage(BaseModel):
    recipient_id: int | None = None
    appointment_id: int | None = None
    subject: str = ""
    body: str


@router.post("/messages")
async def send_message(request: Request, user=Depends(ANY)):
    """FR-MSG-01: inbox between clients/staff and the owner."""
    d = await body(request, NewMessage)
    text = d.body.strip()
    if not text or len(text) > 2000:
        raise HTTPException(422, "Please write a message (max 2000 characters).")
    if user["role"] == "OWNER":
        rec = db.q("SELECT * FROM users WHERE user_id=? AND status='ACTIVE'", (d.recipient_id,), one=True)
        if not rec:
            raise HTTPException(404, "Recipient not found")
    elif user["role"] in ("CLIENT", "STAFF"):
        o = owners()
        if not o:
            raise HTTPException(503, "The salon owner account is not set up.")
        rec = o[0]
        if d.appointment_id and user["role"] == "CLIENT":
            if not db.q("SELECT 1 FROM appointments WHERE appointment_id=? AND client_user_id=?", (d.appointment_id, user["user_id"]), one=True):
                raise HTTPException(404, "Appointment not found")
    else:
        raise HTTPException(403, "Not allowed")
    email_status = None
    if user["role"] == "OWNER" and rec["role"] == "CLIENT":
        # Email copy carries no personal details – it only tells the client to open the app (SRS 6.2).
        email_status = send_email(rec["email"], "New message from MOSN Nails", "You have a new message from MOSN Nails. Please open the app to read it.")
    ts = db.iso(db.now())
    mid = db.x("""INSERT INTO messages(sender_id,recipient_id,appointment_id,kind,channel,subject,body,status,email_status,created_at,sent_at)
                  VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
               (user["user_id"], rec["user_id"], d.appointment_id, "MESSAGE", "IN_APP", d.subject.strip()[:120] or "Message", text, "SENT", email_status, ts, ts))
    audit(user["user_id"], "MESSAGE_SENT", f"to user {rec['user_id']}")
    return {"message_id": mid}


# ------------------------------------------------------------------ WhatsApp-style conversations (FR-MSG-01, UC-09)
# Every message is stored in the messages table; a "conversation" is simply all messages between one client (or
# staff member) and the salon, oldest first. Booking updates and sent reminders appear in the same thread.
SYSTEM_THREAD = 0   # owner only: automatic notices to the owner (new deposit, cancellation, …)


def _owner_ids() -> list[int]:
    return [o["user_id"] for o in owners()] or [-1]


def _thread_rows(party: int) -> list[dict]:
    oids = _owner_ids()
    ph = ",".join("?" * len(oids))
    return db.q(f"""SELECT * FROM messages WHERE (recipient_id=? AND status IN ('SENT','FAILED'))
                    OR (sender_id=? AND recipient_id IN ({ph})) ORDER BY COALESCE(sent_at, created_at), message_id""", [party, party, *oids])


def _bubble(m: dict, me: int, party: int | None) -> dict:
    o = msg_out(m)
    mine = (m["sender_id"] == me) if party is None else (m["sender_id"] != party)   # owner side: anything not from the client is "ours"
    return {"message_id": m["message_id"], "mine": mine, "kind": m["kind"], "subject": m["subject"], "body": m["body"],
            "sender_name": o["sender_name"], "at": m["sent_at"] or m["created_at"], "read_at": m["read_at"], "status": m["status"],
            "ai_drafted": bool(m["ai_drafted"]), "appointment": o.get("appointment"), "whatsapp_link": o.get("whatsapp_link")}


@router.get("/conversations")
async def conversations(request: Request, user=Depends(ANY)):
    uid = user["user_id"]
    if user["role"] != "OWNER":
        last = db.q("""SELECT body, COALESCE(sent_at, created_at) at FROM messages WHERE (recipient_id=? AND status IN ('SENT','FAILED')) OR sender_id=?
                       ORDER BY COALESCE(sent_at, created_at) DESC LIMIT 1""", (uid, uid), one=True)
        n = db.q("SELECT COUNT(*) n FROM messages WHERE recipient_id=? AND status IN ('SENT','FAILED') AND read_at IS NULL", (uid,), one=True)["n"]
        return [{"user_id": SYSTEM_THREAD, "full_name": "MOSN Nails", "role": "SALON", "last": last["body"] if last else "", "at": last["at"] if last else None, "unread": n}]
    oids = _owner_ids()
    ph = ",".join("?" * len(oids))
    rows = db.q(f"""SELECT u.user_id, u.full_name, u.role, MAX(COALESCE(m.sent_at, m.created_at)) at,
                    SUM(CASE WHEN m.sender_id=u.user_id AND m.recipient_id=? AND m.read_at IS NULL THEN 1 ELSE 0 END) unread
                    FROM users u JOIN messages m ON (m.sender_id=u.user_id AND m.recipient_id IN ({ph}))
                         OR (m.recipient_id=u.user_id AND m.status IN ('SENT','FAILED'))
                    WHERE u.role IN ('CLIENT','STAFF') GROUP BY u.user_id ORDER BY at DESC""", [uid, *oids])
    q = (qp(request, "q") or "").lower()
    out = []
    for r in rows:
        if q and q not in r["full_name"].lower():
            continue
        last = _thread_rows(r["user_id"])[-1]
        out.append({**r, "last": ("You: " if last["sender_id"] != r["user_id"] else "") + last["body"]})
    sys_last = db.q("SELECT body, COALESCE(sent_at, created_at) at FROM messages WHERE recipient_id=? AND sender_id IS NULL ORDER BY at DESC LIMIT 1", (uid,), one=True)
    if sys_last and not q:
        n = db.q("SELECT COUNT(*) n FROM messages WHERE recipient_id=? AND sender_id IS NULL AND read_at IS NULL", (uid,), one=True)["n"]
        out.append({"user_id": SYSTEM_THREAD, "full_name": "Salon notifications", "role": "SYSTEM", "at": sys_last["at"], "unread": n, "last": sys_last["body"]})
        out.sort(key=lambda r: r["at"] or "", reverse=True)
    return out


@router.get("/conversations/{party}")
async def conversation(party: int, user=Depends(ANY)):
    uid, ts = user["user_id"], db.iso(db.now())
    if user["role"] != "OWNER":                               # clients and staff have one thread: with the salon
        rows = _thread_rows(uid)
        db.x("UPDATE messages SET read_at=? WHERE recipient_id=? AND read_at IS NULL", (ts, uid))
        return {"peer": {"user_id": SYSTEM_THREAD, "full_name": "MOSN Nails" if user["role"] == "CLIENT" else "Salon owner", "role": "SALON"},
                "messages": [_bubble(m, uid, None) for m in rows]}
    if party == SYSTEM_THREAD:
        rows = db.q("SELECT * FROM messages WHERE recipient_id=? AND sender_id IS NULL ORDER BY COALESCE(sent_at, created_at), message_id", (uid,))
        db.x("UPDATE messages SET read_at=? WHERE recipient_id=? AND sender_id IS NULL AND read_at IS NULL", (ts, uid))
        return {"peer": {"user_id": 0, "full_name": "Salon notifications", "role": "SYSTEM"}, "messages": [{**_bubble(m, uid, None), "mine": False} for m in rows]}
    peer = db.q("SELECT user_id, full_name, role, phone FROM users WHERE user_id=? AND role IN ('CLIENT','STAFF')", (party,), one=True)
    if not peer:
        raise HTTPException(404, "Conversation not found")
    rows = _thread_rows(party)
    db.x(f"UPDATE messages SET read_at=? WHERE sender_id=? AND recipient_id=? AND read_at IS NULL", (ts, party, uid))
    return {"peer": peer, "messages": [_bubble(m, uid, party) for m in rows]}


# ------------------------------------------------------------------ reminders (UC-16)
async def generate_reminders(created_by=None) -> int:
    """FR-MSG-02/03: drafts for confirmed appointments in the next 24 h, in each client's language."""
    now = db.now()
    appts = db.q("""SELECT a.*, u.full_name, u.preferred_language FROM appointments a JOIN users u ON u.user_id=a.client_user_id
                    WHERE a.status='CONFIRMED' AND a.start_time>? AND a.start_time<=?
                    AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.appointment_id=a.appointment_id AND m.kind='REMINDER')""",
                 (db.iso(now), db.iso(now + timedelta(hours=24))))
    n = 0
    for a in appts:
        svc = db.q("""SELECT group_concat(s.name, ' + ') n FROM appointment_services x JOIN services s ON s.service_id=x.service_id
                      WHERE x.appointment_id=?""", (a["appointment_id"],), one=True)["n"] or "nail"
        lang = a["preferred_language"] or "en"
        text, used = await ai.draft_reminder(first_name(a["full_name"]), svc, fmt_when(a["start_time"]), lang)
        db.x("""INSERT INTO messages(sender_id,recipient_id,appointment_id,kind,channel,subject,body,language,ai_drafted,status,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
             (None, a["client_user_id"], a["appointment_id"], "REMINDER", "IN_APP+EMAIL",
              f"Your MOSN appointment – {fmt_when(a['start_time'])}", text, lang, 1, "DRAFT", db.iso(db.now())))
        n += 1
    if n:
        db.set_setting("last_reminder_run", db.iso(now))
        audit(created_by, "REMINDERS_DRAFTED", f"{n} drafts")
    return n


@router.post("/reminders/generate")
async def gen(user=Depends(OWNER)):
    return {"created": await generate_reminders(user["user_id"])}


class FromAssistant(BaseModel):
    query_id: str
    params: dict = {}


@router.post("/reminders/from-assistant")
async def from_assistant(request: Request, user=Depends(OWNER)):
    """Follow-up action from an assistant answer (Figure 10 – 'Draft reminders for these clients')."""
    d = await body(request, FromAssistant)
    if d.query_id == "Q02_APPOINTMENTS_TOMORROW":
        return {"created": await generate_reminders(user["user_id"])}
    if d.query_id != "Q07_LAPSED_CLIENTS":
        raise HTTPException(422, "Drafting is available for lapsed clients and tomorrow's appointments.")
    weeks = int(d.params.get("weeks", 6)) if str(d.params.get("weeks", 6)).isdigit() else 6
    cutoff = db.iso(db.now() - timedelta(weeks=weeks))
    clients = db.q("""SELECT u.user_id, u.full_name, u.preferred_language,
                      (SELECT sv.name FROM appointment_services x JOIN appointments a2 ON a2.appointment_id=x.appointment_id
                       JOIN services sv ON sv.service_id=x.service_id WHERE a2.client_user_id=u.user_id GROUP BY sv.name ORDER BY COUNT(*) DESC LIMIT 1) AS svc
                      FROM users u JOIN appointments a ON a.client_user_id=u.user_id AND a.status='COMPLETED'
                      WHERE u.role='CLIENT' AND u.status='ACTIVE'
                      AND NOT EXISTS (SELECT 1 FROM appointments f WHERE f.client_user_id=u.user_id AND f.status IN ('CONFIRMED','PENDING_DEPOSIT') AND f.start_time>=?)
                      GROUP BY u.user_id HAVING MAX(a.start_time) < ?""", (db.iso(db.now()), cutoff))
    n = 0
    for c in clients:
        text, _ = await ai.draft_reminder(first_name(c["full_name"]), c["svc"] or "nails", "", c["preferred_language"] or "en", followup=True)
        db.x("""INSERT INTO messages(sender_id,recipient_id,kind,channel,subject,body,language,ai_drafted,status,created_at)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
             (None, c["user_id"], "REMINDER", "IN_APP+EMAIL", "We miss you at MOSN Nails", text, c["preferred_language"] or "en", 1, "DRAFT", db.iso(db.now())))
        n += 1
    audit(user["user_id"], "FOLLOWUPS_DRAFTED", f"{n} drafts from {d.query_id}")
    return {"created": n}


class DraftEdit(BaseModel):
    subject: str | None = None
    body: str | None = None


@router.patch("/messages/{message_id}")
async def edit_draft(message_id: int, request: Request, user=Depends(OWNER)):
    d = await body(request, DraftEdit)
    m = db.q("SELECT * FROM messages WHERE message_id=? AND status IN ('DRAFT','APPROVED')", (message_id,), one=True)
    if not m:
        raise HTTPException(404, "Draft not found")
    db.x("UPDATE messages SET subject=COALESCE(?,subject), body=COALESCE(?,body) WHERE message_id=?",
         (d.subject, (d.body or "").strip()[:2000] or None, message_id))
    return {"ok": True}


@router.delete("/messages/{message_id}")
async def discard(message_id: int, user=Depends(OWNER)):
    db.x("DELETE FROM messages WHERE message_id=? AND status IN ('DRAFT','APPROVED')", (message_id,))
    audit(user["user_id"], "DRAFT_DISCARDED", str(message_id))
    return {"ok": True}


class SendIn(BaseModel):
    ids: list[int] = []
    all: bool = False


@router.post("/reminders/send")
async def send_reminders(request: Request, user=Depends(OWNER)):
    """FR-MSG-04: nothing is sent without the owner's approval – this call is the approval."""
    d = await body(request, SendIn)
    if d.all:
        drafts = db.q("SELECT * FROM messages WHERE status IN ('DRAFT','APPROVED')")
    else:
        if not d.ids:
            raise HTTPException(422, "Choose at least one draft.")
        drafts = db.q(f"SELECT * FROM messages WHERE status IN ('DRAFT','APPROVED') AND message_id IN ({','.join('?' * len(d.ids))})", d.ids)
    sent = failed = 0
    for m in drafts:
        rec = db.q("SELECT email FROM users WHERE user_id=?", (m["recipient_id"],), one=True)
        audit(user["user_id"], "MESSAGE_APPROVED", f"message {m['message_id']}")
        email_status = send_email(rec and rec["email"], m["subject"] or "MOSN Nails", m["body"])
        status = "FAILED" if email_status.startswith("failed") else "SENT"
        db.x("UPDATE messages SET status=?, sender_id=?, email_status=?, sent_at=? WHERE message_id=?",
             (status, user["user_id"], email_status, db.iso(db.now()), m["message_id"]))
        sent += status == "SENT"
        failed += status == "FAILED"
    audit(user["user_id"], "REMINDERS_SENT", f"sent {sent}, failed {failed}")
    return {"sent": sent, "failed": failed}
