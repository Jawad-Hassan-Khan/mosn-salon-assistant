"""Query whitelist for the Owner AI Assistant (FR-AI-04, NFR-SEC-04).

The LLM may only choose a query ID and parameters from this list. Each query is fixed,
parameterised SQL and is executed on a READ-ONLY database connection, so the assistant
cannot change or delete anything.
"""
import re
from datetime import date, timedelta

from . import config, db


def _month_range(m: str):
    y, mo = int(m[:4]), int(m[5:7])
    start = date(y, mo, 1)
    end = date(y + (mo == 12), mo % 12 + 1, 1)
    return start.isoformat(), end.isoformat()


def _today():
    return db.now().date()


# Each param: (type, default_factory, description)
PARAM_TYPES = {
    "month": (lambda: _today().strftime("%Y-%m"), "month as YYYY-MM"),
    "date": (lambda: _today().isoformat(), "date as YYYY-MM-DD"),
    "weeks": (lambda: 6, "number of weeks (1-52)"),
    "name": (lambda: "", "part of a client's name"),
}


def _validate(ptype: str, value):
    if value in (None, ""):
        return PARAM_TYPES[ptype][0]()
    v = str(value).strip()
    if ptype == "month" and re.fullmatch(r"\d{4}-\d{2}", v) and 1 <= int(v[5:]) <= 12:
        return v
    if ptype == "date" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
        date.fromisoformat(v)
        return v
    if ptype == "weeks" and v.isdigit() and 1 <= int(v) <= 52:
        return int(v)
    if ptype == "name" and 0 < len(v) <= 60:
        return v
    raise ValueError(f"Invalid {ptype}: {value}")


def _run(conn, sql, params):
    cur = conn.execute(sql, params)
    cols = [c[0] for c in cur.description]
    return cols, [list(r) for r in cur.fetchall()]


ACTIVE = "('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED','COMPLETED','NO_SHOW')"


def q01(conn, p):
    return _run(conn, f"""SELECT substr(a.start_time,12,5) AS time, u.full_name AS client,
        (SELECT group_concat(s.name, ', ') FROM appointment_services x JOIN services s ON s.service_id=x.service_id WHERE x.appointment_id=a.appointment_id) AS service,
        t.full_name AS technician, a.status FROM appointments a JOIN users u ON u.user_id=a.client_user_id
        LEFT JOIN users t ON t.user_id=a.staff_user_id WHERE substr(a.start_time,1,10)=? AND a.status IN {ACTIVE} ORDER BY a.start_time""", (p["date"],))


def q02(conn, p):
    return q01(conn, {"date": (_today() + timedelta(days=1)).isoformat()})


def q03(conn, p):
    s = _today().isoformat(); e = (_today() + timedelta(days=7)).isoformat()
    return _run(conn, f"""SELECT substr(start_time,1,10) AS day, COUNT(*) AS appointments FROM appointments
        WHERE substr(start_time,1,10) BETWEEN ? AND ? AND status IN ('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED') GROUP BY day ORDER BY day""", (s, e))


def q04(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, """SELECT COUNT(*) AS completed_appointments, ROUND(SUM(amount),2) AS revenue_rm FROM appt_revenue
        WHERE status='COMPLETED' AND start_time>=? AND start_time<?""", (s, e))


def q05(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, """SELECT sv.name AS service, COUNT(*) AS count, ROUND(SUM(x.price_charged),2) AS revenue_rm
        FROM appointment_services x JOIN appointments a ON a.appointment_id=x.appointment_id JOIN services sv ON sv.service_id=x.service_id
        WHERE a.status='COMPLETED' AND a.start_time>=? AND a.start_time<? GROUP BY sv.name ORDER BY revenue_rm DESC""", (s, e))


def q06(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, f"""SELECT d.title AS design, COUNT(*) AS bookings FROM appointments a JOIN designs d ON d.design_id=a.design_id
        WHERE a.start_time>=? AND a.start_time<? AND a.status IN {ACTIVE} GROUP BY d.title ORDER BY bookings DESC LIMIT 10""", (s, e))


def q07(conn, p):
    cutoff = (_today() - timedelta(weeks=p["weeks"])).isoformat()
    return _run(conn, """SELECT u.full_name AS client, MAX(substr(a.start_time,1,10)) AS last_visit, u.phone,
        (SELECT sv.name FROM appointment_services x JOIN appointments a2 ON a2.appointment_id=x.appointment_id JOIN services sv ON sv.service_id=x.service_id
         WHERE a2.client_user_id=u.user_id GROUP BY sv.name ORDER BY COUNT(*) DESC LIMIT 1) AS usual_service
        FROM users u JOIN appointments a ON a.client_user_id=u.user_id AND a.status='COMPLETED'
        WHERE u.role='CLIENT' AND u.status='ACTIVE'
        AND NOT EXISTS (SELECT 1 FROM appointments f WHERE f.client_user_id=u.user_id AND f.status IN ('CONFIRMED','PENDING_DEPOSIT') AND f.start_time>=?)
        GROUP BY u.user_id HAVING MAX(a.start_time) < ? ORDER BY last_visit""", (_today().isoformat(), cutoff))


def q08(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, """SELECT substr(a.start_time,1,10) AS date, u.full_name AS client FROM appointments a JOIN users u ON u.user_id=a.client_user_id
        WHERE a.status='NO_SHOW' AND a.start_time>=? AND a.start_time<? ORDER BY a.start_time""", (s, e))


def q09(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, """SELECT substr(a.start_time,1,10) AS date, u.full_name AS client, COALESCE(a.cancel_reason,'') AS reason
        FROM appointments a JOIN users u ON u.user_id=a.client_user_id WHERE a.status='CANCELLED' AND a.start_time>=? AND a.start_time<? ORDER BY a.start_time""", (s, e))


def q10(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, f"""SELECT CASE strftime('%w', start_time) WHEN '0' THEN 'Sunday' WHEN '1' THEN 'Monday' WHEN '2' THEN 'Tuesday'
        WHEN '3' THEN 'Wednesday' WHEN '4' THEN 'Thursday' WHEN '5' THEN 'Friday' ELSE 'Saturday' END AS weekday, COUNT(*) AS appointments
        FROM appointments WHERE start_time>=? AND start_time<? AND status IN {ACTIVE} GROUP BY weekday ORDER BY appointments DESC""", (s, e))


def q11(conn, p):
    return _run(conn, """SELECT u.full_name AS client, a.reference, substr(a.start_time,1,16) AS appointment, d.amount, d.status
        FROM deposits d JOIN appointments a ON a.appointment_id=d.appointment_id JOIN users u ON u.user_id=a.client_user_id
        WHERE d.status IN ('AWAITING','SUBMITTED') AND a.status='PENDING_DEPOSIT' ORDER BY a.start_time""", ())


def q12(conn, p):
    return _run(conn, """SELECT u.full_name AS client, a.reference, a.client_request AS request, substr(a.start_time,1,16) AS appointment
        FROM appointments a JOIN users u ON u.user_id=a.client_user_id WHERE a.status='PENDING_QUOTE' ORDER BY a.created_at""", ())


def q13(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, """SELECT full_name AS client, substr(created_at,1,10) AS registered FROM users
        WHERE role='CLIENT' AND created_at>=? AND created_at<? ORDER BY created_at""", (s, e))


def q14(conn, p):
    return _run(conn, """SELECT u.full_name AS client, substr(a.start_time,1,10) AS date,
        (SELECT group_concat(s.name, ', ') FROM appointment_services x JOIN services s ON s.service_id=x.service_id WHERE x.appointment_id=a.appointment_id) AS service,
        a.status, r.amount AS amount_rm FROM appointments a JOIN users u ON u.user_id=a.client_user_id JOIN appt_revenue r ON r.appointment_id=a.appointment_id
        WHERE u.role='CLIENT' AND lower(u.full_name) LIKE ? ORDER BY a.start_time DESC LIMIT 30""", (f"%{p['name'].lower()}%",))


def q15(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, """SELECT COUNT(*) AS completed_appointments, ROUND(AVG(amount),2) AS average_ticket_rm FROM appt_revenue
        WHERE status='COMPLETED' AND start_time>=? AND start_time<?""", (s, e))


def q16(conn, p):
    s, e = _month_range(p["month"])
    return _run(conn, f"""SELECT t.full_name AS technician, COUNT(*) AS appointments,
        ROUND(SUM((julianday(a.end_time)-julianday(a.start_time))*24),1) AS hours FROM appointments a JOIN users t ON t.user_id=a.staff_user_id
        WHERE a.start_time>=? AND a.start_time<? AND a.status IN {ACTIVE} GROUP BY t.full_name ORDER BY appointments DESC""", (s, e))


def q17(conn, p):
    return _run(conn, """SELECT u.full_name AS client, c.allergy_notes AS allergy FROM client_profiles c JOIN users u ON u.user_id=c.user_id
        WHERE trim(COALESCE(c.allergy_notes,''))<>'' AND u.status='ACTIVE' ORDER BY u.full_name""", ())


def q18(conn, p):
    return _run(conn, """SELECT s.full_name AS from_user, m.subject, substr(m.created_at,1,16) AS received FROM messages m
        JOIN users s ON s.user_id=m.sender_id JOIN users r ON r.user_id=m.recipient_id
        WHERE r.role='OWNER' AND m.kind='MESSAGE' AND m.read_at IS NULL ORDER BY m.created_at DESC""", ())


def _n(rows):
    return len(rows)


QUERIES = {
    "Q01_APPOINTMENTS_ON_DATE": ("Appointments on a given date", {"date": "date"}, q01,
                                 lambda r, p: f"There are {_n(r)} appointments on {p['date']}."),
    "Q02_APPOINTMENTS_TOMORROW": ("Who has an appointment tomorrow", {}, q02,
                                  lambda r, p: f"{_n(r)} appointments are booked for tomorrow."),
    "Q03_NEXT_7_DAYS": ("Number of upcoming bookings for each of the next 7 days", {}, q03,
                        lambda r, p: f"{sum(x[1] for x in r)} bookings in the next 7 days."),
    "Q04_REVENUE_MONTH": ("Total revenue for a month", {"month": "month"}, q04,
                          lambda r, p: f"Revenue in {p['month']} was RM {r[0][1] or 0:,.2f} from {r[0][0]} completed appointments."),
    "Q05_REVENUE_BY_SERVICE": ("Revenue and count per service for a month (which services earned most)", {"month": "month"}, q05,
                               lambda r, p: (f"{r[0][0]} earned the most in {p['month']} (RM {r[0][2]:,.2f})." if r else f"No completed services in {p['month']}.")),
    "Q06_TOP_DESIGNS": ("Most booked designs in a month", {"month": "month"}, q06,
                        lambda r, p: (f"The most booked design in {p['month']} was {r[0][0]} ({r[0][1]} bookings)." if r else "No designs were booked.")),
    "Q07_LAPSED_CLIENTS": ("Clients who have not visited for N weeks and have nothing booked", {"weeks": "weeks"}, q07,
                           lambda r, p: f"{_n(r)} clients have not visited in the last {p['weeks']} weeks and have no upcoming booking."),
    "Q08_NO_SHOWS": ("No-shows in a month", {"month": "month"}, q08,
                     lambda r, p: f"There were {_n(r)} no-shows in {p['month']}."),
    "Q09_CANCELLATIONS": ("Cancelled appointments in a month", {"month": "month"}, q09,
                          lambda r, p: f"There were {_n(r)} cancellations in {p['month']}."),
    "Q10_BUSIEST_WEEKDAY": ("Bookings per weekday in a month (busiest day)", {"month": "month"}, q10,
                            lambda r, p: (f"{r[0][0]} was the busiest day in {p['month']} with {r[0][1]} appointments." if r else "No bookings that month.")),
    "Q11_PENDING_DEPOSITS": ("Bookings still waiting for a deposit", {}, q11,
                             lambda r, p: f"{_n(r)} bookings are waiting for a deposit."),
    "Q12_PENDING_QUOTES": ("Custom design requests waiting for a price quote", {}, q12,
                           lambda r, p: f"{_n(r)} custom requests are waiting for a quote."),
    "Q13_NEW_CLIENTS": ("New clients registered in a month", {"month": "month"}, q13,
                        lambda r, p: f"{_n(r)} new clients registered in {p['month']}."),
    "Q14_CLIENT_HISTORY": ("Visit history of a client by name", {"name": "name"}, q14,
                           lambda r, p: f"Found {_n(r)} appointments for clients matching '{p['name']}'."),
    "Q15_AVERAGE_TICKET": ("Average amount spent per completed appointment in a month", {"month": "month"}, q15,
                           lambda r, p: f"The average ticket in {p['month']} was RM {r[0][1] or 0:,.2f}."),
    "Q16_STAFF_WORKLOAD": ("Appointments and hours per technician in a month", {"month": "month"}, q16,
                           lambda r, p: f"Workload for {_n(r)} technicians in {p['month']}."),
    "Q17_CLIENTS_WITH_ALLERGIES": ("Clients with allergy notes", {}, q17,
                                   lambda r, p: f"{_n(r)} clients have allergy notes on file."),
    "Q18_UNREAD_MESSAGES": ("Unread messages from clients or staff", {}, q18,
                            lambda r, p: f"You have {_n(r)} unread messages."),
}


def catalogue_text() -> str:
    lines = []
    for qid, (desc, params, _, _) in QUERIES.items():
        ps = ", ".join(f"{k} ({PARAM_TYPES[t][1]})" for k, t in params.items()) or "none"
        lines.append(f"- {qid} – {desc} – params: {ps}")
    return "\n".join(lines)


def is_allowed(query_id: str, role: str) -> bool:
    return query_id in QUERIES and role == "OWNER"


def validate_params(query_id: str, params: dict) -> dict:
    spec = QUERIES[query_id][1]
    return {k: _validate(t, (params or {}).get(k)) for k, t in spec.items()}


def execute(query_id: str, params: dict):
    """Run on a read-only connection (NFR-SEC-04)."""
    conn = db.connect(config.DB_PATH, readonly=True)
    try:
        cols, rows = QUERIES[query_id][2](conn, params)
    finally:
        conn.close()
    return cols, rows


def fallback_summary(query_id: str, rows, params) -> str:
    try:
        return QUERIES[query_id][3](rows, params)
    except Exception:  # noqa: BLE001
        return f"Found {len(rows)} results."
