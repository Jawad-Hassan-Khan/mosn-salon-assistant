// Staff Portal and shared desk pages (SRS 3.2.2): schedule, client profile + AI summary + visit notes, catalogue, messages, search.
import React, { useEffect, useState } from "react";
import { ChatThread } from "./chat.jsx";
import { api, go, useApi, fmtDate, fmtTime, fmtDateTime, rm, isoDate, setSession, parseLocal, since } from "./lib.js";
import { Btn, Pill, Card, AIBox, Field, Spinner, Empty, ErrorMsg, Modal, Tabs, DesignImg, toast, useUnread, AuthImg, ThemeToggle, LLMBadge } from "./ui.jsx";

export function Shell({ user, nav, active, children, badge = {} }) {
  const [open, setOpen] = useState(false);
  const portal = { OWNER: "Owner Portal", STAFF: "Staff Portal", ADMIN: "Administration" }[user.role];
  const logout = async () => { try { await api("/auth/logout", { method: "POST" }); } catch { /* ignore */ } setSession(null, null); go("/login"); };
  return <div className="desk">
    <aside className={`side ${open ? "open" : ""}`}>
      <div className="logo"><img src="/assets/icon.svg" alt="" width="32" height="32" /><div>MOSN Salon<div className="muted small">{portal}</div></div></div>
      <div className="side-badge"><LLMBadge /></div>
      <nav>{nav.map(([href, label]) => <a key={href} href={"#" + href} onClick={() => setOpen(false)} className={`nav ${active === href ? "on" : ""}`}>
        {label}{badge[href] ? <span className="nb">{badge[href]}</span> : null}</a>)}</nav>
      <div className="side-foot"><div className="small"><b>{user.full_name}</b><div className="muted">{user.email}</div></div>
        <div className="row gap"><Btn small onClick={logout}>Log out</Btn><ThemeToggle /></div></div>
    </aside>
    <div className="desk-main">
      <div className="topbar"><button className="burger" onClick={() => setOpen(!open)} aria-label="Menu">☰</button>
        {user.role !== "ADMIN" && <form className="gsearch" onSubmit={e => { e.preventDefault(); const q = e.target.q.value.trim(); if (q) go(`/search?q=${encodeURIComponent(q)}`); }}>
          <input name="q" placeholder="🔍 Search clients, bookings, designs, notes…" aria-label="Search" /></form>}
        <span className="topbar-theme"><ThemeToggle compact /></span></div>
      <div className="content">{children}</div>
    </div>
  </div>;
}

export function StaffApp({ user, route, extra = {} }) {
  const unread = useUnread();
  const p = route.path;
  const perms = user.permissions?.length ? user.permissions : ["view_schedule", "view_clients", "add_notes"];
  const nav = [["/s", "My schedule"], ["/clients", "Clients"], ["/s/catalogue", "Design catalogue"], ["/s/messages", "Messages"],
    ...(perms.includes("verify_deposits") ? [["/s/deposits", "Deposits"]] : []), ...(perms.includes("reports") ? [["/s/reports", "Reports"]] : [])];
  const { DepositsQuotes, Reports } = extra;
  let page, active = p;
  if (p === "/" || p === "/s") { page = <Schedule user={user} />; active = "/s"; }
  else if (p === "/clients") page = <ClientList />;
  else if (p.startsWith("/clients/")) { page = <ClientProfile id={p.split("/")[2]} user={user} />; active = "/clients"; }
  else if (p === "/s/catalogue") page = <CatalogueView />;
  else if (p === "/s/messages") page = <StaffMessages />;
  else if (p === "/s/deposits" && DepositsQuotes) page = <DepositsQuotes />;
  else if (p === "/s/reports" && Reports) page = <Reports user={user} />;
  else if (p === "/search") page = <SearchPage user={user} q={route.query.q} />;
  else page = <Schedule user={user} />;
  return <Shell user={user} nav={nav} active={active} badge={{ "/s/messages": unread.unread }}>{page}</Shell>;
}

// ------------------------------------------------------------------ schedule (UC-10)
export function Schedule({ user }) {
  const [day, setDay] = useState(isoDate(new Date()));
  const s = useApi(`/schedule?date=${day}`, [day]);
  const [note, setNote] = useState(null);
  const shift = n => { const d = parseLocal(day); d.setDate(d.getDate() + n); setDay(isoDate(d)); };
  const nxt = s.data?.next;
  return <div>
    <div className="top"><div><h1>{user.role === "OWNER" ? "Schedule" : "My schedule"}</h1>
      <div className="muted">{fmtDate(day, { weekday: "long", day: "numeric", month: "long", year: "numeric" })}{user.role === "STAFF" ? ` · Nail technician: ${user.full_name}` : ""}</div></div>
      <div className="row gap"><Btn small onClick={() => shift(-1)}>← Prev</Btn><Btn small onClick={() => setDay(isoDate(new Date()))}>Today</Btn><Btn small onClick={() => shift(1)}>Next →</Btn></div></div>
    {s.loading ? <Spinner /> : s.error ? <ErrorMsg error={s.error} /> :
      <div className="grid side-right">
        <Card>{!s.data.appointments.length ? <Empty>No appointments on this day.</Empty> :
          <div className="tbl-wrap"><table><thead><tr><th>Time</th><th>Client</th><th>Service</th><th>Duration</th><th>Status</th><th /></tr></thead><tbody>
            {s.data.appointments.map(a => {
              const allergy = a.client?.allergy_notes;
              const mins = (parseLocal(a.end_time) - parseLocal(a.start_time)) / 60000;
              return <tr key={a.appointment_id}>
                <td><b>{fmtTime(a.start_time)}</b></td>
                <td>{a.client?.full_name}{allergy && <div className="allergy">⚠ {allergy}</div>}</td>
                <td>{a.services.map(x => x.name).join(", ")}{a.design ? <div className="muted small">{a.design.title}</div> : null}</td>
                <td>{mins} min</td><td><Pill s={a.status} /></td>
                <td className="nowrap">{a.client?.client_id && <Btn small onClick={() => go(`/clients/${a.client.client_id}`)}>Open</Btn>}
                  {a.status === "CONFIRMED" && !a.visit_note && parseLocal(a.start_time) <= new Date(new Date().setHours(23, 59)) &&
                    <Btn small kind="p" onClick={() => setNote(a)}>Add note</Btn>}</td></tr>;
            })}</tbody></table></div>}</Card>
        <div className="stack">
          <MiniCalendar day={day} setDay={setDay} staff={user.role === "STAFF"} />
          <Card title={day === isoDate(new Date()) ? "Today at a glance" : "Day at a glance"}><div className="muted">Booked hours</div><div className="kpi">{s.data.booked_hours} h</div>
            <div className="meter"><i style={{ width: `${Math.min(100, s.data.booked_hours / 10 * 100)}%` }} /></div>
            <div className="muted pad-t">Clients</div><div className="kpi">{s.data.clients}</div></Card>
          {nxt && <AIBox label={`AI preference summary – next client (${fmtTime(nxt.start_time)})`}>
            <b>{nxt.client?.full_name}</b>
            {nxt.client?.allergy_notes && <div className="allergy">⚠ Allergy: {nxt.client.allergy_notes}</div>}
            <p className="small pad-t">{nxt.summary?.summary_text || "No summary yet – open the profile to create one."}</p>
            {nxt.client?.client_id && <Btn small onClick={() => go(`/clients/${nxt.client.client_id}`)}>Open profile</Btn>}
          </AIBox>}
        </div>
      </div>}
    {note && <VisitNote a={note} onClose={() => setNote(null)} onDone={() => { setNote(null); s.reload(); }} />}
  </div>;
}

// ------------------------------------------------------------------ mini month calendar
function MiniCalendar({ day, setDay, staff }) {
  const [month, setMonth] = useState(day.slice(0, 7));
  useEffect(() => setMonth(day.slice(0, 7)), [day]);
  const cal = useApi(`/schedule/month?month=${month}`, [month]);
  const shift = n => { const [y, m] = month.split("-").map(Number); const d = new Date(y, m - 1 + n, 1); setMonth(`${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`); };
  const today = isoDate(new Date());
  const title = new Date(month + "-01T00:00:00").toLocaleDateString("en-GB", { month: "long", year: "numeric" });
  return <Card className="minical">
    <div className="mc-head"><button className="mc-nav" onClick={() => shift(-1)} aria-label="Previous month">‹</button><b>{title}</b>
      <button className="mc-nav" onClick={() => shift(1)} aria-label="Next month">›</button></div>
    <div className="mc-grid">
      {["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"].map(w => <span key={w} className="mc-wd">{w}</span>)}
      {cal.data && Array.from({ length: cal.data.first_weekday }, (_, i) => <span key={"e" + i} />)}
      {cal.data?.days.map(d => <button key={d.date} onClick={() => setDay(d.date)}
        className={`mc-day ${d.level} ${d.date === day ? "sel" : ""} ${d.date === today ? "today" : ""}`}
        title={d.level === "closed" ? `Closed${d.note ? ` – ${d.note}` : ""}` : d.count ? `${d.count} appointment${d.count > 1 ? "s" : ""} · ${d.hours} h booked` : "No appointments"}>
        {Number(d.date.slice(8))}{d.count > 0 && <i>{d.count}</i>}</button>)}
    </div>
    <div className="mc-legend"><span><i className="lg booked" />Booked</span><span><i className="lg full" />{staff ? "Fully booked" : "Busy (75%+)"}</span><span><i className="lg closed" />Closed</span></div>
  </Card>;
}

// ------------------------------------------------------------------ visit note (UC-12)
export function VisitNote({ a, onClose, onDone }) {
  const [f, setF] = useState({ service_performed: a.services.map(s => s.name).join(" + "), nail_shape: "", colours_used: "", final_price: a.total ?? "", notes: "" });
  const [photo, setPhoto] = useState(null);
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(null);
  const save = async () => {
    setBusy(true); setErr(null);
    const fd = new FormData(); Object.entries(f).forEach(([k, v]) => fd.append(k, v)); if (photo) fd.append("photo", photo);
    try { const r = await api(`/appointments/${a.appointment_id}/visit-note`, { method: "POST", form: fd }); toast("Visit note saved · appointment completed", "ok"); onDone(r); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return <Modal title={`Add visit note – ${fmtTime(a.start_time)} ${a.client?.full_name || ""}`} onClose={onClose}>
    <div className="stack">
      <Field label="Service performed"><input value={f.service_performed} onChange={e => setF({ ...f, service_performed: e.target.value })} /></Field>
      <div className="grid2"><Field label="Nail shape"><select value={f.nail_shape} onChange={e => setF({ ...f, nail_shape: e.target.value })}>
        <option value="">Choose…</option>{["short almond", "almond", "square", "squoval", "oval", "round", "coffin", "stiletto"].map(x => <option key={x}>{x}</option>)}</select></Field>
        <Field label="Final price (RM)"><input type="number" value={f.final_price} onChange={e => setF({ ...f, final_price: e.target.value })} /></Field></div>
      <Field label="Colours / products used"><input value={f.colours_used} onChange={e => setF({ ...f, colours_used: e.target.value })} placeholder="e.g. milky pink, silver chrome powder" /></Field>
      <Field label="Notes"><textarea rows={3} value={f.notes} onChange={e => setF({ ...f, notes: e.target.value })} placeholder="e.g. wants slightly longer next time" /></Field>
      <Field label="Photo (optional, stored encrypted on this laptop)"><input type="file" accept="image/*" onChange={e => setPhoto(e.target.files[0])} /></Field>
      <ErrorMsg error={err} />
      <div className="row end gap"><Btn onClick={onClose}>Cancel</Btn><Btn kind="p" busy={busy} onClick={save}>Save note</Btn></div>
    </div></Modal>;
}

// ------------------------------------------------------------------ clients (FR-REC)
export function ClientList() {
  const [q, setQ] = useState("");
  const list = useApi(`/clients?q=${encodeURIComponent(q)}`, [q]);
  return <div>
    <div className="top"><h1>Clients</h1><input className="w300" placeholder="Search name or phone" value={q} onChange={e => setQ(e.target.value)} /></div>
    <Card>{list.loading ? <Spinner /> : !list.data?.length ? <Empty>No clients found.</Empty> :
      <div className="tbl-wrap"><table><thead><tr><th>Name</th><th>Phone</th><th>Visits</th><th>Last visit</th><th>Language</th><th /></tr></thead><tbody>
        {list.data.map(c => <tr key={c.client_id} className="click" onClick={() => go(`/clients/${c.client_id}`)}>
          <td><b>{c.full_name}</b>{c.allergy_notes && <div className="allergy">⚠ {c.allergy_notes}</div>}</td><td>{c.phone}</td><td>{c.visits}</td>
          <td>{c.last_visit ? fmtDate(c.last_visit) : "–"}</td><td>{{ en: "English", ms: "BM", zh: "中文" }[c.preferred_language]}</td><td><Btn small>Open</Btn></td></tr>)}
      </tbody></table></div>}</Card>
  </div>;
}

export function ClientProfile({ id, user }) {
  const c = useApi(`/clients/${id}`);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState(null);
  const [editAllergy, setEditAllergy] = useState(null);
  if (c.loading) return <Spinner />;
  if (c.error) return <ErrorMsg error={c.error} />;
  const { profile: p, history, notes, summary } = c.data;
  const today = isoDate(new Date());
  const todays = history.find(h => h.start_time.slice(0, 10) <= today && h.status === "CONFIRMED" && !h.visit_note);
  const refresh = async () => { setBusy(true); try { await api(`/clients/${id}/summary`, { method: "POST" }); c.reload(); } catch (e) { toast(e.message, "bad"); } finally { setBusy(false); } };
  return <div>
    <div className="top"><div><a href="#/clients" className="back">←</a> <h1 className="inline">{p.full_name}</h1>
      <div className="muted">Client since {fmtDate(p.created_at, { month: "short", year: "numeric" })} · {c.data.visits} visits · prefers {{ en: "English", ms: "Bahasa Melayu", zh: "Chinese" }[p.preferred_language]} · {p.phone}</div></div>
      <div className="row gap">{user.role === "OWNER" && <OwnerClientActions id={id} p={p} reload={c.reload} />}
        <Btn small onClick={() => setEditAllergy(p.allergy_notes || "")}>Edit allergy</Btn></div></div>
    {p.allergy_notes && <div className="allergy-banner">⚠ Allergy: {p.allergy_notes}</div>}
    <div className="grid two">
      <div className="stack">
        <AIBox label={`AI preference summary${summary ? ` (from ${summary.note_count} visit notes · ${fmtDate(summary.generated_at)} · ${summary.model})` : ""}`}>
          <p>{summary ? summary.summary_text : "No summary yet."}</p>
          <div className="row gap"><Btn small busy={busy} onClick={refresh}>Refresh summary</Btn><span className="muted small">Staff should check before relying on it.</span></div>
        </AIBox>
        <Card title="Visit history">{!notes.length ? <Empty>No visit notes yet.</Empty> :
          <div className="tbl-wrap"><table><thead><tr><th>Date</th><th>Service</th><th>Shape / colours</th><th>Price</th><th>Tech</th></tr></thead><tbody>
            {notes.map(n => <tr key={n.note_id}><td className="nowrap">{fmtDate(n.start_time)}</td><td>{n.service_performed}<div className="muted small">{n.notes}</div>
              {n.has_photo ? <AuthImg src={`/api/visit-notes/${n.note_id}/photo`} className="thumb" alt="visit photo" /> : null}</td>
              <td>{n.nail_shape}<div className="muted small">{n.colours_used}</div></td><td>{rm(n.final_price)}</td><td>{n.staff_name}</td></tr>)}
          </tbody></table></div>}</Card>
      </div>
      <div className="stack">
        {todays && <Card title={`Today ${fmtTime(todays.start_time)}`}><p>{todays.services.map(s => s.name).join(", ")}{todays.design ? ` – ${todays.design.title}` : ""}</p>
          <Btn kind="p" onClick={() => setNote(todays)}>Add visit note</Btn></Card>}
        <Card title="Bookings">{history.slice(0, 12).map(h => <div key={h.appointment_id} className="list-row">
          <span>{fmtDateTime(h.start_time)}<div className="muted small">{h.services.map(s => s.name).join(", ")}</div></span><Pill s={h.status} /></div>)}</Card>
      </div>
    </div>
    {note && <VisitNote a={{ ...note, client: { full_name: p.full_name } }} onClose={() => setNote(null)} onDone={() => { setNote(null); c.reload(); }} />}
    {editAllergy !== null && <Modal title="Allergy / skin notes" onClose={() => setEditAllergy(null)}>
      <textarea rows={3} value={editAllergy} onChange={e => setEditAllergy(e.target.value)} />
      <div className="row end gap pad-t"><Btn onClick={() => setEditAllergy(null)}>Cancel</Btn><Btn kind="p" onClick={async () => {
        await api(`/clients/${id}`, { method: "PATCH", body: { allergy_notes: editAllergy } }); setEditAllergy(null); c.reload(); }}>Save</Btn></div></Modal>}
  </div>;
}

function OwnerClientActions({ id, p, reload }) {
  const [confirm, setConfirm] = useState(false);
  const [typed, setTyped] = useState("");
  return <>
    <Btn small onClick={async () => {
      const res = await api(`/clients/${id}/export`, { raw: true }); const blob = await res.blob();
      const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `client-${id}-data.json`; a.click();
    }}>Export data (PDPA)</Btn>
    <Btn small onClick={() => go(`/o/messages?with=${p.user_id}`)}>💬 Message</Btn>
    <Btn small kind="r" onClick={() => setConfirm(true)}>Anonymise</Btn>
    {confirm && <Modal title="Anonymise client" onClose={() => setConfirm(false)}>
      <p>This removes {p.full_name}'s name, contact details, notes, photos, receipts and messages. Booking and payment history is kept without personal data. This cannot be undone.</p>
      <Field label='Type "DELETE" to confirm'><input value={typed} onChange={e => setTyped(e.target.value)} /></Field>
      <div className="row end gap"><Btn onClick={() => setConfirm(false)}>Back</Btn><Btn kind="r" disabled={typed !== "DELETE"} onClick={async () => {
        await api(`/clients/${id}/anonymise`, { method: "POST" }); toast("Client anonymised"); setConfirm(false); reload(); }}>Anonymise</Btn></div>
    </Modal>}
  </>;
}

// ------------------------------------------------------------------ catalogue (view)
export function CatalogueView() {
  const [q, setQ] = useState("");
  const list = useApi(`/designs?q=${encodeURIComponent(q)}&active=1`, [q]);
  const [desc, setDesc] = useState(""); const [recs, setRecs] = useState(null);
  return <div>
    <div className="top"><h1>Design catalogue</h1><input className="w300" placeholder="Search designs" value={q} onChange={e => setQ(e.target.value)} /></div>
    <AIBox label="Help a client choose – describe the look">
      <form className="row gap" onSubmit={async e => { e.preventDefault(); setRecs(await api("/designs/recommend", { method: "POST", body: { description: desc } })); }}>
        <input value={desc} onChange={e => setDesc(e.target.value)} placeholder="e.g. something sparkly for Raya" /><Btn kind="p" type="submit">Find</Btn></form>
      {recs && <div className="dgrid pad-t">{recs.designs.map(d => <div key={d.design_id} className="dcard"><DesignImg d={d} /><div className="dcard-b"><b>{d.title}</b><div className="reason">{d.reason}</div></div></div>)}</div>}
    </AIBox>
    {list.loading ? <Spinner /> : <div className="dgrid pad-t">{list.data.map(d => <div key={d.design_id} className="dcard"><DesignImg d={d} />
      <div className="dcard-b"><b>{d.title}</b><div className="muted small">from {rm(d.price_from)} · {d.length} · booked {d.bookings}×</div></div></div>)}</div>}
  </div>;
}

// ------------------------------------------------------------------ staff messages – conversation with the owner
function StaffMessages() {
  return <div>
    <div className="top"><h1>Messages</h1></div>
    <div className="card wa-card desk-wa">
      <ChatThread peerId={0} header={() => <div className="wa-peer"><span className="wa-av salon"><img src="/assets/icon.svg" alt="" width="22" height="22" /></span>
        <div><b>Salon owner</b><div className="muted small">Your conversation with the owner</div></div></div>} />
    </div>
  </div>;
}

// ------------------------------------------------------------------ global search (FR-SRC-03..06)
export function SearchPage({ user, q = "" }) {
  const [query, setQuery] = useState(q);
  const [f, setF] = useState({ type: "all", from: "", to: "", status: "", smart: "1" });
  useEffect(() => setQuery(q), [q]);
  const params = new URLSearchParams({ q: query, smart: f.smart, ...(f.from && { from: f.from }), ...(f.to && { to: f.to }), ...(f.status && { status: f.status }) }).toString();
  const r = useApi(query.length >= 2 ? `/search?${params}` : null, [params]);
  const d = r.data || { designs: [], bookings: [], clients: [], notes: [] };
  const counts = { designs: d.designs.length, bookings: d.bookings.length, clients: d.clients.length, notes: d.notes.length };
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const show = k => f.type === "all" || f.type === k;
  return <div>
    <div className="top"><div><h1>Search results for “{query}”</h1><div className="muted">{total} results · searched clients, bookings, designs and visit notes</div></div>
      <form onSubmit={e => { e.preventDefault(); go(`/search?q=${encodeURIComponent(e.target.q.value)}`); }}><input name="q" className="w300" defaultValue={query} key={query} /></form></div>
    <div className="filters wide">
      <div className="tabs inline">{[["all", `All (${total})`], ["designs", `Designs (${counts.designs})`], ["bookings", `Bookings (${counts.bookings})`], ["clients", `Clients (${counts.clients})`], ["notes", `Notes (${counts.notes})`]].map(([k, l]) =>
        <button key={k} className={`tab ${f.type === k ? "on" : ""}`} onClick={() => setF({ ...f, type: k })}>{l}</button>)}</div>
      <input type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} aria-label="From" />
      <input type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} aria-label="To" />
      <select value={f.status} onChange={e => setF({ ...f, status: e.target.value })}><option value="">Any status</option>
        {["CONFIRMED", "COMPLETED", "PENDING_DEPOSIT", "PENDING_QUOTE", "CANCELLED", "NO_SHOW"].map(s => <option key={s} value={s}>{s.replace("_", " ").toLowerCase()}</option>)}</select>
      <label className="check inline"><input type="checkbox" checked={f.smart === "1"} onChange={e => setF({ ...f, smart: e.target.checked ? "1" : "0" })} /><span>✨ Smart search (AI)</span></label>
    </div>
    {r.loading && query.length >= 2 ? <Spinner /> : <div className="grid two">
      {show("designs") && <Card title="Designs">{!d.designs.length ? <Empty>No designs.</Empty> : <div className="dgrid small">{d.designs.map(x =>
        <div key={x.design_id} className="dcard"><DesignImg d={x} /><div className="dcard-b"><b>{x.title}</b><div className="muted small">{rm(x.price_from)}</div><div className="reason">{x.reason}</div></div></div>)}</div>}</Card>}
      {show("bookings") && <Card title="Bookings">{!d.bookings.length ? <Empty>No bookings.</Empty> : <div className="tbl-wrap"><table><thead><tr><th>Date</th><th>Client</th><th>Service</th><th>Status</th><th>Match</th></tr></thead><tbody>
        {d.bookings.map(b => <tr key={b.appointment_id}><td className="nowrap">{fmtDate(b.start_time)}</td><td>{b.client?.full_name}</td>
          <td>{b.services.map(s => s.name).join(", ")}{b.design ? ` – ${b.design.title}` : ""}</td><td><Pill s={b.status} /></td><td className="muted small">{b.reason}</td></tr>)}</tbody></table></div>}</Card>}
      {show("clients") && <Card title="Clients">{!d.clients.length ? <Empty>No clients.</Empty> : d.clients.map(c =>
        <a key={c.client_id} href={`#/clients/${c.client_id}`} className="list-row"><span><b>{c.full_name}</b> · {c.phone}</span><span className="muted small">{c.visits} visits · {c.reason}</span></a>)}</Card>}
      {show("notes") && <Card title="Visit notes">{!d.notes.length ? <Empty>No notes.</Empty> : d.notes.map(n =>
        <a key={n.note_id} href={`#/clients/${n.client_id}`} className="list-row"><span><b>{n.client}</b> · {fmtDate(n.start_time)}<div className="small">{n.service_performed} – {n.colours_used}. {n.notes}</div></span>
          <span className="muted small">{n.reason}</span></a>)}</Card>}
    </div>}
  </div>;
}

