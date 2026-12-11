"""Free-slot calculation (FR-BKG-01): opening hours, blocked dates, service duration, existing bookings."""
from datetime import date, datetime, timedelta

from . import config, db

ACTIVE_STATUSES = ("PENDING_DEPOSIT", "PENDING_QUOTE", "CONFIRMED", "COMPLETED")
WINDOWS = {"morning": (0, 12 * 60), "afternoon": (12 * 60, 17 * 60), "evening": (17 * 60, 24 * 60), "any": (0, 24 * 60)}


def technicians() -> list[dict]:
    return db.q("SELECT user_id, full_name FROM users WHERE is_technician=1 AND status='ACTIVE' ORDER BY role DESC, user_id")


def _hours(d: date):
    h = db.q("SELECT * FROM business_hours WHERE weekday=?", (d.weekday(),), one=True)
    if not h or h["closed"]:
        return None
    if db.q("SELECT 1 FROM blocked_dates WHERE date=?", (d.isoformat(),), one=True):
        return None
    o = datetime.combine(d, datetime.strptime(h["open_time"], "%H:%M").time())
    c = datetime.combine(d, datetime.strptime(h["close_time"], "%H:%M").time())
    return o, c


def busy(staff_id: int, start: datetime, end: datetime, ignore_appt: int | None = None) -> bool:
    rows = db.q(f"""SELECT appointment_id FROM appointments
                   WHERE staff_user_id=? AND status IN ({','.join('?' * len(ACTIVE_STATUSES))})
                   AND start_time < ? AND end_time > ?""",
                (staff_id, *ACTIVE_STATUSES, db.iso(end), db.iso(start)))
    return any(r["appointment_id"] != ignore_appt for r in rows)


def free_slots(d: date, duration: int, window: str = "any", ignore_appt=None, staff_id=None) -> list[dict]:
    hrs = _hours(d)
    if not hrs:
        return []
    open_dt, close_dt = hrs
    lo, hi = WINDOWS.get(window or "any", WINDOWS["any"])
    earliest = db.now() + timedelta(hours=1)
    techs = [t for t in technicians() if staff_id in (None, t["user_id"])]
    out, t = [], open_dt
    while t + timedelta(minutes=duration) <= close_dt:
        mins = t.hour * 60 + t.minute
        if t >= earliest and lo <= mins < hi:
            end = t + timedelta(minutes=duration)
            for tech in techs:
                if not busy(tech["user_id"], t, end, ignore_appt):
                    out.append({"start": db.iso(t), "end": db.iso(end), "staff_user_id": tech["user_id"],
                                "staff_name": tech["full_name"]})
                    break
        t += timedelta(minutes=config.SLOT_STEP_MIN)
    return out


def spread(slots: list[dict], n: int = 3) -> list[dict]:
    """Pick n slots spread across the list so the client sees real choice."""
    if len(slots) <= n:
        return slots
    step = (len(slots) - 1) / (n - 1)
    return [slots[round(i * step)] for i in range(n)]


def find_options(d: date, duration: int, window: str, n: int = 3) -> tuple[list[dict], bool]:
    """Returns (slots, exact). If the requested day/window is full, looks up to 14 days ahead (UC-03 4a)."""
    s = free_slots(d, duration, window)
    if s:
        return spread(s, n), True
    out = []
    for k in range(1, 15):
        s = free_slots(d + timedelta(days=k), duration, window) or free_slots(d + timedelta(days=k), duration, "any")
        if s:
            out.append(s[0])
            if len(out) >= n:
                break
    return out, False
