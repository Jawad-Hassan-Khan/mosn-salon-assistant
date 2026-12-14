# Changelog – MOSN Salon Assistant prototype

All changes to the prototype are recorded here, newest first.

## 2026-12-13 – v1.12 Nur A'isya removed
- Nur A'isya Damia Binti Faizal is removed from the demo clients (Aisya Daamia is the demo client). Existing data:
  her account and everything linked to it (bookings, deposits, messages, chat) is removed on the next start.
- Demo clients are now: Aisya Daamia, Mashaal Shaker, Lee Chia Ying, Fatima Ezzahrae Arika,
  Lujain Yousaf Zeinablabideen and Chloe Thong.

## 2026-12-13 – v1.11 Demo client renamed to Aisya Daamia
- The login-page demo client (was Jade Hassan Khan) is now Aisya Daamia: aisya@example.com / Client@1234.
- Existing data is renamed automatically on the next start, including names inside earlier messages.

## 2026-12-13 – v1.10 Group D names, new look, dark mode
- Demo clients are now the group members: Jade Hassan Khan, Mashaal Shaker, Nur A'isya Damia Binti Faizal,
  Lee Chia Ying, Fatima Ezzahrae Arika, Lujain Yousaf Zeinablabideen and Chloe Thong. The demo staff member is
  Jawad Hassan Khan (jawad@mosn.local). Logins: e.g. jade@example.com / Client@1234.
- Existing data is renamed automatically once (names in earlier messages and AI summaries follow too);
  the two extra old demo clients are removed if they have no bookings or messages.
- New monochrome design in #171716, #e4e2dd, #a7a49e and black; new icon.
- Login / sign-up: left panel titled "Marsha-On-Some-Nails" with an original nail-swatch fan illustration and a
  "Private Local LLM" badge at the top left (also shown under the logo in every portal).
- Light / dark mode switch in every portal (sidebar, phone header, login page). The first visit follows the
  device setting; the choice is remembered per browser.

## 2026-12-11 – v1.9 AI replies work with "thinking" / cloud models
- Fix: with deepseek-v4.1-flash:cloud (a "thinking" model) every reply fell back to basic mode, because the model
  spent its whole reply budget on hidden reasoning and returned an empty answer. The app now asks models to answer
  directly (no hidden reasoning), retries without that switch for models that don't support it, and gives a thinking
  model more room once if it still comes back empty.
- AI errors are no longer silent: System Admin → AI model has a "Test the AI now" button that shows the model's
  reply and speed, or the exact error (e.g. "401 unauthorized – run ollama signin"), plus the last AI problem seen.
- The price guardrail now accepts totals of two real prices (e.g. gel manicure + removal).
- Basic mode answers "recommend me something" with popular designs instead of the services list.

## 2026-12-10 – v1.8 WhatsApp-style messaging
- Client Inbox, staff Messages and the owner's Messages are now conversations instead of email-style lists:
  bubbles left/right, day separators ("Today", "Yesterday"), times, ✓ sent / ✓✓ read ticks, Enter to send.
- The full history is kept in the database and shown oldest → newest. Booking updates and sent reminders appear
  in the same thread as "🔔 Booking update" / "⏰ Reminder" bubbles.
- Owner: two-pane "Chats" (conversation list with unread counts and search, "+ New" chat, thread on the right) and
  a separate "Reminder drafts" tab. Automatic notices for the owner have their own "Salon notifications" chat.
  Client profiles have a "💬 Message" button that opens that client's chat.
- "Message the salon" from a booking attaches the booking reference to the message.

## 2026-12-10 – v1.7 "Revenue this month" on the owner dashboard
- Replaces "Revenue this week" (which only counted completed visits, so it stayed at RM0 during a demo).
- Counts every booking this month that is paid for (deposit approved → Confirmed) or done (Completed). It goes up
  as soon as the owner approves a deposit; once a visit note is saved, the final price is used.
- The line underneath shows the deposits received this month.

## 2026-12-10 – v1.6 Mini calendar on the schedule
- Staff "My schedule" (and the owner's Schedule) has a month calendar, Monday first.
- Days are coloured: light pink = booked, solid pink = fully booked (75%+ of opening hours taken), grey = closed
  (Mondays and holidays). A small number shows how many appointments that day has; hover for booked hours.
- Click a date to open that day's schedule; ‹ › change month. Staff only see their own bookings; the owner sees the whole salon.

## 2026-12-10 – v1.5 Clean start for the demo
- All past entries removed: no sample bookings, deposits, quotes, visit notes, AI summaries, messages, chat history
  or logs. Accounts, services, designs, opening hours and the chosen AI model are kept.
- Existing data is cleaned automatically, once, the first time v1.5 starts.
- New `--clean` option (e.g. `start-windows.bat --clean`) empties everything again before another demo run.
- The old 100-day sample history is still available for testing: `--reset-demo --sample-history`.

## 2026-12-10 – v1.4 Optional cloud models for a faster demo
- New "Allow cloud models" tick box on System Admin → System settings → AI model (off by default = SRS behaviour).
- When ticked, Ollama cloud models (e.g. deepseek-v4.1-flash:cloud) can be picked in the dropdown and added from
  the ollama.com search. A warning shows while a cloud model is in use, and the client chat badge says "Cloud AI".
- Unticking switches the assistant back to an installed local model (or basic mode if none is installed).
- Cloud models need a free Ollama account: run `ollama signin` once on the laptop.

## 2026-12-10 – v1.3 Booking assistant answers questions
- The client chat now tells questions apart from booking requests. Questions ("What nail sets do you have?",
  "Are you open on Sunday?", "How long does gel last?", "When is my appointment?") get a real answer instead of
  "Which day would you like to come in?". Booking messages still go straight to free time slots.
- Answers are grounded in the salon's live data: services, prices, durations, designs, opening hours, closed
  dates, deposit and change rules, and the client's own upcoming bookings. General questions are answered briefly too.
- Guardrails: replies that mention a price not in the database are rejected, markdown is cleaned into "•" points,
  and hidden reasoning from "thinking" models is removed. The conversation so far is remembered for follow-ups.
- Works without the AI as well (basic mode answers common questions from the database in EN / BM / 中文).
- New prompt "Booking chat – answer client questions" can be edited under System settings → Prompts.

## 2026-12-10 – v1.2 Simple AI model chooser
- System Admin → System settings → **AI model** is now one simple screen: a dropdown of the models installed in
  Ollama on this laptop, plus an **Install a model** panel (recommended models, search of ollama.com, progress bar).
- Cloud-only models are listed but blocked, so all AI stays on the laptop (SRS privacy requirement).
- Temperature, reply length and the 20-message test moved under "Advanced".
- The owner sees the model in use (read-only); only the System Admin can change or install models.

## 2026-12-06 – v1.1 Laptop-first layout
- Client portal redesigned for laptops: left sidebar, wide pages, two-column chat with booking guide,
  5-column design gallery, booking cards grid, two-pane inbox, two-column profile.
- Login / register: split screen with a branded panel on laptops.
- Phones adapt from the laptop design (top bar + bottom tabs below ~820 px wide).

## 2026-12-06 – v1.0 First working prototype
- Four portals (Client, Staff, Owner, System Admin) covering UC-01 to UC-23 of the SRS.
- FastAPI back end, local LLM via Ollama (qwen2.5:7b + nomic-embed-text) with rule-based fallback.
- HTTPS on the salon LAN, encrypted files and backups, audit log, PDPA retention jobs.
