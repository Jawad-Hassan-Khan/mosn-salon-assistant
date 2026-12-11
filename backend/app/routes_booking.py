"""Booking & calendar (FR-BKG), quotes & deposits (FR-DEP), services & hours (FR-CAT-04), chat booking (FR-AI-01/02)."""
import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, field_validator

from . import ai, config, db, slots, storage
from .common import audit, body, fmt_when, new_reference, notify, notify_owners, qp
from .security import ANY, CLIENT, OWNER, get_current_user, has_perm

router = APIRouter(prefix="/api")


# ================================================================== services and hours
@router.get("/services")
async def list_services(request: Request, user=Depends(ANY)):
    if user["role"] == "CLIENT" or qp(request, "active") == "1":
        return db.q("SELECT * FROM services WHERE active=1 ORDER BY service_id")
    return db.q("SELECT * FROM services ORDER BY active DESC, service_id")


class ServiceIn(BaseModel):
    name: str
    description: str = ""
    duration_mins: int
    base_price: float
    active: bool = True

    @field_validator("duration_mins")
    @classmethod
    def _d(cls, v):
        if not 10 <= v <= 300:
            raise ValueError("Duration must be 10–300 minutes")
        return v

    @field_validator("base_price")
    @classmethod
    def _p(cls, v):
        if v < 0:
            raise ValueError("Price cannot be negative")
        return round(v, 2)


@router.post("/services")
async def create_service(request: Request, user=Depends(OWNER)):
    d = await body(request, ServiceIn)
    sid = db.x("INSERT INTO services(name,description,duration_mins,base_price,active) VALUES(?,?,?,?,?)",
               (d.name.strip(), d.description, d.duration_mins, d.base_price, int(d.active)))
    audit(user["user_id"], "SERVICE_CREATED", d.name)
    return {"service_id": sid}


@router.patch("/services/{service_id}")
async def update_service(service_id: int, request: Request, user=Depends(OWNER)):
    d = await body(request, ServiceIn)
    if not d.active:   # UC-17 2a – warn about future bookings
        future = db.q("""SELECT a.reference, a.start_time, u.full_name FROM appointments a JOIN appointment_services s ON s.appointment_id=a.appointment_id
                         JOIN users u ON u.user_id=a.client_user_id
                         WHERE s.service_id=? AND a.start_time>? AND a.status IN ('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED')""",
                      (service_id, db.iso(db.now())))
        if future and qp(request, "confirm") != "1":
            return {"warning": "This service has upcoming bookings. Deactivating it will not cancel them.", "affected": future}
    db.x("UPDATE services SET name=?, description=?, duration_mins=?, base_price=?, active=? WHERE service_id=?",
         (d.name.strip(), d.description, d.duration_mins, d.base_price, int(d.active), service_id))
    audit(user["user_id"], "SERVICE_UPDATED", f"{service_id} {d.name}")
    return {"ok": True}


@router.get("/hours")
async def get_hours(user=Depends(ANY)):
    return {"hours": db.q("SELECT * FROM business_hours ORDER BY weekday"),
            "blocked": db.q("SELECT * FROM blocked_dates WHERE date>=? ORDER BY date", (db.now().date().isoformat(),)),
            "deposit_amount": db.get_setting("deposit_amount", config.DEFAULT_DEPOSIT),
            "payment_details": db.get_setting("payment_details", config.PAYMENT_DETAILS)}


class HourIn(BaseModel):
    weekday: int
    open_time: str
    close_time: str
    closed: bool = False


class HoursIn(BaseModel):
    hours: list[HourIn]
    deposit_amount: float | None = None
    payment_details: str | None = None


@router.put("/hours")
async def put_hours(request: Request, user=Depends(OWNER)):
    d = await body(request, HoursIn)
    for h in d.hours:
        if not (0 <= h.weekday <= 6) or (not h.closed and h.open_time >= h.close_time):
            raise HTTPException(422, f"Check the opening hours for day {h.weekday}.")
        db.x("""INSERT INTO business_hours(weekday,open_time,close_time,closed) VALUES(?,?,?,?)
                ON CONFLICT(weekday) DO UPDATE SET open_time=excluded.open_time, close_time=excluded.close_time, closed=excluded.closed""",
             (h.weekday, h.open_time, h.close_time, int(h.closed)))
    if d.deposit_amount is not None:
        db.set_setting("deposit_amount", round(max(0.0, d.deposit_amount), 2))
    if d.payment_details is not None:
        db.set_setting("payment_details", d.payment_details.strip()[:200])
    audit(user["user_id"], "HOURS_UPDATED")
    return {"ok": True}


class BlockIn(BaseModel):
    date: str
    reason: str = ""


@router.post("/blocked-dates")
async def add_block(request: Request, user=Depends(OWNER)):
    d = await body(request, BlockIn)
    date.fromisoformat(d.date)
    db.x("INSERT OR REPLACE INTO blocked_dates(date,reason) VALUES(?,?)", (d.date, d.reason))
    audit(user["user_id"], "DATE_BLOCKED", d.date)
    return {"ok": True}


@router.delete("/blocked-dates/{day}")
async def del_block(day: str, user=Depends(OWNER)):
    db.x("DELETE FROM blocked_dates WHERE date=?", (day,))
    return {"ok": True}


@router.get("/slots")
async def get_slots(request: Request, user=Depends(ANY)):
    svc = db.q("SELECT * FROM services WHERE service_id=? AND active=1", (qp(request, "service_id", cast=int),), one=True)
    if not svc:
        raise HTTPException(404, "Service not found")
    start = date.fromisoformat(qp(request, "date", db.now().date().isoformat()))
    days = min(qp(request, "days", 1, int), 14)
    ignore = qp(request, "ignore", None, int)
    out = []
    for k in range(days):
        d = start + timedelta(days=k)
        out.append({"date": d.isoformat(), "slots": slots.free_slots(d, svc["duration_mins"], "any", ignore_appt=ignore)})
    return {"service": svc, "days": out}


# ================================================================== appointments
def appt_detail(a: dict) -> dict:
    a = dict(a)
    a["services"] = db.q("""SELECT s.service_id, s.name, x.price_charged FROM appointment_services x JOIN services s ON s.service_id=x.service_id
                            WHERE x.appointment_id=?""", (a["appointment_id"],))
    a["deposit"] = db.q("SELECT deposit_id, amount, status, reject_reason, submitted_at, receipt_name FROM deposits WHERE appointment_id=?",
                        (a["appointment_id"],), one=True)
    a["quote"] = db.q("SELECT * FROM quotes WHERE appointment_id=?", (a["appointment_id"],), one=True)
    a["design"] = db.q("SELECT design_id, title, image_path, price_from FROM designs WHERE design_id=?", (a["design_id"],), one=True) if a["design_id"] else None
    c = db.q("SELECT u.full_name, u.phone, u.email, u.preferred_language, c.allergy_notes, c.client_id FROM users u LEFT JOIN client_profiles c ON c.user_id=u.user_id WHERE u.user_id=?",
             (a["client_user_id"],), one=True)
    a["client"] = c
    t = db.q("SELECT full_name FROM users WHERE user_id=?", (a["staff_user_id"],), one=True) if a["staff_user_id"] else None
    a["staff_name"] = t["full_name"] if t else None
    a["visit_note"] = db.q("SELECT note_id, nail_shape, colours_used, final_price, notes FROM visit_notes WHERE appointment_id=?",
                           (a["appointment_id"],), one=True)
    a["total"] = a["quoted_price"] if a["quoted_price"] is not None else sum(s["price_charged"] for s in a["services"])
    a["can_change"] = db.parse_dt(a["start_time"]) - db.now() > timedelta(hours=24) and a["status"] in ("PENDING_DEPOSIT", "PENDING_QUOTE", "CONFIRMED")
    return a


def load_appt(appointment_id: int, user: dict) -> dict:
    a = db.q("SELECT * FROM appointments WHERE appointment_id=?", (appointment_id,), one=True)
    if not a:
        raise HTTPException(404, "Appointment not found")
    if user["role"] == "CLIENT" and a["client_user_id"] != user["user_id"]:   # FR-SRC-05 / access matrix: own records only
        raise HTTPException(404, "Appointment not found")
    if user["role"] == "ADMIN":
        raise HTTPException(403, "System administrators cannot open bookings.")
    return a


class BookIn(BaseModel):
    service_id: int
    start: str
    staff_user_id: int | None = None
    design_id: int | None = None
    custom: bool = False
    client_request: str = ""
    client_user_id: int | None = None      # owner booking on behalf of a client


@router.post("/appointments")
async def create_appointment(request: Request, user=Depends(ANY)):
    """UC-06 Book Appointment (FR-BKG-02/03/04)."""
    d = await body(request, BookIn)
    if user["role"] == "CLIENT":
        client_id = user["user_id"]
    elif user["role"] == "OWNER" and d.client_user_id:
        client_id = d.client_user_id
    else:
        raise HTTPException(403, "Only clients (or the owner on behalf of a client) can book.")
    svc = db.q("SELECT * FROM services WHERE service_id=? AND active=1", (d.service_id,), one=True)
    if not svc:
        raise HTTPException(404, "Service not found")
    design = db.q("SELECT * FROM designs WHERE design_id=? AND active=1", (d.design_id,), one=True) if d.design_id else None
    start = db.parse_dt(d.start)
    end = start + timedelta(minutes=svc["duration_mins"])
    if start < db.now() + timedelta(minutes=30):
        raise HTTPException(422, "Please choose a time in the future.")
    free = [s for s in slots.free_slots(start.date(), svc["duration_mins"]) if s["start"] == db.iso(start)]
    staff = d.staff_user_id if d.staff_user_id and not slots.busy(d.staff_user_id, start, end) else (free[0]["staff_user_id"] if free else None)
    if not staff:
        # UC-06 2a: slot taken meanwhile – offer the next free slots
        nxt, _ = slots.find_options(start.date(), svc["duration_mins"], "any")
        raise HTTPException(409, {"message": "Sorry, that slot was just taken. Please choose another time.", "alternatives": nxt})
    price = max(svc["base_price"], design["price_from"] if design else 0)
    custom = bool(d.custom)
    now = db.now()
    hold = min(now + timedelta(hours=config.HOLD_HOURS), start - timedelta(hours=1))
    status = "PENDING_QUOTE" if custom else "PENDING_DEPOSIT"
    ref = new_reference()
    deposit_amount = float(db.get_setting("deposit_amount", config.DEFAULT_DEPOSIT))
    with db.tx() as c:
        aid = c.execute("""INSERT INTO appointments(reference,client_user_id,staff_user_id,design_id,start_time,end_time,status,client_request,
                           is_custom,hold_expires_at,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (ref, client_id, staff, design["design_id"] if design else None, db.iso(start), db.iso(end), status,
                         d.client_request.strip()[:500], int(custom), None if custom else db.iso(hold), db.iso(now), db.iso(now))).lastrowid
        c.execute("INSERT INTO appointment_services(appointment_id,service_id,price_charged) VALUES(?,?,?)", (aid, svc["service_id"], price))
        if not custom:
            c.execute("INSERT INTO deposits(appointment_id,amount,status) VALUES(?,?,?)", (aid, deposit_amount, "AWAITING"))
    db.x("UPDATE chat_sessions SET state='{}' WHERE user_id=?", (client_id,))
    when = fmt_when(db.iso(start))
    if custom:
        notify(client_id, f"Request received – {ref}", f"We received your custom design request for {when}. The owner will send you a price quote soon.", aid)
        notify_owners(f"Quote needed – {ref}", f"Custom design request for {when}: {d.client_request[:200]}", aid)
    else:
        notify(client_id, f"Booking received – {ref}",
               f"Your {svc['name']} on {when} is held until {fmt_when(db.iso(hold))}. Please pay the RM{deposit_amount:.0f} deposit and upload the receipt to confirm.", aid)
        notify_owners(f"New booking – {ref}", f"{svc['name']} on {when} – waiting for deposit.", aid)
    audit(user["user_id"], "BOOKING_CREATED", f"{ref} status {status}")
    return appt_detail(db.q("SELECT * FROM appointments WHERE appointment_id=?", (aid,), one=True))


@router.get("/appointments")
async def list_appointments(request: Request, user=Depends(ANY)):
    sql = "SELECT a.* FROM appointments a WHERE 1=1"
    params = []
    if user["role"] == "CLIENT":
        sql += " AND a.client_user_id=?"; params.append(user["user_id"])
    elif user["role"] == "ADMIN":
        raise HTTPException(403, "System administrators cannot view bookings.")
    elif user["role"] == "STAFF" and qp(request, "mine") == "1":
        sql += " AND a.staff_user_id=?"; params.append(user["user_id"])
    if qp(request, "from"):
        sql += " AND a.start_time>=?"; params.append(qp(request, "from"))
    if qp(request, "to"):
        sql += " AND a.start_time<?"; params.append(qp(request, "to") + "T23:59:59" if len(qp(request, "to")) == 10 else qp(request, "to"))
    if qp(request, "status"):
        st = qp(request, "status").split(",")
        sql += f" AND a.status IN ({','.join('?' * len(st))})"; params += st
    if qp(request, "when") == "upcoming":
        sql += " AND a.end_time>=?"; params.append(db.iso(db.now()))
    elif qp(request, "when") == "past":
        sql += " AND a.end_time<?"; params.append(db.iso(db.now()))
    sql += " ORDER BY a.start_time " + ("DESC" if qp(request, "when") == "past" else "ASC") + " LIMIT 300"
    return [appt_detail(a) for a in db.q(sql, params)]


@router.get("/appointments/{appointment_id}")
async def get_appointment(appointment_id: int, user=Depends(ANY)):
    return appt_detail(load_appt(appointment_id, user))


class RescheduleIn(BaseModel):
    start: str


@router.post("/appointments/{appointment_id}/reschedule")
async def reschedule(appointment_id: int, request: Request, user=Depends(ANY)):
    """UC-07 / FR-BKG-05: clients may change only more than 24 h before; owner any time."""
    a = load_appt(appointment_id, user)
    if user["role"] not in ("CLIENT", "OWNER"):
        raise HTTPException(403, "Not allowed")
    if user["role"] == "CLIENT" and db.parse_dt(a["start_time"]) - db.now() <= timedelta(hours=24):
        raise HTTPException(422, "Less than 24 hours to go – please message the salon to change this booking.")
    if a["status"] not in ("PENDING_DEPOSIT", "PENDING_QUOTE", "CONFIRMED"):
        raise HTTPException(422, "This booking can no longer be changed.")
    d = await body(request, RescheduleIn)
    dur = db.parse_dt(a["end_time"]) - db.parse_dt(a["start_time"])
    start = db.parse_dt(d.start)
    free = [s for s in slots.free_slots(start.date(), int(dur.total_seconds() // 60), ignore_appt=appointment_id) if s["start"] == db.iso(start)]
    if not free:
        raise HTTPException(409, "That time is no longer free. Please pick another slot.")
    db.x("UPDATE appointments SET start_time=?, end_time=?, staff_user_id=?, updated_at=? WHERE appointment_id=?",
         (db.iso(start), db.iso(start + dur), free[0]["staff_user_id"], db.iso(db.now()), appointment_id))
    notify(a["client_user_id"], f"Booking moved – {a['reference']}", f"Your appointment is now on {fmt_when(db.iso(start))}.", appointment_id)
    notify_owners(f"Rescheduled – {a['reference']}", f"Moved from {fmt_when(a['start_time'])} to {fmt_when(db.iso(start))}.", appointment_id)
    audit(user["user_id"], "BOOKING_RESCHEDULED", a["reference"])
    return {"ok": True}


class CancelIn(BaseModel):
    reason: str = ""


@router.post("/appointments/{appointment_id}/cancel")
async def cancel(appointment_id: int, request: Request, user=Depends(ANY)):
    a = load_appt(appointment_id, user)
    d = await body(request, CancelIn)
    if user["role"] == "STAFF":
        raise HTTPException(403, "Staff cannot cancel bookings.")
    if user["role"] == "CLIENT" and db.parse_dt(a["start_time"]) - db.now() <= timedelta(hours=24):
        raise HTTPException(422, "Less than 24 hours to go – please message the salon. Deposit rules apply.")
    if a["status"] in ("CANCELLED", "COMPLETED", "NO_SHOW"):
        raise HTTPException(422, "This booking is already closed.")
    db.x("UPDATE appointments SET status='CANCELLED', cancel_reason=?, hold_expires_at=NULL, updated_at=? WHERE appointment_id=?",
         ((d.reason or ("Cancelled by client" if user["role"] == "CLIENT" else "Cancelled by salon"))[:200], db.iso(db.now()), appointment_id))
    if user["role"] == "CLIENT":
        notify_owners(f"Cancelled – {a['reference']}", f"Client cancelled {fmt_when(a['start_time'])}. Reason: {d.reason or '–'}", appointment_id)
    else:
        notify(a["client_user_id"], f"Booking cancelled – {a['reference']}", f"Your appointment on {fmt_when(a['start_time'])} was cancelled. {d.reason}", appointment_id)
    audit(user["user_id"], "BOOKING_CANCELLED", a["reference"])
    return {"ok": True}


class StatusIn(BaseModel):
    status: str
    reason: str = ""


@router.post("/appointments/{appointment_id}/status")
async def set_status(appointment_id: int, request: Request, user=Depends(OWNER)):
    a = load_appt(appointment_id, user)
    d = await body(request, StatusIn)
    if d.status not in ("CONFIRMED", "COMPLETED", "NO_SHOW"):
        raise HTTPException(422, "Use Confirmed, Completed or No-show here; cancellations use Cancel.")
    db.x("UPDATE appointments SET status=?, hold_expires_at=NULL, updated_at=? WHERE appointment_id=?", (d.status, db.iso(db.now()), appointment_id))
    if d.status == "CONFIRMED":
        notify(a["client_user_id"], f"Booking confirmed – {a['reference']}", f"See you on {fmt_when(a['start_time'])}!", appointment_id)
    audit(user["user_id"], f"BOOKING_{d.status}", a["reference"])
    return {"ok": True}


# ================================================================== deposits (UC-08, UC-14)
@router.post("/appointments/{appointment_id}/deposit")
async def upload_deposit(appointment_id: int, request: Request, user=Depends(CLIENT)):
    a = load_appt(appointment_id, user)
    dep = db.q("SELECT * FROM deposits WHERE appointment_id=?", (appointment_id,), one=True)
    if a["status"] != "PENDING_DEPOSIT" or not dep or dep["status"] not in ("AWAITING", "SUBMITTED"):
        raise HTTPException(422, "This booking is not waiting for a deposit.")
    form = await request.form()
    f = form.get("file")
    if f is None or not hasattr(f, "read"):
        raise HTTPException(422, "Please choose a receipt file.")
    data = await f.read()
    if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
        raise HTTPException(413, f"File is too large (max {config.MAX_UPLOAD_MB} MB).")
    mime = storage.sniff(data)
    if mime not in storage.ALLOWED:                         # FR-DEP-02: JPG, PNG or PDF only
        raise HTTPException(415, "Please upload a JPG, PNG or PDF file.")
    storage.delete(dep["receipt_path"])
    path = storage.save_encrypted(data, "receipts")
    db.x("UPDATE deposits SET receipt_path=?, receipt_name=?, receipt_type=?, status='SUBMITTED', submitted_at=? WHERE deposit_id=?",
         (path, (getattr(f, "filename", "") or "receipt")[:80], mime, db.iso(db.now()), dep["deposit_id"]))
    notify_owners(f"Deposit to verify – {a['reference']}", f"{user['full_name']} uploaded a RM{dep['amount']:.0f} receipt for {fmt_when(a['start_time'])}.", appointment_id)
    audit(user["user_id"], "DEPOSIT_SUBMITTED", a["reference"])
    return {"ok": True}


def can_verify(user):
    return user["role"] == "OWNER" or has_perm(user, "verify_deposits")


@router.get("/deposits")
async def list_deposits(request: Request, user=Depends(ANY)):
    if not can_verify(user):
        raise HTTPException(403, "You do not have permission to view deposits.")
    st = qp(request, "status", "SUBMITTED")
    rows = db.q("""SELECT d.*, a.reference, a.start_time, a.hold_expires_at, a.status AS appt_status, u.full_name AS client_name, a.appointment_id
                   FROM deposits d JOIN appointments a ON a.appointment_id=d.appointment_id JOIN users u ON u.user_id=a.client_user_id
                   WHERE d.status=? ORDER BY d.submitted_at""", (st,))
    for r in rows:
        r.pop("receipt_path", None)
        r["appointment"] = appt_detail(db.q("SELECT * FROM appointments WHERE appointment_id=?", (r["appointment_id"],), one=True))
    return rows


@router.get("/deposits/{deposit_id}/receipt")
async def receipt(deposit_id: int, user=Depends(get_current_user)):
    dep = db.q("SELECT d.*, a.client_user_id FROM deposits d JOIN appointments a ON a.appointment_id=d.appointment_id WHERE deposit_id=?",
               (deposit_id,), one=True)
    if not dep or not dep["receipt_path"]:
        raise HTTPException(404, "No receipt")
    if not (can_verify(user) or dep["client_user_id"] == user["user_id"]):
        raise HTTPException(403, "Not allowed")
    return Response(storage.load_decrypted(dep["receipt_path"]), media_type=dep["receipt_type"] or "application/octet-stream",
                    headers={"Cache-Control": "no-store"})


@router.post("/deposits/{deposit_id}/approve")
async def approve(deposit_id: int, user=Depends(ANY)):
    if not can_verify(user):
        raise HTTPException(403, "Not allowed")
    dep = db.q("SELECT * FROM deposits WHERE deposit_id=?", (deposit_id,), one=True)
    if not dep or dep["status"] != "SUBMITTED":
        raise HTTPException(422, "This deposit is not waiting for verification.")
    a = db.q("SELECT * FROM appointments WHERE appointment_id=?", (dep["appointment_id"],), one=True)
    if a["status"] != "PENDING_DEPOSIT":
        raise HTTPException(422, f"The booking is {a['status'].replace('_', ' ').lower()}.")
    now = db.iso(db.now())
    with db.tx() as c:
        c.execute("UPDATE deposits SET status='VERIFIED', verified_by=?, verified_at=? WHERE deposit_id=?", (user["user_id"], now, deposit_id))
        c.execute("UPDATE appointments SET status='CONFIRMED', hold_expires_at=NULL, updated_at=? WHERE appointment_id=?", (now, a["appointment_id"]))
    notify(a["client_user_id"], f"Booking confirmed – {a['reference']}", f"Thank you! Your deposit was received and your appointment on {fmt_when(a['start_time'])} is confirmed.", a["appointment_id"])
    audit(user["user_id"], "DEPOSIT_APPROVED", a["reference"])
    return {"ok": True}


class RejectIn(BaseModel):
    reason: str

    @field_validator("reason")
    @classmethod
    def _r(cls, v):
        if len(v.strip()) < 3:
            raise ValueError("Please give a reason")
        return v.strip()[:200]


@router.post("/deposits/{deposit_id}/reject")
async def reject(deposit_id: int, request: Request, user=Depends(ANY)):
    if not can_verify(user):
        raise HTTPException(403, "Not allowed")
    d = await body(request, RejectIn)
    dep = db.q("SELECT * FROM deposits WHERE deposit_id=?", (deposit_id,), one=True)
    if not dep or dep["status"] != "SUBMITTED":
        raise HTTPException(422, "This deposit is not waiting for verification.")
    a = db.q("SELECT * FROM appointments WHERE appointment_id=?", (dep["appointment_id"],), one=True)
    now = db.iso(db.now())
    with db.tx() as c:
        c.execute("UPDATE deposits SET status='REJECTED', reject_reason=?, verified_by=?, verified_at=? WHERE deposit_id=?", (d.reason, user["user_id"], now, deposit_id))
        c.execute("UPDATE appointments SET status='CANCELLED', cancel_reason=?, hold_expires_at=NULL, updated_at=? WHERE appointment_id=?",
                  (f"Deposit rejected: {d.reason}", now, a["appointment_id"]))
    notify(a["client_user_id"], f"Booking cancelled – {a['reference']}", f"We could not verify your deposit ({d.reason}), so the slot on {fmt_when(a['start_time'])} was released. Please book again or message us.", a["appointment_id"])
    audit(user["user_id"], "DEPOSIT_REJECTED", f"{a['reference']}: {d.reason}")
    return {"ok": True}


# ================================================================== quotes (UC-13)
@router.get("/quotes")
async def list_quotes(user=Depends(OWNER)):
    rows = db.q("""SELECT a.* FROM appointments a WHERE a.is_custom=1 AND (a.status='PENDING_QUOTE' OR a.appointment_id IN
                   (SELECT appointment_id FROM quotes WHERE status='SENT')) ORDER BY a.created_at""")
    return [appt_detail(r) for r in rows]


class QuoteIn(BaseModel):
    price: float
    note: str = ""


@router.post("/appointments/{appointment_id}/quote")
async def send_quote(appointment_id: int, request: Request, user=Depends(OWNER)):
    a = load_appt(appointment_id, user)
    if a["status"] != "PENDING_QUOTE":
        raise HTTPException(422, "This booking is not waiting for a quote.")
    d = await body(request, QuoteIn)
    if d.price <= 0:
        raise HTTPException(422, "Price must be more than 0.")
    exp = db.iso(db.now() + timedelta(hours=config.QUOTE_HOURS))
    db.x("""INSERT INTO quotes(appointment_id,price,note,status,expires_at,created_at) VALUES(?,?,?,?,?,?)
            ON CONFLICT(appointment_id) DO UPDATE SET price=excluded.price, note=excluded.note, status='SENT', expires_at=excluded.expires_at""",
         (appointment_id, round(d.price, 2), d.note[:300], "SENT", exp, db.iso(db.now())))
    notify(a["client_user_id"], f"Your quote is ready – {a['reference']}",
           f"The price for your custom design on {fmt_when(a['start_time'])} is RM{d.price:.0f}. {d.note} Please accept or decline within 48 hours in My bookings.", appointment_id)
    audit(user["user_id"], "QUOTE_SENT", f"{a['reference']} RM{d.price:.2f}")
    return {"ok": True}


@router.post("/quotes/{quote_id}/{decision}")
async def decide_quote(quote_id: int, decision: str, user=Depends(CLIENT)):
    qt = db.q("SELECT * FROM quotes WHERE quote_id=?", (quote_id,), one=True)
    if not qt:
        raise HTTPException(404, "Quote not found")
    a = load_appt(qt["appointment_id"], user)
    if qt["status"] != "SENT" or a["status"] != "PENDING_QUOTE":
        raise HTTPException(422, "This quote is no longer open.")
    now = db.now()
    if decision == "accept":
        hold = min(now + timedelta(hours=config.HOLD_HOURS), db.parse_dt(a["start_time"]) - timedelta(hours=1))
        amount = float(db.get_setting("deposit_amount", config.DEFAULT_DEPOSIT))
        with db.tx() as c:
            c.execute("UPDATE quotes SET status='ACCEPTED' WHERE quote_id=?", (quote_id,))
            c.execute("UPDATE appointments SET status='PENDING_DEPOSIT', quoted_price=?, hold_expires_at=?, updated_at=? WHERE appointment_id=?",
                      (qt["price"], db.iso(hold), db.iso(now), a["appointment_id"]))
            c.execute("INSERT OR IGNORE INTO deposits(appointment_id,amount,status) VALUES(?,?,?)", (a["appointment_id"], amount, "AWAITING"))
        notify_owners(f"Quote accepted – {a['reference']}", f"{user['full_name']} accepted RM{qt['price']:.0f}. Waiting for deposit.", a["appointment_id"])
        audit(user["user_id"], "QUOTE_ACCEPTED", a["reference"])
    elif decision == "decline":
        with db.tx() as c:
            c.execute("UPDATE quotes SET status='DECLINED' WHERE quote_id=?", (quote_id,))
            c.execute("UPDATE appointments SET status='CANCELLED', cancel_reason='Quote declined', updated_at=? WHERE appointment_id=?", (db.iso(now), a["appointment_id"]))
        notify_owners(f"Quote declined – {a['reference']}", f"{user['full_name']} declined the quote.", a["appointment_id"])
        audit(user["user_id"], "QUOTE_DECLINED", a["reference"])
    else:
        raise HTTPException(404, "Unknown action")
    return {"ok": True}


# ================================================================== chat booking assistant (UC-03)
class ChatIn(BaseModel):
    message: str
    design_id: int | None = None


@router.post("/chat/booking")
async def chat_booking(request: Request, user=Depends(CLIENT)):
    d = await body(request, ChatIn)
    return await ai.booking_chat(user, d.message, d.design_id)


@router.get("/chat/history")
async def chat_history(user=Depends(CLIENT)):
    s = db.q("SELECT * FROM chat_sessions WHERE user_id=?", (user["user_id"],), one=True)
    return {"history": json.loads(s["history"]) if s else [], "state": json.loads(s["state"]) if s else {}}


@router.post("/chat/reset")
async def chat_reset(user=Depends(CLIENT)):
    db.x("DELETE FROM chat_sessions WHERE user_id=?", (user["user_id"],))
    return {"ok": True}
