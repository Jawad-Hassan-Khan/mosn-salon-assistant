"""Settings: local AI model, prompt versions with test set, query whitelist, backups, health (UC-21, UC-22, FR-ADM-04/05)."""
import socket

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from . import ai, config, db, jobs, llm, models, whitelist
from .common import audit, body, smtp_configured
from .prompts import DEFAULTS
from .security import ADMIN, OWNER_OR_ADMIN

router = APIRouter(prefix="/api")


def lan_ips() -> list[str]:
    ips = set()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if not ip.startswith("127."):
                ips.add(ip)
    except OSError:
        pass
    return sorted(ips)


@router.get("/server-info")
async def server_info(request: Request):
    port = request.url.port or (443 if request.url.scheme == "https" else 80)
    urls = [f"{request.url.scheme}://{ip}:{port}" for ip in lan_ips()]
    return {"salon": config.SALON_NAME, "lan_urls": urls, "scheme": request.url.scheme}


@router.get("/health")
async def health():
    st = llm.status()
    return {"app": "ok", "cloud_model": llm.uses_cloud() and st["chat_ready"], "ollama_reachable": st["reachable"], "chat_model_ready": st["chat_ready"], "embed_model_ready": st["embed_ready"],
            "fallback_mode": not st["chat_ready"]}


@router.get("/settings")
async def get_settings(user=Depends(OWNER_OR_ADMIN)):
    st = llm.status(force=True)
    usage = db.q("SELECT ROUND(AVG(ms)/1000.0,1) s FROM ai_usage WHERE fallback=0 AND created_at>=?",
                 (db.iso(db.now().replace(hour=0, minute=0)),), one=True)
    prompts = db.q("SELECT name, MAX(version) latest, (SELECT version FROM prompt_templates p2 WHERE p2.name=p.name AND active=1) active FROM prompt_templates p GROUP BY name")
    return {"ai": llm.settings(), "status": st, "ollama_url": config.OLLAMA_URL, "avg_reply_seconds_today": usage["s"] if usage else None,
            "prompts": prompts, "whitelist_count": len(whitelist.QUERIES), "backups": jobs.list_backups(),
            "backup_dir": str(jobs.backup_dir()), "last_backup": db.get_setting("last_backup"), "last_backup_ok": db.get_setting("last_backup_ok"),
            "retention": {"receipts_days": config.RECEIPT_RETENTION_DAYS, "audit_days": config.AUDIT_RETENTION_DAYS, "chat_days": config.CHAT_RETENTION_DAYS},
            "smtp_configured": smtp_configured(), "can_edit": user["role"] == "ADMIN", "lan_urls": lan_ips()}


class AISettingsIn(BaseModel):
    chat_model: str
    embed_model: str
    temperature: float = 0.2
    max_tokens: int = 400
    backup_dir: str | None = None


@router.put("/settings/ai")
async def put_ai(request: Request, user=Depends(ADMIN)):
    d = await body(request, AISettingsIn)
    if not (0 <= d.temperature <= 1.5) or not (50 <= d.max_tokens <= 2000):
        raise HTTPException(422, "Temperature must be 0–1.5 and max tokens 50–2000.")
    old_embed = llm.settings()["embed_model"]
    db.set_setting("chat_model", d.chat_model.strip())
    db.set_setting("embed_model", d.embed_model.strip())
    db.set_setting("temperature", d.temperature)
    db.set_setting("max_tokens", d.max_tokens)
    if d.backup_dir:
        db.set_setting("backup_dir", d.backup_dir.strip())
    llm.status(force=True)
    if old_embed != d.embed_model.strip():
        db.x("UPDATE designs SET embedding=NULL")       # re-index lazily with the new embedding model
    audit(user["user_id"], "AI_SETTINGS_CHANGED", f"chat={d.chat_model} embed={d.embed_model} temp={d.temperature}")
    return {"ok": True, "status": llm.status(force=True)}


# ------------------------------------------------------------------ simple model chooser + installer (UC-20)
@router.get("/settings/models")
async def get_models(user=Depends(OWNER_OR_ADMIN)):
    s = llm.settings()
    inst = models.installed()
    names = [m["name"] for m in inst["models"]]
    embed_ok = any(models.same_model(n, s["embed_model"]) for n in names)
    chat_ok = any(models.same_model(n, s["chat_model"]) for n in names)
    return {"running": inst["running"], "forced_fallback": config.FORCE_FALLBACK, "current": s["chat_model"], "current_installed": chat_ok,
            "chat_models": [m for m in inst["models"] if not m["embedding"]],
            "embed": {"name": s["embed_model"], "installed": embed_ok, "size": models.EMBED_RECOMMENDED["size"]},
            "recommended": [{**r, "installed": any(models.same_model(n, r["name"]) for n in names)} for r in models.RECOMMENDED],
            "advanced": {"temperature": s["temperature"], "max_tokens": s["max_tokens"]},
            "pulls": models.pulls(), "can_edit": user["role"] == "ADMIN",
            "allow_cloud": models.cloud_allowed(), "current_cloud": llm.is_cloud_name(s["chat_model"]), "last": llm.last_problem()}


@router.post("/settings/quick-test")
async def quick_test(user=Depends(OWNER_OR_ADMIN)):
    """Sends one short question to the chosen model and shows the reply or the exact error (no guessing)."""
    import time as _t
    if not llm.available():
        return {"ok": False, "error": "The chosen model is not ready: Ollama isn't running, or the model isn't installed / allowed.", "ms": 0}
    t0 = _t.time()
    try:
        reply = await llm.generate("You are the friendly receptionist of a nail salon.", "A client asks: can you recommend a nail design for a wedding? Answer in one sentence.", max_tokens=200)
        return {"ok": True, "reply": reply, "ms": int((_t.time() - t0) * 1000), "model": llm.settings()["chat_model"]}
    except OSError as e:
        return {"ok": False, "error": str(e), "ms": int((_t.time() - t0) * 1000), "model": llm.settings()["chat_model"]}


class ChooseModelIn(BaseModel):
    chat_model: str


@router.put("/settings/model")
async def choose_model(request: Request, user=Depends(ADMIN)):
    d = await body(request, ChooseModelIn)
    inst = models.installed()
    m = next((m for m in inst["models"] if models.same_model(m["name"], d.chat_model)), None)
    if not m:
        raise HTTPException(422, f"{d.chat_model} is not installed on this laptop. Install it first.")
    if m["cloud"] and not models.cloud_allowed():
        raise HTTPException(422, "Cloud models are switched off. Tick 'Allow cloud models' first, or choose a local model.")
    if m["embedding"]:
        raise HTTPException(422, "That is a search (embedding) model, not a chat model.")
    old = llm.settings()["chat_model"]
    db.set_setting("chat_model", m["name"])
    llm.status(force=True)
    audit(user["user_id"], "AI_MODEL_CHANGED", f"{old} -> {m['name']}")
    return {"ok": True, "current": m["name"]}


class AllowCloudIn(BaseModel):
    allow: bool


@router.put("/settings/allow-cloud")
async def allow_cloud(request: Request, user=Depends(ADMIN)):
    """Prototype/demo switch. Off = SRS behaviour (local only). If switched off while a cloud model is in use,
    the assistant falls back to the first installed local model, or to basic mode."""
    d = await body(request, AllowCloudIn)
    db.set_setting("allow_cloud", "1" if d.allow else "0")
    note = ""
    if not d.allow and llm.uses_cloud():
        local = [m for m in models.installed()["models"] if not m["cloud"] and not m["embedding"]]
        if local:
            db.set_setting("chat_model", local[0]["name"])
            note = f" The assistant now uses {local[0]['name']}."
        else:
            db.set_setting("chat_model", config.CHAT_MODEL)
            note = " No local model is installed, so the assistant uses basic mode until you install one."
    llm.status(force=True)
    audit(user["user_id"], "AI_CLOUD_" + ("ALLOWED" if d.allow else "BLOCKED"), note.strip())
    return {"ok": True, "message": ("Cloud models allowed." if d.allow else "Cloud models switched off.") + note}


class AdvancedIn(BaseModel):
    temperature: float = 0.2
    max_tokens: int = 400


@router.put("/settings/model-advanced")
async def model_advanced(request: Request, user=Depends(ADMIN)):
    d = await body(request, AdvancedIn)
    if not (0 <= d.temperature <= 1.5) or not (50 <= d.max_tokens <= 2000):
        raise HTTPException(422, "Temperature must be 0–1.5 and max tokens 50–2000.")
    db.set_setting("temperature", d.temperature)
    db.set_setting("max_tokens", d.max_tokens)
    audit(user["user_id"], "AI_SETTINGS_CHANGED", f"temp={d.temperature} max_tokens={d.max_tokens}")
    return {"ok": True}


@router.get("/settings/library")
async def library(request: Request, user=Depends(ADMIN)):
    import asyncio
    q = request.query_params.get("q", "")[:60]
    res = await asyncio.to_thread(models.search_library, q)
    names = [m["name"] for m in models.installed()["models"]]
    for r in res["results"]:
        r["installed_sizes"] = [sz for sz in r["sizes"] if any(models.same_model(n, f"{r['name']}:{sz}") for n in names)]
        r["installed"] = bool(r["installed_sizes"]) or any(n.split(":")[0] == r["name"] for n in names)
    return res


class PullIn(BaseModel):
    name: str


@router.post("/settings/pull")
async def pull(request: Request, user=Depends(ADMIN)):
    d = await body(request, PullIn)
    name = d.name.strip().lower()
    if not models.valid_name(name):
        raise HTTPException(422, "Model names look like qwen2.5:7b or llama3.2:3b.")
    if llm.is_cloud_name(name) and not models.cloud_allowed():
        raise HTTPException(422, "Cloud models are switched off. Tick 'Allow cloud models' first.")
    if not models.installed()["running"]:
        raise HTTPException(409, "Ollama is not running on this laptop. Install it from ollama.com/download and open it, then try again.")
    audit(user["user_id"], "AI_MODEL_INSTALL", name)
    return models.start_pull(name)


@router.get("/settings/pulls")
async def pull_progress(user=Depends(OWNER_OR_ADMIN)):
    return models.pulls()


@router.post("/settings/test-model")
async def test_model(user=Depends(OWNER_OR_ADMIN)):
    """Runs the 20-message booking test set against the current model and prompt."""
    res = await ai.run_test_set()
    audit(user["user_id"], "MODEL_TESTED", f"{res['passed']}/{res['total']} llm={res['llm']}")
    return res


@router.get("/settings/whitelist")
async def get_whitelist(user=Depends(OWNER_OR_ADMIN)):
    return [{"query_id": k, "description": v[0], "params": v[1], "roles": ["OWNER"], "read_only": True} for k, v in whitelist.QUERIES.items()]


@router.get("/settings/prompts/{name}")
async def prompt_versions(name: str, user=Depends(OWNER_OR_ADMIN)):
    if name not in DEFAULTS:
        raise HTTPException(404, "Unknown prompt")
    return db.q("SELECT id, name, version, system_text, active, test_result, created_at FROM prompt_templates WHERE name=? ORDER BY version DESC", (name,))


class PromptIn(BaseModel):
    system_text: str


@router.post("/settings/prompts/{name}")
async def new_prompt_version(name: str, request: Request, user=Depends(ADMIN)):
    """FR-ADM-04: a new version is activated only if it passes the test set (≥ 90 %)."""
    if name not in DEFAULTS:
        raise HTTPException(404, "Unknown prompt")
    d = await body(request, PromptIn)
    text = d.system_text.strip()
    import re
    required = set(re.findall(r"\{(\w+)\}", DEFAULTS[name]))
    present = set(re.findall(r"\{(\w+)\}", text))
    if not required <= present:
        raise HTTPException(422, f"The prompt must keep these placeholders: {', '.join('{' + p + '}' for p in sorted(required - present))}")
    ver = (db.q("SELECT MAX(version) v FROM prompt_templates WHERE name=?", (name,), one=True)["v"] or 0) + 1
    pid = db.x("INSERT INTO prompt_templates(name,version,system_text,active,created_by,created_at) VALUES(?,?,?,?,?,?)",
               (name, ver, text, 0, user["user_id"], db.iso(db.now())))
    if not llm.available():
        db.x("UPDATE prompt_templates SET test_result=? WHERE id=?", ("not tested – Ollama not running", pid))
        audit(user["user_id"], "PROMPT_SAVED_UNTESTED", f"{name} v{ver}")
        return {"version": ver, "activated": False, "message": "Saved, but not activated: the local model is not running, so the test set cannot run."}
    if name == "booking_extract":
        res = await ai.run_test_set(text)
        ok = res["rate"] >= 0.9
        result = f"{res['passed']}/{res['total']} passed"
    else:
        try:
            ai.prompt  # noqa: B018
            sample = text.format(**{p: "test" for p in required})
            out = await llm.generate(sample, "Test.", max_tokens=60)
            ok, result = bool(out), "smoke test " + ("passed" if out else "failed")
        except (KeyError, IndexError, ValueError, OSError) as e:
            ok, result = False, f"smoke test failed: {e}"
    db.x("UPDATE prompt_templates SET test_result=? WHERE id=?", (result, pid))
    if ok:
        db.x("UPDATE prompt_templates SET active=0 WHERE name=?", (name,))
        db.x("UPDATE prompt_templates SET active=1 WHERE id=?", (pid,))
    audit(user["user_id"], "PROMPT_VERSION", f"{name} v{ver}: {result}; activated={ok}")
    return {"version": ver, "activated": ok, "message": result}


@router.post("/settings/prompts/{name}/activate/{version}")
async def activate_version(name: str, version: int, user=Depends(ADMIN)):
    row = db.q("SELECT * FROM prompt_templates WHERE name=? AND version=?", (name, version), one=True)
    if not row:
        raise HTTPException(404, "Version not found")
    if row["version"] != 1 and not (row["test_result"] or "").startswith(("20/", "19/", "18/", "smoke test passed")):
        raise HTTPException(422, "Only versions that passed their test (or version 1, the default) can be activated.")
    db.x("UPDATE prompt_templates SET active=0 WHERE name=?", (name,))
    db.x("UPDATE prompt_templates SET active=1 WHERE id=?", (row["id"],))
    audit(user["user_id"], "PROMPT_ROLLBACK", f"{name} v{version}")
    return {"ok": True}


@router.post("/backups/run")
async def backup_now(user=Depends(ADMIN)):
    return jobs.run_backup(user["user_id"])


class RestoreIn(BaseModel):
    name: str
    confirm: bool = False


@router.post("/backups/restore")
async def restore(request: Request, user=Depends(ADMIN)):
    d = await body(request, RestoreIn)
    if not d.confirm:
        raise HTTPException(422, "Please confirm the restore.")
    try:
        return jobs.restore_backup(d.name, user["user_id"])
    except FileNotFoundError:
        raise HTTPException(404, "Backup not found")
