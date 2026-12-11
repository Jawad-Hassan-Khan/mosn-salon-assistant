"""SQLite data layer (schema = SRS Section 5.5 ERD plus a few operational tables).

All SQL in the app uses '?' parameters – values are never concatenated into SQL.
"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import config

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name TEXT NOT NULL,
    email TEXT UNIQUE,
    phone TEXT UNIQUE,
    password_hash TEXT,
    role TEXT NOT NULL CHECK (role IN ('CLIENT','STAFF','OWNER','ADMIN')),
    status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('PENDING','ACTIVE','DISABLED')),
    preferred_language TEXT NOT NULL DEFAULT 'en',
    is_technician INTEGER NOT NULL DEFAULT 0,
    permissions TEXT NOT NULL DEFAULT '[]',
    failed_logins INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    activation_token TEXT,
    activation_expires TEXT,
    reset_token TEXT,
    reset_expires TEXT,
    last_login TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS client_profiles (
    client_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(user_id),
    allergy_notes TEXT DEFAULT '',
    marketing_consent INTEGER NOT NULL DEFAULT 0,
    pdpa_consent_at TEXT
);
CREATE TABLE IF NOT EXISTS services (
    service_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    duration_mins INTEGER NOT NULL,
    base_price REAL NOT NULL,
    active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS designs (
    design_id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    image_path TEXT,
    tags TEXT DEFAULT '',
    length TEXT DEFAULT 'short',
    price_from REAL NOT NULL DEFAULT 0,
    embedding TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appointments (
    appointment_id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference TEXT UNIQUE NOT NULL,
    client_user_id INTEGER NOT NULL REFERENCES users(user_id) ON DELETE RESTRICT,
    staff_user_id INTEGER REFERENCES users(user_id) ON DELETE RESTRICT,
    design_id INTEGER REFERENCES designs(design_id),
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED','COMPLETED','CANCELLED','NO_SHOW')),
    quoted_price REAL,
    client_request TEXT DEFAULT '',
    is_custom INTEGER NOT NULL DEFAULT 0,
    hold_expires_at TEXT,
    cancel_reason TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS appointment_services (
    appointment_id INTEGER NOT NULL REFERENCES appointments(appointment_id) ON DELETE RESTRICT,
    service_id INTEGER NOT NULL REFERENCES services(service_id),
    price_charged REAL NOT NULL,
    PRIMARY KEY (appointment_id, service_id)
);
CREATE TABLE IF NOT EXISTS deposits (
    deposit_id INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointments(appointment_id) ON DELETE RESTRICT,
    amount REAL NOT NULL,
    receipt_path TEXT,
    receipt_name TEXT,
    receipt_type TEXT,
    status TEXT NOT NULL DEFAULT 'AWAITING' CHECK (status IN ('AWAITING','SUBMITTED','VERIFIED','REJECTED')),
    reject_reason TEXT,
    submitted_at TEXT,
    verified_by INTEGER REFERENCES users(user_id),
    verified_at TEXT
);
CREATE TABLE IF NOT EXISTS quotes (
    quote_id INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointments(appointment_id),
    price REAL NOT NULL,
    note TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'SENT' CHECK (status IN ('SENT','ACCEPTED','DECLINED','EXPIRED')),
    expires_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS visit_notes (
    note_id INTEGER PRIMARY KEY AUTOINCREMENT,
    appointment_id INTEGER NOT NULL UNIQUE REFERENCES appointments(appointment_id),
    staff_user_id INTEGER NOT NULL REFERENCES users(user_id),
    service_performed TEXT DEFAULT '',
    nail_shape TEXT DEFAULT '',
    colours_used TEXT DEFAULT '',
    final_price REAL,
    notes TEXT DEFAULT '',
    photo_path TEXT,
    embedding TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS preference_summaries (
    summary_id INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER NOT NULL UNIQUE REFERENCES client_profiles(client_id),
    summary_text TEXT NOT NULL,
    note_count INTEGER NOT NULL DEFAULT 0,
    model TEXT,
    generated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    message_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sender_id INTEGER REFERENCES users(user_id),
    recipient_id INTEGER NOT NULL REFERENCES users(user_id),
    appointment_id INTEGER REFERENCES appointments(appointment_id),
    kind TEXT NOT NULL DEFAULT 'MESSAGE' CHECK (kind IN ('MESSAGE','REMINDER','NOTIFICATION')),
    channel TEXT NOT NULL DEFAULT 'IN_APP',
    subject TEXT DEFAULT '',
    body TEXT NOT NULL,
    language TEXT DEFAULT 'en',
    ai_drafted INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'SENT' CHECK (status IN ('DRAFT','APPROVED','SENT','FAILED')),
    email_status TEXT,
    read_at TEXT,
    created_at TEXT NOT NULL,
    sent_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_logs (
    log_id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER REFERENCES users(user_id),
    action TEXT NOT NULL,
    query_id TEXT,
    detail TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS business_hours (
    weekday INTEGER PRIMARY KEY,      -- 0 = Monday
    open_time TEXT NOT NULL DEFAULT '10:00',
    close_time TEXT NOT NULL DEFAULT '20:00',
    closed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS blocked_dates (
    date TEXT PRIMARY KEY,
    reason TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS prompt_templates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    version INTEGER NOT NULL,
    system_text TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 0,
    test_result TEXT,
    created_by INTEGER,
    created_at TEXT NOT NULL,
    UNIQUE (name, version)
);
CREATE TABLE IF NOT EXISTS chat_sessions (
    user_id INTEGER PRIMARY KEY REFERENCES users(user_id),
    state TEXT NOT NULL DEFAULT '{}',
    history TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    feature TEXT NOT NULL,
    ms INTEGER NOT NULL,
    ok INTEGER NOT NULL,
    fallback INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE VIEW IF NOT EXISTS appt_revenue AS
    SELECT a.appointment_id, a.client_user_id, a.staff_user_id, a.design_id, a.start_time, a.status,
           COALESCE(v.final_price, a.quoted_price,
                    (SELECT SUM(price_charged) FROM appointment_services s WHERE s.appointment_id = a.appointment_id), 0) AS amount
    FROM appointments a LEFT JOIN visit_notes v ON v.appointment_id = a.appointment_id;
CREATE INDEX IF NOT EXISTS ix_appt_start ON appointments(start_time);
CREATE INDEX IF NOT EXISTS ix_appt_client ON appointments(client_user_id);
CREATE INDEX IF NOT EXISTS ix_msg_recipient ON messages(recipient_id);
CREATE INDEX IF NOT EXISTS ix_audit_time ON audit_logs(created_at);
"""

_lock = threading.RLock()


def now() -> datetime:
    """Current local salon time (naive datetime, UTC+8 by default)."""
    return (datetime.now(timezone.utc) + timedelta(hours=config.TIMEZONE_OFFSET_HOURS)).replace(tzinfo=None, microsecond=0)


def iso(dt: datetime | None) -> str | None:
    return dt.strftime("%Y-%m-%dT%H:%M:%S") if dt else None


def parse_dt(s: str | None) -> datetime | None:
    return datetime.fromisoformat(s) if s else None


def connect(path=None, readonly=False) -> sqlite3.Connection:
    path = path or config.DB_PATH
    if readonly:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
    else:
        conn = sqlite3.connect(path, check_same_thread=False, timeout=15)
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
    conn.row_factory = sqlite3.Row
    return conn


_conn: sqlite3.Connection | None = None


def get_conn() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = connect()
    return _conn


def reset_connection():
    global _conn
    if _conn is not None:
        _conn.close()
    _conn = None


def init_db():
    with _lock:
        get_conn().executescript(SCHEMA)
        get_conn().commit()


def q(sql: str, params=(), one=False):
    with _lock:
        cur = get_conn().execute(sql, params)
        rows = cur.fetchall()
    if one:
        return dict(rows[0]) if rows else None
    return [dict(r) for r in rows]


def x(sql: str, params=()) -> int:
    """Execute a write and commit. Returns lastrowid."""
    with _lock:
        cur = get_conn().execute(sql, params)
        get_conn().commit()
        return cur.lastrowid


@contextmanager
def tx():
    """Transaction for multi-statement writes."""
    with _lock:
        conn = get_conn()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def get_setting(key, default=None):
    r = q("SELECT value FROM settings WHERE key=?", (key,), one=True)
    if not r:
        return default
    try:
        return json.loads(r["value"])
    except (TypeError, ValueError):
        return r["value"]


def set_setting(key, value):
    x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
      (key, json.dumps(value)))
