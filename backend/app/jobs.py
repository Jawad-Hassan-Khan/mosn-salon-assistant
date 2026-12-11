"""Scheduler (SRS 4.2 secondary actor): hold expiry, quote expiry, daily reminders, nightly backups, PDPA retention."""
import asyncio
import io
import logging
import sqlite3
import zipfile
from datetime import timedelta

from . import config, db, storage
from .common import audit, fmt_when, notify

log = logging.getLogger("mosn.jobs")


def expire_holds() -> int:
    """FR-BKG-03: release unpaid slots after the 24-hour hold."""
    now = db.iso(db.now())
    rows = db.q("""SELECT a.* FROM appointments a JOIN deposits d ON d.appointment_id=a.appointment_id
                   WHERE a.status='PENDING_DEPOSIT' AND a.hold_expires_at IS NOT NULL AND a.hold_expires_at<? AND d.status='AWAITING'""", (now,))
    for a in rows:
        db.x("UPDATE appointments SET status='CANCELLED', cancel_reason='Deposit not received within 24 hours', hold_expires_at=NULL, updated_at=? WHERE appointment_id=?",
             (now, a["appointment_id"]))
        notify(a["client_user_id"], f"Booking released – {a['reference']}",
               f"We did not receive a deposit for {fmt_when(a['start_time'])}, so the slot has been released. You are welcome to book again.", a["appointment_id"])
        audit(None, "HOLD_EXPIRED", a["reference"])
    return len(rows)


def expire_quotes() -> int:
    """FR-DEP-04: unanswered quotes expire after 48 h."""
    now = db.iso(db.now())
    rows = db.q("""SELECT q.*, a.client_user_id, a.reference, a.start_time FROM quotes q JOIN appointments a ON a.appointment_id=q.appointment_id
                   WHERE q.status='SENT' AND q.expires_at<?""", (now,))
    for r in rows:
        db.x("UPDATE quotes SET status='EXPIRED' WHERE quote_id=?", (r["quote_id"],))
        db.x("UPDATE appointments SET status='CANCELLED', cancel_reason='Quote not answered within 48 hours', updated_at=? WHERE appointment_id=?",
             (now, r["appointment_id"]))
        notify(r["client_user_id"], f"Quote expired – {r['reference']}", "Your custom design request was withdrawn because the quote was not answered within 48 hours.", r["appointment_id"])
        audit(None, "QUOTE_EXPIRED", r["reference"])
    return len(rows)


def retention() -> dict:
    """NFR-SEC-06 / FR-DEP-05: receipts 90 days after the appointment, audit log 12 months, chats 30 days."""
    now = db.now()
    old = db.q("""SELECT d.deposit_id, d.receipt_path FROM deposits d JOIN appointments a ON a.appointment_id=d.appointment_id
                  WHERE d.receipt_path IS NOT NULL AND a.start_time<?""", (db.iso(now - timedelta(days=config.RECEIPT_RETENTION_DAYS)),))
    for d in old:
        storage.delete(d["receipt_path"])
        db.x("UPDATE deposits SET receipt_path=NULL WHERE deposit_id=?", (d["deposit_id"],))
    db.x("DELETE FROM audit_logs WHERE created_at<?", (db.iso(now - timedelta(days=config.AUDIT_RETENTION_DAYS)),))
    db.x("DELETE FROM chat_sessions WHERE updated_at<?", (db.iso(now - timedelta(days=config.CHAT_RETENTION_DAYS)),))
    return {"receipts_deleted": len(old)}


# ------------------------------------------------------------------ backups (UC-22, NFR-REL-03)
def backup_dir():
    from pathlib import Path
    return Path(db.get_setting("backup_dir", str(config.BACKUP_DIR)))


def run_backup(user_id=None) -> dict:
    """Encrypted (AES-256-GCM) zip of the database and encrypted files; keeps the last 14."""
    target = backup_dir()
    try:
        target.mkdir(parents=True, exist_ok=True)
        buf = io.BytesIO()
        snap = config.DATA_DIR / "backup-snapshot.db"
        src = db.connect()
        dst = sqlite3.connect(snap)
        with dst:
            src.backup(dst)
        dst.close(); src.close()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(snap, "mosn.db")
            for p in config.FILES_DIR.rglob("*.bin"):
                z.write(p, "files/" + str(p.relative_to(config.FILES_DIR)).replace("\\", "/"))
            for p in config.DESIGNS_DIR.glob("*"):
                if p.is_file():
                    z.write(p, "designs/" + p.name)
        snap.unlink(missing_ok=True)
        name = f"mosn-backup-{db.now().strftime('%Y%m%d-%H%M%S')}.mosnbak"
        (target / name).write_bytes(storage.encrypt_bytes(buf.getvalue()))
        backups = sorted(target.glob("mosn-backup-*.mosnbak"))
        for old in backups[:-config.BACKUPS_TO_KEEP]:
            old.unlink()
        storage.decrypt_bytes((target / name).read_bytes())          # verify the file can be read back
        db.set_setting("last_backup", db.iso(db.now()))
        db.set_setting("last_backup_ok", True)
        audit(user_id, "BACKUP_CREATED", name)
        return {"ok": True, "file": name, "folder": str(target)}
    except OSError as e:
        db.set_setting("last_backup_ok", False)
        audit(user_id, "BACKUP_FAILED", str(e)[:200])
        return {"ok": False, "error": f"Backup folder not available: {e}"}


def list_backups() -> list[dict]:
    t = backup_dir()
    if not t.exists():
        return []
    return [{"name": p.name, "size_kb": round(p.stat().st_size / 1024), "created": p.name[12:27]}
            for p in sorted(t.glob("mosn-backup-*.mosnbak"), reverse=True)]


def restore_backup(name: str, user_id=None) -> dict:
    path = backup_dir() / name
    if "/" in name or "\\" in name or not path.exists():
        raise FileNotFoundError(name)
    data = storage.decrypt_bytes(path.read_bytes())
    run_backup(user_id)                       # safety copy of the current state first
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        tmp = config.DATA_DIR / "restore.db"
        tmp.write_bytes(z.read("mosn.db"))
        src = sqlite3.connect(tmp)
        conn = db.get_conn()
        with db._lock:
            src.backup(conn)
        src.close(); tmp.unlink(missing_ok=True)
        for n in z.namelist():
            if n.startswith("files/"):
                out = config.FILES_DIR / n[6:]
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(z.read(n))
            elif n.startswith("designs/"):
                (config.DESIGNS_DIR / n[8:]).write_bytes(z.read(n))
    audit(user_id, "BACKUP_RESTORED", name)
    return {"ok": True}


# ------------------------------------------------------------------ loop
async def scheduler_loop():
    from .routes_messages import generate_reminders
    while True:
        try:
            expire_holds()
            expire_quotes()
            now = db.now()
            today = now.date().isoformat()
            if now.hour >= config.REMINDER_HOUR and db.get_setting("reminders_done_for") != today:
                db.set_setting("reminders_done_for", today)
                await generate_reminders(None)
            if now.hour >= config.BACKUP_HOUR and db.get_setting("backup_done_for") != today:
                db.set_setting("backup_done_for", today)
                await asyncio.to_thread(run_backup, None)
                retention()
        except Exception:  # noqa: BLE001 – keep the scheduler alive
            log.exception("scheduler error")
        await asyncio.sleep(60)

