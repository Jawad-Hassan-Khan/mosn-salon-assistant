// Client Portal (mobile-first) – SRS 3.2.1, UC-01..UC-09.
import React, { useEffect, useRef, useState } from "react";
import { ChatThread } from "./chat.jsx";
import { api, go, useApi, fmtDate, fmtTime, fmtDateTime, rm, until, setSession, isoDate, parseLocal } from "./lib.js";
import { t, LANGS } from "./i18n.js";
import { Btn, Pill, Card, AIBox, Field, Spinner, Empty, ErrorMsg, Modal, Tabs, DesignImg, toast, useUnread, Confirm, AuthImg , ThemeToggle, LLMBadge } from "./ui.jsx";

const NAV = [["home", "/c"], ["chat", "/c/chat"], ["designs", "/c/designs"], ["bookings", "/c/bookings"], ["inbox", "/c/inbox"]];
const ICON = { home: "⌂", chat: "✉", designs: "✦", bookings: "▦", inbox: "☰" };

const PROFILE_IC = "☺";

// Wide screens (laptop) get the sidebar layout; narrow screens (phone) get the top bar + bottom tabs.
export function useWide(px = 821) {
  const q = `(min-width: ${px}px)`;
  const [w, setW] = useState(() => window.matchMedia(q).matches);
  useEffect(() => { const m = window.matchMedia(q); const on = () => setW(m.matches); m.addEventListener("change", on); return () => m.removeEventListener("change", on); }, [q]);
  return w;
}

export function ClientApp({ user, route, refreshUser }) {
  const L = t(user.preferred_language);
  const unread = useUnread();
  const p = route.path;
  let page;
  if (p === "/c" || p === "/") page = <Home user={user} L={L} />;
  else if (p === "/c/chat") page = <Chat user={user} L={L} query={route.query} />;
  else if (p === "/c/designs") page = <Designs user={user} L={L} />;
  else if (p === "/c/bookings") page = <Bookings L={L} />;
  else if (p.startsWith("/c/booking/")) page = <BookingDetail id={p.split("/")[3]} L={L} />;
  else if (p === "/c/inbox") page = <Inbox L={L} />;
  else if (p === "/c/profile") page = <Profile user={user} L={L} refreshUser={refreshUser} />;
  else page = <Home user={user} L={L} />;
  const active = p === "/c/profile" ? "profile" : NAV.find(([, href]) => href !== "/c" && p.startsWith(href.replace("/c/bookings", "/c/booking")))?.[0] || (p === "/c" || p === "/" ? "home" : "");
  const logout = async () => { try { await api("/auth/logout", { method: "POST" }); } catch { /* ignore */ } setSession(null, null); go("/login"); };
  return <div className="cportal">
    <aside className="side c-side">
      <div className="logo"><img src="/assets/icon.svg" alt="" width="32" height="32" /><div>MOSN Nails<div className="muted small">{L.client_portal}</div></div></div>
      <div className="side-badge"><LLMBadge /></div>
      <nav>{[...NAV, ["profile", "/c/profile"]].map(([k, href]) => <a key={k} href={"#" + href} className={`nav ${active === k ? "on" : ""}`}>
        <span className="nav-ic">{ICON[k] || PROFILE_IC}</span><span>{L[k]}</span>{k === "inbox" && unread.unread > 0 && <span className="nb">{unread.unread}</span>}</a>)}</nav>
      <div className="side-foot"><div className="small"><b>{user.full_name}</b><div className="muted">{user.email || user.phone}</div></div>
        <div className="row gap"><Btn small onClick={logout}>{L.logout}</Btn><ThemeToggle /></div></div>
    </aside>
    <div className="c-main">
      <header className="m-head"><a href="#/c" className="m-brand"><img src="/assets/icon.svg" alt="" width="26" height="26" />MOSN Nails</a>
        <div className="row gap"><ThemeToggle compact /><a href="#/c/profile" className="m-prof" aria-label={L.profile}>{user.full_name.charAt(0)}</a></div></header>
      <main className={`c-body ${p === "/c/chat" ? "is-chat" : ""}`}>{page}</main>
    </div>
    <nav className="m-nav">{NAV.map(([k, href]) => <a key={k} href={"#" + href} className={active === k ? "on" : ""}>
      <span className="ic">{ICON[k]}{k === "inbox" && unread.unread > 0 && <i className="dot">{unread.unread}</i>}</span>{L[k]}</a>)}</nav>
  </div>;
}

// ------------------------------------------------------------------ Home
function Home({ user, L }) {
  const up = useApi("/appointments?when=upcoming&status=PENDING_DEPOSIT,PENDING_QUOTE,CONFIRMED");
  const designs = useApi("/designs?active=1");
  const next = up.data && up.data[0];
  return <div className="stack">
    <div className="hero">
      <div><h1>{L.hello}, {user.full_name.split(" ")[0]}!</h1><p className="muted">{L.home_tag}</p></div>
      <div className="hero-actions">
        <button className="big-action" onClick={() => go("/c/chat")}><span>✉</span>{L.book_chat}</button>
        <button className="big-action" onClick={() => go("/c/designs")}><span>✦</span>{L.browse_designs}</button>
      </div>
    </div>
    <div className="grid home-grid">
      <div className="stack">
        <Card title={L.next_booking}>
          {up.loading ? <Spinner /> : !next ? <div className="row between"><p className="muted">{L.no_upcoming}</p><Btn kind="p" small onClick={() => go("/c/chat")}>{L.book_chat}</Btn></div> :
            <div className="next">
              <div className="next-date"><div className="nd-day">{fmtDate(next.start_time, { day: "numeric" })}</div><div className="nd-mon">{fmtDate(next.start_time, { month: "short" })}</div></div>
              <div className="grow">
                <div className="row between gap"><b className="big-t">{fmtDate(next.start_time, { weekday: "long" })} · {fmtTime(next.start_time)}</b><Pill s={next.status} label={L.status[next.status]} /></div>
                <div>{next.services.map(s => s.name).join(", ")}{next.design ? ` · ${next.design.title}` : ""}</div>
                <div className="muted small">{next.staff_name ? `${next.staff_name} · ` : ""}{rm(next.total)} · Ref {next.reference}</div>
                {next.status === "PENDING_DEPOSIT" && <div className="warn-text small">{L.held_until} {fmtDateTime(next.hold_expires_at)}</div>}
                <div className="pad-t"><Btn small onClick={() => go(`/c/booking/${next.appointment_id}`)}>{L.view_booking}</Btn></div>
              </div>
            </div>}
        </Card>
        {up.data && up.data.length > 1 && <Card title={L.upcoming}>{up.data.slice(1, 6).map(a =>
          <a key={a.appointment_id} href={`#/c/booking/${a.appointment_id}`} className="list-row"><span>{fmtDateTime(a.start_time)}<div className="muted small">{a.services.map(s => s.name).join(", ")}</div></span><Pill s={a.status} label={L.status[a.status]} /></a>)}</Card>}
      </div>
      <Card title={L.popular_designs} actions={<Btn small onClick={() => go("/c/designs")}>{L.see_all}</Btn>}>
        {designs.loading ? <Spinner /> : <div className="dgrid mini">{(designs.data || []).slice(0, 4).map(d =>
          <button key={d.design_id} className="dcard" onClick={() => go(`/c/chat?design=${d.design_id}`)}><DesignImg d={d} />
            <div className="dcard-b"><b className="small">{d.title}</b><div className="muted small">{L.from} {rm(d.price_from)}</div></div></button>)}</div>}
      </Card>
    </div>
  </div>;
}

// ------------------------------------------------------------------ Chat booking assistant (UC-03)
function Chat({ user, L, query }) {
  const [msgs, setMsgs] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState([]);
  const [pick, setPick] = useState(null);
  const [mode, setMode] = useState(null);
  const health = useApi("/health");
  const designId = query.design ? Number(query.design) : null;
  const design = useApi(designId ? `/designs?active=1` : null);
  const chosen = designId && design.data ? design.data.find(d => d.design_id === designId) : null;
  const end = useRef(null);

  useEffect(() => {
    api("/chat/history").then(h => {
      const intro = { role: "assistant", text: ({ en: "Hi! Ask me anything about our nails, prices and opening hours, or tell me what you'd like to book. English, BM or 中文 is fine.", ms: "Hai! Tanya apa sahaja tentang servis, harga dan waktu operasi kami, atau beritahu apa yang anda mahu tempah. Boleh guna BM, English atau 中文.", zh: "您好！可以问我任何关于美甲、价格和营业时间的问题，或告诉我想预约什么。中文、English 或 BM 都可以。" }[user.preferred_language] || "") };
      setMsgs(designId ? [intro] : [intro, ...h.history]);
      if (designId) api("/chat/reset", { method: "POST" });
    }).catch(() => {});
  }, []); // eslint-disable-line
  useEffect(() => { end.current && end.current.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs, options, busy]);

  const send = async (message) => {
    const m = (message ?? text).trim();
    if (!m || busy) return;
    setText(""); setOptions([]); setMsgs(x => [...x, { role: "user", text: m }]); setBusy(true);
    try {
      const r = await api("/chat/booking", { method: "POST", body: { message: m, design_id: designId } });
      setMsgs(x => [...x, { role: "assistant", text: r.reply }]); setOptions(r.options || []); setMode(r.ai);
    } catch (e) { setMsgs(x => [...x, { role: "assistant", text: e.message, error: true }]); }
    finally { setBusy(false); }
  };
  const reset = async () => { await api("/chat/reset", { method: "POST" }); setMsgs([]); setOptions([]); go("/c/chat"); };

  return <div className="chat-layout"><div className="chat card">
    <div className="row between chat-top"><div><b>{L.assistant_title}</b> <span className="pill info">{health.data?.cloud_model ? "Cloud AI" : L.ai_local}</span>
      {mode === "fallback" && <span className="pill warn" title="The local model is not running; using the rule-based assistant">basic mode</span>}</div>
      <Btn small onClick={reset}>{L.start_over}</Btn></div>
    {chosen && <div className="chosen phone-only"><DesignImg d={chosen} className="thumb" /><div><div className="small muted">{L.designs}</div><b>{chosen.title}</b> · {L.from} {rm(chosen.price_from)}</div></div>}
    <div className="bubbles">
      {msgs.map((m, i) => <div key={i} className={`bub ${m.role === "user" ? "me" : "bot"} ${m.error ? "error" : ""}`}>{m.text}</div>)}
      {busy && <div className="bub bot typing"><i /><i /><i /></div>}
      {options.length > 0 && <div className="slots">
        {options.map((o, i) => <button key={i} className="slot" onClick={() => setPick(o)}>
          <b>{o.label}</b><span>{o.service} · {o.duration} min · {o.custom ? "price by quote" : "est. " + rm(o.price)}</span></button>)}
        <div className="small muted">{L.tap_slot}</div></div>}
      <div ref={end} />
    </div>
    {msgs.length <= 1 && !busy && <div className="suggest phone-only">
      {["What nail sets do you have?", "Gel French tip with chrome this Saturday afternoon, under RM120", "Saya nak buat kuku gel esok petang", "我想星期六做法式美甲"].map(s =>
        <button key={s} className="tag" onClick={() => send(s)}>{s}</button>)}</div>}
    <form className="composer" onSubmit={e => { e.preventDefault(); send(); }}>
      <input value={text} onChange={e => setText(e.target.value)} placeholder={L.type_message} maxLength={500} aria-label={L.type_message} />
      <Btn kind="p" type="submit" busy={busy}>{L.send}</Btn></form>
    {pick && <BookSheet L={L} o={pick} designId={designId} onClose={() => setPick(null)} />}
  </div>
  <aside className="chat-side stack">
    {chosen && <Card title={L.designs}><DesignImg d={chosen} className="dimg" /><div className="pad-t"><b>{chosen.title}</b><div className="muted small">{L.from} {rm(chosen.price_from)}</div></div></Card>}
    <Card title={L.how_it_works}><ol className="steps"><li>{L.step1}</li><li>{L.step2}</li><li>{L.step3}</li></ol></Card>
    <Card title={L.try_saying}><div className="stack">{["What nail sets do you have?", "Gel French tip with chrome this Saturday afternoon, under RM120", "Saya nak buat kuku gel esok petang", "我想星期六做法式美甲"].map(x =>
      <button key={x} className="tag left" disabled={busy} onClick={() => send(x)}>{x}</button>)}</div></Card>
  </aside></div>;
}

function BookSheet({ L, o, designId, onClose }) {
  const hours = useApi("/hours");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const book = async () => {
    setBusy(true);
    try {
      const a = await api("/appointments", { method: "POST", body: { service_id: o.service_id, start: o.start, staff_user_id: o.staff_user_id, design_id: designId || o.design_id, custom: o.custom, client_request: note } });
      toast(L.status[a.status] + " · " + a.reference, "ok"); go(`/c/booking/${a.appointment_id}`);
    } catch (e) {
      toast(e.message, "bad"); onClose();
    } finally { setBusy(false); }
  };
  return <Modal title={L.confirm_booking} onClose={onClose}>
    <div className="stack">
      <div className="card flat"><b>{o.label}</b><div className="muted">{o.service} · {o.duration} min · {o.staff_name}</div>
        <div>{o.custom ? "Price: the owner will send a quote" : `Estimated price ${rm(o.price)}`}</div></div>
      {!o.custom && hours.data && <div className="small">{L.deposit}: <b>{rm(hours.data.deposit_amount)}</b> – {L.tap_slot}</div>}
      {o.custom && <Field label="Describe your custom design"><textarea rows={3} value={note} onChange={e => setNote(e.target.value)} placeholder="e.g. 3D flowers on almond nails" /></Field>}
      <div className="row end gap"><Btn onClick={onClose}>Back</Btn><Btn kind="p" busy={busy} onClick={book}>{L.confirm_booking}</Btn></div>
    </div>
  </Modal>;
}

// ------------------------------------------------------------------ Designs + AI recommendations (UC-04, UC-05)
function Designs({ user, L }) {
  const [desc, setDesc] = useState("");
  const [recs, setRecs] = useState(null);
  const [busy, setBusy] = useState(false);
  const [f, setF] = useState({ q: "", length: "", max_price: "" });
  const [show, setShow] = useState(null);
  const qs = new URLSearchParams(Object.entries(f).filter(([, v]) => v)).toString();
  const list = useApi(`/designs?${qs}`, [qs]);
  const find = async e => {
    e.preventDefault(); if (!desc.trim()) return; setBusy(true);
    try { setRecs(await api("/designs/recommend", { method: "POST", body: { description: desc, length: f.length || null, max_price: f.max_price ? Number(f.max_price) : null } })); }
    catch (x) { toast(x.message, "bad"); } finally { setBusy(false); }
  };
  return <div className="stack">
    <h1 className="wide-only">{L.designs}</h1>
    <AIBox label={L.describe_look}>
      <form onSubmit={find} className="row gap"><input value={desc} onChange={e => setDesc(e.target.value)} placeholder="soft pastel for a wedding guest, short nails" maxLength={300} />
        <Btn kind="p" busy={busy} type="submit">{L.find_designs}</Btn></form>
    </AIBox>
    {recs && <div><h3>{recs.popular_fallback ? "Popular designs" : L.top_matches}</h3>
      {recs.message && <p className="muted">{recs.message}</p>}
      <div className="dgrid">{recs.designs.map(d => <DesignCard key={d.design_id} d={d} L={L} reason={d.reason} onOpen={() => setShow(d)} />)}</div></div>}
    <div className="row between gap toolbar"><h3>{L.all_designs}</h3>
    <div className="filters inline">
      <input placeholder={L.search} value={f.q} onChange={e => setF({ ...f, q: e.target.value })} />
      <select value={f.length} onChange={e => setF({ ...f, length: e.target.value })}><option value="">{L.any_length}</option>
        <option value="short">{L.short}</option><option value="medium">{L.medium}</option><option value="long">{L.long}</option></select>
      <input type="number" placeholder={L.max_price} value={f.max_price} onChange={e => setF({ ...f, max_price: e.target.value })} />
    </div></div>
    {list.loading ? <Spinner /> : !list.data?.length ? <Empty>No designs match. Try removing a filter or describing the look above.</Empty> :
      <div className="dgrid">{list.data.map(d => <DesignCard key={d.design_id} d={d} L={L} onOpen={() => setShow(d)} />)}</div>}
    {show && <Modal title={show.title} onClose={() => setShow(null)} wide>
      <div className="grid two"><DesignImg d={show} className="dimg big" />
        <div className="stack"><p>{show.description}</p>
          <div>{(show.tags || "").split(",").filter(Boolean).map(x => <span key={x} className="tag">{x}</span>)}</div>
          {show.reason && <div className="reason">{show.reason}</div>}
          <div className="kpi">{L.from} {rm(show.price_from)}</div>
          <Btn kind="p" onClick={() => go(`/c/chat?design=${show.design_id}`)}>{L.book_design}</Btn></div></div>
    </Modal>}
  </div>;
}

function DesignCard({ d, L, reason, onOpen }) {
  return <button className="dcard" onClick={onOpen}>
    <DesignImg d={d} />
    <div className="dcard-b"><b>{d.title}</b><div className="muted small">{L.from} {rm(d.price_from)}</div>
      {reason && <div className="reason">{reason}</div>}</div></button>;
}

// ------------------------------------------------------------------ Bookings (UC-06..08)
function Bookings({ L }) {
  const [tab, setTab] = useState("upcoming");
  const list = useApi(`/appointments?when=${tab}`, [tab]);
  return <div className="stack">
    <div className="row between"><h1>{L.bookings}</h1><Btn kind="p" onClick={() => go("/c/chat")}>{L.book_chat}</Btn></div>
    <Tabs tabs={[["upcoming", L.upcoming], ["past", L.past]]} value={tab} onChange={setTab} />
    {list.loading ? <Spinner /> : !list.data?.length ? <Empty>{L.no_upcoming}</Empty> : <div className="bgrid">{
      list.data.map(a => <a key={a.appointment_id} href={`#/c/booking/${a.appointment_id}`} className="card booking">
        <div className="row between"><b>{fmtDateTime(a.start_time)}</b><Pill s={a.status} label={L.status[a.status]} /></div>
        <div className="muted small">{a.services.map(s => s.name).join(", ")}{a.design ? ` – ${a.design.title}` : ""} · {rm(a.total)} · Ref {a.reference}</div>
        {a.status === "PENDING_DEPOSIT" && a.deposit?.status === "AWAITING" && <div className="warn-text small">{L.held_until} {fmtDateTime(a.hold_expires_at)}</div>}
        {a.status === "PENDING_DEPOSIT" && a.deposit?.status === "SUBMITTED" && <div className="small">Receipt received – waiting for the owner to verify.</div>}
        {a.quote?.status === "SENT" && <div className="small info-text">Quote ready: {rm(a.quote.price)}</div>}
      </a>)}</div>}
  </div>;
}

function BookingDetail({ id, L }) {
  const a = useApi(`/appointments/${id}`);
  const hours = useApi("/hours");
  const [mode, setMode] = useState(null);
  if (a.loading) return <Spinner />;
  if (a.error) return <ErrorMsg error={a.error} />;
  const b = a.data;
  const side = b.status === "PENDING_DEPOSIT" && b.deposit;
  return <div className="stack">
    <div className="row"><a href="#/c/bookings" className="back">←</a><h1>{fmtDate(b.start_time, { weekday: "long", day: "numeric", month: "long" })}</h1></div>
    <div className={`grid ${side ? "two" : "detail-one"}`}><div className="stack">
    <Card>
      <div className="row between"><b>{fmtTime(b.start_time)} – {fmtTime(b.end_time)}</b><Pill s={b.status} label={L.status[b.status]} /></div>
      <div className="muted">{b.services.map(s => s.name).join(", ")}{b.design ? ` – ${b.design.title}` : ""}</div>
      <div className="muted small">Ref {b.reference} · {b.staff_name || ""} · {rm(b.total)}</div>
      {b.client_request && <div className="small pad-t">Your request: {b.client_request}</div>}
      {b.cancel_reason && <div className="small bad-text pad-t">{b.cancel_reason}</div>}
    </Card>
    {b.quote && b.quote.status === "SENT" && <Card title="Your quote">
      <div className="kpi">{rm(b.quote.price)}</div><p className="muted">{b.quote.note}</p>
      <div className="muted small">Please answer before {fmtDateTime(b.quote.expires_at)}.</div>
      <div className="row gap pad-t"><Btn kind="p" onClick={async () => { await api(`/quotes/${b.quote.quote_id}/accept`, { method: "POST" }); toast("Quote accepted", "ok"); a.reload(); }}>{L.accept_quote}</Btn>
        <Btn kind="r" onClick={async () => { await api(`/quotes/${b.quote.quote_id}/decline`, { method: "POST" }); a.reload(); }}>{L.decline}</Btn></div>
    </Card>}
    {["PENDING_DEPOSIT", "PENDING_QUOTE", "CONFIRMED"].includes(b.status) && <Card>
      {b.can_change ? <div className="row gap"><Btn onClick={() => setMode("move")}>{L.reschedule}</Btn><Btn kind="r" onClick={() => setMode("cancel")}>{L.cancel}</Btn></div>
        : <p className="muted small">{L.within_24h}</p>}
      <div className="pad-t"><a href={`#/c/inbox?appt=${b.appointment_id}`}>{L.write_salon}</a></div>
    </Card>}
    </div>
    {side && <Deposit b={b} L={L} hours={hours.data} reload={a.reload} />}
    </div>
    {mode === "move" && <Reschedule b={b} L={L} onClose={() => setMode(null)} onDone={a.reload} />}
    {mode === "cancel" && <CancelDlg b={b} L={L} onClose={() => setMode(null)} onDone={a.reload} />}
  </div>;
}

function Deposit({ b, L, hours, reload }) {
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(null);
  const submitted = b.deposit.status === "SUBMITTED";
  const submit = async () => {
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) return setErr(new Error("File is too large (max 5 MB)."));
    setBusy(true); setErr(null);
    const fd = new FormData(); fd.append("file", file);
    try { await api(`/appointments/${b.appointment_id}/deposit`, { method: "POST", form: fd }); toast("Receipt sent", "ok"); setFile(null); reload(); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return <Card title={`${L.deposit} ${rm(b.deposit.amount)}`}>
    <div className="warn-text small pad-b">{L.held_until} {fmtDateTime(b.hold_expires_at)} ({until(b.hold_expires_at)})</div>
    {submitted ? <p>Receipt received ({b.deposit.receipt_name}). {L.verify_note} You can upload a different file if needed.</p> : null}
    <div className="lbl">{L.pay_by}</div>
    <div className="paybox">{hours?.payment_details}<div className="muted small">Reference: {b.reference}</div></div>
    <div className="lbl pad-t">{L.upload_receipt}</div>
    <label className="drop"><input type="file" accept="image/jpeg,image/png,application/pdf" onChange={e => setFile(e.target.files[0])} hidden />
      {file ? <b>{file.name}</b> : <>⇪ {L.choose_file}<br /><span className="small">{L.file_rules}</span></>}</label>
    <ErrorMsg error={err} />
    <Btn kind="p block" busy={busy} disabled={!file} onClick={submit}>{L.submit_verification}</Btn>
    {!submitted && <div className="muted small center pad-t">{L.verify_note}</div>}
  </Card>;
}

function Reschedule({ b, L, onClose, onDone }) {
  const [day, setDay] = useState(isoDate(new Date(Date.now() + 2 * 86400000)));
  const svc = b.services[0];
  const s = useApi(`/slots?service_id=${svc.service_id}&date=${day}&days=1&ignore=${b.appointment_id}`, [day]);
  const [busy, setBusy] = useState(false);
  const minDay = isoDate(new Date(Date.now() + 86400000));
  return <Modal title={L.pick_time} onClose={onClose}>
    <Field label="Date"><input type="date" value={day} min={minDay} onChange={e => setDay(e.target.value)} /></Field>
    {s.loading ? <Spinner /> : !s.data?.days[0].slots.length ? <Empty>No free times that day.</Empty> :
      <div className="slotgrid">{s.data.days[0].slots.map(x => <button key={x.start} className="slot sm" disabled={busy} onClick={async () => {
        setBusy(true);
        try { await api(`/appointments/${b.appointment_id}/reschedule`, { method: "POST", body: { start: x.start } }); toast("Booking moved", "ok"); onDone(); onClose(); }
        catch (e) { toast(e.message, "bad"); } finally { setBusy(false); }
      }}>{fmtTime(x.start)}</button>)}</div>}
  </Modal>;
}

function CancelDlg({ b, L, onClose, onDone }) {
  const [reason, setReason] = useState("");
  return <Confirm title={L.cancel_booking} text={`${fmtDateTime(b.start_time)} · ${b.reference}`} okText={L.cancel_booking} danger onClose={onClose}
    onOk={async () => { await api(`/appointments/${b.appointment_id}/cancel`, { method: "POST", body: { reason } }); toast("Booking cancelled"); onDone(); }}>
    <Field label={L.reason_optional}><input value={reason} onChange={e => setReason(e.target.value)} /></Field>
  </Confirm>;
}

// ------------------------------------------------------------------ Inbox (UC-09) – one WhatsApp-style conversation with the salon
function Inbox({ L }) {
  const apptId = (window.location.hash.match(/appt=(\d+)/) || [])[1];
  const [appt, setAppt] = useState(null);
  useEffect(() => { if (apptId) api(`/appointments/${apptId}`).then(a => setAppt({ appointment_id: a.appointment_id, reference: a.reference })).catch(() => {}); }, [apptId]);
  return <div className="stack">
    <h1 className="wide-only">{L.inbox}</h1>
    <div className="card wa-card client-wa">
      <ChatThread peerId={0} appointment={appt} onClearAppointment={() => setAppt(null)} placeholder={L.type_message || "Type a message"}
        header={() => <div className="wa-peer"><span className="wa-av salon"><img src="/assets/icon.svg" alt="" width="22" height="22" /></span>
          <div><b>MOSN Nails</b><div className="muted small">{L.inbox_sub || "Messages, booking updates and reminders"}</div></div></div>} />
    </div>
  </div>;
}

function ComposeToSalon({ L, apptId, onClose, preset = "" }) {
  const [body, setBody] = useState(preset); const [busy, setBusy] = useState(false);
  return <Modal title={L.write_salon} onClose={onClose}>
    <textarea rows={5} value={body} onChange={e => setBody(e.target.value)} maxLength={2000} autoFocus />
    <div className="row end gap pad-t"><Btn onClick={onClose}>Back</Btn><Btn kind="p" busy={busy} disabled={!body.trim()} onClick={async () => {
      setBusy(true);
      try { await api("/messages", { method: "POST", body: { subject: "Message from client", body, appointment_id: apptId ? Number(apptId) : null } }); toast("Sent – see Inbox", "ok"); onClose(); }
      catch (e) { toast(e.message, "bad"); } finally { setBusy(false); }
    }}>{L.send}</Btn></div>
  </Modal>;
}

// ------------------------------------------------------------------ Profile (FR-USR-06, FR-REC-04)
function Profile({ user, L, refreshUser }) {
  const me = useApi("/auth/me");
  const [f, setF] = useState(null);
  const [pw, setPw] = useState({ current_password: "", new_password: "" });
  const [busy, setBusy] = useState(false);
  const [pdpa, setPdpa] = useState(false);
  useEffect(() => { if (me.data) setF({ full_name: me.data.full_name, phone: me.data.phone, email: me.data.email, preferred_language: me.data.preferred_language,
    allergy_notes: me.data.profile?.allergy_notes || "", marketing_consent: !!me.data.profile?.marketing_consent }); }, [me.data]);
  if (!f) return <Spinner />;
  const save = async body => {
    setBusy(true);
    try { const r = await api("/auth/me", { method: "PATCH", body }); setSession(r.token, r.user); refreshUser(r.user); toast(L.saved, "ok"); setPw({ current_password: "", new_password: "" }); }
    catch (e) { toast(e.message, "bad"); } finally { setBusy(false); }
  };
  return <div className="stack">
    <h1>{L.profile}</h1>
    <div className="grid two"><Card title={L.my_details}><div className="stack">
      <Field label={L.full_name}><input value={f.full_name} onChange={e => setF({ ...f, full_name: e.target.value })} /></Field>
      <Field label={L.mobile}><input value={f.phone || ""} onChange={e => setF({ ...f, phone: e.target.value })} /></Field>
      <Field label={L.email}><input value={f.email || ""} onChange={e => setF({ ...f, email: e.target.value })} /></Field>
      <div><div className="lbl">{L.language}</div><div className="langs">{LANGS.map(([k, l]) => <button key={k} className={`tag ${f.preferred_language === k ? "on" : ""}`} onClick={() => setF({ ...f, preferred_language: k })}>{l}</button>)}</div></div>
      <Field label={L.allergy}><textarea rows={2} value={f.allergy_notes} onChange={e => setF({ ...f, allergy_notes: e.target.value })} /></Field>
      <label className="check"><input type="checkbox" checked={f.marketing_consent} onChange={e => setF({ ...f, marketing_consent: e.target.checked })} /><span>{L.marketing}</span></label>
      <Btn kind="p" busy={busy} onClick={() => save(f)}>{L.save}</Btn></div></Card>
    <div className="stack"><Card title={L.change_password}><div className="stack">
      <Field label={L.current_password}><input type="password" value={pw.current_password} onChange={e => setPw({ ...pw, current_password: e.target.value })} /></Field>
      <Field label={L.new_password}><input type="password" minLength={8} value={pw.new_password} onChange={e => setPw({ ...pw, new_password: e.target.value })} /></Field>
      <Btn busy={busy} disabled={pw.new_password.length < 8} onClick={() => save(pw)}>{L.change_password}</Btn></div></Card>
    <Card title={L.privacy}><div className="stack"><p className="muted small">PDPA consent given {fmtDate(me.data.profile?.pdpa_consent_at, { day: "numeric", month: "short", year: "numeric" })}</p>
      <Btn onClick={() => setPdpa(true)}>{L.request_copy}</Btn>
      <Btn kind="r" onClick={async () => { try { await api("/auth/logout", { method: "POST" }); } catch { /* ignore */ } setSession(null, null); go("/login"); }}>{L.logout}</Btn></div></Card></div></div>
    {pdpa && <ComposeToSalon L={L} onClose={() => setPdpa(false)} preset="PDPA request: please send me a copy of the personal data MOSN holds about me." />}
  </div>;
}

export { parseLocal };
