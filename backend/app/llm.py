"""LLMClient – the ONLY code that talks to the local Ollama server (SRS Figure 27, NFR-MNT-01).

Moving to a cloud GPU VM or an on-premise server later only means changing OLLAMA_URL.
If Ollama is not running, `available()` is False and the AI Orchestrator uses rule-based
fallbacks so that booking and search keep working (FR-AI-07, NFR-REL-02).
"""
import asyncio
import hashlib
import json
import math
import re
import time
import urllib.error
import urllib.request

from . import config, db

FALLBACK_EMBED_ID = "fallback-hash-v1"
_status_cache = {"t": 0.0, "value": None}
_sem: asyncio.Semaphore | None = None


def _semaphore() -> asyncio.Semaphore:
    """One LLM request at a time; extra requests queue (NFR-PERF-04)."""
    global _sem
    if _sem is None:
        _sem = asyncio.Semaphore(1)
    return _sem


def settings() -> dict:
    return {
        "chat_model": db.get_setting("chat_model", config.CHAT_MODEL),
        "embed_model": db.get_setting("embed_model", config.EMBED_MODEL),
        "temperature": float(db.get_setting("temperature", 0.2)),
        "max_tokens": int(db.get_setting("max_tokens", 400)),
    }


def _http(path: str, payload: dict | None = None, timeout: float | None = None):
    url = config.OLLAMA_URL.rstrip("/") + path
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"},
                                 method="POST" if payload is not None else "GET")
    # Ollama is on localhost: never send it through a proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout or config.LLM_TIMEOUT) as r:
        return json.loads(r.read().decode())


def status(force: bool = False) -> dict:
    if config.FORCE_FALLBACK:
        return {"reachable": False, "models": [], "chat_ready": False, "embed_ready": False, "forced_fallback": True}
    if not force and _status_cache["value"] and time.time() - _status_cache["t"] < 20:
        return _status_cache["value"]
    s = settings()
    try:
        tags = _http("/api/tags", timeout=3)
        names = [m.get("name", "") for m in tags.get("models", [])]

        def present(model):
            if model in names or model + ":latest" in names:
                return True
            return ":" not in model and any(n.split(":")[0] == model for n in names)
        value = {"reachable": True, "models": names, "chat_ready": present(s["chat_model"]),
                 "embed_ready": present(s["embed_model"]), "forced_fallback": False}
    except (urllib.error.URLError, OSError, ValueError):
        value = {"reachable": False, "models": [], "chat_ready": False, "embed_ready": False, "forced_fallback": False}
    _status_cache.update(t=time.time(), value=value)
    return value


def is_cloud_name(name: str) -> bool:
    tag = name.split(":")[-1] if ":" in name else ""
    return tag == "cloud" or tag.endswith("-cloud") or name.endswith("-cloud")


def uses_cloud() -> bool:
    """True when the chosen chat model runs on Ollama's cloud (allowed only when the admin ticks 'Allow cloud models')."""
    return is_cloud_name(settings()["chat_model"])


def available() -> bool:
    return status()["chat_ready"]


def embed_available() -> bool:
    return status()["embed_ready"]


class LLMError(OSError):
    """The model answered with an error or an unusable reply. Subclass of OSError so every caller falls back safely."""


_last = {"error": None, "at": None, "ok_at": None}


def note_problem(msg: str):
    """Remembers the latest AI problem so the System Admin page can show it instead of failing silently."""
    _last.update(error=msg[:300], at=db.iso(db.now()))


def last_problem() -> dict:
    return dict(_last)


def _clean(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()   # "thinking" models (qwen3, deepseek-r1) add hidden reasoning


async def generate(system: str, user: str, json_mode: bool = False, max_tokens: int | None = None, ctx: int | None = None) -> str:
    s = settings()
    budget = max_tokens or s["max_tokens"]
    payload = {"model": s["chat_model"], "stream": False, "think": False,      # answer directly – no hidden reasoning
               "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
               "options": {"temperature": s["temperature"], "num_predict": budget}}
    if json_mode:
        payload["format"] = "json"
    if ctx:
        payload["options"]["num_ctx"] = ctx      # room for the salon facts + conversation (Ollama's default window can be 2048)

    async def call():
        try:
            return await asyncio.to_thread(_http, "/api/chat", payload)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code == 400 and "think" in detail.lower() and "think" in payload:
                payload.pop("think")              # this model doesn't accept the think switch – ask again without it
                return await call()
            hint = " – run  ollama signin  on this laptop" if e.code in (401, 403) else ""
            raise LLMError(f"Ollama error {e.code}: {detail}{hint}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise LLMError(f"Could not reach the model ({e.__class__.__name__}: {e})") from None

    try:
        async with _semaphore():
            res = await call()
            if res.get("error"):
                raise LLMError(f"Ollama error: {res['error']}")
            msg = res.get("message") or {}
            text = _clean(msg.get("content", ""))
            if not text and (msg.get("thinking") or res.get("done_reason") == "length"):
                # the model spent its whole budget on hidden reasoning – give it more room and ask once more
                payload["options"]["num_predict"] = max(2048, budget * 4)
                res = await call()
                msg = res.get("message") or {}
                text = _clean(msg.get("content", ""))
        if not text:
            raise LLMError("The model returned an empty reply" + (" (it used all its tokens on hidden reasoning)" if msg.get("thinking") else ""))
        _last["ok_at"] = db.iso(db.now())
        return text
    except LLMError as e:
        note_problem(str(e))
        raise


async def embed(text: str) -> tuple[list[float], str]:
    """Returns (vector, model_id). Uses Ollama's embedding model, or a local hashing fallback."""
    if embed_available():
        s = settings()
        try:
            async with _semaphore():
                try:
                    res = await asyncio.to_thread(_http, "/api/embed", {"model": s["embed_model"], "input": text})
                    vec = res["embeddings"][0]
                except (urllib.error.HTTPError, KeyError):
                    res = await asyncio.to_thread(_http, "/api/embeddings", {"model": s["embed_model"], "prompt": text})
                    vec = res["embedding"]
            return normalise(vec), s["embed_model"]
        except (urllib.error.URLError, OSError, ValueError):
            pass
    return fallback_embed(text), FALLBACK_EMBED_ID


# ---------- fallback embedding: hashed bag of words with a small salon thesaurus ----------
_THESAURUS = {
    "pastel": "soft light pale", "soft": "pastel light subtle", "wedding": "elegant bridal formal pearl nude",
    "bridal": "wedding elegant", "elegant": "classy wedding nude pearl", "office": "nude subtle short simple neutral",
    "work": "office simple neutral", "party": "glitter bold chrome sparkle", "glitter": "sparkle party shimmer",
    "sparkle": "glitter shimmer", "chrome": "metallic mirror shine", "metallic": "chrome", "pearl": "white shimmer elegant",
    "nude": "neutral beige natural elegant", "natural": "nude neutral simple", "simple": "minimal natural",
    "minimal": "simple subtle", "floral": "flower spring", "flower": "floral", "cute": "kawaii pastel fun",
    "bold": "bright dark party", "dark": "bold black", "red": "bold classic", "pink": "rose blush pastel",
    "blush": "pink soft", "lilac": "purple lavender pastel", "purple": "lilac", "blue": "ocean", "green": "emerald",
    "emerald": "green", "christmas": "red festive", "raya": "festive green elegant", "cny": "red festive gold",
    "festive": "party", "gold": "metallic festive", "french": "tip classic white", "ombre": "gradient", "short": "short",
    "long": "long", "summer": "bright beach", "holiday": "beach summer", "date": "pink romantic",
    "pengantin": "wedding", "kahwin": "wedding", "婚礼": "wedding", "粉色": "pink", "淡": "pastel",
}


def _tokens(text: str) -> list[str]:
    text = text.lower()
    toks = re.findall(r"[a-z]+|[一-鿿]{1,2}", text)
    out = []
    for t in toks:
        out.append(t)
        out.extend(_THESAURUS.get(t, "").split())
    return out


def fallback_embed(text: str, dim: int = 384) -> list[float]:
    vec = [0.0] * dim
    for t in _tokens(text):
        h = int(hashlib.md5(t.encode()).hexdigest(), 16)
        vec[h % dim] += 1.0 if (h >> 9) & 1 else -1.0
    return normalise(vec)


def normalise(v: list[float]) -> list[float]:
    n = math.sqrt(sum(a * a for a in v)) or 1.0
    return [a / n for a in v]


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    return sum(x * y for x, y in zip(a, b))
