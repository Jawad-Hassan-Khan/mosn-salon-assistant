"""Demo data so the prototype can be shown straight away. Run `python run.py --reset-demo` to start fresh.

All people below are fictional sample data.
"""
import json
import random
import struct
import zlib
from datetime import datetime, timedelta

from . import ai, config, db, storage
from .security import hash_password

SERVICES = [
    ("Gel manicure", "Classic gel colour on natural nails", 60, 85),
    ("Gel French tip", "Gel with French tips, incl. micro French", 90, 100),
    ("Gel with nail art", "Gel plus design: chrome, cat eye, ombre, floral, glitter", 90, 110),
    ("Builder gel overlay", "BIAB / builder gel for strength", 75, 120),
    ("Gel removal", "Soak-off removal of old gel", 30, 30),
    ("Press-on set fitting", "Fit and size a custom press-on set", 45, 60),
]

# (title, description, tags, length, price, palette, style)
DESIGNS = [
    ("Milky Pastel Ombre", "Milky white fading into soft blush pink; gentle and elegant for weddings and daytime events.", "pastel,pink,ombre,wedding,soft,milky", "short", 95, ["#F9E1E6", "#FFFFFF"], "ombre"),
    ("Lilac Micro French", "Sheer nude base with a thin lilac French line; subtle, short-nail friendly.", "lilac,purple,french,pastel,minimal,short", "short", 85, ["#F3E4DC", "#B9A2E0"], "french"),
    ("Pearl Chrome Nude", "Sheer nude base with pearl chrome powder; elegant, suits weddings and the office.", "nude,chrome,pearl,wedding,elegant,office", "medium", 110, ["#EBD3C3", "#FFFFFF"], "chrome"),
    ("Floral Accent", "Blush pink with hand-painted white flowers on accent nails; cute spring look.", "floral,flower,pink,cute,spring", "medium", 120, ["#F6C9D3", "#FFFFFF"], "floral"),
    ("Cat Eye Emerald", "Deep emerald magnetic cat-eye gel with a velvet shine; bold for parties.", "cat eye,green,emerald,bold,party", "medium", 100, ["#0E5E4B", "#7FE0B8"], "cateye"),
    ("Aurora Chrome", "Iridescent aurora chrome that shifts between pink, blue and gold; eye-catching.", "chrome,aurora,holographic,party,metallic", "long", 125, ["#E6D9FF", "#B8F0FF"], "aurora"),
    ("Classic Red", "Glossy classic red; timeless and festive, great for CNY and dinners.", "red,classic,bold,festive,cny", "short", 80, ["#C1121F", "#E85D66"], "solid"),
    ("Silver Chrome Tips", "Nude base with mirror silver chrome tips; modern party French.", "chrome,silver,french,metallic,party", "medium", 105, ["#EBD3C3", "#C9CED6"], "chrometip"),
    ("Glitter Gold Festive", "Champagne glitter with gold flakes; festive for Raya, weddings and New Year.", "glitter,gold,festive,raya,party,sparkle", "long", 115, ["#F4E3B5", "#D4A017"], "glitter"),
    ("Nude Minimal Dots", "Natural nude with tiny white dots; simple and office-friendly.", "nude,minimal,office,simple,natural,neutral", "short", 80, ["#E8CDBA", "#FFFFFF"], "dots"),
    ("Ocean Marble", "Blue and white marble swirls; fresh summer and holiday look.", "blue,marble,ocean,summer,holiday", "long", 120, ["#5DA9E9", "#FFFFFF"], "marble"),
    ("Black Matte Edge", "Matte black with a glossy tip line; bold and dark.", "black,matte,bold,dark", "medium", 95, ["#1D1D1F", "#5A5A60"], "matte"),
]

CLIENTS = [  # name, email, phone, lang, allergy
    ("Aisya Daamia", "aisya@example.com", "+60123456789", "en", "Sensitive to acrylic – gel only"),
    ("Mashaal Shaker", "mashaal@example.com", "+60122223333", "en", ""),
    ("Lee Chia Ying", "chiaying@example.com", "+60177778888", "zh", ""),
    ("Fatima Ezzahrae Arika", "fatima@example.com", "+60188889999", "en", "Latex gloves cause a rash – use nitrile"),
    ("Lujain Yousaf Zeinablabideen", "lujain@example.com", "+60144445555", "en", ""),
    ("Chloe Thong", "chloe@example.com", "+60199990000", "en", ""),
]

SHAPES = ["short almond", "square", "oval", "short almond", "coffin", "round"]
NOTE_LINES = ["Client happy with the result.", "Wants slightly longer next time.", "Cuticles a bit dry – recommended cuticle oil.",
              "Prefers thin layers.", "Asked about press-on sets for travel.", "Chose design from catalogue.", "Brought a reference photo.",
              "Nails growing well after builder gel.", "Booked for a wedding next month."]


# ------------------------------------------------------------------ original SVG artwork for catalogue designs
def nail_svg(palette, style, seed):
    r = random.Random(seed)
    a, b = palette
    w, h = 480, 360
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
             '<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#FBF7F4"/><stop offset="1" stop-color="#F1E8E3"/></linearGradient>',
             f'<linearGradient id="om" x1="0" y1="1" x2="0" y2="0"><stop offset="0" stop-color="{b}"/><stop offset="1" stop-color="{a}"/></linearGradient>',
             f'<linearGradient id="ch" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{a}"/><stop offset=".5" stop-color="{b}"/><stop offset="1" stop-color="{a}"/></linearGradient>',
             '<linearGradient id="au" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#F7C6E4"/><stop offset=".35" stop-color="#C9D7FF"/><stop offset=".7" stop-color="#B8F0FF"/><stop offset="1" stop-color="#FFE7A8"/></linearGradient>',
             f'<radialGradient id="ce" cx=".5" cy=".45" r=".6"><stop offset="0" stop-color="{b}"/><stop offset=".35" stop-color="{a}"/><stop offset="1" stop-color="#062B22"/></radialGradient>',
             '</defs>', f'<rect width="{w}" height="{h}" fill="url(#bg)"/>']
    xs = [70, 150, 240, 330, 410]
    heights = [150, 190, 205, 190, 140]
    for i, (x, nh) in enumerate(zip(xs, heights)):
        top, nw = 300 - nh, 62 if i not in (0, 4) else 54
        path = f"M{x - nw / 2},{300} L{x - nw / 2},{top + nw * 0.55} Q{x - nw / 2},{top} {x},{top} Q{x + nw / 2},{top} {x + nw / 2},{top + nw * 0.55} L{x + nw / 2},{300} Z"
        fill = {"ombre": "url(#om)", "chrome": "url(#ch)", "aurora": "url(#au)", "cateye": "url(#ce)", "matte": a}.get(style, a)
        parts.append(f'<path d="{path}" fill="{fill}" stroke="#00000018" stroke-width="2"/>')
        if style in ("french", "chrometip"):
            tip = top + nw * 0.42
            parts.append(f'<path d="M{x - nw / 2 + 1},{tip} Q{x},{tip + 16} {x + nw / 2 - 1},{tip} L{x + nw / 2 - 1},{top + nw * 0.5} Q{x + nw / 2},{top} {x},{top} Q{x - nw / 2},{top} {x - nw / 2 + 1},{top + nw * 0.5} Z" fill="{b}"/>')
        if style == "floral" and i in (1, 3):
            cx, cy = x, top + nh * 0.45
            for k in range(5):
                import math
                ang = k * 2 * math.pi / 5
                parts.append(f'<circle cx="{cx + 9 * math.cos(ang):.1f}" cy="{cy + 9 * math.sin(ang):.1f}" r="7" fill="{b}"/>')
            parts.append(f'<circle cx="{cx}" cy="{cy}" r="5" fill="#F2C14E"/>')
        if style == "glitter":
            for _ in range(28):
                gx, gy = x + r.uniform(-nw / 2 + 6, nw / 2 - 6), r.uniform(top + 12, 295)
                parts.append(f'<circle cx="{gx:.1f}" cy="{gy:.1f}" r="{r.uniform(1.5, 3.8):.1f}" fill="{b}" opacity="{r.uniform(.6, 1):.2f}"/>')
        if style == "dots" and i in (1, 2, 3):
            for k in range(3):
                parts.append(f'<circle cx="{x}" cy="{top + 40 + k * 32}" r="4" fill="{b}"/>')
        if style == "marble":
            for _ in range(3):
                y0 = r.uniform(top + 20, 280)
                parts.append(f'<path d="M{x - nw / 2 + 3},{y0:.0f} C{x - 8},{y0 - 30:.0f} {x + 8},{y0 + 30:.0f} {x + nw / 2 - 3},{y0 - 10:.0f}" stroke="{b}" stroke-width="5" fill="none" opacity=".85"/>')
        if style == "matte":
            parts.append(f'<path d="M{x - nw / 2 + 4},{top + nw * 0.5} Q{x - nw / 2 + 4},{top + 4} {x},{top + 4} Q{x + nw / 2 - 4},{top + 4} {x + nw / 2 - 4},{top + nw * 0.5}" stroke="{b}" stroke-width="4" fill="none"/>')
        if style not in ("matte",):
            parts.append(f'<path d="M{x - nw / 4},{top + 28} Q{x - nw / 4 + 4},{top + 14} {x - 2},{top + 12}" stroke="#FFFFFF" stroke-width="5" stroke-linecap="round" fill="none" opacity=".55"/>')
    parts.append("</svg>")
    return "".join(parts)


def receipt_png() -> bytes:
    """A tiny placeholder 'bank receipt' image (PNG) generated without extra libraries."""
    w, h = 240, 340
    px = [[(255, 255, 255)] * w for _ in range(h)]

    def rect(x0, y0, x1, y1, c):
        for y in range(y0, y1):
            for x in range(x0, x1):
                px[y][x] = c
    rect(0, 0, w, 44, (255, 204, 0))
    rect(20, 70, 200, 82, (60, 60, 60)); rect(20, 100, 150, 108, (150, 150, 150)); rect(20, 120, 170, 128, (150, 150, 150))
    rect(20, 170, 120, 190, (20, 120, 60)); rect(20, 220, 210, 226, (200, 200, 200)); rect(20, 240, 180, 246, (200, 200, 200))
    rect(20, 290, 220, 300, (120, 120, 120))
    raw = b"".join(b"\x00" + bytes(c for p in row for c in p) for row in px)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b"")


def is_empty() -> bool:
    return not db.q("SELECT 1 FROM users LIMIT 1", one=True)


def seed(history: bool = False):
    """Accounts, services, designs and hours. With history=True also ~100 days of fictional bookings (old v1.0 demo)."""
    rnd = random.Random(42)
    now = db.now()
    ts = db.iso(now)
    for wd in range(7):
        db.x("INSERT OR REPLACE INTO business_hours(weekday,open_time,close_time,closed) VALUES(?,?,?,?)", (wd, "10:00", "20:00", 1 if wd == 0 else 0))
    db.set_setting("deposit_amount", config.DEFAULT_DEPOSIT)
    db.set_setting("payment_details", config.PAYMENT_DETAILS)
    ai.seed_prompts()

    def add_user(name, email, phone, role, pw, tech=0, lang="en", perms="[]", created=None):
        return db.x("""INSERT INTO users(full_name,email,phone,password_hash,role,status,preferred_language,is_technician,permissions,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?)""", (name, email, phone, hash_password(pw), role, "ACTIVE", lang, tech, perms, created or ts))
    owner = add_user("Salon Owner", "owner@mosn.local", "+60100000001", "OWNER", "Owner@1234", tech=1)
    farah = add_user(STAFF_NAME, STAFF_EMAIL, "+60100000002", "STAFF", "Staff@1234", tech=1,
                     perms=json.dumps(["view_schedule", "view_clients", "add_notes"]))
    add_user("Group D Support", "admin@mosn.local", None, "ADMIN", "Admin@1234")
    techs = [owner, farah]

    svc_ids = []
    for name, desc, dur, price in SERVICES:
        svc_ids.append(db.x("INSERT INTO services(name,description,duration_mins,base_price,active) VALUES(?,?,?,?,1)", (name, desc, dur, price)))
    services = db.q("SELECT * FROM services")
    design_ids = []
    for i, (title, desc, tags, length, price, pal, style) in enumerate(DESIGNS):
        fname = f"seed-{i + 1:02d}.svg"
        (config.DESIGNS_DIR / fname).write_text(nail_svg(pal, style, i), encoding="utf-8")
        design_ids.append(db.x("INSERT INTO designs(title,description,image_path,tags,length,price_from,active,created_at) VALUES(?,?,?,?,?,?,1,?)",
                               (title, desc, fname, tags, length, price, db.iso(now - timedelta(days=120)))))

    clients = []
    for k, (name, email, phone, lang, allergy) in enumerate(CLIENTS):
        created = db.iso(now - timedelta(days=rnd.randint(110, 400)) if k != 8 else now - timedelta(days=5))
        uid = add_user(name, email, phone, "CLIENT", "Client@1234", lang=lang, created=created)
        db.x("INSERT INTO client_profiles(user_id,allergy_notes,marketing_consent,pdpa_consent_at) VALUES(?,?,?,?)", (uid, allergy, rnd.randint(0, 1), created))
        clients.append(uid)
    if not history:              # clean start: nothing in the past, so the demo workflow is easy to follow
        db.set_setting("reminders_done_for", "")
        db.set_setting("clean_start_done", "1")
        db.set_setting("names_v2_done", "1")
        db.set_setting("names_v3_done", "1")
        db.set_setting("names_v4_done", "1")
        db.x("INSERT INTO audit_logs(user_id,action,detail,created_at) VALUES(?,?,?,?)", (None, "DEMO_DATA_LOADED", "clean start – no past entries", ts))
        return

    # style preferences per client make the AI summaries meaningful
    prefs = {i: (rnd.choice(SHAPES), rnd.sample(["nude", "milky pink", "chrome", "red", "lilac", "emerald", "glitter gold", "pastel blue"], 2))
             for i in range(len(clients))}
    lapsed = {1, 3}            # Mashaal, Fatima: last visit > 6 weeks ago
    from .common import new_reference

    def book(cidx, start, svc, status, design=None, tech=None, note=True, reason=None, created=None):
        end = start + timedelta(minutes=svc["duration_mins"])
        from .slots import busy
        tech = tech or next((t for t in techs if not busy(t, start, end)), None)
        if tech is None:
            return None
        price = max(svc["base_price"], design and DESIGNS[design_ids.index(design)][4] or 0)
        cts = db.iso(created or start - timedelta(days=rnd.randint(2, 10)))
        aid = db.x("""INSERT INTO appointments(reference,client_user_id,staff_user_id,design_id,start_time,end_time,status,cancel_reason,created_at,updated_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?)""", (new_reference(), clients[cidx], tech, design, db.iso(start), db.iso(end), status, reason, cts, cts))
        db.x("INSERT INTO appointment_services(appointment_id,service_id,price_charged) VALUES(?,?,?)", (aid, svc["service_id"], price))
        if status in ("CONFIRMED", "COMPLETED", "NO_SHOW"):
            db.x("INSERT INTO deposits(appointment_id,amount,status,submitted_at,verified_by,verified_at) VALUES(?,?,?,?,?,?)",
                 (aid, config.DEFAULT_DEPOSIT, "VERIFIED", cts, owner, cts))
        if status == "COMPLETED" and note:
            shape, cols = prefs[cidx]
            txt = rnd.choice(NOTE_LINES)
            if cidx == 0:
                txt += " Used gel only (acrylic sensitivity)."
            db.x("""INSERT INTO visit_notes(appointment_id,staff_user_id,service_performed,nail_shape,colours_used,final_price,notes,created_at)
                    VALUES(?,?,?,?,?,?,?,?)""", (aid, tech, svc["name"], shape, ", ".join(cols), price, txt, db.iso(end)))
        return aid

    # ---- past 100 days
    day = now.date() - timedelta(days=100)
    while day < now.date():
        if day.weekday() != 0:
            n = rnd.choice([0, 1, 1, 2]) + (1 if day.weekday() >= 5 else 0)
            for _ in range(n):
                cidx = rnd.randrange(len(clients) - 1)
                if cidx in lapsed and (now.date() - day).days < 50:
                    continue
                hour = rnd.choice([10, 11, 12, 14, 15, 16, 17, 18])
                start = datetime.combine(day, datetime.min.time()).replace(hour=hour, minute=rnd.choice([0, 30]))
                svc = rnd.choice(services)
                design = rnd.choice(design_ids) if svc["name"] == "Gel with nail art" else None
                roll = rnd.random()
                status = "COMPLETED" if roll < 0.9 else ("NO_SHOW" if roll < 0.95 else "CANCELLED")
                book(cidx, start, svc, status, design, reason="Client unwell" if status == "CANCELLED" else None)
        day += timedelta(days=1)

    # ---- today and upcoming (skip closed Mondays)
    def next_open(d):
        while d.weekday() == 0:
            d += timedelta(days=1)
        return d
    today = next_open(now.date())
    tomorrow = next_open(now.date() + timedelta(days=1))
    later = next_open(now.date() + timedelta(days=3))
    s = {x["name"]: x for x in services}

    def at(d, h, m=0):
        return datetime.combine(d, datetime.min.time()).replace(hour=h, minute=m)
    if today == now.date():
        for h, ci, sv in ((max(10, min(now.hour + 1, 18)), 4, "Gel manicure"), (max(11, min(now.hour + 2, 18)), 2, "Builder gel overlay")):
            book(ci, at(today, h), s[sv], "CONFIRMED", tech=farah)
    book(0, at(tomorrow, 14), s["Gel French tip"], "CONFIRMED")
    book(1, at(tomorrow, 10), s["Gel manicure"], "CONFIRMED") if 1 not in lapsed else None
    book(2, at(tomorrow, 11, 30), s["Gel with nail art"], "CONFIRMED", design=design_ids[2])
    book(5, at(tomorrow, 16), s["Gel manicure"], "CONFIRMED")
    # pending deposit with a submitted receipt (owner sees it in the queue)
    aid = book(2, at(later, 17), s["Builder gel overlay"], "PENDING_DEPOSIT", created=now - timedelta(hours=3))
    path = storage.save_encrypted(receipt_png(), "receipts")
    db.x("UPDATE appointments SET hold_expires_at=? WHERE appointment_id=?", (db.iso(now + timedelta(hours=21)), aid))
    db.x("INSERT INTO deposits(appointment_id,amount,receipt_path,receipt_name,receipt_type,status,submitted_at) VALUES(?,?,?,?,?,?,?)",
         (aid, config.DEFAULT_DEPOSIT, path, "receipt_duitnow.png", "image/png", "SUBMITTED", db.iso(now - timedelta(hours=1))))
    # pending deposit not yet paid (client sees "Upload deposit")
    aid = book(0, at(later, 14), s["Gel with nail art"], "PENDING_DEPOSIT", design=design_ids[0], created=now - timedelta(hours=2))
    db.x("UPDATE appointments SET hold_expires_at=? WHERE appointment_id=?", (db.iso(now + timedelta(hours=22)), aid))
    db.x("INSERT INTO deposits(appointment_id,amount,status) VALUES(?,?,?)", (aid, config.DEFAULT_DEPOSIT, "AWAITING"))
    # custom design waiting for a quote
    aid = book(3, at(next_open(now.date() + timedelta(days=5)), 15), s["Gel with nail art"], "PENDING_QUOTE", created=now - timedelta(hours=5))
    db.x("UPDATE appointments SET is_custom=1, client_request=? WHERE appointment_id=?", ("3D floral on almond nails, reference photo of cherry blossoms", aid))

    # ---- messages and AI summaries
    db.x("""INSERT INTO messages(sender_id,recipient_id,kind,subject,body,status,created_at,sent_at) VALUES(?,?,?,?,?,?,?,?)""",
         (clients[3], owner, "MESSAGE", "Bringing my own polish?", "Hi! Can I bring my own polish for my next appointment?", "SENT",
          db.iso(now - timedelta(hours=6)), db.iso(now - timedelta(hours=6))))
    for p in db.q("SELECT client_id FROM client_profiles"):
        prof = db.q("SELECT c.*, u.full_name FROM client_profiles c JOIN users u ON u.user_id=c.user_id WHERE c.client_id=?", (p["client_id"],), one=True)
        notes = db.q("""SELECT v.*, a.start_time FROM visit_notes v JOIN appointments a ON a.appointment_id=v.appointment_id
                        WHERE a.client_user_id=? ORDER BY a.start_time DESC LIMIT 10""", (prof["user_id"],))
        if len(notes) >= 2:
            text = ai.rule_summary(notes, prof)
            if prof["allergy_notes"]:
                text = f"ALLERGY: {prof['allergy_notes']}. " + text
            db.x("INSERT INTO preference_summaries(client_id,summary_text,note_count,model,generated_at) VALUES(?,?,?,?,?)",
                 (p["client_id"], text, len(notes), "rule-based (seed)", ts))
    db.set_setting("reminders_done_for", "")
    db.set_setting("clean_start_done", "1")
    db.set_setting("names_v2_done", "1")
    db.set_setting("names_v3_done", "1")
    db.set_setting("names_v4_done", "1")
    db.x("INSERT INTO audit_logs(user_id,action,detail,created_at) VALUES(?,?,?,?)", (None, "DEMO_DATA_LOADED", "fictional sample data", ts))


STAFF_NAME, STAFF_EMAIL = "Jawad Hassan Khan", "jawad@mosn.local"
# v1.10: the demo people are the Group D members. Older databases are renamed once (old email → new person).
RENAMES = {"aisyah@example.com": 0, "meiling@example.com": 1, "jiahui@example.com": 2,
           "farhana@example.com": 3, "priya@example.com": 4, "chloe@example.com": 5}
RETIRED = ["siti@example.com", "grace@example.com", "nurul@example.com"]


def rename_demo_people():
    old_names = {}
    with db.tx() as c:
        for email, idx in RENAMES.items():
            u = c.execute("SELECT user_id, full_name FROM users WHERE email=?", (email,)).fetchone()
            if not u:
                continue
            name, new_email, phone, lang, allergy = CLIENTS[idx]
            if c.execute("SELECT 1 FROM users WHERE email=? AND user_id<>?", (new_email, u["user_id"])).fetchone():
                continue
            old_names[u["full_name"]] = name
            c.execute("UPDATE users SET full_name=?, email=?, phone=?, preferred_language=? WHERE user_id=?", (name, new_email, phone, lang, u["user_id"]))
            c.execute("UPDATE client_profiles SET allergy_notes=? WHERE user_id=?", (allergy, u["user_id"]))
        for email in RETIRED:          # the two extra old demo clients go, unless they already have bookings or messages
            u = c.execute("SELECT user_id FROM users WHERE email=?", (email,)).fetchone()
            if not u:
                continue
            uid = u["user_id"]
            used = c.execute("""SELECT (SELECT COUNT(*) FROM appointments WHERE client_user_id=?) +
                                       (SELECT COUNT(*) FROM messages WHERE sender_id=? OR recipient_id=?)""", (uid, uid, uid)).fetchone()[0]
            if not used:
                c.execute("DELETE FROM chat_sessions WHERE user_id=?", (uid,))
                c.execute("DELETE FROM preference_summaries WHERE client_id IN (SELECT client_id FROM client_profiles WHERE user_id=?)", (uid,))
                c.execute("DELETE FROM client_profiles WHERE user_id=?", (uid,))
                c.execute("DELETE FROM users WHERE user_id=?", (uid,))
        st = c.execute("SELECT user_id, full_name FROM users WHERE email='farah@mosn.local'").fetchone()
        if st and not c.execute("SELECT 1 FROM users WHERE email=?", (STAFF_EMAIL,)).fetchone():
            old_names[st["full_name"]] = STAFF_NAME
            c.execute("UPDATE users SET full_name=?, email=? WHERE user_id=?", (STAFF_NAME, STAFF_EMAIL, st["user_id"]))
        # names written inside earlier messages and AI summaries ("Hi Aisyah …") follow the new names too
        for old, new in old_names.items():
            for o, n in ((old, new), (old.split()[0], new.split()[0])):
                c.execute("UPDATE messages SET body=REPLACE(body,?,?), subject=REPLACE(subject,?,?)", (o, n, o, n))
                c.execute("UPDATE preference_summaries SET summary_text=REPLACE(summary_text,?,?)", (o, n))
    db.set_setting("names_v2_done", "1")


def rename_demo_client_v3():
    """v1.11: the login-page demo client is Aisya Daamia (was Jade Hassan Khan in v1.10)."""
    with db.tx() as c:
        u = c.execute("SELECT user_id FROM users WHERE email='jade@example.com'").fetchone()
        if u and not c.execute("SELECT 1 FROM users WHERE email='aisya@example.com'").fetchone():
            c.execute("UPDATE users SET full_name='Aisya Daamia', email='aisya@example.com' WHERE user_id=?", (u["user_id"],))
            for o, n in (("Jade Hassan Khan", "Aisya Daamia"), ("Jade", "Aisya")):
                c.execute("UPDATE messages SET body=REPLACE(body,?,?), subject=REPLACE(subject,?,?)", (o, n, o, n))
                c.execute("UPDATE preference_summaries SET summary_text=REPLACE(summary_text,?,?)", (o, n))
    db.set_setting("names_v3_done", "1")


def remove_client(email: str):
    """Deletes a demo client and everything linked to them (bookings, deposits, quotes, notes, messages, chat)."""
    with db.tx() as c:
        u = c.execute("SELECT user_id FROM users WHERE email=? AND role='CLIENT'", (email,)).fetchone()
        if not u:
            return
        uid = u["user_id"]
        appts = [r[0] for r in c.execute("SELECT appointment_id FROM appointments WHERE client_user_id=?", (uid,))]
        files = [r[0] for r in c.execute(f"SELECT receipt_path FROM deposits WHERE appointment_id IN ({','.join('?' * len(appts)) or 'NULL'})", appts) if r[0]]
        files += [r[0] for r in c.execute(f"SELECT photo_path FROM visit_notes WHERE appointment_id IN ({','.join('?' * len(appts)) or 'NULL'})", appts) if r[0]]
        c.execute("DELETE FROM messages WHERE sender_id=? OR recipient_id=?", (uid, uid))
        for a in appts:
            c.execute("DELETE FROM messages WHERE appointment_id=?", (a,))
            for t in ("appointment_services", "deposits", "quotes", "visit_notes"):
                c.execute(f"DELETE FROM {t} WHERE appointment_id=?", (a,))
            c.execute("DELETE FROM appointments WHERE appointment_id=?", (a,))
        c.execute("DELETE FROM preference_summaries WHERE client_id IN (SELECT client_id FROM client_profiles WHERE user_id=?)", (uid,))
        c.execute("DELETE FROM client_profiles WHERE user_id=?", (uid,))
        c.execute("DELETE FROM chat_sessions WHERE user_id=?", (uid,))
        c.execute("UPDATE audit_logs SET user_id=NULL WHERE user_id=?", (uid,))
        c.execute("DELETE FROM users WHERE user_id=?", (uid,))
    for f in files:
        try:
            storage.delete(f)
        except Exception:   # noqa: BLE001 – a missing file is fine
            pass


def remove_nur_aisya_v4():
    """v1.12: Nur A'isya Damia Binti Faizal is removed (Aisya Daamia is the demo client)."""
    remove_client("nuraisya@example.com")
    db.set_setting("names_v4_done", "1")


ACTIVITY_TABLES = ["messages", "deposits", "quotes", "visit_notes", "preference_summaries", "appointment_services", "appointments",
                   "chat_sessions", "ai_usage", "audit_logs"]


def clean():
    """Removes every past entry (bookings, deposits, quotes, visit notes, AI summaries, messages, chat history, AI usage
    and audit log) and the encrypted receipts/photos. Keeps accounts, services, designs, hours and settings, incl. the AI model."""
    with db.tx() as c:
        for t in ACTIVITY_TABLES:
            c.execute(f"DELETE FROM {t}")
    for f in config.FILES_DIR.rglob("*"):
        if f.is_file():
            try:
                f.unlink()
            except OSError:
                pass
    db.set_setting("reminders_done_for", "")
    db.set_setting("clean_start_done", "1")
    db.x("INSERT INTO audit_logs(user_id,action,detail,created_at) VALUES(?,?,?,?)", (None, "DEMO_CLEANED", "all past entries removed", db.iso(db.now())))
