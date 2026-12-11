"""Central configuration. Values can be overridden with environment variables or a .env file."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent          # backend/
ROOT_DIR = BASE_DIR.parent                                  # project root


def _load_env_file():
    env = ROOT_DIR / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


_load_env_file()

DATA_DIR = Path(os.environ.get("MOSN_DATA_DIR", ROOT_DIR / "data"))
DB_PATH = DATA_DIR / "mosn.db"
FILES_DIR = DATA_DIR / "files"            # encrypted receipts and visit photos
DESIGNS_DIR = DATA_DIR / "designs"        # catalogue photos (business images, not personal data)
CERT_DIR = DATA_DIR / "certs"
BACKUP_DIR = Path(os.environ.get("MOSN_BACKUP_DIR", ROOT_DIR / "backups"))
STATIC_DIR = Path(__file__).resolve().parent / "static"

# Local LLM (Ollama) – reached on localhost only
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
CHAT_MODEL = os.environ.get("MOSN_CHAT_MODEL", "qwen2.5:7b")
EMBED_MODEL = os.environ.get("MOSN_EMBED_MODEL", "nomic-embed-text")
LLM_TIMEOUT = float(os.environ.get("MOSN_LLM_TIMEOUT", "90"))
FORCE_FALLBACK = os.environ.get("MOSN_AI_FALLBACK", "0") == "1"   # skip Ollama entirely (testing)

# Business rules from the SRS
SESSION_HOURS = 8                 # NFR-SEC-02
LOCK_AFTER_FAILS = 5              # FR-USR-05
LOCK_MINUTES = 15
ACTIVATION_HOURS = 48             # FR-USR-04
HOLD_HOURS = 24                   # FR-BKG-03
QUOTE_HOURS = 48                  # FR-DEP-04
DEFAULT_DEPOSIT = 30.0            # FR-DEP-01
MAX_UPLOAD_MB = 5                 # FR-DEP-02
RECEIPT_RETENTION_DAYS = 90       # FR-DEP-05
AUDIT_RETENTION_DAYS = 365
CHAT_RETENTION_DAYS = 30
BACKUPS_TO_KEEP = 14
REMINDER_HOUR = 9
BACKUP_HOUR = 2
SLOT_STEP_MIN = 30
TIMEZONE_OFFSET_HOURS = int(os.environ.get("MOSN_TZ_OFFSET", "8"))   # Malaysia (UTC+8)

# Optional email (SMTP). When not set, messages are delivered in-app only.
SMTP_HOST = os.environ.get("SMTP_HOST", "")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
SMTP_FROM = os.environ.get("SMTP_FROM", SMTP_USER or "MOSN Nails <no-reply@mosn.local>")

SALON_NAME = os.environ.get("MOSN_SALON_NAME", "MOSN Nails")
PAYMENT_DETAILS = os.environ.get("MOSN_PAYMENT_DETAILS", "DuitNow / bank transfer to MOSN Nails – Maybank 5141 xxxx xxxx")

for d in (DATA_DIR, FILES_DIR, DESIGNS_DIR, BACKUP_DIR):
    d.mkdir(parents=True, exist_ok=True)
