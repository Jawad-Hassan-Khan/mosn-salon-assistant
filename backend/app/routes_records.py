"""Design catalogue (FR-CAT), client records & visit notes (FR-REC), schedule (FR-BKG-06), AI preference summaries (FR-AI-05)."""
import json
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from . import ai, config, db, llm, storage
from .common import audit, body, qp
from .routes_booking import appt_detail
from .security import ANY, OWNER, get_current_user, has_perm

router = APIRouter(prefix="/api")


# ================================================================== design catalogue
def design_out(d):
    out = {k: v for k, v in d.items() if k != "embedding"}
    out["indexed"] = bool(d.get("embedding"))
    out["bookings"] = (db.q("SELECT COUNT(*) n FROM appointments WHERE design_id=? AND status<>'CANCELLED'", (d["design_id"],), one=True) or {}).get("n", 0)
    return out


@router.get("/designs")
async def list_designs(request: Request, user=Depends(ANY)):
    sql, params = "SELECT * FROM designs WHERE 1=1", []
    if user["role"] != "OWNER" or qp(request, "active") == "1":
        sql += " AND active=1"                                      # FR-CAT-03: clients never see hidden designs
    if qp(request, "q"):
        for word in qp(request, "q").lower().split()[:5]:
            sql += " AND (lower(title) LIKE ? OR lower(tags) LIKE ? OR lower(description) LIKE ?)"
            params += [f"%{word}%"] * 3
    if qp(request, "tag"):
        sql += " AND lower(tags) LIKE ?"; params.append(f"%{qp(request, 'tag').lower()}%")
    if qp(request, "length"):
        sql += " AND length=?"; params.append(qp(request, "length"))
    if qp(request, "min_price"):
        sql += " AND price_from>=?"; params.append(qp(request, "min_price", cast=float))
    if qp(request, "max_price"):
        sql += " AND price_from<=?"; params.append(qp(request, "max_price", cast=float))
    rows = [design_out(d) for d in db.q(sql, params)]
    sort = qp(request, "sort", "popular")
    rows.sort(key=lambda d: (-d["bookings"], d["title"]) if sort == "popular" else (d["price_from"], d["title"]))
    return rows


class RecommendIn(BaseModel):
    description: str
    length: str | None = None
    max_price: float | None = None


@router.post("/designs/recommend")
async def recommend(request: Request, user=Depends(ANY)):
    if user["role"] == "ADMIN":
        raise HTTPException(403, "Not available")
    d = await body(request, RecommendIn)
    return await ai.recommend(d.description, {"length": d.length, "max_price": d.max_price}, user.get("preferred_language") or "en")


@router.get("/designs/{design_id}/image")
async def design_image(design_id: int):
    d = db.q("SELECT image_path FROM designs WHERE design_id=?", (design_id,), one=True)
    if not d or not d["image_path"]:
        raise HTTPException(404, "No image")
    path = (config.DESIGNS_DIR / d["image_path"]).resolve()
    if config.DESIGNS_DIR.resolve() not in path.parents or not path.exists():
        raise HTTPException(404, "No image")
    return FileResponse(path, headers={"Cache-Control": "max-age=3600"})


async def _save_design(request: Request, design_id: int | None, user):
    form = await request.form()
    title = (form.get("title") or "").strip()
    if not title:
        raise HTTPException(422, "Please enter a title.")
    try:
        price = float(form.get("price_from") or 0)
    except ValueError:
        raise HTTPException(422, "Price must be a number.")
    vals = {"title": title[:80], "description": (form.get("description") or "")[:500],
            "tags": ",".join(t.strip().lower() for t in (form.get("tags") or "").split(",") if t.strip())[:200],
            "length": form.get("length") if form.get("length") in ("short", "medium", "long") else "short",
            "price_from": round(price, 2), "active": 1 if str(form.get("active", "1")) in ("1", "true", "on") else 0}
    f = form.get("image")
    image_path = None
    if f is not None and hasattr(f, "read"):
        data = await f.read()
        if data:
            if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
                raise HTTPException(413, "Image too large (max 5 MB).")
            mime = storage.sniff(data)
            if mime not in ("image/jpeg", "image/png", "image/webp"):
                raise HTTPException(415, "Please upload a JPG, PNG or WebP photo.")
            image_path = f"d{secrets.token_hex(6)}{storage.ALLOWED[mime]}"
            (config.DESIGNS_DIR / image_path).write_bytes(data)
    if design_id:
        sets = ", ".join(f"{k}=?" for k in vals) + (", image_path=?" if image_path else "") + ", embedding=NULL"
        db.x(f"UPDATE designs SET {sets} WHERE design_id=?", (*vals.values(), *([image_path] if image_path else []), design_id))
    else:
        design_id = db.x("INSERT INTO designs(title,description,tags,length,price_from,active,image_path,created_at) VALUES(?,?,?,?,?,?,?,?)",
                         (*vals.values(), image_path, db.iso(db.now())))
    d = db.q("SELECT * FROM designs WHERE design_id=?", (design_id,), one=True)
    vec, mid = await llm.embed(ai.design_text(d))                    # FR-CAT-02: index for AI search on save
    db.x("UPDATE designs SET embedding=? WHERE design_id=?", (json.dumps({"model": mid, "v": vec}), design_id))
    audit(user["user_id"], "DESIGN_SAVED", f"{design_id} {title}")
    return design_out(db.q("SELECT * FROM designs WHERE design_id=?", (design_id,), one=True))


@router.post("/designs")
async def create_design(request: Request, user=Depends(OWNER)):
    return await _save_design(request, None, user)


@router.post("/designs/{design_id}")
async def update_design(design_id: int, request: Request, user=Depends(OWNER)):
    if not db.q("SELECT 1 FROM designs WHERE design_id=?", (design_id,), one=True):
        raise HTTPException(404, "Design not found")
    return await _save_design(request, design_id, user)


@router.delete("/designs/{design_id}")
async def delete_design(design_id: int, user=Depends(OWNER)):
    used = db.q("SELECT COUNT(*) n FROM appointments WHERE design_id=?", (design_id,), one=True)["n"]
    if used:
        db.x("UPDATE designs SET active=0 WHERE design_id=?", (design_id,))
        audit(user["user_id"], "DESIGN_HIDDEN", str(design_id))
        return {"ok": True, "hidden_instead": True, "message": "This design has bookings, so it was hidden instead of deleted."}
    db.x("DELETE FROM designs WHERE design_id=?", (design_id,))
    audit(user["user_id"], "DESIGN_DELETED", str(design_id))
    return {"ok": True}


# ================================================================== schedule (UC-10)
@router.get("/schedule")
async def schedule(request: Request, user=Depends(ANY)):
    if not (user["role"] == "OWNER" or has_perm(user, "view_schedule")):
        raise HTTPException(403, "Not allowed")
    day = qp(request, "date", db.now().date().isoformat())
    sql = """SELECT * FROM appointments WHERE substr(start_time,1,10)=? AND status IN ('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED','COMPLETED','NO_SHOW')"""
    params = [day]
    if user["role"] == "STAFF":                                    # staff see only their own appointments
        sql += " AND staff_user_id=?"; params.append(user["user_id"])
    elif qp(request, "staff"):
        sql += " AND staff_user_id=?"; params.append(qp(request, "staff", cast=int))
    rows = [appt_detail(a) for a in db.q(sql + " ORDER BY start_time", params)]
    for r in rows:
        if r["client"] and r["client"].get("client_id"):
            s = db.q("SELECT summary_text, generated_at FROM preference_summaries WHERE client_id=?", (r["client"]["client_id"],), one=True)
            r["summary"] = s
        if user["role"] == "STAFF" and r.get("deposit"):
            r["deposit"] = {"status": r["deposit"]["status"]}      # staff do not see receipts
    now = db.iso(db.now())
    nxt = next((r for r in rows if r["start_time"] >= now and r["status"] == "CONFIRMED"), None)
    booked = sum((db.parse_dt(r["end_time"]) - db.parse_dt(r["start_time"])).total_seconds() / 3600 for r in rows if r["status"] != "NO_SHOW")
    return {"date": day, "appointments": rows, "next": nxt, "booked_hours": round(booked, 1),
            "clients": len({r["client_user_id"] for r in rows})}


@router.get("/schedule/month")
async def schedule_month(request: Request, user=Depends(ANY)):
    """Mini calendar: per day of the month, how many appointments and how full the day is (staff: own diary only)."""
    if not (user["role"] == "OWNER" or has_perm(user, "view_schedule")):
        raise HTTPException(403, "Not allowed")
    import calendar
    from datetime import date
    month = qp(request, "month", db.now().date().strftime("%Y-%m"))
    try:
        y, m = (int(x) for x in month.split("-"))
        first = date(y, m, 1)
    except (ValueError, TypeError):
        raise HTTPException(422, "month must look like 2026-12")
    last = date(y, m, calendar.monthrange(y, m)[1])
    sql = """SELECT start_time, end_time, staff_user_id FROM appointments WHERE substr(start_time,1,10) BETWEEN ? AND ?
             AND status IN ('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED','COMPLETED')"""
    params = [first.isoformat(), last.isoformat()]
    if user["role"] == "STAFF":
        sql += " AND staff_user_id=?"; params.append(user["user_id"])
    techs = 1 if user["role"] == "STAFF" else max(1, db.q("SELECT COUNT(*) n FROM users WHERE is_technician=1 AND status='ACTIVE'", one=True)["n"])
    hours = {h["weekday"]: h for h in db.q("SELECT * FROM business_hours")}
    blocked = {b["date"]: b["reason"] for b in db.q("SELECT * FROM blocked_dates WHERE date BETWEEN ? AND ?", params[:2])}
    per = {}
    for a in db.q(sql, params):
        d = a["start_time"][:10]
        e = per.setdefault(d, {"count": 0, "hours": 0.0})
        e["count"] += 1
        e["hours"] += (db.parse_dt(a["end_time"]) - db.parse_dt(a["start_time"])).total_seconds() / 3600
    days = []
    for n in range(1, last.day + 1):
        d = date(y, m, n)
        h = hours.get(d.weekday())
        closed = bool(not h or h["closed"]) or d.isoformat() in blocked
        open_h = 0 if closed else (int(h["close_time"][:2]) * 60 + int(h["close_time"][3:5]) - int(h["open_time"][:2]) * 60 - int(h["open_time"][3:5])) / 60
        e = per.get(d.isoformat(), {"count": 0, "hours": 0.0})
        fill = e["hours"] / (open_h * techs) if open_h else 0
        level = "closed" if closed else "full" if fill >= 0.75 else "booked" if e["count"] else "free"
        days.append({"date": d.isoformat(), "count": e["count"], "hours": round(e["hours"], 1), "fill": round(fill, 2),
                     "level": level, "note": blocked.get(d.isoformat(), "")})
    return {"month": first.strftime("%Y-%m"), "first_weekday": first.weekday(), "days": days}


# ================================================================== clients (FR-REC)
def require_clients(user=Depends(get_current_user)):
    if user["role"] == "OWNER" or has_perm(user, "view_clients"):
        return user
    raise HTTPException(403, "Not allowed")


@router.get("/clients")
async def list_clients(request: Request, user=Depends(require_clients)):
    sql = """SELECT u.user_id, u.full_name, u.phone, u.email, u.preferred_language, u.status, u.created_at, c.client_id, c.allergy_notes,
             (SELECT COUNT(*) FROM appointments a WHERE a.client_user_id=u.user_id AND a.status='COMPLETED') AS visits,
             (SELECT MAX(start_time) FROM appointments a WHERE a.client_user_id=u.user_id AND a.status='COMPLETED') AS last_visit
             FROM users u JOIN client_profiles c ON c.user_id=u.user_id WHERE u.role='CLIENT'"""
    params = []
    if qp(request, "q"):
        sql += " AND (lower(u.full_name) LIKE ? OR u.phone LIKE ? OR lower(u.email) LIKE ?)"
        t = f"%{qp(request, 'q').lower()}%"; params += [t, t, t]
    rows = db.q(sql + " ORDER BY u.full_name", params)
    if user["role"] != "OWNER":
        for r in rows:
            r.pop("email", None)
    return rows


def client_bundle(client_id: int, user) -> dict:
    prof = db.q("""SELECT u.user_id, u.full_name, u.phone, u.email, u.preferred_language, u.status, u.created_at, c.*
                   FROM client_profiles c JOIN users u ON u.user_id=c.user_id WHERE c.client_id=?""", (client_id,), one=True)
    if not prof:
        raise HTTPException(404, "Client not found")
    history = [appt_detail(a) for a in db.q("SELECT * FROM appointments WHERE client_user_id=? ORDER BY start_time DESC LIMIT 50", (prof["user_id"],))]
    notes = db.q("""SELECT v.note_id, v.appointment_id, v.service_performed, v.nail_shape, v.colours_used, v.final_price, v.notes,
                    v.photo_path IS NOT NULL AS has_photo, v.created_at, a.start_time, s.full_name AS staff_name
                    FROM visit_notes v JOIN appointments a ON a.appointment_id=v.appointment_id JOIN users s ON s.user_id=v.staff_user_id
                    WHERE a.client_user_id=? ORDER BY a.start_time DESC""", (prof["user_id"],))
    summary = db.q("SELECT * FROM preference_summaries WHERE client_id=?", (client_id,), one=True)
    if user["role"] != "OWNER":
        prof.pop("email", None)
        for h in history:
            if h.get("deposit"):
                h["deposit"] = {"status": h["deposit"]["status"]}
    return {"profile": prof, "history": history, "notes": notes, "summary": summary,
            "visits": sum(1 for h in history if h["status"] == "COMPLETED")}


@router.get("/clients/{client_id}")
async def get_client(client_id: int, user=Depends(require_clients)):
    return client_bundle(client_id, user)


@router.post("/clients/{client_id}/summary")
async def refresh_summary(client_id: int, user=Depends(require_clients)):
    if not db.q("SELECT 1 FROM client_profiles WHERE client_id=?", (client_id,), one=True):
        raise HTTPException(404, "Client not found")
    return await ai.summarise_client(client_id)


class AllergyIn(BaseModel):
    allergy_notes: str


@router.patch("/clients/{client_id}")
async def update_client(client_id: int, request: Request, user=Depends(require_clients)):
    d = await body(request, AllergyIn)
    db.x("UPDATE client_profiles SET allergy_notes=? WHERE client_id=?", (d.allergy_notes.strip()[:300], client_id))
    audit(user["user_id"], "CLIENT_UPDATED", f"client {client_id} allergy notes")
    return {"ok": True}


@router.get("/clients/{client_id}/export")
async def export_client(client_id: int, user=Depends(OWNER)):
    """FR-REC-04: PDPA access request – a copy of the client's personal data."""
    b = client_bundle(client_id, user)
    msgs = db.q("SELECT subject, body, created_at FROM messages WHERE recipient_id=? OR sender_id=? ORDER BY created_at",
                (b["profile"]["user_id"], b["profile"]["user_id"]))
    out = {"exported_at": db.iso(db.now()), "profile": b["profile"], "appointments": b["history"], "visit_notes": b["notes"],
           "preference_summary": b["summary"], "messages": msgs}
    audit(user["user_id"], "CLIENT_DATA_EXPORTED", f"client {client_id}")
    return Response(json.dumps(out, indent=2, default=str), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="client-{client_id}-data.json"'})


@router.post("/clients/{client_id}/anonymise")
async def anonymise(client_id: int, user=Depends(OWNER)):
    """FR-REC-04: correction/deletion request. Keeps financial history but removes personal data."""
    prof = db.q("SELECT * FROM client_profiles WHERE client_id=?", (client_id,), one=True)
    if not prof:
        raise HTTPException(404, "Client not found")
    uid = prof["user_id"]
    for v in db.q("SELECT v.photo_path FROM visit_notes v JOIN appointments a ON a.appointment_id=v.appointment_id WHERE a.client_user_id=?", (uid,)):
        storage.delete(v["photo_path"])
    for d in db.q("SELECT d.receipt_path FROM deposits d JOIN appointments a ON a.appointment_id=d.appointment_id WHERE a.client_user_id=?", (uid,)):
        storage.delete(d["receipt_path"])
    with db.tx() as c:
        c.execute("UPDATE users SET full_name=?, email=NULL, phone=NULL, password_hash=NULL, status='DISABLED' WHERE user_id=?", (f"Deleted client #{client_id}", uid))
        c.execute("UPDATE client_profiles SET allergy_notes='', marketing_consent=0 WHERE client_id=?", (client_id,))
        c.execute("DELETE FROM preference_summaries WHERE client_id=?", (client_id,))
        c.execute("UPDATE visit_notes SET notes='', photo_path=NULL, embedding=NULL WHERE appointment_id IN (SELECT appointment_id FROM appointments WHERE client_user_id=?)", (uid,))
        c.execute("UPDATE deposits SET receipt_path=NULL WHERE appointment_id IN (SELECT appointment_id FROM appointments WHERE client_user_id=?)", (uid,))
        c.execute("UPDATE appointments SET client_request='' WHERE client_user_id=?", (uid,))
        c.execute("DELETE FROM messages WHERE recipient_id=? OR sender_id=?", (uid, uid))
        c.execute("DELETE FROM chat_sessions WHERE user_id=?", (uid,))
    audit(user["user_id"], "CLIENT_ANONYMISED", f"client {client_id}")
    return {"ok": True}


# ================================================================== visit notes (UC-12)
@router.post("/appointments/{appointment_id}/visit-note")
async def add_visit_note(appointment_id: int, request: Request, user=Depends(ANY)):
    if not (user["role"] == "OWNER" or has_perm(user, "add_notes")):
        raise HTTPException(403, "Not allowed")
    a = db.q("SELECT * FROM appointments WHERE appointment_id=?", (appointment_id,), one=True)
    if not a:
        raise HTTPException(404, "Appointment not found")
    if a["status"] not in ("CONFIRMED", "COMPLETED"):
        raise HTTPException(422, "Visit notes can only be added to confirmed appointments.")
    if db.parse_dt(a["start_time"]).date() > db.now().date():
        raise HTTPException(422, "You can add the note on the day of the appointment.")
    if db.q("SELECT 1 FROM visit_notes WHERE appointment_id=?", (appointment_id,), one=True):
        raise HTTPException(409, "A visit note already exists for this appointment.")  # FR-REC-02: once per appointment
    form = await request.form()
    service = (form.get("service_performed") or "").strip()
    if not service:
        raise HTTPException(422, "Please enter the service performed.")
    try:
        price = float(form.get("final_price")) if form.get("final_price") else None
    except ValueError:
        raise HTTPException(422, "Final price must be a number.")
    photo = None
    f = form.get("photo")
    if f is not None and hasattr(f, "read"):
        data = await f.read()
        if data:
            if len(data) > config.MAX_UPLOAD_MB * 1024 * 1024:
                raise HTTPException(413, "Photo too large (max 5 MB).")
            if storage.sniff(data) not in ("image/jpeg", "image/png", "image/webp"):
                raise HTTPException(415, "Please upload a JPG, PNG or WebP photo.")
            photo = storage.save_encrypted(data, "photos")
    text = f"{service}. {form.get('nail_shape', '')}. {form.get('colours_used', '')}. {form.get('notes', '')}"
    vec, mid = await llm.embed(text)
    now = db.iso(db.now())
    with db.tx() as c:
        c.execute("""INSERT INTO visit_notes(appointment_id,staff_user_id,service_performed,nail_shape,colours_used,final_price,notes,photo_path,embedding,created_at)
                     VALUES(?,?,?,?,?,?,?,?,?,?)""",
                  (appointment_id, user["user_id"], service[:120], (form.get("nail_shape") or "")[:40], (form.get("colours_used") or "")[:200],
                   price, (form.get("notes") or "")[:1000], photo, json.dumps({"model": mid, "v": vec}), now))
        c.execute("UPDATE appointments SET status='COMPLETED', updated_at=? WHERE appointment_id=?", (now, appointment_id))
    audit(user["user_id"], "VISIT_NOTE_ADDED", a["reference"])
    prof = db.q("SELECT client_id FROM client_profiles WHERE user_id=?", (a["client_user_id"],), one=True)
    summary = await ai.summarise_client(prof["client_id"]) if prof else None     # UC-12 step 4: refresh the AI summary
    return {"ok": True, "summary": summary}


@router.get("/visit-notes/{note_id}/photo")
async def note_photo(note_id: int, user=Depends(get_current_user)):
    if not (user["role"] == "OWNER" or has_perm(user, "view_clients")):
        raise HTTPException(403, "Not allowed")
    n = db.q("SELECT photo_path FROM visit_notes WHERE note_id=?", (note_id,), one=True)
    if not n or not n["photo_path"]:
        raise HTTPException(404, "No photo")
    data = storage.load_decrypted(n["photo_path"])
    return Response(data, media_type=storage.sniff(data) or "image/jpeg", headers={"Cache-Control": "no-store"})

