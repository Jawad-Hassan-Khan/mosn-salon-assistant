"""Owner dashboard, AI assistant (UC-15), global search (FR-SRC), reports (SRS 7.2) and audit log (UC-23)."""
import csv
import io
import json
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from . import ai, db, llm, whitelist
from .common import audit, body, qp
from .routes_booking import appt_detail
from .security import ANY, OWNER, OWNER_OR_ADMIN, get_current_user, has_perm

router = APIRouter(prefix="/api")


# ================================================================== dashboard
@router.get("/dashboard")
async def dashboard(request: Request, user=Depends(OWNER)):
    today = db.now().date()
    todays = [appt_detail(a) for a in db.q("""SELECT * FROM appointments WHERE substr(start_time,1,10)=?
                AND status IN ('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED','COMPLETED','NO_SHOW') ORDER BY start_time""", (today.isoformat(),))]
    deposits = db.q("""SELECT d.deposit_id, d.amount, a.reference, a.start_time, a.hold_expires_at, u.full_name FROM deposits d
                       JOIN appointments a ON a.appointment_id=d.appointment_id JOIN users u ON u.user_id=a.client_user_id
                       WHERE d.status='SUBMITTED' AND a.status='PENDING_DEPOSIT' ORDER BY a.hold_expires_at""")
    quotes = db.q("""SELECT a.appointment_id, a.reference, a.client_request, a.start_time, u.full_name FROM appointments a
                     JOIN users u ON u.user_id=a.client_user_id WHERE a.status='PENDING_QUOTE'
                     AND NOT EXISTS (SELECT 1 FROM quotes q WHERE q.appointment_id=a.appointment_id AND q.status='SENT') ORDER BY a.created_at""")
    drafts = db.q("SELECT COUNT(*) n FROM messages WHERE status='DRAFT'", one=True)["n"]
    unread = db.q("SELECT COUNT(*) n FROM messages WHERE recipient_id=? AND kind='MESSAGE' AND read_at IS NULL", (user["user_id"],), one=True)["n"]
    # Revenue this month = bookings this month that are paid for (deposit verified → CONFIRMED) or done (COMPLETED).
    # It goes up the moment the owner approves a deposit, and uses the final price once a visit note is saved.
    m_start = today.replace(day=1)
    m_end = (m_start + timedelta(days=32)).replace(day=1)
    rng = (m_start.isoformat(), m_end.isoformat())
    revenue = db.q("SELECT COALESCE(SUM(amount),0) r FROM appt_revenue WHERE status IN ('CONFIRMED','COMPLETED') AND start_time>=? AND start_time<?", rng, one=True)["r"]
    deposits_in = db.q("SELECT COALESCE(SUM(amount),0) r FROM deposits WHERE status='VERIFIED' AND verified_at>=? AND verified_at<?", rng, one=True)["r"]
    backup_ok = db.get_setting("last_backup_ok")
    st = llm.status()
    return {"today": today.isoformat(), "appointments": todays, "deposits": deposits, "quotes": quotes,
            "kpis": {"today": len([a for a in todays if a["status"] != "NO_SHOW"]), "deposits": len(deposits), "quotes": len(quotes),
                     "revenue_month": round(revenue, 2), "deposits_month": round(deposits_in, 2), "month": today.strftime("%B")},
            "drafts": drafts, "unread": unread, "ai": {"ready": st["chat_ready"], "reachable": st["reachable"], "model": llm.settings()["chat_model"]},
            "last_backup": db.get_setting("last_backup"), "backup_ok": backup_ok}


# ================================================================== owner AI assistant
class AskIn(BaseModel):
    question: str


@router.post("/assistant/ask")
async def ask(request: Request, user=Depends(OWNER)):
    d = await body(request, AskIn)
    return await ai.assistant(user, d.question)


@router.get("/assistant/queries")
async def queries(user=Depends(OWNER_OR_ADMIN)):
    return [{"query_id": k, "description": v[0], "params": v[1]} for k, v in whitelist.QUERIES.items()]


@router.post("/assistant/export")
async def export_answer(request: Request, user=Depends(OWNER)):
    """Re-runs the approved query (never trusts rows from the browser) and returns CSV."""
    d = await request.json()
    qid = d.get("query_id")
    if not whitelist.is_allowed(qid or "", user["role"]):
        raise HTTPException(422, "Unknown query")
    params = whitelist.validate_params(qid, d.get("params") or {})
    cols, rows = whitelist.execute(qid, params)
    audit(user["user_id"], "AI_ASSISTANT_EXPORT", f"rows={len(rows)}", query_id=qid)
    return csv_response(cols, rows, f"{qid.lower()}.csv")


def csv_response(cols, rows, name):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    w.writerows(rows)
    return Response("﻿" + buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ================================================================== global search (FR-SRC-03..06)
@router.get("/search")
async def search(request: Request, user=Depends(ANY)):
    if user["role"] not in ("OWNER", "STAFF"):
        raise HTTPException(403, "Search is for staff and the owner.")
    q = (qp(request, "q") or "").strip()
    if len(q) < 2:
        return {"q": q, "designs": [], "bookings": [], "clients": [], "notes": []}
    like = f"%{q.lower()}%"
    smart = qp(request, "smart", "1") == "1"
    frm, to, status, tech = qp(request, "from"), qp(request, "to"), qp(request, "status"), qp(request, "tech", None, int)
    out = {"q": q, "smart": smart}

    designs = {d["design_id"]: {**{k: d[k] for k in ("design_id", "title", "price_from", "tags", "image_path", "active")},
                                "reason": f"Title or tag contains “{q}”"}
               for d in db.q("SELECT * FROM designs WHERE lower(title) LIKE ? OR lower(tags) LIKE ? OR lower(description) LIKE ?", (like, like, like))}
    note_hits = {}
    for n in db.q("""SELECT v.note_id, v.appointment_id, v.service_performed, v.colours_used, v.notes, a.start_time,
                     u.full_name AS client, c.client_id FROM visit_notes v JOIN appointments a ON a.appointment_id=v.appointment_id
                     JOIN users u ON u.user_id=a.client_user_id JOIN client_profiles c ON c.user_id=u.user_id
                     WHERE lower(v.notes) LIKE ? OR lower(v.colours_used) LIKE ? OR lower(v.service_performed) LIKE ? OR lower(v.nail_shape) LIKE ?""",
                  (like, like, like, like)):
        n["reason"] = f"Note text contains “{q}”"
        note_hits[n["note_id"]] = n
    if smart:                                                   # AI similarity search (embeddings)
        qvec, mid = await llm.embed(q)
        threshold = 0.2 if mid == llm.FALLBACK_EMBED_ID else 0.45
        for d in db.q("SELECT * FROM designs"):
            if d["design_id"] in designs:
                continue
            vec = await ai.ensure_design_embedding(d, mid)
            if llm.cosine(qvec, vec) >= threshold:
                designs[d["design_id"]] = {**{k: d[k] for k in ("design_id", "title", "price_from", "tags", "image_path", "active")},
                                           "reason": "Similar meaning (AI smart search)"}
        for n in db.q("""SELECT v.note_id, v.appointment_id, v.service_performed, v.colours_used, v.notes, v.embedding, a.start_time,
                         u.full_name AS client, c.client_id FROM visit_notes v JOIN appointments a ON a.appointment_id=v.appointment_id
                         JOIN users u ON u.user_id=a.client_user_id JOIN client_profiles c ON c.user_id=u.user_id WHERE v.embedding IS NOT NULL"""):
            if n["note_id"] in note_hits:
                continue
            emb = json.loads(n.pop("embedding"))
            if emb.get("model") == mid and llm.cosine(qvec, emb["v"]) >= threshold:
                note_hits[n["note_id"]] = {**n, "reason": "Similar meaning (AI smart search)"}
    if user["role"] != "OWNER":
        designs = {k: v for k, v in designs.items() if v["active"]}
    out["designs"] = list(designs.values())[:24]
    if not (user["role"] == "OWNER" or has_perm(user, "view_clients")):
        note_hits = {}
    out["notes"] = [dict({k: v for k, v in n.items() if k != "embedding"}) for n in list(note_hits.values())[:30]]

    sql = """SELECT DISTINCT a.* FROM appointments a JOIN users u ON u.user_id=a.client_user_id
             LEFT JOIN appointment_services x ON x.appointment_id=a.appointment_id LEFT JOIN services s ON s.service_id=x.service_id
             LEFT JOIN designs d ON d.design_id=a.design_id
             WHERE (lower(a.reference) LIKE ? OR lower(u.full_name) LIKE ? OR lower(s.name) LIKE ? OR lower(COALESCE(d.title,'')) LIKE ?
                    OR lower(COALESCE(a.client_request,'')) LIKE ? OR a.appointment_id IN (SELECT appointment_id FROM visit_notes WHERE note_id IN (%s)))""" % (
        ",".join(str(int(k)) for k in note_hits) or "0")
    params = [like] * 5
    if frm:
        sql += " AND a.start_time>=?"; params.append(frm)
    if to:
        sql += " AND a.start_time<=?"; params.append(to + "T23:59:59")
    if status:
        sql += " AND a.status=?"; params.append(status)
    if tech:
        sql += " AND a.staff_user_id=?"; params.append(tech)
    if user["role"] == "STAFF":
        sql += " AND a.staff_user_id=?"; params.append(user["user_id"])
    rows = [appt_detail(a) for a in db.q(sql + " ORDER BY a.start_time DESC LIMIT 50", params)]
    for r in rows:
        r["reason"] = ("Reference" if q.lower() in r["reference"].lower() else "Client name" if q.lower() in (r["client"] or {}).get("full_name", "").lower()
                       else "Service or design" if any(q.lower() in s["name"].lower() for s in r["services"]) or (r["design"] and q.lower() in r["design"]["title"].lower())
                       else "Visit notes")
        if user["role"] != "OWNER" and r.get("deposit"):           # FR-SRC-05: staff do not see receipts/deposit details
            r["deposit"] = {"status": r["deposit"]["status"]}
    out["bookings"] = rows
    if user["role"] == "OWNER" or has_perm(user, "view_clients"):
        out["clients"] = db.q("""SELECT u.user_id, u.full_name, u.phone, c.client_id,
                                 (SELECT COUNT(*) FROM appointments a WHERE a.client_user_id=u.user_id AND a.status='COMPLETED') AS visits
                                 FROM users u JOIN client_profiles c ON c.user_id=u.user_id
                                 WHERE u.role='CLIENT' AND (lower(u.full_name) LIKE ? OR u.phone LIKE ? OR lower(COALESCE(u.email,'')) LIKE ?) LIMIT 20""",
                              (like, like, like))
        for c in out["clients"]:
            c["reason"] = "Name, phone or email"
    else:
        out["clients"] = []
    return out


# ================================================================== reports (SRS Table 7.2)
REPORTS = {"daily": "Daily appointments", "revenue": "Monthly revenue", "deposits": "Deposits", "popularity": "Service and design popularity",
           "retention": "Client retention", "noshows": "No-shows and cancellations", "ai": "AI usage", "audit": "Audit log extract"}


def _range(request):
    today = db.now().date()
    frm = qp(request, "from") or today.replace(day=1).isoformat()
    to = qp(request, "to") or today.isoformat()
    return frm, to, (date.fromisoformat(to) + timedelta(days=1)).isoformat()


def build_report(name: str, frm: str, to: str, to_excl: str) -> dict:
    if name == "daily":
        rows = db.q("""SELECT substr(a.start_time,12,5) time, u.full_name client,
                       (SELECT group_concat(s.name,', ') FROM appointment_services x JOIN services s ON s.service_id=x.service_id WHERE x.appointment_id=a.appointment_id) service,
                       t.full_name technician, a.status, CASE WHEN trim(COALESCE(c.allergy_notes,''))<>'' THEN 'YES: '||c.allergy_notes ELSE '' END allergy
                       FROM appointments a JOIN users u ON u.user_id=a.client_user_id LEFT JOIN client_profiles c ON c.user_id=u.user_id
                       LEFT JOIN users t ON t.user_id=a.staff_user_id WHERE substr(a.start_time,1,10)=? AND a.status<>'CANCELLED' ORDER BY a.start_time""", (frm,))
        return {"title": f"Daily appointments – {frm}", "kpis": [{"label": "Appointments", "value": len(rows)},
                                                                 {"label": "With allergies", "value": sum(1 for r in rows if r["allergy"])}],
                "columns": ["time", "client", "service", "technician", "status", "allergy"], "rows": [list(r.values()) for r in rows]}
    if name == "revenue":
        rev = db.q("SELECT start_time, amount, status FROM appt_revenue WHERE start_time>=? AND start_time<?", (frm, to_excl))
        done = [r for r in rev if r["status"] == "COMPLETED"]
        total = sum(r["amount"] for r in done)
        span = date.fromisoformat(to_excl) - date.fromisoformat(frm)
        prev_from = (date.fromisoformat(frm) - span).isoformat()
        prev = db.q("SELECT COALESCE(SUM(amount),0) r FROM appt_revenue WHERE status='COMPLETED' AND start_time>=? AND start_time<?", (prev_from, frm), one=True)["r"]
        weeks = {}
        for r in done:
            d = db.parse_dt(r["start_time"]).date()
            wk = (d - timedelta(days=d.weekday())).isoformat()
            weeks[wk] = weeks.get(wk, 0) + r["amount"]
        by_service = db.q("""SELECT s.name service, COUNT(*) count, ROUND(SUM(x.price_charged),2) revenue FROM appointment_services x
                             JOIN appointments a ON a.appointment_id=x.appointment_id JOIN services s ON s.service_id=x.service_id
                             WHERE a.status='COMPLETED' AND a.start_time>=? AND a.start_time<? GROUP BY s.name ORDER BY revenue DESC""", (frm, to_excl))
        noshow = sum(1 for r in rev if r["status"] == "NO_SHOW")
        change = f"{(total - prev) / prev * 100:+.0f}% vs previous period" if prev else "no earlier data"
        return {"title": f"Revenue {frm} to {to}",
                "kpis": [{"label": "Revenue", "value": f"RM {total:,.2f}", "note": change}, {"label": "Completed appointments", "value": len(done)},
                         {"label": "Average ticket", "value": f"RM {total / len(done):,.2f}" if done else "–"},
                         {"label": "No-show rate", "value": f"{noshow / max(1, len(done) + noshow) * 100:.0f}%"}],
                "chart": {"label": "Revenue by week (RM)", "labels": [f"Wk of {k[5:]}" for k in sorted(weeks)], "values": [round(weeks[k], 2) for k in sorted(weeks)]},
                "columns": ["service", "count", "revenue"], "rows": [list(r.values()) for r in by_service]}
    if name == "deposits":
        rows = db.q("""SELECT a.reference, u.full_name client, substr(a.start_time,1,16) appointment, d.amount, d.status, COALESCE(d.reject_reason,'') reason
                       FROM deposits d JOIN appointments a ON a.appointment_id=d.appointment_id JOIN users u ON u.user_id=a.client_user_id
                       WHERE a.start_time>=? AND a.start_time<? ORDER BY a.start_time""", (frm, to_excl))
        expired = db.q("SELECT COUNT(*) n FROM appointments WHERE cancel_reason LIKE 'Deposit not received%' AND start_time>=? AND start_time<?", (frm, to_excl), one=True)["n"]
        by = {s: sum(1 for r in rows if r["status"] == s) for s in ("SUBMITTED", "VERIFIED", "REJECTED", "AWAITING")}
        return {"title": f"Deposits {frm} to {to}",
                "kpis": [{"label": "Verified", "value": by["VERIFIED"]}, {"label": "Waiting", "value": by["SUBMITTED"] + by["AWAITING"]},
                         {"label": "Rejected", "value": by["REJECTED"]}, {"label": "Expired holds", "value": expired},
                         {"label": "Verified amount", "value": f"RM {sum(r['amount'] for r in rows if r['status'] == 'VERIFIED'):,.2f}"}],
                "columns": ["reference", "client", "appointment", "amount", "status", "reason"], "rows": [list(r.values()) for r in rows]}
    if name == "popularity":
        svc = db.q("""SELECT s.name, COUNT(*) n FROM appointment_services x JOIN appointments a ON a.appointment_id=x.appointment_id
                      JOIN services s ON s.service_id=x.service_id WHERE a.status<>'CANCELLED' AND a.start_time>=? AND a.start_time<? GROUP BY s.name ORDER BY n DESC""", (frm, to_excl))
        des = db.q("""SELECT d.title, COUNT(*) n FROM appointments a JOIN designs d ON d.design_id=a.design_id
                      WHERE a.status<>'CANCELLED' AND a.start_time>=? AND a.start_time<? GROUP BY d.title ORDER BY n DESC""", (frm, to_excl))
        rows = [["Service", r["name"], r["n"]] for r in svc] + [["Design", r["title"], r["n"]] for r in des]
        return {"title": f"Service and design popularity {frm} to {to}",
                "kpis": [{"label": "Top service", "value": svc[0]["name"] if svc else "–"}, {"label": "Top design", "value": des[0]["title"] if des else "–"}],
                "chart": {"label": "Bookings per service", "labels": [r["name"] for r in svc], "values": [r["n"] for r in svc]},
                "columns": ["type", "name", "bookings"], "rows": rows}
    if name == "retention":
        visits = db.q("""SELECT a.client_user_id, MIN(a.start_time) first FROM appointments a WHERE a.status='COMPLETED' GROUP BY a.client_user_id""")
        in_range = db.q("SELECT DISTINCT client_user_id FROM appointments WHERE status='COMPLETED' AND start_time>=? AND start_time<?", (frm, to_excl))
        firsts = {v["client_user_id"]: v["first"] for v in visits}
        new = sum(1 for r in in_range if firsts.get(r["client_user_id"], "") >= frm)
        returning = len(in_range) - new
        cols, lapsed = whitelist.execute("Q07_LAPSED_CLIENTS", {"weeks": 6})
        return {"title": f"Client retention {frm} to {to}",
                "kpis": [{"label": "Clients served", "value": len(in_range)}, {"label": "New", "value": new}, {"label": "Returning", "value": returning},
                         {"label": "Not seen 6+ weeks", "value": len(lapsed)}],
                "chart": {"label": "New vs returning", "labels": ["New", "Returning"], "values": [new, returning]},
                "columns": cols, "rows": lapsed}
    if name == "noshows":
        rows = db.q("""SELECT substr(a.start_time,1,10) date, u.full_name client, a.status, COALESCE(a.cancel_reason,'') reason FROM appointments a
                       JOIN users u ON u.user_id=a.client_user_id WHERE a.status IN ('NO_SHOW','CANCELLED') AND a.start_time>=? AND a.start_time<? ORDER BY a.start_time""", (frm, to_excl))
        total = db.q("SELECT COUNT(*) n FROM appointments WHERE start_time>=? AND start_time<?", (frm, to_excl), one=True)["n"]
        names = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
        by = [sum(1 for r in rows if date.fromisoformat(r["date"]).weekday() == i) for i in range(7)]
        ns = sum(1 for r in rows if r["status"] == "NO_SHOW")
        return {"title": f"No-shows and cancellations {frm} to {to}",
                "kpis": [{"label": "No-shows", "value": ns}, {"label": "Cancellations", "value": len(rows) - ns},
                         {"label": "Rate", "value": f"{len(rows) / max(1, total) * 100:.0f}%"}],
                "chart": {"label": "By day of week", "labels": [n[:3] for n in names], "values": by},
                "columns": ["date", "client", "status", "reason"], "rows": [list(r.values()) for r in rows]}
    if name == "ai":
        rows = db.q("""SELECT feature, COUNT(*) requests, ROUND(AVG(ms)/1000.0,2) avg_seconds, SUM(fallback) fallback_used, SUM(1-ok) not_answered
                       FROM ai_usage WHERE created_at>=? AND created_at<? GROUP BY feature ORDER BY requests DESC""", (frm, to_excl))
        refused = db.q("SELECT COUNT(*) n FROM audit_logs WHERE action='AI_ASSISTANT_REFUSED' AND created_at>=? AND created_at<?", (frm, to_excl), one=True)["n"]
        return {"title": f"AI usage {frm} to {to} (no personal data)",
                "kpis": [{"label": "AI requests", "value": sum(r["requests"] for r in rows)}, {"label": "Assistant refusals", "value": refused},
                         {"label": "Fallback used", "value": sum(r["fallback_used"] or 0 for r in rows)}],
                "chart": {"label": "Requests per feature", "labels": [r["feature"] for r in rows], "values": [r["requests"] for r in rows]},
                "columns": ["feature", "requests", "avg_seconds", "fallback_used", "not_answered"], "rows": [list(r.values()) for r in rows]}
    if name == "audit":
        rows = db.q("""SELECT substr(l.created_at,1,19) time, COALESCE(u.full_name,'system') user, l.action, COALESCE(l.query_id,'') query_id, l.detail
                       FROM audit_logs l LEFT JOIN users u ON u.user_id=l.user_id WHERE l.created_at>=? AND l.created_at<? ORDER BY l.created_at DESC LIMIT 1000""", (frm, to_excl))
        return {"title": f"Audit log {frm} to {to}", "kpis": [{"label": "Entries", "value": len(rows)}],
                "columns": ["time", "user", "action", "query_id", "detail"], "rows": [list(r.values()) for r in rows]}
    raise HTTPException(404, "Unknown report")


@router.get("/reports")
async def list_reports(user=Depends(get_current_user)):
    return [{"name": k, "title": v} for k, v in REPORTS.items()]


@router.get("/reports/{name}")
async def report(name: str, request: Request, user=Depends(get_current_user)):
    if name == "audit" or name == "ai":
        if user["role"] not in ("OWNER", "ADMIN"):
            raise HTTPException(403, "Not allowed")
    elif not (user["role"] == "OWNER" or has_perm(user, "reports")):
        raise HTTPException(403, "Not allowed")
    frm, to, to_excl = _range(request)
    rep = build_report(name, frm, to, to_excl)
    audit(user["user_id"], "REPORT_VIEWED", name)
    if qp(request, "format") == "csv":
        return csv_response(rep["columns"], rep["rows"], f"mosn-{name}-{frm}-to-{to}.csv")
    return rep


# ================================================================== audit log (UC-23)
@router.get("/audit")
async def audit_log(request: Request, user=Depends(OWNER_OR_ADMIN)):
    sql = """SELECT l.*, COALESCE(u.full_name,'system') user_name, u.role FROM audit_logs l LEFT JOIN users u ON u.user_id=l.user_id WHERE 1=1"""
    params = []
    if qp(request, "action"):
        sql += " AND l.action LIKE ?"; params.append(f"%{qp(request, 'action').upper()}%")
    if qp(request, "user"):
        sql += " AND lower(COALESCE(u.full_name,'system')) LIKE ?"; params.append(f"%{qp(request, 'user').lower()}%")
    if qp(request, "from"):
        sql += " AND l.created_at>=?"; params.append(qp(request, "from"))
    if qp(request, "to"):
        sql += " AND l.created_at<=?"; params.append(qp(request, "to") + "T23:59:59")
    return db.q(sql + " ORDER BY l.created_at DESC LIMIT 500", params)
