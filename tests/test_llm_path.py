"""Tests the Ollama code path with a fake Ollama server that speaks the same HTTP API.

This checks prompt routing, JSON parsing and the guardrails without needing a GPU.
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parents[1]
APP_PORT, OLLAMA_PORT = 8798, 11555
BASE = f"http://127.0.0.1:{APP_PORT}"
CALLS = []


def next_weekday(wd):
    t = date.today()
    return t + timedelta(days=(wd - t.weekday()) % 7)


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, obj):
        b = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        self._send({"models": [{"name": "qwen2.5:7b"}, {"name": "nomic-embed-text:latest"}]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path in ("/api/embed", "/api/embeddings"):
            text = body.get("input") or body.get("prompt")
            sys.path.insert(0, str(ROOT / "backend"))
            from app.llm import fallback_embed
            return self._send({"embeddings": [fallback_embed(text, 768)]})
        system = body["messages"][0]["content"]
        user = body["messages"][1]["content"]
        CALLS.append(system[:40])
        if "extract booking details" in system:
            sat = next_weekday(5).isoformat()
            content = json.dumps({"service": "gel french tip", "style": "French tip with chrome", "date": sat,
                                  "time_of_day": "afternoon", "budget": "RM120", "custom": False, "language": "en"})
        elif "map a salon owner's question" in system:
            month = date.today().strftime("%Y-%m")
            content = json.dumps({"query_id": "Q04_REVENUE_MONTH", "params": {"month": month}}) if "revenue" in user.lower() \
                else json.dumps({"query_id": None, "params": {}})
        elif "concise assistant" in system:
            content = "Revenue this month is shown in the table."
        elif "friendly booking assistant" in system:
            content = "Lovely – a French tip with chrome on Saturday afternoon."
        elif "choose a design" in system:
            content = json.dumps({"reasons": ["Soft and elegant.", "Subtle pastel.", "Pearly and bridal."]})
        elif "appointment reminder" in system:
            content = "Hi there! See you tomorrow – reply if you need to change."      # deliberately omits the time
        elif "Summarise a nail-salon client" in system:
            content = "Likes short almond nails in nude and chrome."                  # deliberately omits the allergy
        else:
            content = "ok"
        self._send({"message": {"role": "assistant", "content": content}})


@pytest.fixture(scope="module")
def app_server(tmp_path_factory):
    srv = HTTPServer(("127.0.0.1", OLLAMA_PORT), FakeOllama)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    tmp = tmp_path_factory.mktemp("mosnllm")
    env = dict(os.environ, MOSN_DATA_DIR=str(tmp / "data"), MOSN_BACKUP_DIR=str(tmp / "b"), MOSN_SAMPLE_HISTORY="1", MOSN_AI_FALLBACK="0",
               OLLAMA_URL=f"http://127.0.0.1:{OLLAMA_PORT}",
               PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT / "backend"), os.environ.get("PYTHONPATH", "")])))
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(APP_PORT)], cwd=ROOT / "backend", env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    for _ in range(100):
        try:
            if requests.get(BASE + "/api/health", timeout=1).ok:
                break
        except requests.ConnectionError:
            time.sleep(0.2)
    yield
    p.terminate()
    srv.shutdown()


def tok(who, pw):
    return {"Authorization": "Bearer " + requests.post(BASE + "/api/auth/login", json={"login": who, "password": pw}).json()["token"]}


def test_health_reports_model_ready(app_server):
    h = requests.get(BASE + "/api/health").json()
    assert h["chat_model_ready"] and h["embed_model_ready"] and not h["fallback_mode"]


def test_llm_booking_extraction_maps_to_real_service(app_server):
    c = tok("aisyah@example.com", "Client@1234")
    requests.post(BASE + "/api/chat/reset", headers=c)
    r = requests.post(BASE + "/api/chat/booking", headers=c, json={"message": "gel french tip with chrome, saturday afternoon, under RM120"}).json()
    assert r["ai"] == "llm"
    assert r["state"]["service"] == "Gel French tip"           # free text mapped to a real service
    assert r["state"]["budget"] == 120.0                       # "RM120" string coerced by the schema
    assert r["options"] and all(o["start"][:10] >= date.today().isoformat() for o in r["options"])


def test_llm_assistant_routing_and_refusal(app_server):
    o = tok("owner@mosn.local", "Owner@1234")
    r = requests.post(BASE + "/api/assistant/ask", headers=o, json={"question": "What was my revenue this month?"}).json()
    assert r["query_id"] == "Q04_REVENUE_MONTH" and r["ai"] == "llm"
    r = requests.post(BASE + "/api/assistant/ask", headers=o, json={"question": "What colour is the sky?"}).json()
    assert r.get("refused")


def test_guardrails_on_llm_output(app_server):
    o = tok("owner@mosn.local", "Owner@1234")
    clients = requests.get(BASE + "/api/clients", headers=o).json()
    aisyah = next(c for c in clients if c["full_name"] == "Aisyah Rahman")
    s = requests.post(BASE + f"/api/clients/{aisyah['client_id']}/summary", headers=o).json()
    assert s["ai"] == "llm" and s["summary_text"].startswith("ALLERGY")         # allergy added by the guardrail
    requests.post(BASE + "/api/reminders/generate", headers=o)
    drafts = requests.get(BASE + "/api/messages?box=drafts", headers=o).json()
    assert drafts and all(any(ch.isdigit() for ch in d["body"]) for d in drafts)  # LLM draft without the time was replaced


def test_design_recommendation_uses_llm_reasons(app_server):
    c = tok("aisyah@example.com", "Client@1234")
    r = requests.post(BASE + "/api/designs/recommend", headers=c, json={"description": "soft pastel wedding"}).json()
    assert r["embedding_model"] == "nomic-embed-text" and r["designs"][0]["reason"] == "Soft and elegant."
