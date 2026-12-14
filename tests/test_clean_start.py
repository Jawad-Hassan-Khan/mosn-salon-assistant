"""v1.5: the demo starts with no past entries, and data from an older version is cleaned once on start."""
import os
import subprocess
import sys
import time
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parents[1]
PORT = 8797
BASE = f"http://127.0.0.1:{PORT}"


def start(tmp, **extra):
    env = dict(os.environ, MOSN_DATA_DIR=str(tmp / "data"), MOSN_BACKUP_DIR=str(tmp / "b"), MOSN_AI_FALLBACK="1",
               PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT / "backend"), os.environ.get("PYTHONPATH", "")])), **extra)
    env.pop("MOSN_SAMPLE_HISTORY", None) if "MOSN_SAMPLE_HISTORY" not in extra else None
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)], cwd=ROOT / "backend", env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            if requests.get(BASE + "/api/health", timeout=1).ok:
                return p
        except requests.ConnectionError:
            time.sleep(0.2)
    return p


def owner_view():
    tok = requests.post(BASE + "/api/auth/login", json={"login": "owner@mosn.local", "password": "Owner@1234"}).json()["token"]
    h = {"Authorization": "Bearer " + tok}
    appts = requests.get(BASE + "/api/appointments?from=2000-01-01&to=2100-01-01", headers=h).json()
    msgs = requests.get(BASE + "/api/messages?box=inbox", headers=h).json()
    clients = requests.get(BASE + "/api/clients", headers=h).json()
    return appts, msgs, clients


def test_fresh_start_is_clean(tmp_path):
    p = start(tmp_path)
    try:
        appts, msgs, clients = owner_view()
        assert appts == [] and msgs == [] and len(clients) >= 1
    finally:
        p.terminate(); p.wait()


def test_old_data_is_cleaned_once(tmp_path):
    p = start(tmp_path, MOSN_SAMPLE_HISTORY="1")
    try:
        appts, _, _ = owner_view()
        assert len(appts) > 10
    finally:
        p.terminate(); p.wait()
    import sqlite3   # simulate a database from v1.4 (no clean-start marker)
    db = sqlite3.connect(tmp_path / "data" / "mosn.db")
    db.execute("DELETE FROM settings WHERE key='clean_start_done'"); db.commit(); db.close()
    p = start(tmp_path)
    try:
        appts, msgs, clients = owner_view()
        assert appts == [] and msgs == [] and len(clients) == 6
    finally:
        p.terminate(); p.wait()


def test_revenue_this_month_updates_after_deposit_approved(tmp_path):
    import pytest
    p = start(tmp_path)
    try:
        own = {"Authorization": "Bearer " + requests.post(BASE + "/api/auth/login", json={"login": "owner@mosn.local", "password": "Owner@1234"}).json()["token"]}
        cli = {"Authorization": "Bearer " + requests.post(BASE + "/api/auth/login", json={"login": "aisya@example.com", "password": "Client@1234"}).json()["token"]}
        k = requests.get(BASE + "/api/dashboard", headers=own).json()["kpis"]
        assert k["revenue_month"] == 0 and "revenue_week" not in k
        svc = requests.get(BASE + "/api/services", headers=cli).json()[0]
        days = requests.get(BASE + f"/api/slots?service_id={svc['service_id']}&days=14", headers=cli).json()["days"]
        month = time.strftime("%Y-%m")
        slot = next((s for d in days for s in d["slots"] if s["start"].startswith(month)), None)
        if not slot:
            pytest.skip("no free slot left this month")
        a = requests.post(BASE + "/api/appointments", headers=cli, json={"service_id": svc["service_id"], "start": slot["start"]}).json()
        png = b"\x89PNG\r\n\x1a\n" + b"0" * 200
        requests.post(BASE + f"/api/appointments/{a['appointment_id']}/deposit", headers=cli, files={"file": ("r.png", png, "image/png")})
        assert requests.get(BASE + "/api/dashboard", headers=own).json()["kpis"]["revenue_month"] == 0   # not counted before approval
        dep = next(d for d in requests.get(BASE + "/api/deposits", headers=own).json() if d["appointment_id"] == a["appointment_id"])
        assert requests.post(BASE + f"/api/deposits/{dep['deposit_id']}/approve", headers=own).status_code == 200
        k = requests.get(BASE + "/api/dashboard", headers=own).json()["kpis"]
        assert k["revenue_month"] == svc["base_price"] and k["deposits_month"] > 0
    finally:
        p.terminate(); p.wait()


def test_old_demo_names_are_renamed_once(tmp_path):
    import sqlite3
    p = start(tmp_path)
    p.terminate(); p.wait()
    db = sqlite3.connect(tmp_path / "data" / "mosn.db")    # make it look like a v1.9 database
    db.execute("UPDATE users SET full_name='Aisyah Rahman', email='aisyah@example.com' WHERE email='aisya@example.com'")
    db.execute("UPDATE users SET full_name='Farah Aziz', email='farah@mosn.local' WHERE email='jawad@mosn.local'")
    uid = db.execute("SELECT user_id FROM users WHERE email='aisyah@example.com'").fetchone()[0]
    db.execute("INSERT INTO messages(sender_id,recipient_id,kind,subject,body,status,created_at,sent_at) VALUES(NULL,?,'NOTIFICATION','Hi','Hi Aisyah, see you!','SENT','2026-12-10T10:00:00','2026-12-10T10:00:00')", (uid,))
    db.execute("DELETE FROM settings WHERE key='names_v2_done'"); db.commit(); db.close()
    p = start(tmp_path)
    try:
        tok = requests.post(BASE + "/api/auth/login", json={"login": "aisya@example.com", "password": "Client@1234"}).json()["token"]
        msgs = requests.get(BASE + "/api/conversations/0", headers={"Authorization": "Bearer " + tok}).json()["messages"]
        assert any(m["body"] == "Hi Aisya, see you!" for m in msgs)
        assert requests.post(BASE + "/api/auth/login", json={"login": "jawad@mosn.local", "password": "Staff@1234"}).status_code == 200
        _, _, clients = owner_view()
        assert {c["full_name"] for c in clients} == {"Aisya Daamia", "Mashaal Shaker", "Lee Chia Ying",
                                                    "Fatima Ezzahrae Arika", "Lujain Yousaf Zeinablabideen", "Chloe Thong"}
    finally:
        p.terminate(); p.wait()


def test_v110_demo_client_becomes_aisya(tmp_path):
    import sqlite3
    p = start(tmp_path)
    p.terminate(); p.wait()
    db = sqlite3.connect(tmp_path / "data" / "mosn.db")    # a v1.10 database still has Jade as the demo client
    db.execute("UPDATE users SET full_name='Jade Hassan Khan', email='jade@example.com' WHERE email='aisya@example.com'")
    db.execute("DELETE FROM settings WHERE key='names_v3_done'"); db.commit(); db.close()
    p = start(tmp_path)
    try:
        assert requests.post(BASE + "/api/auth/login", json={"login": "aisya@example.com", "password": "Client@1234"}).status_code == 200
        _, _, clients = owner_view()
        names = {c["full_name"] for c in clients}
        assert "Aisya Daamia" in names and "Jade Hassan Khan" not in names and len(names) == 6
    finally:
        p.terminate(); p.wait()


def test_nur_aisya_removed_with_her_data(tmp_path):
    p = start(tmp_path)
    try:   # give a client a booking + message, then pretend she is the old Nur A'isya account
        cli = {"Authorization": "Bearer " + requests.post(BASE + "/api/auth/login", json={"login": "mashaal@example.com", "password": "Client@1234"}).json()["token"]}
        requests.post(BASE + "/api/messages", headers=cli, json={"body": "hello"})
        svc = requests.get(BASE + "/api/services", headers=cli).json()[0]
        days = requests.get(BASE + f"/api/slots?service_id={svc['service_id']}&days=14", headers=cli).json()["days"]
        slot = next(s for d in days for s in d["slots"])
        requests.post(BASE + "/api/appointments", headers=cli, json={"service_id": svc["service_id"], "start": slot["start"]})
    finally:
        p.terminate(); p.wait()
    import sqlite3
    db = sqlite3.connect(tmp_path / "data" / "mosn.db")
    db.execute("UPDATE users SET full_name=?, email='nuraisya@example.com' WHERE email='mashaal@example.com'", ("Nur A'isya Damia Binti Faizal",))
    db.execute("DELETE FROM settings WHERE key='names_v4_done'"); db.commit(); db.close()
    p = start(tmp_path)
    try:
        appts, msgs, clients = owner_view()
        assert "Nur A'isya Damia Binti Faizal" not in {c["full_name"] for c in clients} and appts == []
        assert requests.post(BASE + "/api/auth/login", json={"login": "nuraisya@example.com", "password": "Client@1234"}).status_code != 200
    finally:
        p.terminate(); p.wait()
