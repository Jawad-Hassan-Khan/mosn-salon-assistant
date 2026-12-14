# MOSN Salon Assistant – working prototype

This is the working prototype of the system described in the Group D SRS: an assistant for the salon that runs on a local LLM. Everything runs on **one laptop**. The phones of clients and staff connect to that laptop over the **salon Wi-Fi**. No data leaves the laptop, and no cloud AI is used.

| Portal | Who | Opens at | Built for |
|---|---|---|---|
| Client Portal | clients | `#/c` | laptop first, adapts to phones (English / Bahasa Melayu / 中文) |
| Staff Portal | nail technicians | `#/s` | laptop / tablet (adapts to phones) |
| Owner Portal | salon owner (Admin) | `#/o` | laptop |
| System Admin | IT person | `#/a` | laptop |

All four portals are the same web app. The account that logs in decides which portal opens (SRS 3.2, role-based access).

---

## 1. Run it on your laptop

### What you need
* **Python 3.10 or newer.** Use 3.11 or 3.12 if you can. On Windows, download it from python.org and tick **"Add Python to PATH"** during setup.
* An internet connection **for the first run only**, to install the packages.
* *Optional, for the real AI:* **Ollama** (https://ollama.com) and about 6 GB of free disk space.

### Start it
**Windows:** unzip the folder and double-click **`start-windows.bat`**.

**macOS / Linux:** open Terminal in the folder and run:
```bash
chmod +x start-mac-linux.sh
./start-mac-linux.sh
```
The first run creates a `.venv` folder and installs the packages. This takes 1–2 minutes. After that, the app starts in a few seconds.

The window then shows something like:
```
  On this laptop : https://localhost:8443
  On your phone  : https://192.168.1.23:8443   (same Wi-Fi)
```
Open the **laptop** address in Chrome, Edge or Safari. The app uses HTTPS with a self-signed certificate (SRS: "HTTPS on the LAN"), so the browser warns you the first time. Click **Advanced → Proceed to localhost** to continue.

To stop the app, press **Ctrl + C** in that window or close the window.

### Demo accounts (also listed on the login page)
| Role | Email | Password |
|---|---|---|
| Owner | owner@mosn.local | Owner@1234 |
| Staff (technician) – Jawad Hassan Khan | jawad@mosn.local | Staff@1234 |
| Client – Aisya Daamia | aisya@example.com (also mashaal@, chiaying@, fatima@, lujain@, chloe@ … @example.com) | Client@1234 |
| System admin | admin@mosn.local | Admin@1234 |

The app starts **clean**: the demo accounts, 6 services, 12 designs and opening hours are ready, but there are no past bookings, messages or logs. Everything the marker sees during the demo is created live, step by step. To clear the slate again before another demo run, use `--clean` (below).

### Turn on the real local AI (optional but recommended)
Without Ollama the app still works fully in **basic mode**: the booking chat, search, recommendations and owner assistant use built-in rules instead of the LLM (SRS FR-AI-07, the fallback requirement).

1. Install Ollama on the laptop from https://ollama.com/download and open it once.
2. Log in as the **System Admin** (`admin@mosn.local` / `Admin@1234`) and open **System settings → AI model**.
3. Under **Install a model**, click **Install** next to *Qwen 2.5 – 7B* (or *Qwen 2.5 – 3B* on an 8 GB RAM laptop). You can also search ollama.com from the same box and install any other model. A progress bar shows the download.
4. Pick the model in the **Model used by the AI assistant** dropdown. That's it — the change applies immediately.
5. Optional: click **Install** next to *Smart search model* for better design search.

**Faster demo with cloud models (optional):** tick **Allow cloud models** on the same page, run `ollama signin` once in a terminal, then pick a cloud model (e.g. `deepseek-v4.1-flash:cloud`) in the dropdown. Replies are much faster, but client messages go to Ollama's servers, which the SRS privacy requirement does not allow, so use this for the prototype demo only and untick it to go back to local models. The owner can see which model is in use but only the System Admin can change it (SRS role split).

### Useful options
```
start-windows.bat --http          use plain HTTP on port 8000 (no certificate warning; fine for a demo)
start-windows.bat --fallback      ignore Ollama even if installed (basic mode)
start-windows.bat --clean         remove all bookings, messages and history before a demo (keeps accounts, designs, AI model)
start-windows.bat --reset-demo    wipe everything (incl. AI model choice) and start from the demo accounts again
start-windows.bat --port 9000     use another port
```
(On Mac/Linux, pass the same options to `./start-mac-linux.sh`.)

---

## 2. Open it on your phone

The phone does **not** need Ollama or anything installed. It only opens a web page served by the laptop, and the laptop does all the AI work (SRS 3.1).

1. Connect the **phone and the laptop to the same Wi-Fi network**. A phone hotspot works too: connect the laptop to the phone's hotspot.
2. Start the app on the laptop and note the **"On your phone"** address, e.g. `https://192.168.1.23:8443`. The owner dashboard also shows it under **Client link (salon Wi-Fi)**.
3. Type that address into **Chrome (Android)** or **Safari (iPhone)**.
   * The first time, the certificate warning appears. On Android: **Advanced → Proceed**. On iPhone: **Show Details → visit this website → Visit Website**.
   * If you started with `--http`, use `http://…:8000`. There is no warning in that case.
4. Log in as a client (e.g. `aisya@example.com` / `Client@1234`) and try **Chat → "Gel French tip with chrome this Saturday afternoon"**.
5. *Optional:* use **Add to Home Screen** (Safari share menu / Chrome ⋮ menu). The app then opens full-screen like an installed app.

**If the phone can't connect:**
* **Windows:** when Windows asks *"Allow Python on private networks?"*, click **Allow**. If you missed the prompt, go to Windows Security → Firewall → Allow an app → tick **Python** for **Private**. Also make sure the Wi-Fi is set as a **Private** network, not Public.
* **macOS:** System Settings → Network → Firewall → allow incoming connections for Python.
* University or café Wi-Fi often blocks devices from talking to each other ("client isolation"). Use a phone hotspot or a home router instead.
* Check that the address uses the laptop's **Wi-Fi** IP (usually `192.168.x.x` or `10.x.x.x`), not `localhost`.

---

## 3. A short demo script (≈ 5 minutes)
1. **Phone, client:** Chat → book a gel French tip for Saturday afternoon → tap a slot → confirm. Upload any image as the deposit receipt on the booking page.
2. **Laptop, owner:** Dashboard → *Deposit from …* → review the receipt → **Approve**. The client's booking turns *Confirmed* and the client gets a message.
3. **Owner → ✨ AI assistant:** ask *"Which clients haven't visited in 6 weeks?"* → **Draft reminders for these clients** → Messages → *Reminder drafts* → edit one → **Approve & send**.
4. Ask the assistant *"delete all clients"*. It refuses, because it is read-only (guardrail).
5. **Staff (log in as jawad@mosn.local, on a tablet or phone):** My schedule → see the allergy warning and the AI preference summary → **Add note** after the visit.
6. **Owner → Reports:** Monthly revenue → **CSV** or **Print / PDF**. **Settings → Run 20-message booking test** (target ≥ 90 %).

---

## 4. How the prototype maps to the SRS

| SRS area | Where in the app |
|---|---|
| FR-USR (accounts, PDPA consent, roles, lockout after 5 failed logins for 15 min, 8-hour sessions, activation and reset links) | Login / Register; Owner → Users |
| FR-BKG (slots, 24 h deposit hold, RM30 deposit, 48 h quotes, reschedule/cancel ≥ 24 h ahead) | Client Chat / Bookings; Owner → Appointments, Deposits & quotes |
| FR-AI (booking chat EN/BM/ZH, design recommendations, client summaries, owner assistant on a whitelist of 18 read-only queries, guardrails, fallback) | Client Chat & Designs; Staff schedule/profile; Owner → AI assistant; Settings |
| FR-MSG (inbox, AI reminder drafts that need owner approval, email copy, WhatsApp fallback) | Messages (all portals) |
| FR-SRC (global search, smart/semantic search, filters, role restrictions) | Search bar at the top of the staff and owner portals |
| FR-REC / CAT / DEP | Clients, Design catalogue, Deposits |
| FR-ADM (model settings, prompt versions activated only if the test passes, backups, audit) | System Admin → Settings; Audit log |
| NFR security | bcrypt passwords, JWT sessions, AES-256-GCM encrypted receipts/photos/backups, HTTPS, security headers, audit log, read-only DB connection for the assistant |
| NFR retention | receipts deleted after 90 days, audit kept 12 months, chat 30 days, nightly encrypted backups (keep 14) |

Use case → screen: UC-01/02 Register/Login · UC-03 Chat booking · UC-04 Design recommendations · UC-05–07 My bookings (view/reschedule/cancel) · UC-08 Deposit upload · UC-09 Inbox · UC-10 Staff schedule · UC-11 Client profile + AI summary · UC-12 Visit note · UC-13 Quotes · UC-14 Deposit verification · UC-15 AI assistant · UC-16 Reminder drafts · UC-17 Services & hours · UC-18 Catalogue · UC-19 Users · UC-20 Model settings · UC-21 Reports · UC-22 Backups · UC-23 Audit log.

---

## 5. Where the prototype differs from the SRS (honest list)
These are simplifications made for a student prototype. The design in the SRS is unchanged.
* **Database:** SQLite (a single file in `data/`) instead of PostgreSQL + pgvector. The design embeddings are stored with each design and compared with cosine similarity in Python. For a salon catalogue of under 1,000 designs the result is the same. The schema follows the ERD in SRS 5.5.
* **PDF reports:** reports export to **CSV** (opens in Excel) and print to **PDF via the browser's print dialog**, instead of server-side PDF generation.
* **Scheduler:** nightly jobs (reminder drafts after 9 am, backup and data retention after 2 am, expiry of deposit holds and quotes) run inside the app process. They only run while the app is running.
* **Email:** works if you fill in the SMTP settings in `.env`. Otherwise, messages are delivered in-app and the owner gets a WhatsApp link for each failed email (FR-MSG-06).
* **Certificate:** self-signed, so browsers show a one-time warning. A real deployment would install a local CA certificate on the salon devices.
* **Payments:** as in the SRS, there is no payment gateway. Clients upload a DuitNow/bank receipt and the owner verifies it.

## 6. Folder layout
```
run.py                  starts the server (HTTPS on 8443 by default)
start-windows.bat       one-click start for Windows
start-mac-linux.sh      start for macOS / Linux
backend/app/            FastAPI back end (routes_*.py, ai.py = AI orchestrator, whitelist.py, prompts.py, llm.py = Ollama client, jobs.py)
backend/app/static/     the built web app (ready to use – no Node.js needed)
frontend/src/           React source of the web app (only needed if you want to change the UI)
tests/                  automated API tests (pip install -r requirements-dev.txt, then: python -m pytest tests)
data/                   created on first run: database, encrypted files, keys, certificate – keep private
backups/                encrypted nightly backups
```

### Changing the UI (optional)
You need Node.js 18+. Then run:
```
cd frontend
npm install
npm run build
```
This rebuilds `backend/app/static`.

### Data and keys
`data/` holds the secret keys that encrypt receipts, photos and backups. Never share or commit this folder. Back up `data/` and `backups/` together; a backup can't be restored without the key in `data/`.
