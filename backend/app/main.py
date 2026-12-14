"""MOSN Local LLM-Powered Salon Assistant – FastAPI application entry point."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import ai, config, db, jobs, seed
from . import routes_admin, routes_auth, routes_booking, routes_messages, routes_owner, routes_records

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app):
    db.init_db()
    if seed.is_empty():
        seed.seed(history=os.environ.get("MOSN_SAMPLE_HISTORY") == "1")
    elif not db.get_setting("clean_start_done"):
        seed.clean()             # v1.5: data from older versions starts clean once, so the demo has no past entries
    if not db.get_setting("names_v2_done"):
        seed.rename_demo_people()   # v1.10: demo people are the Group D members
    if not db.get_setting("names_v3_done"):
        seed.rename_demo_client_v3()   # v1.11: login-page demo client is Aisya Daamia
    if not db.get_setting("names_v4_done"):
        seed.remove_nur_aisya_v4()     # v1.12: Nur A'isya removed
    ai.seed_prompts()
    task = asyncio.create_task(jobs.scheduler_loop())
    yield
    task.cancel()


app = FastAPI(title="MOSN Salon Assistant API", version="1.0.0", lifespan=lifespan)

for r in (routes_auth, routes_booking, routes_records, routes_messages, routes_owner, routes_admin):
    app.include_router(r.router)


class SecurityHeaders:
    """Basic browser hardening for every response."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        is_api = scope["path"].startswith("/api/")

        async def _send(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                headers += [(b"x-content-type-options", b"nosniff"), (b"x-frame-options", b"DENY"),
                            (b"referrer-policy", b"no-referrer")]
                if is_api:
                    headers.append((b"cache-control", b"no-store"))
                else:   # everything is served from this laptop – no third-party scripts, fonts or trackers
                    headers.append((b"content-security-policy", b"default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
                                                                b"script-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'"))
                message["headers"] = headers
            await send(message)
        await self.app(scope, receive, _send)


app.add_middleware(SecurityHeaders)

if (config.STATIC_DIR / "assets").exists():
    app.mount("/assets", StaticFiles(directory=config.STATIC_DIR / "assets"), name="assets")


@app.get("/")
async def index():
    return FileResponse(config.STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
async def manifest():
    return JSONResponse({"name": "MOSN Nails", "short_name": "MOSN", "start_url": "/", "display": "standalone",
                         "background_color": "#ffffff", "theme_color": "#1f2937",
                         "icons": [{"src": "/assets/icon.svg", "sizes": "any", "type": "image/svg+xml"}]})


@app.get("/{path:path}")
async def spa(path: str):
    if path.startswith("api/"):
        raise HTTPException(404, "Not found")
    return FileResponse(config.STATIC_DIR / "index.html", headers={"Cache-Control": "no-cache"})
