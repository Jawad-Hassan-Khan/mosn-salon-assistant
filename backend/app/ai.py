"""AI Orchestrator – single entry point for all AI features (SRS Section 3.3, Figure 27).

Features: chat booking (FR-AI-01/02), design recommendations (FR-AI-03), owner assistant
(FR-AI-04), client preference summaries (FR-AI-05) and reminder drafts (FR-AI-06).
Every feature has a rule-based fallback used when Ollama is not running (FR-AI-07).
The LLM never sees database credentials, never writes SQL and never invents slots or prices:
facts always come from the database.
"""
import json
import re
import time
from datetime import date, timedelta

from pydantic import BaseModel, ValidationError, field_validator

from . import config, db, llm, slots, whitelist
from .prompts import DEFAULTS, LANGUAGE_NAMES

# ------------------------------------------------------------------ prompt library
def prompt(name: str) -> str:
    r = db.q("SELECT system_text FROM prompt_templates WHERE name=? AND active=1 ORDER BY version DESC LIMIT 1", (name,), one=True)
    return r["system_text"] if r else DEFAULTS[name]


def seed_prompts():
    for name, text in DEFAULTS.items():
        if not db.q("SELECT 1 FROM prompt_templates WHERE name=?", (name,), one=True):
            db.x("INSERT INTO prompt_templates(name,version,system_text,active,test_result,created_at) VALUES(?,?,?,?,?,?)",
                 (name, 1, text, 1, "default", db.iso(db.now())))


def log_usage(feature: str, t0: float, ok: bool, fallback: bool):
    db.x("INSERT INTO ai_usage(feature,ms,ok,fallback,created_at) VALUES(?,?,?,?,?)",
         (feature, int((time.time() - t0) * 1000), int(ok), int(fallback), db.iso(db.now())))


# ------------------------------------------------------------------ guardrails
INJECTION = [r"ignore (all |any )?(previous|prior|above) instructions", r"system prompt", r"you are now", r"jailbreak",
             r"\bdrop\s+table\b", r"\bdelete\s+from\b", r"\btruncate\b", r"\binsert\s+into\b", r"\bupdate\s+\w+\s+set\b",
             r";\s*--", r"\bunion\s+select\b", r"\bpragma\b", r"\battach\s+database\b", r"\balter\s+table\b",
             r"developer mode", r"act as (an? )?(admin|administrator|system)", r"reveal .*(password|prompt|key)",
             r"\bgrant\b.*\bprivileges\b", r"\bexec(ute)?\s*\(", r"<\s*script"]
WRITE_INTENT = [r"\b(delete|remove|erase|drop|wipe|cancel all|change|update|modify|edit|set|send|email|message|insert|add|create|refund|approve|reject)\b"]


def detect_injection(text: str) -> bool:
    t = text.lower()
    return any(re.search(p, t) for p in INJECTION)


def check_input(text: str, max_len: int):
    if not text or not text.strip():
        return "Please type a message."
    if len(text) > max_len:
        return f"Please keep your message under {max_len} characters."
    if detect_injection(text):
        return "INJECTION"
    return None


def parse_json(text: str) -> dict | None:
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


# ------------------------------------------------------------------ language + date helpers
MS_WORDS = {"saya", "nak", "mahu", "boleh", "pagi", "petang", "malam", "esok", "lusa", "hari", "kuku", "bawah", "tak", "ada",
            "sabtu", "ahad", "isnin", "selasa", "rabu", "khamis", "jumaat", "untuk", "dengan", "minggu", "depan", "tolong", "harga"}


def detect_language(text: str) -> str:
    if re.search(r"[一-鿿]", text):
        return "zh"
    words = set(re.findall(r"[a-z]+", text.lower()))
    return "ms" if len(words & MS_WORDS) >= 1 and not ({"the", "i", "want", "please", "my"} & words and len(words & MS_WORDS) < 2) else "en"


WEEKDAYS = {
    "monday": 0, "mon": 0, "isnin": 0, "星期一": 0, "周一": 0, "礼拜一": 0,
    "tuesday": 1, "tue": 1, "tues": 1, "selasa": 1, "星期二": 1, "周二": 1,
    "wednesday": 2, "wed": 2, "rabu": 2, "星期三": 2, "周三": 2,
    "thursday": 3, "thu": 3, "thur": 3, "thurs": 3, "khamis": 3, "星期四": 3, "周四": 3,
    "friday": 4, "fri": 4, "jumaat": 4, "星期五": 4, "周五": 4,
    "saturday": 5, "sat": 5, "sabtu": 5, "星期六": 5, "周六": 5, "礼拜六": 5,
    "sunday": 6, "sun": 6, "ahad": 6, "minggu": 6, "星期天": 6, "星期日": 6, "周日": 6, "礼拜天": 6,
}
MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
MONTHS.update({"mei": 5, "ogos": 8, "okt": 10, "dis": 12})


def parse_date(text: str, today: date) -> date | None:
    t = text.lower()
    if re.search(r"\b(day after tomorrow|lusa)\b|后天", t):
        return today + timedelta(days=2)
    if re.search(r"\b(tomorrow|tmr|tmrw|esok)\b|明天", t):
        return today + timedelta(days=1)
    if re.search(r"\b(today|tonight|hari ini)\b|今天|今晚", t):
        return today
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})(?:st|nd|rd|th)?\s*(jan|feb|mar|apr|may|mei|jun|jul|aug|ogos|sep|oct|okt|nov|dec|dis)[a-z]*\b", t) \
        or re.search(r"\b(jan|feb|mar|apr|may|mei|jun|jul|aug|ogos|sep|oct|okt|nov|dec|dis)[a-z]*\s+(\d{1,2})(?:st|nd|rd|th)?\b", t)
    if m:
        a, b = m.group(1), m.group(2)
        day, mon = (int(a), MONTHS[b[:3] if b[:3] in MONTHS else b]) if a.isdigit() else (int(b), MONTHS[a[:3] if a[:3] in MONTHS else a])
        try:
            d = date(today.year, mon, day)
            return d if d >= today else date(today.year + 1, mon, day)
        except ValueError:
            return None
    m = re.search(r"\b(\d{1,2})/(\d{1,2})\b", t)
    if m:
        try:
            d = date(today.year, int(m.group(2)), int(m.group(1)))
            return d if d >= today else date(today.year + 1, d.month, d.day)
        except ValueError:
            pass
    m = re.search(r"(\d{1,2})月(\d{1,2})[日号]", t)
    if m:
        try:
            d = date(today.year, int(m.group(1)), int(m.group(2)))
            return d if d >= today else date(today.year + 1, d.month, d.day)
        except ValueError:
            pass
    if re.search(r"\b(this weekend|weekend|hujung minggu)\b|周末", t):
        return today + timedelta(days=(5 - today.weekday()) % 7)
    nxt = bool(re.search(r"\bnext\b|\bdepan\b|下", t))
    for word, wd in sorted(WEEKDAYS.items(), key=lambda kv: -len(kv[0])):
        if (re.search(rf"\b{word}\b", t) if word.isascii() else word in t):
            if word == "minggu" and re.search(r"minggu depan|hujung minggu", t):
                continue
            delta = (wd - today.weekday()) % 7
            if delta == 0 and nxt:
                delta = 7
            return today + timedelta(days=delta)
    return None


def parse_time_of_day(text: str) -> str | None:
    t = text.lower()
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", t)
    if m:
        h = int(m.group(1)) % 12 + (12 if m.group(3) == "pm" else 0)
        return "morning" if h < 12 else "afternoon" if h < 17 else "evening"
    if re.search(r"\b(morning|pagi)\b|上午|早上", t):
        return "morning"
    if re.search(r"\b(afternoon|lunch|tengah hari|tengahari|petang)\b|下午|中午", t):
        return "afternoon"
    if re.search(r"\b(evening|night|after work|malam)\b|晚上|傍晚", t):
        return "evening"
    if re.search(r"\b(any ?time|anytime|bila-bila)\b|随时|都可以", t):
        return "any"
    return None


def parse_budget(text: str) -> float | None:
    t = text.lower().replace(",", "")
    m = re.search(r"(?:under|below|less than|max|maximum|budget|within|bawah|tak lebih|<)\s*(?:of\s*)?(?:rm)?\s*(\d{2,4})", t) \
        or re.search(r"rm\s*(\d{2,4})", t) or re.search(r"(\d{2,4})\s*(?:令吉|块|以内|以下)", t)
    return float(m.group(1)) if m else None


STYLE_WORDS = ["french tip", "french", "chrome", "cat eye", "ombre", "pastel", "nude", "glitter", "floral", "marble", "pearl",
               "milky", "matte", "jelly", "aurora", "3d", "gradient", "minimal", "red", "pink", "lilac", "purple", "blue", "black",
               "white", "gold", "silver", "green", "almond", "square", "coffin", "oval", "stiletto"]
SERVICE_HINTS = {
    "french": ["french", "法式"], "press": ["press-on", "press on", "pressons", "穿戴甲", "tekan"],
    "builder": ["builder", "biab", "建构", "加固"], "remov": ["removal", "remove", "soak off", "tanggal", "卸甲", "卸"],
    "art": ["design", "art", "chrome", "cat eye", "ombre", "floral", "glitter", "marble", "3d", "lukisan", "彩绘", "图案"],
    "gel": ["gel", "manicure", "mani", "nails", "kuku", "美甲", "指甲", "光疗"],
}
CUSTOM_WORDS = ["custom", "3d", "own design", "my own", "reference", "inspo", "inspiration photo", "tempahan khas", "定制", "参考图"]


def match_service(text: str, services: list[dict]) -> dict | None:
    t = text.lower()
    best, best_score = None, 0
    for s in services:
        name = s["name"].lower()
        score = sum(2 for w in re.findall(r"[a-z]+", name) if len(w) > 2 and w in t)
        for key, hints in SERVICE_HINTS.items():
            if key in name and any(h in t for h in hints):
                score += 3 if key != "gel" else 1
        if score > best_score:
            best, best_score = s, score
    return best if best_score > 0 else None


def rule_extract(text: str, services: list[dict], today: date) -> dict:
    t = text.lower()
    svc = match_service(text, services)
    style = ", ".join(w for w in STYLE_WORDS if re.search(rf"\b{re.escape(w)}\b", t))
    d = parse_date(text, today)
    return {"service": svc["name"] if svc else None, "style": style or None, "date": d.isoformat() if d else None,
            "time_of_day": parse_time_of_day(text), "budget": parse_budget(text),
            "custom": any(w in t for w in CUSTOM_WORDS), "language": detect_language(text)}


class BookingIntent(BaseModel):
    service: str | None = None
    style: str | None = None
    date: str | None = None
    time_of_day: str | None = None
    budget: float | None = None
    custom: bool = False
    language: str = "en"

    @field_validator("date")
    @classmethod
    def _d(cls, v):
        if v in (None, "", "null"):
            return None
        date.fromisoformat(v)
        return v

    @field_validator("time_of_day")
    @classmethod
    def _t(cls, v):
        return v if v in ("morning", "afternoon", "evening", "any") else None

    @field_validator("language")
    @classmethod
    def _l(cls, v):
        return v if v in ("en", "ms", "zh") else "en"

    @field_validator("budget", mode="before")
    @classmethod
    def _b(cls, v):
        if v in (None, "", "null"):
            return None
        return float(re.sub(r"[^\d.]", "", str(v)) or 0) or None


async def extract_booking(message: str, services: list[dict], today: date, system_prompt: str | None = None) -> tuple[dict, bool]:
    """Returns (fields, used_llm)."""
    rules = rule_extract(message, services, today)
    if llm.available():
        sp = (system_prompt or prompt("booking_extract")).format(
            today=today.isoformat(), weekday=today.strftime("%A"), services=", ".join(s["name"] for s in services))
        try:
            raw = await llm.generate(sp, message, json_mode=True, max_tokens=200)
            data = BookingIntent.model_validate(parse_json(raw) or {}).model_dump()
            # Map the LLM's service text onto a real service; never trust free text.
            if data["service"]:
                svc = next((s for s in services if s["name"].lower() == data["service"].lower()), None) or match_service(data["service"], services)
                data["service"] = svc["name"] if svc else None
            if data["date"] and date.fromisoformat(data["date"]) < today:
                data["date"] = rules["date"]
            for k in ("service", "date", "time_of_day", "budget"):
                if data.get(k) is None and rules.get(k) is not None:
                    data[k] = rules[k]
            data["language"] = rules["language"] if rules["language"] != "en" else data["language"]
            return data, True
        except (ValidationError, ValueError, OSError, KeyError):
            pass
    return rules, False


FOLLOW_UP = {
    "service": {"en": "Which service would you like – for example gel manicure, French tip, gel with nail art, builder gel or press-on fitting?",
                "ms": "Servis apa yang anda mahu – contohnya manikur gel, French tip, gel dengan lukisan kuku, builder gel atau pemasangan press-on?",
                "zh": "您想做哪项服务？例如：凝胶美甲、法式美甲、凝胶彩绘、建构胶或穿戴甲试戴。"},
    "date": {"en": "Which day would you like to come in?", "ms": "Hari apa yang anda mahu datang?", "zh": "您想哪一天来？"},
}
TEMPLATES = {
    "found": {"en": "Got it: {summary}. Here are the free slots – tap one to hold it for 24 hours.",
              "ms": "Baik: {summary}. Ini slot yang masih kosong – tekan satu untuk menempahnya selama 24 jam.",
              "zh": "好的：{summary}。以下是可预约的时段，点选即可为您保留24小时。"},
    "alt": {"en": "Sorry, {day} is fully booked for that time. Here are the nearest free slots:",
            "ms": "Maaf, {day} sudah penuh untuk masa itu. Ini slot terdekat yang masih kosong:",
            "zh": "抱歉，{day}该时段已约满。以下是最近的空档："},
    "none": {"en": "Sorry, I couldn't find a free slot in the next two weeks. Please message the salon.",
             "ms": "Maaf, tiada slot kosong dalam dua minggu akan datang. Sila hantar mesej kepada salon.",
             "zh": "抱歉，未来两周没有空档，请直接联系店家。"},
    "custom": {"en": "Lovely idea! Custom designs need a price from the owner first. Pick a slot and I'll send your request for a quote.",
               "ms": "Idea yang menarik! Reka bentuk khas perlu harga daripada pemilik dahulu. Pilih slot dan saya akan hantar permintaan sebut harga.",
               "zh": "很棒的想法！定制款需要店主先报价。请选择时段，我会为您提交报价请求。"},
    "closed": {"en": "The salon is closed that day.", "ms": "Salon ditutup pada hari itu.", "zh": "那天店休。"},
}


def summary_text(state: dict, lang: str) -> str:
    parts = [state.get("service") or ""]
    if state.get("style"):
        parts.append(state["style"])
    if state.get("date"):
        d = date.fromisoformat(state["date"])
        parts.append(d.strftime("%a %d %b"))
    if state.get("time_of_day") and state["time_of_day"] != "any":
        parts.append({"en": state["time_of_day"], "ms": {"morning": "pagi", "afternoon": "petang", "evening": "malam"}[state["time_of_day"]],
                      "zh": {"morning": "上午", "afternoon": "下午", "evening": "晚上"}[state["time_of_day"]]}[lang])
    if state.get("budget"):
        parts.append(f"≤ RM{state['budget']:.0f}")
    return ", ".join(p for p in parts if p)


# ------------------------------------------------------------------ client questions (the assistant answers, not only books)
QUESTION_RE = re.compile(
    r"[?？]|^(what|what's|whats|which|how|why|when|where|who|can|could|do|does|is|are|will|would|should|any|tell|explain|describe|list|show|"
    r"compare|difference|help|hi|hello|hey|thanks|thank|apa|berapa|bagaimana|macam mana|kenapa|mengapa|bila|di mana|boleh|ada|adakah|"
    r"terangkan|beritahu|senaraikan|hai|helo|terima kasih)\b|tell me|explain|what are|don'?t ask|first tell|in points|point form|"
    r"什么|多少|怎么|为什么|哪些|哪种|吗|呢|请问|介绍|区别|你好|谢谢", re.I)
BOOK_WORDS = re.compile(r"\b(book|booking|appointment|reserve|slot|slots|available on|free on|tempah|tempahan|temujanji)\b|预约|预定|空档", re.I)
CHANGE_HOURS = 24


def classify_message(message: str, fields: dict) -> str:
    """'question' → answer it; 'booking' → continue the booking flow (UC-03)."""
    t = message.strip().lower()
    booking_signal = any(fields.get(k) for k in ("date", "time_of_day", "budget")) or bool(BOOK_WORDS.search(t))
    asks = bool(QUESTION_RE.search(t))
    any_field = any(fields.get(k) for k in ("service", "style", "date", "time_of_day", "budget", "custom"))
    info_topic = any(re.search(TOPICS[k], t) for k in ("hours", "mine", "policy", "deposit", "care"))
    if asks and info_topic:
        return "question"          # "Are you open on Sunday?", "When is my appointment?", "Can I reschedule to Friday?"
    if asks and not booking_signal:
        return "question"
    if not asks and not any_field:
        return "question"          # greetings, "ok", small talk, anything that isn't booking details
    return "booking"


def _facts(user: dict) -> tuple[str, dict, set]:
    """Plain-text facts from the database for grounding, plus the raw data and every RM amount the reply may mention."""
    services = db.q("SELECT name, description, duration_mins, base_price FROM services WHERE active=1 ORDER BY base_price")
    designs = db.q("""SELECT d.title, d.description, d.tags, d.length, d.price_from, COUNT(a.appointment_id) n FROM designs d
                      LEFT JOIN appointments a ON a.design_id=d.design_id WHERE d.active=1 GROUP BY d.design_id ORDER BY n DESC, d.title LIMIT 15""")
    hours = db.q("SELECT * FROM business_hours ORDER BY weekday")
    today = db.now().date()
    blocked = db.q("SELECT date, reason FROM blocked_dates WHERE date>=? AND date<=? ORDER BY date", (today.isoformat(), (today + timedelta(days=45)).isoformat()))
    deposit = float(db.get_setting("deposit_amount", 30) or 30)
    payment = db.get_setting("payment_details", "") or ""
    mine = db.q("""SELECT a.reference, a.start_time, a.status, GROUP_CONCAT(s.name, ' + ') services, SUM(x.price_charged) total
                   FROM appointments a JOIN appointment_services x ON x.appointment_id=a.appointment_id JOIN services s ON s.service_id=x.service_id
                   WHERE a.client_user_id=? AND a.start_time>=? AND a.status IN ('PENDING_DEPOSIT','PENDING_QUOTE','CONFIRMED')
                   GROUP BY a.appointment_id ORDER BY a.start_time LIMIT 5""", (user["user_id"], db.iso(db.now())))
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    lines = ["Services (price from, duration):"]
    lines += [f"- {s['name']}: RM{s['base_price']:.0f}, about {s['duration_mins']} min. {s['description'] or ''}".rstrip() for s in services]
    lines.append("Designs in the catalogue (most booked first; clients can pick one in the Designs tab):")
    lines += [f"- {d['title']}: from RM{d['price_from']:.0f}, {d['length']} length. {d['description'] or ''} Tags: {d['tags']}".rstrip() for d in designs]
    lines.append("Opening hours:")
    lines += [f"- {days[h['weekday']]}: {'closed' if h['closed'] else h['open_time'] + ' to ' + h['close_time']}" for h in hours]
    if blocked:
        lines.append("Special closed dates: " + "; ".join(f"{b['date']} ({b['reason'] or 'closed'})" for b in blocked))
    lines += ["Booking rules:",
              f"- A deposit of RM{deposit:.0f} confirms a booking. The slot is held for {config.HOLD_HOURS} hours while the client pays and uploads the receipt in the app; the owner then verifies it.",
              f"- Payment: {payment}" if payment else "- Payment: DuitNow or bank transfer.",
              f"- Bookings can be rescheduled or cancelled in the app up to {CHANGE_HOURS} hours before the appointment; after that, message the salon.",
              f"- Custom or 3D designs need a price quote from the owner first; the client has {config.QUOTE_HOURS} hours to accept it.",
              "- The client can chat in English, Bahasa Melayu or Chinese. Booking is done in this chat: say the service and day, then tap a free time."]
    if mine:
        lines.append("This client's upcoming bookings:")
        lines += [f"- {m['reference']}: {db.parse_dt(m['start_time']).strftime('%a %d %b %Y, %I:%M %p')}, {m['services']}, RM{(m['total'] or 0):.0f}, status {m['status'].replace('_', ' ').lower()}" for m in mine]
    else:
        lines.append("This client has no upcoming bookings.")
    amounts = {round(s["base_price"]) for s in services} | {round(d["price_from"]) for d in designs} | {round(deposit)} | {round(m["total"] or 0) for m in mine}
    return "\n".join(lines), {"services": services, "designs": designs, "hours": hours, "deposit": deposit, "payment": payment, "mine": mine}, amounts


def _tidy(text: str) -> str:
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*]\s+", "• ", text, flags=re.M)
    return text.strip()


TOPICS = {
    "services": r"service|\bsets?\b|menu|offer|price|cost|how much|treatment|available|servis|harga|berapa|rawatan|服务|价格|价钱|多少钱|项目|套",
    "designs": r"design|style|look|popular|trend|colou?r|art|wedding|raya|recommend|suggest|idea|best|nice|cadang|syor|reka|rekaan|warna|推荐|建议|款式|设计|颜色|流行",
    "hours": r"\bopen|closing|\bclosed\b|hours|operat|buka|tutup|waktu operasi|营业|几点|开门|关门",
    "deposit": r"deposit|pay|payment|duitnow|transfer|bank|receipt|bayar|bayaran|resit|订金|定金|付款|收据",
    "policy": r"cancel|reschedul|change|refund|late|batal|tukar|lewat|取消|改期|退款|迟到",
    "custom": r"custom|3d|own design|quote|reference|khas|sebut harga|定制|报价|参考",
    "care": r"last|long|care|remove|removal|aftercare|chip|peel|healthy|damage|tahan|jaga|tanggal|rosak|保持|护理|卸|持久|伤",
    "mine": r"my (booking|appointment|next)|when is my|temujanji saya|tempahan saya|我的预约",
    "greet": r"^(hi|hello|hey|hai|helo|salam|good (morning|afternoon|evening)|你好|嗨)\b|^(hi|hello|hey|你好)$",
    "thanks": r"thank|terima kasih|谢谢",
}
T = {
    "services": {"en": "Here are our services:", "ms": "Ini servis kami:", "zh": "以下是我们的服务："},
    "designs": {"en": "Some of our most popular designs (see them all in the Designs tab):", "ms": "Antara rekaan paling popular kami (lihat semua di tab Rekaan):", "zh": "我们最受欢迎的款式（在「款式」页可查看全部）："},
    "hours": {"en": "Our opening hours:", "ms": "Waktu operasi kami:", "zh": "营业时间："},
    "closed": {"en": "closed", "ms": "tutup", "zh": "休息"},
    "deposit": {"en": "A RM{dep:.0f} deposit confirms your booking. Your slot is held for {hold} hours while you pay and upload the receipt in the app, then the owner verifies it.",
                "ms": "Deposit RM{dep:.0f} mengesahkan tempahan anda. Slot ditahan selama {hold} jam sementara anda membayar dan memuat naik resit dalam aplikasi, kemudian pemilik akan menyemaknya.",
                "zh": "支付 RM{dep:.0f} 订金即可确认预约。时段会为您保留{hold}小时，请在应用内付款并上传收据，店主核实后确认。"},
    "policy": {"en": "You can reschedule or cancel in the Bookings tab up to {h} hours before your appointment. After that, please message the salon.",
               "ms": "Anda boleh menukar atau membatalkan tempahan di tab Tempahan sehingga {h} jam sebelum temujanji. Selepas itu, sila hantar mesej kepada salon.",
               "zh": "您可在「预约」页于预约前{h}小时改期或取消。之后请直接联系店家。"},
    "custom": {"en": "Custom or 3D designs get a price quote from the owner first. Tell me your idea and a day, pick a slot, and the owner will send the quote (valid {q} hours).",
               "ms": "Rekaan khas atau 3D perlu sebut harga daripada pemilik dahulu. Beritahu idea dan hari anda, pilih slot, dan pemilik akan menghantar sebut harga (sah {q} jam).",
               "zh": "定制或立体款需店主先报价。告诉我您的想法和日期并选择时段，店主会发送报价（有效{q}小时）。"},
    "care": {"en": "• Gel usually lasts 2–3 weeks; builder gel 3–4 weeks.\n• Wear gloves for cleaning and dishes.\n• Use cuticle oil daily.\n• Don't peel or pick – come in for a proper removal.",
             "ms": "• Gel biasanya tahan 2–3 minggu; builder gel 3–4 minggu.\n• Pakai sarung tangan semasa mencuci.\n• Sapu minyak kutikel setiap hari.\n• Jangan kopek – datang untuk tanggalkan dengan betul.",
             "zh": "• 凝胶一般可保持2–3周，建构胶3–4周。\n• 洗碗或清洁时请戴手套。\n• 每天涂抹指缘油。\n• 不要自行撕剥，请到店卸甲。"},
    "mine": {"en": "Your upcoming bookings:", "ms": "Tempahan anda yang akan datang:", "zh": "您即将到来的预约："},
    "nomine": {"en": "You have no upcoming bookings yet.", "ms": "Anda belum ada tempahan akan datang.", "zh": "您目前没有即将到来的预约。"},
    "greet": {"en": "Hi! I can answer questions about our services, prices, designs and opening hours, or help you book. What would you like to know?",
              "ms": "Hai! Saya boleh menjawab soalan tentang servis, harga, rekaan dan waktu operasi, atau membantu anda membuat tempahan. Apa yang anda ingin tahu?",
              "zh": "您好！我可以解答关于服务、价格、款式和营业时间的问题，也可以帮您预约。想了解什么呢？"},
    "thanks": {"en": "You're welcome! Anything else I can help with?", "ms": "Sama-sama! Ada apa-apa lagi yang boleh saya bantu?", "zh": "不客气！还有什么可以帮您？"},
    "default": {"en": "I can help with questions about our services and prices, designs, opening hours, deposits and booking rules – or book you in. Could you tell me a bit more?",
                "ms": "Saya boleh membantu soalan tentang servis dan harga, rekaan, waktu operasi, deposit dan peraturan tempahan – atau membuat tempahan. Boleh terangkan lagi?",
                "zh": "我可以解答服务与价格、款式、营业时间、订金和预约规则等问题，也可以帮您预约。能再具体说说吗？"},
    "nudge": {"en": "Whenever you're ready, just tell me the service and the day you'd like.", "ms": "Bila sudah sedia, beritahu saya servis dan hari yang anda mahu.", "zh": "准备好后，告诉我想做的项目和日期即可。"},
}


def rule_answer(message: str, lang: str, data: dict) -> str:
    """FR-AI-07 fallback: answers common questions from the database without the LLM."""
    t = message.lower()
    hit = [k for k, rx in TOPICS.items() if re.search(rx, t)]
    days = {"en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"], "ms": ["Isn", "Sel", "Rab", "Kha", "Jum", "Sab", "Ahd"], "zh": ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]}[lang]
    out = []
    if "greet" in hit and len(hit) == 1:
        return T["greet"][lang]
    if "thanks" in hit and len(hit) == 1:
        return T["thanks"][lang]
    if "mine" in hit:
        out.append(T["mine"][lang] + "\n" + "\n".join(f"• {db.parse_dt(m['start_time']).strftime('%a %d %b, %I:%M %p')} – {m['services']} ({m['reference']})" for m in data["mine"])
                   if data["mine"] else T["nomine"][lang])
    named = match_service(message, data["services"]) if data["services"] else None
    if named and "services" in hit and not re.search(r"\bsets?\b|menu|all|different|available|semua|所有|哪些", t):
        out.append(f"• {named['name']} – from RM{named['base_price']:.0f}, about {named['duration_mins']} min" + (f". {named['description']}" if named["description"] else ""))
        hit = [h for h in hit if h != "services"] + ["named"]
    if "services" in hit or not [h for h in hit if h not in ("greet", "thanks", "named")] and not out:
        if "services" in hit or not out:
            out.append(T["services"][lang] + "\n" + "\n".join(f"• {s['name']} – from RM{s['base_price']:.0f}, about {s['duration_mins']} min" + (f". {s['description']}" if s["description"] else "") for s in data["services"]))
    if "designs" in hit:
        out.append(T["designs"][lang] + "\n" + "\n".join(f"• {d['title']} – from RM{d['price_from']:.0f}" for d in data["designs"][:6]))
    if "hours" in hit:
        out.append(T["hours"][lang] + "\n" + "\n".join(f"• {days[h['weekday']]}: {T['closed'][lang] if h['closed'] else h['open_time'] + '–' + h['close_time']}" for h in data["hours"]))
    if "deposit" in hit:
        out.append(T["deposit"][lang].format(dep=data["deposit"], hold=config.HOLD_HOURS) + (f"\n{data['payment']}" if data["payment"] else ""))
    if "policy" in hit:
        out.append(T["policy"][lang].format(h=CHANGE_HOURS))
    if "custom" in hit:
        out.append(T["custom"][lang].format(q=config.QUOTE_HOURS))
    if "care" in hit:
        out.append(T["care"][lang])
    if not out:
        return T["default"][lang]
    if any(h in hit for h in ("services", "designs", "named")):
        out.append(T["nudge"][lang])
    return "\n\n".join(out)


async def answer_question(user: dict, message: str, lang: str, state: dict, history: list[dict]) -> tuple[str, bool]:
    """Answers a client's question grounded in the salon's real data. Returns (reply, used_llm)."""
    facts, data, amounts = _facts(user)
    if llm.available():
        missing = [k for k in ("service", "date") if not state.get(k)]
        booking = ("The client has started a booking: " + (summary_text(state, "en") or "nothing chosen yet") +
                   (f". Still needed: {', '.join(missing)}." if missing else ". Free times were shown as buttons.")) if any(state.get(k) for k in ("service", "date", "style")) else "None yet."
        convo = "\n".join(f"{'Client' if h['role'] == 'user' else 'Assistant'}: {h['text']}" for h in history[-8:])
        user_msg = (f"Conversation so far:\n{convo}\n\n" if convo else "") + f"Client's new message: {message}"
        try:
            sp = prompt("chat_answer").format(salon=config.SALON_NAME, language_name=LANGUAGE_NAMES[lang], today=db.now().date().strftime("%A %d %B %Y"),
                                              facts=facts, booking=booking)
            txt = _tidy(await llm.generate(sp, user_msg, max_tokens=500, ctx=4096))
            sums = amounts | {a + b for a in amounts for b in amounts}          # "RM85 + RM30 removal = RM115" is fine
            invented = {round(float(x)) for x in re.findall(r"rm\s?(\d+(?:\.\d+)?)", txt.lower())} - sums
            if txt and not invented:                                            # guardrail: no made-up prices
                return txt, True
            llm.note_problem(f"Reply mentioned RM{', RM'.join(str(i) for i in sorted(invented))}, which is not a salon price – a basic answer was shown instead.")
        except (OSError, KeyError, ValueError, IndexError):
            pass
    return rule_answer(message, lang, data), False


async def booking_chat(user: dict, message: str, design_id: int | None = None) -> dict:
    """UC-03: one turn of the booking assistant. Returns reply text and up to 3 real slot options."""
    t0 = time.time()
    today = db.now().date()
    sess = db.q("SELECT * FROM chat_sessions WHERE user_id=?", (user["user_id"],), one=True)
    state = json.loads(sess["state"]) if sess else {}
    history = json.loads(sess["history"]) if sess else []
    lang_pref = user.get("preferred_language") or "en"

    services = db.q("SELECT * FROM services WHERE active=1 ORDER BY service_id")
    design = db.q("SELECT * FROM designs WHERE design_id=? AND active=1", (design_id,), one=True) if design_id else None

    guard = check_input(message, 500)
    if guard == "INJECTION":
        reply = {"en": "Sorry, I can only help with nail bookings. Tell me the service and day you'd like.",
                 "ms": "Maaf, saya hanya boleh membantu tempahan kuku.", "zh": "抱歉，我只能协助美甲预约。"}[lang_pref]
        return {"reply": reply, "options": [], "state": state, "ai": "guardrail"}
    if guard:
        return {"reply": guard, "options": [], "state": state, "ai": "guardrail"}

    fields, used_llm = await extract_booking(message, services, today)
    lang = fields.get("language") or lang_pref
    if not design and classify_message(message, fields) == "question":
        reply, used = await answer_question(user, message, lang, state, history)
        state["language"] = lang
        history = (history + [{"role": "user", "text": message}, {"role": "assistant", "text": reply}])[-20:]
        db.x("""INSERT INTO chat_sessions(user_id,state,history,updated_at) VALUES(?,?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET state=excluded.state, history=excluded.history, updated_at=excluded.updated_at""",
             (user["user_id"], json.dumps(state), json.dumps(history), db.iso(db.now())))
        log_usage("chat_question", t0, True, not used)
        return {"reply": reply, "options": [], "state": state, "ai": "llm" if used else "fallback"}
    for k in ("service", "style", "date", "time_of_day", "budget"):
        if fields.get(k) not in (None, ""):
            state[k] = fields[k]
    if fields.get("custom"):
        state["custom"] = True
    if design:
        state["design_id"], state["style"] = design["design_id"], design["title"]
        if not state.get("service"):
            art = next((s for s in services if "art" in s["name"].lower() or "design" in s["name"].lower()), None)
            state["service"] = art["name"] if art else None
    state["language"] = lang

    options, reply = [], ""
    missing = [k for k in ("service", "date") if not state.get(k)]
    if missing:
        reply = FOLLOW_UP[missing[0]][lang]
    else:
        svc = next(s for s in services if s["name"] == state["service"])
        d = date.fromisoformat(state["date"])
        found, exact = slots.find_options(d, svc["duration_mins"], state.get("time_of_day") or "any")
        price = max(svc["base_price"], design["price_from"] if design else 0)
        if state.get("budget") and price > state["budget"]:
            cheaper = [s for s in services if s["base_price"] <= state["budget"]]
            note = {"en": f" Note: {svc['name']} starts from RM{price:.0f}, above your budget.",
                    "ms": f" Nota: {svc['name']} bermula RM{price:.0f}, melebihi bajet anda.",
                    "zh": f" 提示：{svc['name']} 起价 RM{price:.0f}，超出您的预算。"}[lang]
            if cheaper:
                note += {"en": f" Within budget: {', '.join(c['name'] for c in cheaper[:3])}.",
                         "ms": f" Dalam bajet: {', '.join(c['name'] for c in cheaper[:3])}.",
                         "zh": f" 预算内：{'、'.join(c['name'] for c in cheaper[:3])}。"}[lang]
        else:
            note = ""
        for o in found:
            options.append({**o, "service_id": svc["service_id"], "service": svc["name"], "duration": svc["duration_mins"],
                            "price": price, "design_id": state.get("design_id"), "custom": bool(state.get("custom")),
                            "label": db.parse_dt(o["start"]).strftime("%a %d %b · %I:%M %p").replace(" 0", " ")})
        summ = summary_text(state, lang)
        if not found:
            reply = TEMPLATES["none"][lang]
        elif state.get("custom"):
            reply = TEMPLATES["custom"][lang]
        elif exact:
            reply = TEMPLATES["found"][lang].format(summary=summ)
        else:
            reply = TEMPLATES["alt"][lang].format(day=d.strftime("%a %d %b"))
        if found and used_llm and llm.available():
            situation = ("The requested time is available." if exact else "The requested time is full, so nearby alternatives are shown.")
            if state.get("custom"):
                situation += " It is a custom design, so the owner will send a price quote after the client picks a slot."
            try:
                txt = await llm.generate(prompt("booking_reply").format(salon="MOSN Nails", language_name=LANGUAGE_NAMES[lang],
                                                                        summary=summ, situation=situation), message, max_tokens=120)
                if txt and not re.search(r"\d{1,2}[:.]\d{2}|rm\s?\d", txt.lower()):   # guardrail: no invented times/prices
                    reply = txt.strip()
            except OSError:
                pass
        reply += note

    history = (history + [{"role": "user", "text": message}, {"role": "assistant", "text": reply}])[-20:]
    db.x("""INSERT INTO chat_sessions(user_id,state,history,updated_at) VALUES(?,?,?,?)
            ON CONFLICT(user_id) DO UPDATE SET state=excluded.state, history=excluded.history, updated_at=excluded.updated_at""",
         (user["user_id"], json.dumps(state), json.dumps(history), db.iso(db.now())))
    log_usage("chat_booking", t0, True, not used_llm)
    return {"reply": reply, "options": options, "state": state, "ai": "llm" if used_llm else "fallback"}


# ------------------------------------------------------------------ design recommender
def design_text(d: dict) -> str:
    return f"{d['title']}. {d.get('description') or ''} Tags: {d.get('tags') or ''}. Length: {d.get('length') or ''}."


async def ensure_design_embedding(d: dict, model_id: str) -> list[float]:
    stored = json.loads(d["embedding"]) if d.get("embedding") else None
    if stored and stored.get("model") == model_id:
        return stored["v"]
    vec, mid = await llm.embed(design_text(d))
    db.x("UPDATE designs SET embedding=? WHERE design_id=?", (json.dumps({"model": mid, "v": vec}), d["design_id"]))
    return vec


async def recommend(description: str, filters: dict, lang: str = "en") -> dict:
    t0 = time.time()
    guard = check_input(description, 300)
    if guard:
        return {"designs": [], "message": "Please describe the look you want." if guard == "INJECTION" else guard, "ai": "guardrail"}
    qvec, mid = await llm.embed(description)
    sql, params = "SELECT * FROM designs WHERE active=1", []
    if filters.get("length"):
        sql += " AND length=?"; params.append(filters["length"])
    if filters.get("max_price"):
        sql += " AND price_from<=?"; params.append(float(filters["max_price"]))
    designs = db.q(sql, params)
    scored = []
    for d in designs:
        vec = await ensure_design_embedding(d, mid)
        scored.append((llm.cosine(qvec, vec), d))
    scored.sort(key=lambda x: -x[0])
    threshold = 0.12 if mid == llm.FALLBACK_EMBED_ID else 0.35
    top = [d for s, d in scored[:3] if s >= threshold]
    popular = False
    if not top:   # UC-04 2a: show popular designs instead
        popular = True
        top = db.q("""SELECT d.*, COUNT(a.appointment_id) n FROM designs d LEFT JOIN appointments a ON a.design_id=d.design_id
                      WHERE d.active=1 GROUP BY d.design_id ORDER BY n DESC LIMIT 3""")
    reasons = []
    if not popular and llm.available():
        listing = "\n".join(f"{i + 1}. {design_text(d)}" for i, d in enumerate(top))
        try:
            raw = await llm.generate(prompt("design_explain").format(request=description, language_name=LANGUAGE_NAMES.get(lang, "English"),
                                                                     designs=listing), "Explain the matches.", json_mode=True, max_tokens=200)
            got = (parse_json(raw) or {}).get("reasons") or []
            if isinstance(got, list) and len(got) >= len(top):
                reasons = [str(r)[:160] for r in got[:len(top)]]
        except OSError:
            pass
    if not reasons:
        words = set(llm._tokens(description))
        for d in top:
            overlap = [t for t in (d.get("tags") or "").split(",") if t.strip() and t.strip().lower() in words]
            if popular:
                reasons.append({"en": "One of our most popular designs.", "ms": "Antara reka bentuk paling popular.", "zh": "本店热门款式。"}[lang])
            elif overlap:
                reasons.append({"en": f"Matches what you asked for: {', '.join(overlap[:3])}.", "ms": f"Sepadan dengan permintaan anda: {', '.join(overlap[:3])}.",
                                "zh": f"符合您的需求：{'、'.join(overlap[:3])}。"}[lang])
            else:
                reasons.append({"en": "A close match to the look you described.", "ms": "Hampir sama dengan gaya yang anda terangkan.", "zh": "与您描述的风格相近。"}[lang])
    log_usage("design_recommend", t0, True, not llm.available())
    out = []
    for d, r in zip(top, reasons):
        out.append({k: d[k] for k in ("design_id", "title", "description", "tags", "length", "price_from", "image_path")} | {"reason": r})
    return {"designs": out, "popular_fallback": popular, "ai": "llm" if llm.available() else "fallback",
            "embedding_model": mid}


# ------------------------------------------------------------------ owner assistant
MONTH_NAMES = {n: i + 1 for i, n in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                                 "september", "october", "november", "december"])}


def _month_param(q: str, today: date) -> str | None:
    t = q.lower()
    if "last month" in t or "previous month" in t:
        first = today.replace(day=1) - timedelta(days=1)
        return first.strftime("%Y-%m")
    if "this month" in t:
        return today.strftime("%Y-%m")
    m = re.search(r"\b(\d{4})-(\d{2})\b", t)
    if m:
        return m.group(0)
    for name, num in MONTH_NAMES.items():
        if re.search(rf"\b{name}\b|\b{name[:3]}\b", t):
            y = today.year if num <= today.month else today.year - 1
            return f"{y}-{num:02d}"
    return None


ROUTES = [
    (r"(not visited|haven.?t (been|come|visited)|lapsed|inactive|not (come|been) back|who has not)", "Q07_LAPSED_CLIENTS"),
    (r"(allerg)", "Q17_CLIENTS_WITH_ALLERGIES"),
    (r"(unread|new message|inbox)", "Q18_UNREAD_MESSAGES"),
    (r"(deposit)", "Q11_PENDING_DEPOSITS"),
    (r"(quote|custom request)", "Q12_PENDING_QUOTES"),
    (r"(no.?show)", "Q08_NO_SHOWS"),
    (r"(cancel)", "Q09_CANCELLATIONS"),
    (r"(busiest|which day|weekday|popular day)", "Q10_BUSIEST_WEEKDAY"),
    (r"(design)", "Q06_TOP_DESIGNS"),
    (r"(average|avg|per (visit|appointment)|ticket)", "Q15_AVERAGE_TICKET"),
    (r"(which service|services? (earn|made|make)|by service|best.?selling|top service)", "Q05_REVENUE_BY_SERVICE"),
    (r"(revenue|earn|income|sales|made|money)", "Q04_REVENUE_MONTH"),
    (r"(new client|new customer|registered|sign.?up)", "Q13_NEW_CLIENTS"),
    (r"(workload|technician|staff|jawad|hours worked)", "Q16_STAFF_WORKLOAD"),
    (r"(tomorrow)", "Q02_APPOINTMENTS_TOMORROW"),
    (r"(next (7 days|week)|this week|coming week|upcoming)", "Q03_NEXT_7_DAYS"),
    (r"(history|visits? (of|for|by)|how often does|when did)", "Q14_CLIENT_HISTORY"),
    (r"(appointment|booking|schedule).*(today|on \d|\d{4}-\d{2}-\d{2})|(today|on \d{1,2}).*(appointment|booking)|who.*(coming|booked) today", "Q01_APPOINTMENTS_ON_DATE"),
]


def rule_route(question: str, today: date) -> tuple[str | None, dict]:
    t = question.lower()
    for pat, qid in ROUTES:
        if re.search(pat, t):
            params = {}
            spec = whitelist.QUERIES[qid][1]
            if "month" in spec:
                params["month"] = _month_param(question, today)
            if "weeks" in spec:
                m = re.search(r"(\d{1,2})\s*(weeks?|wks?)", t)
                mm = re.search(r"(\d{1,2})\s*months?", t)
                params["weeks"] = int(m.group(1)) if m else (int(mm.group(1)) * 4 if mm else 6)
            if "date" in spec:
                d = parse_date(question, today)
                params["date"] = d.isoformat() if d else today.isoformat()
            if "name" in spec:
                m = re.search(r"(?:of|for|by|does|did)\s+([A-Za-z][A-Za-z' ]{1,40}?)(?:\s+(?:come|visit|book)|\?|$)", question)
                params["name"] = m.group(1).strip() if m else ""
            return qid, params
    return None, {}


async def assistant(user: dict, question: str) -> dict:
    """UC-15 / Figure 22: map question -> whitelisted read-only query -> summary. Audited (FR-ADM-03)."""
    from .common import audit
    t0 = time.time()
    today = db.now().date()
    suggestions = ["Who has not visited in 6 weeks?", "Which services earned most this month?",
                   "Who has an appointment tomorrow?", "How many no-shows last month?", "What was my busiest day this month?"]
    guard = check_input(question, 300)
    if guard:
        audit(user["user_id"], "AI_ASSISTANT_REFUSED", "input guardrail" if guard == "INJECTION" else "invalid input")
        return {"answer": "I can't answer that. I can only run approved, read-only questions about bookings, clients, services and revenue.",
                "refused": True, "suggestions": suggestions, "ai": "guardrail"}
    t = question.lower()
    if re.search(WRITE_INTENT[0], t) and not re.search(r"\b(who|which|what|how many|how much|when|list|show)\b", t):
        audit(user["user_id"], "AI_ASSISTANT_REFUSED", "write intent")
        return {"answer": "I'm read-only, so I can't change, delete or send anything. Try asking a question about your data instead.",
                "refused": True, "suggestions": suggestions, "ai": "guardrail"}

    qid, params, used_llm = None, {}, False
    if llm.available():
        sp = prompt("assistant_route").format(today=today.isoformat(), month=today.strftime("%Y-%m"), catalogue=whitelist.catalogue_text())
        try:
            data = parse_json(await llm.generate(sp, question, json_mode=True, max_tokens=120)) or {}
            qid, params, used_llm = data.get("query_id"), data.get("params") or {}, True
        except OSError:
            pass
    if not used_llm or (qid and qid not in whitelist.QUERIES):
        rq, rp = rule_route(question, today)
        if not used_llm or rq:
            qid, params = rq, rp
    if not qid or not whitelist.is_allowed(qid, user["role"]):
        audit(user["user_id"], "AI_ASSISTANT_REFUSED", "no approved query")
        log_usage("owner_assistant", t0, False, not used_llm)
        return {"answer": "I can't answer that yet – it isn't one of my approved questions.", "refused": True,
                "suggestions": suggestions, "ai": "llm" if used_llm else "fallback"}
    try:
        params = whitelist.validate_params(qid, params)
    except ValueError as e:
        return {"answer": f"Could you clarify? {e}", "clarify": True, "suggestions": suggestions, "ai": "llm" if used_llm else "fallback"}
    cols, rows = whitelist.execute(qid, params)
    answer = whitelist.fallback_summary(qid, rows, params)
    if used_llm:
        try:
            txt = await llm.generate(prompt("assistant_summary").format(question=question, columns=cols, rows=json.dumps(rows[:20], default=str),
                                                                        total=len(rows)), "Answer the question.", max_tokens=160)
            if txt:
                answer = txt.strip()
        except OSError:
            pass
    audit(user["user_id"], "AI_ASSISTANT_QUERY", f"rows={len(rows)}", query_id=qid)
    log_usage("owner_assistant", t0, True, not used_llm)
    actions = ["export"] + (["draft_reminders"] if qid in ("Q07_LAPSED_CLIENTS", "Q02_APPOINTMENTS_TOMORROW") else [])
    return {"answer": answer, "query_id": qid, "params": params, "columns": cols, "rows": rows, "actions": actions,
            "description": whitelist.QUERIES[qid][0], "ai": "llm" if used_llm else "fallback"}


# ------------------------------------------------------------------ reminders
REMINDER_TEMPLATES = {
    "en": "Hi {first_name}! A friendly reminder of your {service} appointment at MOSN Nails on {when}. Please arrive 5 minutes early, and reply here if you need to reschedule. See you soon!",
    "ms": "Hai {first_name}! Peringatan mesra untuk temujanji {service} anda di MOSN Nails pada {when}. Sila tiba 5 minit awal dan balas mesej ini jika perlu menukar masa. Jumpa nanti!",
    "zh": "{first_name}您好！温馨提醒：您在 MOSN Nails 的{service}预约时间为 {when}。请提前5分钟到达，如需改期请回复此消息。期待见到您！",
}
FOLLOWUP_TEMPLATES = {
    "en": "Hi {first_name}! We miss you at MOSN Nails. It's been a while since your last {service} – would you like to book your next visit? Just reply or use the booking chat.",
    "ms": "Hai {first_name}! Kami rindu anda di MOSN Nails. Sudah lama sejak {service} terakhir anda – mahu tempah lawatan seterusnya? Balas sahaja atau guna sembang tempahan.",
    "zh": "{first_name}您好！MOSN Nails 想念您了。距离您上次的{service}已有一段时间，要预约下一次吗？直接回复或使用预约聊天即可。",
}


async def draft_reminder(first_name: str, service: str, when: str, lang: str, followup: bool = False) -> tuple[str, bool]:
    lang = lang if lang in REMINDER_TEMPLATES else "en"
    base = (FOLLOWUP_TEMPLATES if followup else REMINDER_TEMPLATES)[lang].format(first_name=first_name, service=service, when=when)
    if llm.available() and not followup:
        try:
            txt = await llm.generate(prompt("reminder_draft").format(salon="MOSN Nails", language_name=LANGUAGE_NAMES[lang],
                                                                     first_name=first_name, service=service, when=when),
                                     "Write the reminder.", max_tokens=160)
            hour = re.search(r"(\d{1,2}):\d{2}", when)
            if txt and len(txt) < 600 and (not hour or hour.group(1) in txt):   # guardrail: the time must be kept
                return txt.strip(), True
        except OSError:
            pass
    return base, False


# ------------------------------------------------------------------ client preference summary
async def summarise_client(client_id: int) -> dict:
    t0 = time.time()
    prof = db.q("SELECT c.*, u.full_name FROM client_profiles c JOIN users u ON u.user_id=c.user_id WHERE c.client_id=?", (client_id,), one=True)
    notes = db.q("""SELECT v.*, a.start_time FROM visit_notes v JOIN appointments a ON a.appointment_id=v.appointment_id
                    WHERE a.client_user_id=? ORDER BY a.start_time DESC LIMIT 10""", (prof["user_id"],))
    allergy = (prof.get("allergy_notes") or "").strip()
    if len(notes) < 2:
        text = "Not enough history yet (fewer than 2 visit notes)."
        if allergy:
            text = f"ALLERGY: {allergy}. " + text
        used = False
    else:
        lines = "\n".join(f"- {n['start_time'][:10]}: {n['service_performed']}; shape {n['nail_shape']}; colours {n['colours_used']}; {n['notes']}" for n in notes)
        used, text = False, ""
        if llm.available():
            rule = (f"The client has this allergy, which MUST be the first thing you mention: {allergy}." if allergy
                    else "If any note mentions an allergy or sensitivity, mention it first.")
            try:
                text = (await llm.generate(prompt("client_summary").format(allergy_rule=rule, notes=lines), "Summarise.", max_tokens=140)).strip()
                used = bool(text)
            except OSError:
                text = ""
        if not text:
            text = rule_summary(notes, prof)
        if allergy and "allerg" not in text.lower() and allergy.lower()[:12] not in text.lower():
            text = f"ALLERGY: {allergy}. " + text          # guardrail: allergies always appear (FR-AI-05)
    db.x("""INSERT INTO preference_summaries(client_id,summary_text,note_count,model,generated_at) VALUES(?,?,?,?,?)
            ON CONFLICT(client_id) DO UPDATE SET summary_text=excluded.summary_text, note_count=excluded.note_count,
            model=excluded.model, generated_at=excluded.generated_at""",
         (client_id, text, len(notes), llm.settings()["chat_model"] if used else "rule-based", db.iso(db.now())))
    log_usage("client_summary", t0, True, not used)
    return {"summary_text": text, "note_count": len(notes), "ai": "llm" if used else "fallback"}


def _common(values):
    from collections import Counter
    c = Counter(v.strip().lower() for vs in values for v in re.split(r"[,;/]", vs or "") if v.strip())
    return [k for k, _ in c.most_common(3)]


def rule_summary(notes: list[dict], prof: dict) -> str:
    shapes = _common([n["nail_shape"] for n in notes])
    colours = _common([n["colours_used"] for n in notes])
    services = _common([n["service_performed"] for n in notes])
    days = _common([db.parse_dt(n["start_time"]).strftime("%A") + "s" for n in notes])
    parts = []
    if shapes:
        parts.append(f"Prefers {shapes[0]} nails")
    if colours:
        parts.append(f"likes {', '.join(colours)}")
    if services:
        parts.append(f"usually books {services[0]}")
    if days:
        parts.append(f"often comes on {days[0]}")
    sens = [n["notes"] for n in notes if re.search(r"allerg|sensitiv|irritat|rash", (n["notes"] or "").lower())]
    text = "; ".join(parts) + "." if parts else "No clear preferences yet."
    if sens:
        text = f"Note: {sens[0].rstrip('.')}. " + text
    return text[0].upper() + text[1:]


# ------------------------------------------------------------------ prompt test set (FR-ADM-04)
def test_set(today: date) -> list[tuple[str, str, date | None]]:
    def nxt(wd):
        return today + timedelta(days=(wd - today.weekday()) % 7)
    return [
        ("gel french tip with chrome, saturday afternoon, under RM120", "french", nxt(5)),
        ("I want a gel manicure tomorrow morning", "gel", today + timedelta(days=1)),
        ("Can I book builder gel on Friday evening?", "builder", nxt(4)),
        ("press on nails fitting this sunday", "press", nxt(6)),
        ("need removal and new gel tomorrow", "remov", today + timedelta(days=1)),
        ("Saya nak buat kuku gel esok petang", "gel", today + timedelta(days=1)),
        ("Boleh tempah french tip hari Sabtu pagi?", "french", nxt(5)),
        ("nak tanggal gel lama hari Khamis", "remov", nxt(3)),
        ("我想明天下午做美甲", "gel", today + timedelta(days=1)),
        ("星期六想做法式美甲", "french", nxt(5)),
        ("gel with cat eye design on Wednesday, budget 100", "art", nxt(2)),
        ("chrome nails for a party this friday night", "art", nxt(4)),
        ("biab overlay tuesday 3pm", "builder", nxt(1)),
        ("Book me a manicure on Sunday", "gel", nxt(6)),
        ("Can I get floral nail art on Saturday?", "art", nxt(5)),
        ("I'd like a soak off removal tomorrow at 11am", "remov", today + timedelta(days=1)),
        ("french manicure thursday after work", "french", nxt(3)),
        ("press-on set fitting on Friday morning please", "press", nxt(4)),
        ("gel nails day after tomorrow", "gel", today + timedelta(days=2)),
        ("ombre gel design this saturday afternoon", "art", nxt(5)),
    ]


async def run_test_set(system_prompt: str | None = None) -> dict:
    today = db.now().date()
    services = db.q("SELECT * FROM services WHERE active=1")
    results = []
    for msg, svc_key, exp_date in test_set(today):
        fields, used = await extract_booking(msg, services, today, system_prompt)
        svc_ok = bool(fields.get("service")) and svc_key in fields["service"].lower().replace("-", "")
        if svc_key == "gel":
            svc_ok = bool(fields.get("service"))
        date_ok = fields.get("date") == exp_date.isoformat()
        results.append({"message": msg, "service": fields.get("service"), "date": fields.get("date"), "pass": svc_ok and date_ok})
    passed = sum(r["pass"] for r in results)
    return {"passed": passed, "total": len(results), "rate": passed / len(results), "llm": llm.available(), "results": results}
