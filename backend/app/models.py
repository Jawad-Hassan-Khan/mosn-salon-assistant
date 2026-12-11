"""Model manager for the System Admin settings page (UC-20, FR-ADM-01).

* lists the models installed in Ollama on this laptop,
* searches the public model library at ollama.com/search,
* installs ("pulls") a model into the laptop's Ollama and reports progress.

By default only local models may be selected. Models tagged "cloud" run on Ollama's servers, so salon data
leaves the laptop, which the SRS privacy requirement does not allow (Section 3.1). For a faster prototype demo
the System Admin can tick "Allow cloud models"; the app then shows a clear warning wherever a cloud model is in use.
"""
import html
import os
import json
import re
import threading
import time
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from . import config, llm

LIBRARY_URL = os.environ.get("MOSN_LIBRARY_URL", "https://ollama.com/search")   # env override is only for automated tests

# A short list that works well for this app on an ordinary laptop (shown first, so the marker/owner does not have to search).
RECOMMENDED = [
    {"name": "qwen2.5:7b", "label": "Qwen 2.5 – 7B", "size": "4.7 GB", "note": "Default in the SRS. Best English / BM / 中文 quality. 16 GB RAM laptop."},
    {"name": "qwen2.5:3b", "label": "Qwen 2.5 – 3B", "size": "1.9 GB", "note": "Faster, for 8 GB RAM laptops. Slightly weaker answers."},
    {"name": "llama3.2:3b", "label": "Llama 3.2 – 3B", "size": "2.0 GB", "note": "Fast alternative, strongest in English."},
]
EMBED_RECOMMENDED = {"name": "nomic-embed-text", "size": "274 MB"}

CAPS = {"tools", "vision", "thinking", "embedding", "cloud", "audio", "code", "insert"}
SIZE_RE = re.compile(r"^(e?\d+(\.\d+)?[bmBM]|\d+x\d+(\.\d+)?b)$")
PULLS_RE = re.compile(r"^\d+(\.\d+)?[KMB]?$")


# ------------------------------------------------------------------ installed models
def is_cloud(m: dict) -> bool:
    name = m.get("name", "")
    return bool(m.get("remote_host") or m.get("remote_model")) or llm.is_cloud_name(name)


def is_embedding(m: dict) -> bool:
    d = m.get("details") or {}
    fams = [d.get("family") or ""] + list(d.get("families") or [])
    return "embed" in m.get("name", "") or any("bert" in (f or "") for f in fams)


def installed() -> dict:
    """{'running': bool, 'models': [...]} straight from the laptop's Ollama (/api/tags)."""
    try:
        tags = llm._http("/api/tags", timeout=4)
    except Exception:   # noqa: BLE001 – Ollama not running / not installed
        return {"running": False, "models": []}
    out = []
    for m in tags.get("models", []):
        d = m.get("details") or {}
        out.append({"name": m.get("name", ""), "size_gb": round((m.get("size") or 0) / 1e9, 1),
                    "params": d.get("parameter_size") or "", "family": d.get("family") or "",
                    "cloud": is_cloud(m), "embedding": is_embedding(m)})
    out.sort(key=lambda x: x["name"])
    return {"running": True, "models": out}


def same_model(a: str, b: str) -> bool:
    norm = lambda s: s if ":" in s else s + ":latest"   # noqa: E731
    return norm(a.strip()) == norm(b.strip())


# ------------------------------------------------------------------ ollama.com library search
class _LibraryParser(HTMLParser):
    """Reads the ollama.com/search page. Uses the page's x-test-* markers when present and falls back to
    recognising the text (sizes like '7b', capability words, pull counts) so small layout changes don't break it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.results, self.cur, self.mark = [], None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        href = a.get("href") or ""
        m = re.fullmatch(r"/library/([\w.\-]+)", href)
        if tag == "a" and m:
            name = m.group(1)
            if not self.cur or self.cur["name"] != name:
                self.cur = {"name": name, "description": "", "capabilities": [], "sizes": [], "pulls": ""}
                self.results.append(self.cur)
        self.mark = None
        for k in a:
            if k.startswith("x-test-"):
                self.mark = k[7:]

    def handle_data(self, data):
        if not self.cur:
            return
        t = " ".join(data.split())
        if not t:
            return
        c = self.cur
        low = t.lower()
        if self.mark == "capability" or (low in CAPS and self.mark in (None, "capability")):
            if low not in c["capabilities"]:
                c["capabilities"].append(low)
        elif self.mark == "size" or (SIZE_RE.match(t) and self.mark is None):
            if low not in c["sizes"]:
                c["sizes"].append(low)
        elif self.mark == "pull-count" or (PULLS_RE.match(t) and not c["pulls"] and self.mark is None):
            c["pulls"] = t
        elif self.mark in (None, "description") and not c["description"] and len(t) > 25 and " " in t and t != c["name"]:
            c["description"] = t

    def handle_endtag(self, tag):
        self.mark = None


def parse_library(page: str) -> list[dict]:
    p = _LibraryParser()
    p.feed(page)
    seen, out = set(), []
    for r in p.results:
        if r["name"] in seen:
            continue
        seen.add(r["name"])
        r["description"] = html.unescape(r["description"])
        r["cloud_only"] = "cloud" in r["capabilities"] and not r["sizes"]
        r["embedding"] = "embedding" in r["capabilities"]
        out.append(r)
    return out


def search_library(q: str) -> dict:
    url = LIBRARY_URL + ("?" + urllib.parse.urlencode({"q": q.strip()}) if q.strip() else "")
    req = urllib.request.Request(url, headers={"User-Agent": "MOSN-Salon-Assistant/1.1 (+local model installer)", "Accept": "text/html"})
    try:
        with urllib.request.urlopen(req, timeout=12) as r:
            page = r.read().decode("utf-8", "replace")
    except Exception as e:   # noqa: BLE001
        return {"ok": False, "results": [], "url": url,
                "error": f"Could not reach ollama.com ({e.__class__.__name__}). Check the laptop's internet connection, or install by name below."}
    results = parse_library(page)
    return {"ok": True, "results": results[:30], "url": url,
            "error": None if results else "ollama.com answered but no models could be read from the page. Install by name below."}


# ------------------------------------------------------------------ installing (pulling) models
_pulls: dict[str, dict] = {}
_lock = threading.Lock()
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._\-/]*(:[a-z0-9._\-]+)?$")


def valid_name(name: str) -> bool:
    return bool(NAME_RE.match(name.strip().lower())) and len(name) <= 100


def pulls() -> list[dict]:
    with _lock:
        now = time.time()
        for k in [k for k, v in _pulls.items() if v["done"] and now - v["finished"] > 600]:
            _pulls.pop(k)                       # forget finished downloads after 10 minutes
        return [dict(v) for v in _pulls.values()]


def start_pull(name: str) -> dict:
    name = name.strip().lower()
    with _lock:
        cur = _pulls.get(name)
        if cur and not cur["done"]:
            return dict(cur)
        _pulls[name] = {"name": name, "status": "starting", "percent": 0, "completed": 0, "total": 0,
                        "done": False, "ok": False, "error": None, "started": time.time(), "finished": 0}
    threading.Thread(target=_pull_worker, args=(name,), daemon=True).start()
    return dict(_pulls[name])


def _update(name, **kw):
    with _lock:
        _pulls[name].update(kw)


def _pull_worker(name: str):
    layers: dict[str, tuple[int, int]] = {}
    url = config.OLLAMA_URL.rstrip("/") + "/api/pull"
    req = urllib.request.Request(url, data=json.dumps({"model": name, "name": name, "stream": True}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # Ollama is local; it downloads by itself
    try:
        with opener.open(req, timeout=60 * 60 * 3) as r:
            for raw in r:
                line = raw.decode("utf-8", "replace").strip()
                if not line:
                    continue
                ev = json.loads(line)
                if ev.get("error"):
                    raise RuntimeError(ev["error"])
                if ev.get("digest") and ev.get("total"):
                    layers[ev["digest"]] = (int(ev.get("completed") or 0), int(ev["total"]))
                done = sum(c for c, _ in layers.values())
                total = sum(t for _, t in layers.values())
                _update(name, status=ev.get("status", ""), completed=done, total=total,
                        percent=round(done * 100 / total) if total else 0)
                if ev.get("status") == "success":
                    break
        _update(name, status="installed", percent=100, done=True, ok=True, finished=time.time())
    except Exception as e:   # noqa: BLE001
        msg = str(e)
        if "unauthorized" in msg.lower() or "401" in msg or "sign in" in msg.lower() or "signin" in msg.lower():
            msg = "Cloud models need an Ollama account: open a terminal on this laptop, run  ollama signin  once, then try again."
        elif "file does not exist" in msg or "not found" in msg.lower():
            msg = f"'{name}' was not found on ollama.com. Check the name and size (e.g. qwen2.5:7b)."
        elif isinstance(e, OSError) and "Connection refused" in msg:
            msg = "Ollama is not running on this laptop. Open the Ollama app and try again."
        _update(name, status="failed", done=True, ok=False, error=msg, finished=time.time())
    llm.status(force=True)


def cloud_allowed() -> bool:
    from . import db
    return db.get_setting("allow_cloud", "0") in ("1", 1, True, "true")
