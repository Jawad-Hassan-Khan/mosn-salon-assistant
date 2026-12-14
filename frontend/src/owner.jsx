// Owner Portal (SRS 3.2.3) and System Admin portal (SRS 3.2.4).
import React, { useEffect, useState } from "react";
import { api, go, useApi, fmtDate, fmtTime, fmtDateTime, rm, isoDate, since, until, download, downloadPost, parseLocal } from "./lib.js";
import { Btn, Pill, Card, AIBox, Field, Spinner, Empty, ErrorMsg, Modal, Tabs, DesignImg, toast, useUnread, AuthImg, KPI, Bars, DataTable, Confirm } from "./ui.jsx";
import { Shell, Schedule, ClientList, ClientProfile, SearchPage } from "./desk.jsx";
import { ChatThread } from "./chat.jsx";

// ================================================================== routing
export function OwnerApp({ user, route }) {
  const unread = useUnread();
  const p = route.path;
  const nav = [["/o", "Dashboard"], ["/o/schedule", "Schedule"], ["/o/appointments", "Appointments"], ["/o/deposits", "Deposits & quotes"],
    ["/o/assistant", "✨ AI assistant"], ["/o/messages", "Messages"], ["/clients", "Clients"], ["/o/catalogue", "Design catalogue"],
    ["/o/services", "Services & hours"], ["/o/reports", "Reports"], ["/o/users", "Users"], ["/o/settings", "Settings"], ["/o/audit", "Audit log"]];
  let page, active = p;
  if (p === "/" || p === "/o") { page = <Dashboard />; active = "/o"; }
  else if (p === "/o/schedule") page = <Schedule user={user} />;
  else if (p === "/o/appointments") page = <Appointments />;
  else if (p === "/o/deposits") page = <DepositsQuotes owner />;
  else if (p === "/o/assistant") page = <Assistant />;
  else if (p === "/o/messages") page = <OwnerMessages tab={route.query.tab} />;
  else if (p === "/clients") page = <ClientList />;
  else if (p.startsWith("/clients/")) { page = <ClientProfile id={p.split("/")[2]} user={user} />; active = "/clients"; }
  else if (p === "/o/catalogue") page = <CatalogueEdit />;
  else if (p === "/o/services") page = <ServicesHours />;
  else if (p === "/o/reports") page = <Reports user={user} />;
  else if (p === "/o/users") page = <Users />;
  else if (p === "/o/settings") page = <Settings />;
  else if (p === "/o/audit") page = <Audit />;
  else if (p === "/search") page = <SearchPage user={user} q={route.query.q} />;
  else page = <Dashboard />;
  return <Shell user={user} nav={nav} active={active} badge={{ "/o/messages": (unread.unread || 0) + (unread.drafts || 0) }}>{page}</Shell>;
}

export function AdminApp({ user, route }) {
  const p = route.path;
  const nav = [["/a", "System settings"], ["/a/users", "Users (view)"], ["/a/reports", "AI & audit reports"], ["/a/audit", "Audit log"]];
  let page;
  if (p === "/a/users") page = <Users />;
  else if (p === "/a/audit") page = <Audit />;
  else if (p === "/a/reports") page = <Reports user={user} />;
  else page = <Settings />;
  return <Shell user={user} nav={nav} active={p === "/" ? "/a" : p}>{page}</Shell>;
}

// ================================================================== dashboard (Figure: owner dashboard)
function Dashboard() {
  const d = useApi("/dashboard");
  const info = useApi("/server-info");
  if (d.loading) return <Spinner />;
  if (d.error) return <ErrorMsg error={d.error} />;
  const x = d.data;
  return <div>
    <div className="top"><div><h1>Good {new Date().getHours() < 12 ? "morning" : new Date().getHours() < 18 ? "afternoon" : "evening"}</h1>
      <div className="muted">{fmtDate(x.today, { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</div></div>
      <div className="row gap"><span className={`pill ${x.ai.ready ? "ok" : "warn"}`}>{x.ai.ready ? `AI ready · ${x.ai.model}` : "AI in basic mode (Ollama not running)"}</span>
        <span className={`pill ${x.backup_ok === "1" || x.backup_ok === 1 ? "ok" : "warn"}`}>{x.last_backup ? `Backup ${since(x.last_backup)}` : "No backup yet"}</span></div></div>
    <div className="kpis">
      <KPI label="Today's appointments" value={x.kpis.today} />
      <KPI label="Deposits to verify" value={x.kpis.deposits} tone={x.kpis.deposits ? "warn" : ""} />
      <KPI label="Quotes to send" value={x.kpis.quotes} tone={x.kpis.quotes ? "warn" : ""} />
      <KPI label={`Revenue this month (${x.kpis.month})`} value={rm(x.kpis.revenue_month)} note={`confirmed & completed bookings · ${rm(x.kpis.deposits_month)} deposits received`} />
    </div>
    <div className="grid side-right">
      <Card title="Today" actions={<Btn small onClick={() => go("/o/schedule")}>Full schedule</Btn>}>
        {!x.appointments.length ? <Empty>No appointments today.</Empty> :
          <div className="tbl-wrap"><table><tbody>{x.appointments.map(a => <tr key={a.appointment_id}>
            <td className="nowrap"><b>{fmtTime(a.start_time)}</b></td><td>{a.client?.full_name}{a.client?.allergy_notes && <div className="allergy">⚠ {a.client.allergy_notes}</div>}</td>
            <td>{a.services.map(s => s.name).join(", ")}</td><td className="muted small">{a.staff_name}</td><td><Pill s={a.status} /></td></tr>)}</tbody></table></div>}
      </Card>
      <div className="stack">
        <Card title="Needs your attention">
          {x.deposits.map(r => <a key={"d" + r.deposit_id} href="#/o/deposits" className="list-row"><span>💳 Deposit from <b>{r.full_name}</b><div className="muted small">{r.reference} · hold expires in {until(r.hold_expires_at)}</div></span><span>›</span></a>)}
          {x.quotes.map(r => <a key={"q" + r.appointment_id} href="#/o/deposits?tab=quotes" className="list-row"><span>✎ Quote request from <b>{r.full_name}</b><div className="muted small">{(r.client_request || "").slice(0, 60)}</div></span><span>›</span></a>)}
          {x.drafts > 0 && <a href="#/o/messages?tab=drafts" className="list-row"><span>✉ {x.drafts} reminder drafts waiting for approval</span><span>›</span></a>}
          {x.unread > 0 && <a href="#/o/messages" className="list-row"><span>💬 {x.unread} unread message{x.unread > 1 ? "s" : ""}</span><span>›</span></a>}
          {!x.deposits.length && !x.quotes.length && !x.drafts && !x.unread && <Empty>All caught up ✓</Empty>}
        </Card>
        <AIBox label="Ask your data"><p className="small">Try “How many no-shows last month?” or “Which clients haven't visited in 6 weeks?”</p>
          <Btn kind="p" small onClick={() => go("/o/assistant")}>Open AI assistant</Btn></AIBox>
        {info.data?.lan_urls?.length > 0 && <Card title="Client link (salon Wi-Fi)"><p className="small muted">Clients and staff open this on their phones while on the salon Wi-Fi:</p>
          {info.data.lan_urls.map(u => <div key={u} className="mono">{u}</div>)}</Card>}
      </div>
    </div>
  </div>;
}

// ================================================================== appointments
function Appointments() {
  const today = isoDate(new Date());
  const [f, setF] = useState({ from: today, to: isoDate(new Date(Date.now() + 14 * 864e5)), status: "" });
  const qs = new URLSearchParams({ from: f.from, to: f.to, ...(f.status && { status: f.status }) }).toString();
  const list = useApi(`/appointments?${qs}`, [qs]);
  const [cancel, setCancel] = useState(null); const [reason, setReason] = useState("");
  const [resched, setResched] = useState(null);
  const status = async (a, s) => { try { await api(`/appointments/${a.appointment_id}/status`, { method: "POST", body: { status: s } }); toast(`${a.reference} marked ${s.toLowerCase().replace("_", "-")}`, "ok"); list.reload(); } catch (e) { toast(e.message, "bad"); } };
  return <div>
    <div className="top"><h1>Appointments</h1></div>
    <div className="filters">
      <Field label="From"><input type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></Field>
      <Field label="To"><input type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} /></Field>
      <Field label="Status"><select value={f.status} onChange={e => setF({ ...f, status: e.target.value })}><option value="">All</option>
        {["CONFIRMED", "PENDING_DEPOSIT", "PENDING_QUOTE", "COMPLETED", "CANCELLED", "NO_SHOW"].map(s => <option key={s} value={s}>{s.replace("_", " ").toLowerCase()}</option>)}</select></Field>
    </div>
    <Card>{list.loading ? <Spinner /> : !list.data?.length ? <Empty>No appointments in this range.</Empty> :
      <div className="tbl-wrap"><table><thead><tr><th>Ref</th><th>When</th><th>Client</th><th>Service</th><th>Tech</th><th>Total</th><th>Status</th><th /></tr></thead><tbody>
        {list.data.map(a => <tr key={a.appointment_id}>
          <td className="mono small">{a.reference}</td><td className="nowrap">{fmtDateTime(a.start_time)}</td>
          <td>{a.client?.client_id ? <a href={`#/clients/${a.client.client_id}`}>{a.client.full_name}</a> : a.client?.full_name}</td>
          <td>{a.services.map(s => s.name).join(", ")}{a.design ? <div className="muted small">{a.design.title}</div> : null}{a.is_custom ? <div className="muted small">Custom: {a.client_request}</div> : null}</td>
          <td>{a.staff_name || "–"}</td><td>{rm(a.total)}</td><td><Pill s={a.status} /></td>
          <td className="nowrap">
            {a.status === "PENDING_DEPOSIT" && <Btn small onClick={() => go("/o/deposits")}>Deposit</Btn>}
            {a.status === "PENDING_QUOTE" && <Btn small onClick={() => go("/o/deposits?tab=quotes")}>Quote</Btn>}
            {a.status === "CONFIRMED" && parseLocal(a.start_time) < new Date() && <><Btn small onClick={() => status(a, "COMPLETED")}>Done</Btn><Btn small onClick={() => status(a, "NO_SHOW")}>No-show</Btn></>}
            {["CONFIRMED", "PENDING_DEPOSIT", "PENDING_QUOTE"].includes(a.status) && parseLocal(a.start_time) > new Date() && <Btn small onClick={() => setResched(a)}>Move</Btn>}
            {["CONFIRMED", "PENDING_DEPOSIT", "PENDING_QUOTE"].includes(a.status) && <Btn small kind="r" onClick={() => { setReason(""); setCancel(a); }}>Cancel</Btn>}
          </td></tr>)}</tbody></table></div>}</Card>
    {cancel && <Confirm title={`Cancel ${cancel.reference}`} text={`Cancel ${cancel.client?.full_name}'s appointment on ${fmtDateTime(cancel.start_time)}? The client is notified.`} okText="Cancel booking" danger
      onClose={() => setCancel(null)} onOk={async () => { await api(`/appointments/${cancel.appointment_id}/cancel`, { method: "POST", body: { reason } }); toast("Booking cancelled"); list.reload(); }}>
      <Field label="Reason (sent to client)"><input value={reason} onChange={e => setReason(e.target.value)} placeholder="e.g. technician unwell" /></Field></Confirm>}
    {resched && <Reschedule a={resched} onClose={() => setResched(null)} onDone={() => { setResched(null); list.reload(); }} />}
  </div>;
}

function Reschedule({ a, onClose, onDone }) {
  const [day, setDay] = useState(a.start_time.slice(0, 10));
  const sid = a.services[0]?.service_id;
  const slots = useApi(`/slots?service_id=${sid}&date=${day}&days=1&ignore=${a.appointment_id}`, [day]);
  const [busy, setBusy] = useState(false);
  const list = slots.data?.days?.[0]?.slots || [];
  return <Modal title={`Move ${a.reference} – ${a.client?.full_name}`} onClose={onClose}>
    <Field label="New date"><input type="date" value={day} min={isoDate(new Date())} onChange={e => setDay(e.target.value)} /></Field>
    {slots.loading ? <Spinner /> : slots.error ? <ErrorMsg error={slots.error} /> : !list.length ? <Empty>No free times that day.</Empty> :
      <div className="slotgrid">{list.map(x => <button key={x.start} className="slot sm" disabled={busy} onClick={async () => {
        setBusy(true); try { await api(`/appointments/${a.appointment_id}/reschedule`, { method: "POST", body: { start: x.start } }); toast("Moved – the client has been notified", "ok"); onDone(); }
        catch (e) { toast(e.message, "bad"); } finally { setBusy(false); } }}>{fmtTime(x.start)}</button>)}</div>}
  </Modal>;
}

// ================================================================== deposits & quotes (UC-13, UC-14)
export function DepositsQuotes({ owner }) {
  const [tab, setTab] = useState(() => (window.location.hash.includes("tab=quotes") ? "quotes" : "deposits"));
  return <div>
    <div className="top"><h1>{owner ? "Deposits & quotes" : "Deposits"}</h1></div>
    {owner && <Tabs tabs={[["deposits", "Deposits to verify"], ["verified", "Verified / rejected"], ["quotes", "Custom quotes"]]} value={tab} onChange={setTab} />}
    {tab === "deposits" && <Deposits status="SUBMITTED" />}
    {tab === "verified" && <><Deposits status="VERIFIED" /><Deposits status="REJECTED" /></>}
    {tab === "quotes" && <Quotes />}
  </div>;
}

function Deposits({ status }) {
  const list = useApi(`/deposits?status=${status}`, [status]);
  const [open, setOpen] = useState(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const act = async (kind) => {
    setBusy(true);
    try { await api(`/deposits/${open.deposit_id}/${kind}`, { method: "POST", body: kind === "reject" ? { reason } : {} });
      toast(kind === "approve" ? "Deposit approved – booking confirmed" : "Deposit rejected – slot released", kind === "approve" ? "ok" : ""); setOpen(null); list.reload(); }
    catch (e) { toast(e.message, "bad"); } finally { setBusy(false); }
  };
  return <Card title={{ SUBMITTED: "Waiting for verification", VERIFIED: "Verified", REJECTED: "Rejected" }[status]}>
    {list.loading ? <Spinner /> : list.error ? <ErrorMsg error={list.error} /> : !list.data.length ? <Empty>Nothing here.</Empty> :
      <div className="tbl-wrap"><table><thead><tr><th>Ref</th><th>Client</th><th>Appointment</th><th>Amount</th><th>{status === "SUBMITTED" ? "Hold expires" : "Status"}</th><th /></tr></thead><tbody>
        {list.data.map(d => <tr key={d.deposit_id}><td className="mono small">{d.reference}</td><td>{d.client_name}</td><td className="nowrap">{fmtDateTime(d.start_time)}</td>
          <td>{rm(d.amount)}</td><td>{status === "SUBMITTED" ? <span className="warn-t">{until(d.hold_expires_at)}</span> : <><Pill s={d.status} />{d.reject_reason && <div className="muted small">{d.reject_reason}</div>}</>}</td>
          <td>{status === "SUBMITTED" && <Btn small kind="p" onClick={() => { setReason(""); setOpen(d); }}>Review</Btn>}</td></tr>)}</tbody></table></div>}
    {open && <Modal title={`Verify deposit – ${open.reference}`} onClose={() => setOpen(null)} wide>
      <div className="grid two">
        <div><AuthImg src={`/api/deposits/${open.deposit_id}/receipt`} className="receipt" alt="Payment receipt" /><div className="muted small">{open.receipt_name}</div></div>
        <div className="stack">
          <div><b>{open.client_name}</b><div>{open.appointment.services.map(s => s.name).join(", ")}</div><div>{fmtDateTime(open.start_time)}</div>
            <div>Deposit due: <b>{rm(open.amount)}</b></div><div className="muted small">Submitted {since(open.submitted_at)} · hold expires in {until(open.hold_expires_at)}</div></div>
          <p className="small muted">Check the receipt shows the right amount, a recent date and the salon's account before approving.</p>
          <Btn kind="p" busy={busy} onClick={() => act("approve")}>✓ Approve – confirm booking</Btn>
          <Field label="Or reject with a reason (sent to client)"><input value={reason} onChange={e => setReason(e.target.value)} placeholder="e.g. amount does not match" /></Field>
          <Btn kind="r" busy={busy} disabled={reason.trim().length < 3} onClick={() => act("reject")}>Reject – release slot</Btn>
        </div></div></Modal>}
  </Card>;
}

function Quotes() {
  const list = useApi("/quotes");
  const [q, setQ] = useState(null); const [f, setF] = useState({ price: "", note: "" });
  return <Card title="Custom design requests">
    {list.loading ? <Spinner /> : !list.data.length ? <Empty>No custom requests waiting.</Empty> :
      <div className="tbl-wrap"><table><thead><tr><th>Ref</th><th>Client</th><th>When</th><th>Request</th><th>Status</th><th /></tr></thead><tbody>
        {list.data.map(a => <tr key={a.appointment_id}><td className="mono small">{a.reference}</td><td>{a.client?.full_name}</td><td className="nowrap">{fmtDateTime(a.start_time)}</td>
          <td>{a.client_request}{a.design && <div className="muted small">Ref design: {a.design.title}</div>}</td>
          <td>{a.quote?.status === "SENT" ? <span>Quote sent {rm(a.quote.price)}<div className="muted small">expires in {until(a.quote.expires_at)}</div></span> : <Pill s={a.status} />}</td>
          <td>{a.status === "PENDING_QUOTE" && a.quote?.status !== "SENT" && <Btn small kind="p" onClick={() => { setF({ price: a.services[0]?.price_charged || "", note: "" }); setQ(a); }}>Send quote</Btn>}</td></tr>)}</tbody></table></div>}
    {q && <Modal title={`Quote for ${q.client?.full_name}`} onClose={() => setQ(null)}>
      <p className="small">“{q.client_request}”</p>
      <Field label="Price (RM)"><input type="number" value={f.price} onChange={e => setF({ ...f, price: e.target.value })} /></Field>
      <Field label="Note to client"><input value={f.note} onChange={e => setF({ ...f, note: e.target.value })} placeholder="e.g. includes 3D flowers on two nails" /></Field>
      <p className="muted small">The client has 48 hours to accept. After accepting, they pay the deposit.</p>
      <div className="row end gap"><Btn onClick={() => setQ(null)}>Cancel</Btn><Btn kind="p" onClick={async () => {
        try { await api(`/appointments/${q.appointment_id}/quote`, { method: "POST", body: { price: Number(f.price), note: f.note } }); toast("Quote sent", "ok"); setQ(null); list.reload(); } catch (e) { toast(e.message, "bad"); } }}>Send quote</Btn></div>
    </Modal>}
  </Card>;
}

// ================================================================== AI assistant (UC-15)
function Assistant() {
  const [items, setItems] = useState([]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const qs = useApi("/assistant/queries");
  const ask = async (question) => {
    if (!question.trim()) return;
    setItems(i => [...i, { q: question }]); setText(""); setBusy(true);
    try { const r = await api("/assistant/ask", { method: "POST", body: { question } }); setItems(i => [...i.slice(0, -1), { q: question, r }]); }
    catch (e) { setItems(i => [...i.slice(0, -1), { q: question, r: { answer: e.message, refused: true } }]); }
    finally { setBusy(false); }
  };
  const examples = ["Who is booked tomorrow?", "Revenue this month", "Which clients haven't visited in 6 weeks?", "How many no-shows last month?", "Most popular designs", "Which day is busiest?", "Deposits waiting for verification", "Average spend per visit this month"];
  return <div>
    <div className="top"><div><h1>✨ AI assistant</h1><div className="muted">Ask about bookings, clients, services and revenue. It runs only approved, read-only questions on this laptop.</div></div></div>
    <div className="grid side-right">
      <div className="stack">
        {!items.length && <Card><p className="muted">Try one of these:</p><div className="chips">{examples.map(x => <button key={x} className="chip" onClick={() => ask(x)}>{x}</button>)}</div></Card>}
        {items.map((it, i) => <div key={i} className="stack">
          <div className="bubble me">{it.q}</div>
          {!it.r ? <div className="bubble ai muted">Thinking… (the local model can take a few seconds)</div> : <AssistantAnswer r={it.r} ask={ask} />}
        </div>)}
        <form className="ask-bar" onSubmit={e => { e.preventDefault(); ask(text); }}>
          <input value={text} onChange={e => setText(e.target.value)} placeholder="Ask a question about your salon…" disabled={busy} /><Btn kind="p" type="submit" busy={busy}>Ask</Btn></form>
      </div>
      <Card title="Approved questions">{qs.data ? <ul className="small qlist">{qs.data.map(x => <li key={x.query_id}><span className="mono muted">{x.query_id.slice(0, 3)}</span> {x.description}</li>)}</ul> : <Spinner />}
        <p className="muted small">The assistant can't change data or run free-form database queries. Every question is recorded in the audit log.</p></Card>
    </div>
  </div>;
}

function AssistantAnswer({ r, ask }) {
  const [drafted, setDrafted] = useState(null);
  return <div className="bubble ai">
    <div className="ailbl">{r.ai === "llm" ? "AI answer" : "Answer"}{r.query_id ? ` · ${r.description}` : ""}</div>
    <p>{r.answer}</p>
    {r.suggestions?.length > 0 && <div className="chips">{r.suggestions.map(s => <button key={s} className="chip" onClick={() => ask(s)}>{s}</button>)}</div>}
    {r.rows?.length > 0 && <DataTable columns={r.columns} rows={r.rows.slice(0, 50).map(row => Array.isArray(row) ? row : r.columns.map(c => row[c]))} />}
    {r.rows?.length > 50 && <div className="muted small">Showing 50 of {r.rows.length} rows – export for all.</div>}
    {r.actions?.length > 0 && <div className="row gap pad-t">
      {r.actions.includes("export") && <Btn small onClick={() => downloadPost("/assistant/export", { query_id: r.query_id, params: r.params }, `${r.query_id.toLowerCase()}.csv`)}>⬇ Export CSV</Btn>}
      {r.actions.includes("draft_reminders") && (drafted === null ? <Btn small kind="p" onClick={async () => { const x = await api("/reminders/from-assistant", { method: "POST", body: { query_id: r.query_id, params: r.params } }); setDrafted(x.created); }}>✉ Draft reminders for these clients</Btn>
        : <span className="small">{drafted} drafts created – <a href="#/o/messages?tab=drafts">review and approve</a></span>)}
    </div>}
  </div>;
}

// ================================================================== messages (UC-16)
function OwnerMessages({ tab: initial }) {
  const [tab, setTab] = useState(initial === "drafts" ? "drafts" : "chats");
  const counts = useUnread();
  return <div>
    <div className="top"><h1>Messages</h1></div>
    <Tabs tabs={[["chats", `Chats${counts.unread ? ` (${counts.unread})` : ""}`], ["drafts", `Reminder drafts${counts.drafts ? ` (${counts.drafts})` : ""}`]]} value={tab} onChange={setTab} />
    {tab === "chats" ? <Chats /> : <Drafts />}
  </div>;
}

const initials = n => (n || "?").split(" ").map(x => x[0]).slice(0, 2).join("").toUpperCase();
const avClass = role => `wa-av ${role === "SYSTEM" ? "sys" : role === "STAFF" ? "staff" : ""}`;

function Chats() {
  const [q, setQ] = useState("");
  const list = useApi(`/conversations?q=${encodeURIComponent(q)}`, [q]);
  const [sel, setSel] = useState(() => { const m = window.location.hash.match(/with=(\d+)/); return m ? Number(m[1]) : null; });
  const [picking, setPicking] = useState(false);
  const [extra, setExtra] = useState(null);           // a person picked for a new chat, before the first message
  useEffect(() => { const t = setInterval(list.reload, 8000); return () => clearInterval(t); }, [list.reload]);
  useEffect(() => { if (sel === null && list.data?.length) setSel(list.data[0].user_id); }, [list.data]);   // eslint-disable-line react-hooks/exhaustive-deps
  const rows = [...(extra && !(list.data || []).some(r => r.user_id === extra.user_id) ? [{ ...extra, last: "New conversation", unread: 0 }] : []), ...(list.data || [])];
  const peer = rows.find(r => r.user_id === sel);
  return <div className="wa-split card">
    <div className="wa-list">
      <div className="wa-list-h"><input value={q} onChange={e => setQ(e.target.value)} placeholder="Search chats" /><Btn small kind="p" onClick={() => setPicking(true)}>+ New</Btn></div>
      {!list.data ? <Spinner /> : !rows.length ? <Empty>No conversations yet.</Empty> : rows.map(r =>
        <button key={r.user_id} className={`wa-item ${sel === r.user_id ? "on" : ""}`} onClick={() => setSel(r.user_id)}>
          <span className={avClass(r.role)}>{r.role === "SYSTEM" ? "🔔" : initials(r.full_name)}</span>
          <span className="grow"><span className="row between"><b>{r.full_name}</b><span className="muted small">{r.at ? since(r.at) : ""}</span></span>
            <span className="row between gap"><span className="muted small clamp1">{r.last}</span>{r.unread > 0 && <span className="nb">{r.unread}</span>}</span></span>
        </button>)}
    </div>
    <div className="wa-main">{sel === null || !peer ? <Empty>Choose a conversation, or start a new one.</Empty> :
      <ChatThread key={sel} peerId={sel} canSend={sel !== 0} onSent={list.reload}
        header={p => <div className="wa-peer"><span className={avClass(peer.role)}>{peer.role === "SYSTEM" ? "🔔" : initials(peer.full_name)}</span>
          <div><b>{peer.full_name}</b><div className="muted small">{peer.role === "SYSTEM" ? "Automatic notices for the owner" : peer.role === "STAFF" ? "Staff" : `Client${p?.phone ? ` · ${p.phone}` : ""}`}</div></div></div>} />}</div>
    {picking && <Modal title="New conversation" onClose={() => setPicking(false)}><PickPerson onPick={p => { setExtra(p); setSel(p.user_id); setPicking(false); }} /></Modal>}
  </div>;
}

function PickPerson({ onPick }) {
  const [q, setQ] = useState("");
  const opts = useApi(`/messages/recipients?q=${encodeURIComponent(q)}`, [q]);
  return <div className="stack"><input autoFocus value={q} onChange={e => setQ(e.target.value)} placeholder="Search client or staff name" />
    <div className="stack">{(opts.data || []).map(o => <button key={o.user_id} className="wa-item" onClick={() => onPick(o)}>
      <span className={avClass(o.role)}>{initials(o.full_name)}</span><span className="grow"><b>{o.full_name}</b> <span className="muted small">· {o.role.toLowerCase()}</span></span></button>)}</div></div>;
}

function Drafts() {
  const list = useApi("/messages?box=drafts");
  const [sel, setSel] = useState({});
  const [edit, setEdit] = useState(null);
  const [busy, setBusy] = useState(false);
  const ids = Object.keys(sel).filter(k => sel[k]).map(Number);
  const send = async (body) => { setBusy(true); try { const r = await api("/reminders/send", { method: "POST", body }); toast(`Sent ${r.sent}${r.failed ? `, ${r.failed} email failed (in-app copy delivered; WhatsApp link in Sent)` : ""}`, r.failed ? "" : "ok"); setSel({}); list.reload(); } catch (e) { toast(e.message, "bad"); } finally { setBusy(false); } };
  return <Card title="AI-drafted reminders – nothing is sent until you approve" actions={<>
    <Btn small onClick={async () => { const r = await api("/reminders/generate", { method: "POST" }); toast(`${r.created} new drafts`); list.reload(); }}>Draft for next 24 h</Btn>
    <Btn small disabled={!ids.length} busy={busy} onClick={() => send({ ids })}>Send selected ({ids.length})</Btn>
    <Btn small kind="p" disabled={!list.data?.length} busy={busy} onClick={() => send({ all: true })}>Approve & send all</Btn></>}>
    {list.loading ? <Spinner /> : !list.data.length ? <Empty>No drafts. Reminders are drafted automatically each morning for the next day's bookings.</Empty> : list.data.map(m =>
      <div key={m.message_id} className="draft">
        <label className="check"><input type="checkbox" checked={!!sel[m.message_id]} onChange={e => setSel({ ...sel, [m.message_id]: e.target.checked })} /></label>
        <div className="grow"><div className="row between"><b>To {m.recipient_name}</b><span className="muted small">{{ en: "English", ms: "Bahasa Melayu", zh: "中文" }[m.language] || m.language}{m.ai_drafted ? " · AI draft" : ""}</span></div>
          <div className="small muted">{m.subject}</div>
          {edit === m.message_id ? <DraftEdit m={m} onDone={() => { setEdit(null); list.reload(); }} /> : <div className="small pre">{m.body}</div>}</div>
        <div className="col gap">{edit !== m.message_id && <Btn small onClick={() => setEdit(m.message_id)}>Edit</Btn>}
          <Btn small kind="r" onClick={async () => { await api(`/messages/${m.message_id}`, { method: "DELETE" }); list.reload(); }}>Discard</Btn></div>
      </div>)}
  </Card>;
}

function DraftEdit({ m, onDone }) {
  const [b, setB] = useState(m.body);
  return <div className="stack"><textarea rows={4} value={b} onChange={e => setB(e.target.value)} />
    <div className="row gap"><Btn small kind="p" onClick={async () => { await api(`/messages/${m.message_id}`, { method: "PATCH", body: { body: b } }); onDone(); }}>Save</Btn><Btn small onClick={onDone}>Cancel</Btn></div></div>;
}

// ================================================================== design catalogue (UC-18)
function CatalogueEdit() {
  const list = useApi("/designs");
  const [edit, setEdit] = useState(null);
  return <div>
    <div className="top"><h1>Design catalogue</h1><Btn kind="p" onClick={() => setEdit({ title: "", description: "", tags: "", length: "short", price_from: "", active: 1 })}>+ Add design</Btn></div>
    {list.loading ? <Spinner /> : <div className="dgrid">{list.data.map(d => <div key={d.design_id} className={`dcard ${d.active ? "" : "off"}`} onClick={() => setEdit(d)}>
      <DesignImg d={d} /><div className="dcard-b"><b>{d.title}</b><div className="muted small">from {rm(d.price_from)} · {d.length} · booked {d.bookings}×</div>
        <div className="tags">{(d.tags || "").split(",").filter(Boolean).slice(0, 4).map(t => <span key={t} className="tag">{t}</span>)}</div>{!d.active && <Pill s="DISABLED" label="Hidden" />}</div></div>)}</div>}
    {edit && <DesignForm d={edit} onClose={() => setEdit(null)} onDone={() => { setEdit(null); list.reload(); }} />}
  </div>;
}

function DesignForm({ d, onClose, onDone }) {
  const [f, setF] = useState({ ...d, active: d.active ? "1" : "0" });
  const [img, setImg] = useState(null);
  const [busy, setBusy] = useState(false); const [err, setErr] = useState(null);
  const save = async () => {
    setBusy(true); setErr(null);
    const fd = new FormData(); ["title", "description", "tags", "length", "price_from", "active"].forEach(k => fd.append(k, f[k] ?? "")); if (img) fd.append("image", img);
    try { await api(d.design_id ? `/designs/${d.design_id}` : "/designs", { method: "POST", form: fd }); toast("Design saved – it is now searchable by the AI", "ok"); onDone(); }
    catch (e) { setErr(e); } finally { setBusy(false); }
  };
  return <Modal title={d.design_id ? `Edit – ${d.title}` : "Add design"} onClose={onClose} wide>
    <div className="grid two"><div><DesignImg d={d} className="dimg big" /><Field label="Photo (JPG/PNG, max 5 MB)"><input type="file" accept="image/png,image/jpeg,image/webp" onChange={e => setImg(e.target.files[0])} /></Field></div>
      <div className="stack">
        <Field label="Title"><input value={f.title} onChange={e => setF({ ...f, title: e.target.value })} /></Field>
        <Field label="Description (the AI uses this to match client requests)"><textarea rows={3} value={f.description} onChange={e => setF({ ...f, description: e.target.value })} /></Field>
        <Field label="Tags (comma separated)"><input value={f.tags} onChange={e => setF({ ...f, tags: e.target.value })} placeholder="pink, chrome, wedding" /></Field>
        <div className="grid2"><Field label="Length"><select value={f.length} onChange={e => setF({ ...f, length: e.target.value })}>{["short", "medium", "long"].map(x => <option key={x}>{x}</option>)}</select></Field>
          <Field label="Price from (RM)"><input type="number" value={f.price_from} onChange={e => setF({ ...f, price_from: e.target.value })} /></Field></div>
        <label className="check"><input type="checkbox" checked={f.active === "1"} onChange={e => setF({ ...f, active: e.target.checked ? "1" : "0" })} /><span>Visible to clients</span></label>
        <ErrorMsg error={err} />
        <div className="row between">{d.design_id ? <Btn kind="r" onClick={async () => { const r = await api(`/designs/${d.design_id}`, { method: "DELETE" }); toast(r.message || "Design deleted"); onDone(); }}>Delete</Btn> : <span />}
          <div className="row gap"><Btn onClick={onClose}>Cancel</Btn><Btn kind="p" busy={busy} onClick={save}>Save</Btn></div></div>
      </div></div></Modal>;
}

// ================================================================== services, hours, deposit (UC-17)
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
function ServicesHours() {
  const sv = useApi("/services");
  const hrs = useApi("/hours");
  const [edit, setEdit] = useState(null);
  const [h, setH] = useState(null);
  const [blk, setBlk] = useState({ date: "", reason: "" });
  useEffect(() => { if (hrs.data) setH(JSON.parse(JSON.stringify(hrs.data))); }, [hrs.data]);
  const saveHours = async () => {
    try { await api("/hours", { method: "PUT", body: { hours: h.hours.map(x => ({ weekday: x.weekday, open_time: x.open_time, close_time: x.close_time, closed: !!x.closed })), deposit_amount: Number(h.deposit_amount), payment_details: h.payment_details } }); toast("Saved", "ok"); hrs.reload(); }
    catch (e) { toast(e.message, "bad"); }
  };
  return <div>
    <div className="top"><h1>Services & hours</h1><Btn kind="p" onClick={() => setEdit({ name: "", description: "", duration_mins: 60, base_price: "", active: true })}>+ Add service</Btn></div>
    <div className="grid two">
      <Card title="Services">{sv.loading ? <Spinner /> : <div className="tbl-wrap"><table><thead><tr><th>Service</th><th>Duration</th><th>Price</th><th /></tr></thead><tbody>
        {sv.data.map(s => <tr key={s.service_id} className={s.active ? "" : "off"}><td><b>{s.name}</b><div className="muted small">{s.description}</div>{!s.active && <Pill s="DISABLED" label="Inactive" />}</td>
          <td>{s.duration_mins} min</td><td>{rm(s.base_price)}</td><td><Btn small onClick={() => setEdit({ ...s, active: !!s.active })}>Edit</Btn></td></tr>)}</tbody></table></div>}</Card>
      <div className="stack">
        <Card title="Opening hours" actions={<Btn small kind="p" onClick={saveHours}>Save</Btn>}>{!h ? <Spinner /> : <>
          {h.hours.map((x, i) => <div key={x.weekday} className="hours-row"><span className="w100">{DAYS[x.weekday]}</span>
            <label className="check inline"><input type="checkbox" checked={!x.closed} onChange={e => { const n = { ...h }; n.hours[i].closed = !e.target.checked; setH(n); }} /><span>Open</span></label>
            <input type="time" value={x.open_time} disabled={!!x.closed} onChange={e => { const n = { ...h }; n.hours[i].open_time = e.target.value; setH(n); }} />–
            <input type="time" value={x.close_time} disabled={!!x.closed} onChange={e => { const n = { ...h }; n.hours[i].close_time = e.target.value; setH(n); }} /></div>)}
          <div className="grid2 pad-t"><Field label="Deposit amount (RM)"><input type="number" value={h.deposit_amount} onChange={e => setH({ ...h, deposit_amount: e.target.value })} /></Field></div>
          <Field label="Payment details shown to clients"><textarea rows={2} value={h.payment_details} onChange={e => setH({ ...h, payment_details: e.target.value })} /></Field></>}</Card>
        <Card title="Closed dates (holidays, leave)">
          {hrs.data?.blocked.map(b => <div key={b.date} className="list-row"><span>{fmtDate(b.date, { weekday: "short", day: "numeric", month: "short", year: "numeric" })} <span className="muted">{b.reason}</span></span>
            <Btn small onClick={async () => { await api(`/blocked-dates/${b.date}`, { method: "DELETE" }); hrs.reload(); }}>Remove</Btn></div>)}
          <div className="row gap pad-t"><input type="date" value={blk.date} min={isoDate(new Date())} onChange={e => setBlk({ ...blk, date: e.target.value })} />
            <input value={blk.reason} placeholder="Reason (e.g. Hari Raya)" onChange={e => setBlk({ ...blk, reason: e.target.value })} />
            <Btn small disabled={!blk.date} onClick={async () => { try { await api("/blocked-dates", { method: "POST", body: blk }); setBlk({ date: "", reason: "" }); hrs.reload(); } catch (e) { toast(e.message, "bad"); } }}>Add</Btn></div></Card>
      </div></div>
    {edit && <ServiceForm s={edit} onClose={() => setEdit(null)} onDone={() => { setEdit(null); sv.reload(); }} />}
  </div>;
}

function ServiceForm({ s, onClose, onDone }) {
  const [f, setF] = useState(s); const [warn, setWarn] = useState(null); const [err, setErr] = useState(null);
  const save = async (confirm) => {
    setErr(null);
    const body = { name: f.name, description: f.description || "", duration_mins: Number(f.duration_mins), base_price: Number(f.base_price), active: !!f.active };
    try {
      const r = s.service_id ? await api(`/services/${s.service_id}${confirm ? "?confirm=1" : ""}`, { method: "PATCH", body }) : await api("/services", { method: "POST", body });
      if (r.warning) { setWarn(r); return; }
      toast("Service saved", "ok"); onDone();
    } catch (e) { setErr(e); }
  };
  return <Modal title={s.service_id ? `Edit ${s.name}` : "Add service"} onClose={onClose}><div className="stack">
    <Field label="Name"><input value={f.name} onChange={e => setF({ ...f, name: e.target.value })} /></Field>
    <Field label="Description"><input value={f.description || ""} onChange={e => setF({ ...f, description: e.target.value })} /></Field>
    <div className="grid2"><Field label="Duration (minutes, steps of 15)"><input type="number" step="15" value={f.duration_mins} onChange={e => setF({ ...f, duration_mins: e.target.value })} /></Field>
      <Field label="Price (RM)"><input type="number" value={f.base_price} onChange={e => setF({ ...f, base_price: e.target.value })} /></Field></div>
    <label className="check"><input type="checkbox" checked={!!f.active} onChange={e => setF({ ...f, active: e.target.checked })} /><span>Active (bookable)</span></label>
    {warn && <div className="warnbox">{warn.warning}<ul>{warn.affected.map(a => <li key={a.reference}>{a.reference} · {a.full_name} · {fmtDateTime(a.start_time)}</li>)}</ul>
      <Btn small kind="r" onClick={() => save(true)}>Deactivate anyway</Btn></div>}
    <ErrorMsg error={err} />
    <div className="row end gap"><Btn onClick={onClose}>Cancel</Btn><Btn kind="p" onClick={() => save(false)}>Save</Btn></div></div></Modal>;
}

// ================================================================== reports (UC-21)
export function Reports({ user }) {
  const list = useApi("/reports");
  const allowed = (list.data || []).filter(r => user.role === "ADMIN" ? ["ai", "audit"].includes(r.name) : user.role === "STAFF" ? !["ai", "audit"].includes(r.name) : true);
  const [name, setName] = useState(user.role === "ADMIN" ? "ai" : "daily");
  const today = isoDate(new Date());
  const [f, setF] = useState({ from: today.slice(0, 8) + "01", to: today });
  const fixed = name === "daily" ? { from: f.to, to: f.to } : f;
  const qs = `from=${fixed.from}&to=${fixed.to}`;
  const rep = useApi(`/reports/${name}?${qs}`, [name, qs]);
  return <div className="printable">
    <div className="top no-print"><h1>Reports</h1><div className="row gap"><Btn small onClick={() => download(`/reports/${name}?${qs}&format=csv`, `${name}.csv`)}>⬇ CSV (Excel)</Btn><Btn small onClick={() => window.print()}>🖶 Print / PDF</Btn></div></div>
    <div className="filters no-print">
      <Field label="Report"><select value={name} onChange={e => setName(e.target.value)}>{allowed.map(r => <option key={r.name} value={r.name}>{r.title}</option>)}</select></Field>
      {name !== "daily" && <Field label="From"><input type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></Field>}
      <Field label={name === "daily" ? "Day" : "To"}><input type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} /></Field>
    </div>
    {rep.loading ? <Spinner /> : rep.error ? <ErrorMsg error={rep.error} /> : <>
      <h2 className="print-title">MOSN Nails – {rep.data.title}</h2>
      {rep.data.kpis?.length > 0 && <div className="kpis">{rep.data.kpis.map(k => <KPI key={k.label} label={k.label} value={k.value} />)}</div>}
      {rep.data.chart && <Card title={rep.data.chart.label}><Bars labels={rep.data.chart.labels} values={rep.data.chart.values} label={rep.data.chart.label} /></Card>}
      <Card><DataTable columns={rep.data.columns} rows={rep.data.rows} empty="No data for this period." /></Card>
      <p className="muted small">Generated {new Date().toLocaleString("en-GB")} on the salon laptop. Exported files may contain personal data – store them securely.</p>
    </>}
  </div>;
}

// ================================================================== users (UC-19)
function Users() {
  const list = useApi("/users");
  const [add, setAdd] = useState(false);
  const [link, setLink] = useState(null);
  const [perm, setPerm] = useState(null);
  if (list.loading) return <Spinner />;
  if (list.error) return <ErrorMsg error={list.error} />;
  const { users, can_edit, all_permissions } = list.data;
  const patch = async (u, body) => { try { await api(`/users/${u.user_id}`, { method: "PATCH", body }); list.reload(); } catch (e) { toast(e.message, "bad"); } };
  return <div>
    <div className="top"><div><h1>Users</h1>{!can_edit && <div className="muted">View only – the owner manages user accounts.</div>}</div>
      {can_edit && <Btn kind="p" onClick={() => setAdd(true)}>+ Add staff or admin</Btn>}</div>
    <Card><div className="tbl-wrap"><table><thead><tr><th>Name</th><th>Role</th><th>Permissions</th><th>Status</th><th>Last login</th>{can_edit && <th />}</tr></thead><tbody>
      {users.map(u => <tr key={u.user_id}><td><b>{u.full_name}</b><div className="muted small">{u.email}</div></td>
        <td>{{ OWNER: "Owner (Admin)", STAFF: u.is_technician ? "Staff · technician" : "Staff", ADMIN: "System admin" }[u.role]}</td>
        <td className="small">{u.role === "STAFF" ? (u.permissions.length ? u.permissions : list.data.default_permissions).map(p => p.replace("_", " ")).join(", ") : u.role === "OWNER" ? "all" : "system settings"}</td>
        <td><Pill s={u.status} label={u.status === "PENDING" ? "Not activated" : undefined} /></td><td className="small">{u.last_login ? since(u.last_login) : "–"}</td>
        {can_edit && <td className="nowrap">
          {u.role === "STAFF" && <Btn small onClick={() => setPerm({ ...u, permissions: u.permissions.length ? u.permissions : list.data.default_permissions })}>Permissions</Btn>}
          {u.status === "PENDING" && <Btn small onClick={async () => setLink((await api(`/users/${u.user_id}/resend`, { method: "POST" })).activation_link)}>New activation link</Btn>}
          {u.status === "ACTIVE" && <Btn small onClick={async () => setLink((await api(`/users/${u.user_id}/reset-link`, { method: "POST" })).reset_link)}>Reset link</Btn>}
          {u.status === "ACTIVE" && u.role !== "OWNER" && <Btn small kind="r" onClick={() => patch(u, { status: "DISABLED" })}>Disable</Btn>}
          {u.status === "DISABLED" && <Btn small onClick={() => patch(u, { status: "ACTIVE" })}>Enable</Btn>}
        </td>}</tr>)}</tbody></table></div></Card>
    {add && <AddUser perms={all_permissions} defaults={list.data.default_permissions} onClose={() => setAdd(false)} onDone={r => { setAdd(false); setLink(r.activation_link); list.reload(); }} />}
    {perm && <Modal title={`Permissions – ${perm.full_name}`} onClose={() => setPerm(null)}>
      {all_permissions.map(p => <label key={p} className="check"><input type="checkbox" checked={perm.permissions.includes(p)} onChange={e => setPerm({ ...perm, permissions: e.target.checked ? [...perm.permissions, p] : perm.permissions.filter(x => x !== p) })} /><span>{PERM_LABEL[p]}</span></label>)}
      <div className="row end gap pad-t"><Btn onClick={() => setPerm(null)}>Cancel</Btn><Btn kind="p" onClick={async () => { await patch(perm, { permissions: perm.permissions }); setPerm(null); }}>Save</Btn></div></Modal>}
    {link && <Modal title="Share this link" onClose={() => setLink(null)}>
      <p className="small">If email isn't set up, send this link to the person (e.g. by WhatsApp). It works once, on the salon Wi-Fi, and expires.</p>
      <div className="mono linkbox">{link}</div>
      <div className="row end gap pad-t"><Btn onClick={() => { navigator.clipboard?.writeText(link); toast("Copied"); }}>Copy</Btn><Btn kind="p" onClick={() => setLink(null)}>Done</Btn></div></Modal>}
  </div>;
}

const PERM_LABEL = { view_schedule: "View schedule", view_clients: "View client profiles", add_notes: "Add visit notes", verify_deposits: "Verify deposits", reports: "View reports" };

function AddUser({ perms, defaults, onClose, onDone }) {
  const [f, setF] = useState({ full_name: "", email: "", phone: "", role: "STAFF", is_technician: true, permissions: defaults });
  const [err, setErr] = useState(null); const [busy, setBusy] = useState(false);
  return <Modal title="Add user" onClose={onClose}><div className="stack">
    <Field label="Full name"><input value={f.full_name} onChange={e => setF({ ...f, full_name: e.target.value })} /></Field>
    <div className="grid2"><Field label="Email"><input type="email" value={f.email} onChange={e => setF({ ...f, email: e.target.value })} /></Field>
      <Field label="Phone"><input value={f.phone} onChange={e => setF({ ...f, phone: e.target.value })} placeholder="01x-xxx xxxx" /></Field></div>
    <Field label="Role"><select value={f.role} onChange={e => setF({ ...f, role: e.target.value })}><option value="STAFF">Staff</option><option value="ADMIN">System admin (IT)</option><option value="OWNER">Owner</option></select></Field>
    {f.role === "STAFF" && <><label className="check"><input type="checkbox" checked={f.is_technician} onChange={e => setF({ ...f, is_technician: e.target.checked })} /><span>Nail technician (takes bookings)</span></label>
      <div className="lbl">Permissions</div>{perms.map(p => <label key={p} className="check"><input type="checkbox" checked={f.permissions.includes(p)} onChange={e => setF({ ...f, permissions: e.target.checked ? [...f.permissions, p] : f.permissions.filter(x => x !== p) })} /><span>{PERM_LABEL[p]}</span></label>)}</>}
    <ErrorMsg error={err} />
    <div className="row end gap"><Btn onClick={onClose}>Cancel</Btn><Btn kind="p" busy={busy} onClick={async () => {
      setBusy(true); setErr(null); try { onDone(await api("/users", { method: "POST", body: f })); toast("User added – activation link created", "ok"); } catch (e) { setErr(e); } finally { setBusy(false); } }}>Add user</Btn></div>
  </div></Modal>;
}

// ================================================================== settings (UC-20, UC-22)
const PROMPT_NAMES = [["booking_extract", "Booking – read client message"], ["booking_reply", "Booking – reply to client"], ["chat_answer", "Booking chat – answer client questions"], ["design_explain", "Design recommendations"],
  ["assistant_route", "Assistant – pick approved question"], ["assistant_summary", "Assistant – summarise answer"], ["reminder_draft", "Reminder drafts"], ["client_summary", "Client preference summary"]];
function Settings() {
  const s = useApi("/settings");
  const [tab, setTab] = useState("ai");
  if (s.loading) return <Spinner />;
  if (s.error) return <ErrorMsg error={s.error} />;
  const x = s.data;
  return <div>
    <div className="top"><div><h1>{x.can_edit ? "System settings" : "Settings"}</h1>{!x.can_edit && <div className="muted">View only – the system administrator changes AI and backup settings.</div>}</div></div>
    <Tabs tabs={[["ai", "AI model"], ["prompts", "Prompts"], ["whitelist", "Approved queries"], ["backups", "Backups & data"]]} value={tab} onChange={setTab} />
    {tab === "ai" && <AISettings canEdit={x.can_edit} />}
    {tab === "prompts" && <Prompts canEdit={x.can_edit} />}
    {tab === "whitelist" && <Whitelist />}
    {tab === "backups" && <Backups x={x} reload={s.reload} />}
  </div>;
}

// One simple screen: pick the model the assistant uses, and install new ones from ollama.com (UC-20).
function AISettings({ canEdit }) {
  const m = useApi("/settings/models");
  const [saving, setSaving] = useState(false);
  const pulling = (m.data?.pulls || []).some(p => !p.done);
  useEffect(() => { if (!pulling) return undefined; const t = setInterval(m.reload, 1500); return () => clearInterval(t); }, [pulling, m.reload]);
  if (!m.data) return m.error ? <ErrorMsg error={m.error} /> : <Spinner />;
  const d = m.data;
  const choose = async name => {
    setSaving(true);
    try { await api("/settings/model", { method: "PUT", body: { chat_model: name } }); toast(`The assistant now uses ${name}`, "ok"); m.reload(); }
    catch (e) { toast(e.message, "bad"); } finally { setSaving(false); }
  };
  const install = async name => {
    try { await api("/settings/pull", { method: "POST", body: { name } }); toast(`Installing ${name} on this laptop…`); m.reload(); }
    catch (e) { toast(e.message, "bad"); }
  };
  const local = d.chat_models.filter(x => !x.cloud), cloud = d.chat_models.filter(x => x.cloud);
  return <div className="grid ai-grid">
    <Card title="AI model">
      <div className={`ollama-state ${d.running ? "on" : "off"}`}><i />{d.forced_fallback ? "AI switched off (started with --fallback)" : d.running ? "Ollama is running on this laptop" : "Ollama is not running – open the Ollama app on this laptop"}
        <Btn small onClick={m.reload}>Refresh</Btn></div>
      <Field label="Model used by the AI assistant">
        <select className="model-select" value={d.current_installed ? d.chat_models.find(x => x.name === d.current || x.name === d.current + ":latest")?.name || d.current : ""}
          disabled={!canEdit || saving || !d.running} onChange={e => e.target.value && choose(e.target.value)}>
          {!d.current_installed && <option value="">{d.current} – not installed yet</option>}
          {local.length > 0 && <optgroup label="On this laptop (private)">
            {local.map(x => <option key={x.name} value={x.name}>{x.name}{x.params ? `  ·  ${x.params}` : ""}{x.size_gb ? `  ·  ${x.size_gb} GB` : ""}</option>)}</optgroup>}
          {cloud.length > 0 && <optgroup label={d.allow_cloud ? "Cloud – faster, data goes to Ollama's servers" : "Cloud – switched off below"}>
            {cloud.map(x => <option key={x.name} value={x.name} disabled={!d.allow_cloud}>{x.name}  ·  cloud</option>)}</optgroup>}
        </select>
      </Field>
      {d.current_cloud && d.current_installed ? <div className="warnbox small">☁ Using a <b>cloud model</b> for a faster demo. Client messages and salon data are sent to Ollama's servers, so this doesn't meet the SRS privacy requirement. Switch back to a local model for real use.</div> :
        <p className="muted small">{!canEdit ? "Only the system administrator can change the model." :
          !d.current_installed ? "Install a model on the right, then pick it here." : "Every AI reply is generated on this laptop. Nothing is sent to the cloud."}</p>}
      {canEdit && <label className="check pad-t"><input type="checkbox" checked={d.allow_cloud} disabled={saving} onChange={async e => {
        setSaving(true); try { const r = await api("/settings/allow-cloud", { method: "PUT", body: { allow: e.target.checked } }); toast(r.message, "ok"); m.reload(); }
        catch (err) { toast(err.message, "bad"); } finally { setSaving(false); } }} />
        <span><b>Allow cloud models</b> <span className="muted small">– prototype demo only. Much faster, but data leaves the laptop. Needs <span className="mono">ollama signin</span> once.</span></span></label>}
      <QuickTest last={d.last} ready={d.current_installed && d.running} />
      <div className="list-row"><span>Smart search model <span className="mono">{d.embed.name}</span></span>
        {d.embed.installed ? <Pill s="ACTIVE" label="Installed" /> : canEdit ? <Btn small onClick={() => install(d.embed.name)} disabled={!d.running}>Install ({d.embed.size})</Btn> : <Pill s="PENDING" label="Not installed" />}</div>
      {canEdit && <Advanced a={d.advanced} />}
    </Card>
    {canEdit && <Installer d={d} install={install} />}
  </div>;
}

function QuickTest({ last, ready }) {
  const [r, setR] = useState(null); const [busy, setBusy] = useState(false);
  const recentProblem = last?.error && (!last.ok_at || last.at > last.ok_at);
  return <div className="qt">
    <div className="row gap"><Btn small busy={busy} disabled={!ready} onClick={async () => { setBusy(true); setR(null); try { setR(await api("/settings/quick-test", { method: "POST" })); } finally { setBusy(false); } }}>Test the AI now</Btn>
      {r && (r.ok ? <span className="ok-text small">✓ Working · replied in {(r.ms / 1000).toFixed(1)} s</span> : <span className="bad-text small">✗ Not working</span>)}</div>
    {r?.ok && <div className="qt-reply small">“{r.reply}”</div>}
    {r && !r.ok && <div className="err small">{r.error}</div>}
    {!r && recentProblem && <div className="warnbox small">Last AI problem ({since(last.at)}): {last.error}</div>}
  </div>;
}

function Installer({ d, install }) {
  const [q, setQ] = useState("");
  const [lib, setLib] = useState(null);
  const [busy, setBusy] = useState(false);
  const [byName, setByName] = useState("");
  const search = async (term = q) => { setBusy(true); try { setLib(await api(`/settings/library?q=${encodeURIComponent(term)}`)); } catch (e) { setLib({ ok: false, results: [], error: e.message }); } finally { setBusy(false); } };
  const pull = name => d.pulls.find(p => p.name === name);
  const state = name => { const p = pull(name); return p && !p.done ? "busy" : null; };
  const installedNames = d.chat_models.map(x => x.name);
  const has = name => installedNames.includes(name) || installedNames.includes(name + ":latest");
  return <Card title="Install a model" actions={<a className="small" href="https://ollama.com/search" target="_blank" rel="noreferrer">ollama.com/search ↗</a>}>
    {d.pulls.length > 0 && <div className="stack pad-b">{d.pulls.map(p => <div key={p.name} className="pull">
      <div className="row between"><b className="mono">{p.name}</b><span className={`small ${p.error ? "bad-text" : p.ok ? "ok-text" : "muted"}`}>
        {p.error ? "Failed" : p.ok ? "Installed ✓" : `${p.percent}%${p.total ? ` of ${(p.total / 1e9).toFixed(1)} GB` : ""}`}</span></div>
      {!p.done && <div className="meter"><i style={{ width: `${p.percent}%` }} /></div>}
      {p.error && <div className="small bad-text">{p.error}</div>}</div>)}</div>}
    <div className="lbl">Recommended for this app</div>
    {d.recommended.map(r => <div key={r.name} className="list-row"><span><b>{r.label}</b> <span className="mono muted">{r.name}</span><div className="muted small">{r.size} · {r.note}</div></span>
      {r.installed || has(r.name) ? <Pill s="ACTIVE" label="Installed" /> : <Btn small kind="p" disabled={!d.running || state(r.name) === "busy"} onClick={() => install(r.name)}>{state(r.name) === "busy" ? "Installing…" : "Install"}</Btn>}</div>)}
    <form className="row gap pad-t" onSubmit={e => { e.preventDefault(); search(); }}>
      <input value={q} onChange={e => setQ(e.target.value)} placeholder="Search ollama.com, e.g. gemma, llama, mistral" /><Btn type="submit" busy={busy}>Search</Btn></form>
    {lib && <div className="lib">
      {lib.error && <div className="warnbox small">{lib.error}</div>}
      {lib.results.map(r => <div key={r.name} className="lib-row">
        <div className="grow"><b>{r.name}</b> {r.capabilities.filter(c => c !== "cloud").map(c => <span key={c} className="tag">{c}</span>)}
          {r.pulls && <span className="muted small"> · {r.pulls} downloads</span>}
          <div className="muted small">{r.description}</div></div>
        <div className="lib-act">{r.cloud_only ? (!d.allow_cloud ? <span className="muted small">Cloud only – tick "Allow cloud models"</span> :
            has(`${r.name}:cloud`) ? <span className="pill ok">cloud ✓</span> :
            <Btn small disabled={!d.running || state(`${r.name}:cloud`) === "busy"} onClick={() => install(`${r.name}:cloud`)}>{state(`${r.name}:cloud`) === "busy" ? "…" : "Add cloud"}</Btn>) :
          r.embedding ? <span className="muted small">Search model</span> :
          (r.sizes.length ? r.sizes : ["latest"]).map(sz => { const name = sz === "latest" ? r.name : `${r.name}:${sz}`;
            return has(name) ? <span key={sz} className="pill ok">{sz} ✓</span> :
              <Btn key={sz} small disabled={!d.running || state(name) === "busy"} onClick={() => install(name)}>{state(name) === "busy" ? "…" : `Install ${sz}`}</Btn>; })}</div>
      </div>)}
    </div>}
    <details className="pad-t"><summary className="small muted">Install by exact name</summary>
      <form className="row gap pad-t" onSubmit={e => { e.preventDefault(); if (byName.trim()) { install(byName.trim()); setByName(""); } }}>
        <input value={byName} onChange={e => setByName(e.target.value)} placeholder="e.g. qwen2.5:14b" /><Btn type="submit" disabled={!d.running}>Install</Btn></form></details>
    <p className="muted small pad-t">Bigger models give better answers but need more memory: about 8 GB RAM for 3B, 16 GB for 7–8B. Downloads continue if you leave this page.</p>
  </Card>;
}

function Advanced({ a }) {
  const [f, setF] = useState(a);
  const [test, setTest] = useState(null); const [busy, setBusy] = useState(false);
  return <details className="adv"><summary>Advanced</summary>
    <div className="grid2 pad-t"><Field label="Temperature (0 = consistent)"><input type="number" step="0.1" value={f.temperature} onChange={e => setF({ ...f, temperature: e.target.value })} /></Field>
      <Field label="Max reply length (tokens)"><input type="number" value={f.max_tokens} onChange={e => setF({ ...f, max_tokens: e.target.value })} /></Field></div>
    <div className="row gap pad-t"><Btn small onClick={async () => { try { await api("/settings/model-advanced", { method: "PUT", body: { temperature: Number(f.temperature), max_tokens: Number(f.max_tokens) } }); toast("Saved", "ok"); } catch (e) { toast(e.message, "bad"); } }}>Save</Btn>
      <Btn small busy={busy} onClick={async () => { setBusy(true); try { setTest(await api("/settings/test-model", { method: "POST" })); } finally { setBusy(false); } }}>Run 20-message booking test</Btn></div>
    {test && <div className="pad-t"><b className={test.rate >= 0.9 ? "ok-text" : "warn-text"}>{test.passed}/{test.total} passed ({Math.round(test.rate * 100)}%) – target ≥ 90%</b> <span className="muted small">{test.llm ? "using the local model" : "basic mode (no model)"}</span>
      <DataTable columns={["message", "service", "date", "result"]} rows={test.results.map(r => [r.message, r.service, r.date, r.pass ? "✓" : "✗"])} /></div>}
  </details>;
}

function Prompts({ canEdit }) {
  const [name, setName] = useState("booking_extract");
  const v = useApi(`/settings/prompts/${name}`, [name]);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (v.data) setText((v.data.find(p => p.active) || v.data[0])?.system_text || ""); }, [v.data]);
  return <div className="grid side-right">
    <Card title="Prompt template" actions={<select value={name} onChange={e => setName(e.target.value)}>{PROMPT_NAMES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select>}>
      <textarea className="mono" rows={14} value={text} readOnly={!canEdit} onChange={e => setText(e.target.value)} />
      {canEdit && <div className="row between pad-t"><span className="muted small">Keep the {"{placeholders}"}. A new version is only activated if it passes its test (≥ 90% for booking).</span>
        <Btn kind="p" busy={busy} onClick={async () => { setBusy(true); try { const r = await api(`/settings/prompts/${name}`, { method: "POST", body: { system_text: text } }); toast(`v${r.version}: ${r.message}${r.activated ? " – activated" : " – not activated"}`, r.activated ? "ok" : ""); v.reload(); } catch (e) { toast(e.message, "bad"); } finally { setBusy(false); } }}>Save & test new version</Btn></div>}
    </Card>
    <Card title="Versions">{v.loading ? <Spinner /> : v.data.map(p => <div key={p.id} className="list-row"><span>v{p.version} {p.active ? <Pill s="ACTIVE" label="Active" /> : null}<div className="muted small">{fmtDateTime(p.created_at)} · {p.test_result || "default"}</div></span>
      {canEdit && !p.active && <Btn small onClick={async () => { try { await api(`/settings/prompts/${name}/activate/${p.version}`, { method: "POST" }); v.reload(); } catch (e) { toast(e.message, "bad"); } }}>Roll back</Btn>}</div>)}</Card>
  </div>;
}

function Whitelist() {
  const w = useApi("/settings/whitelist");
  return <Card title="Approved assistant queries (read-only)">{w.loading ? <Spinner /> :
    <DataTable columns={["id", "description", "parameters", "access"]} rows={w.data.map(q => [q.query_id, q.description, Object.keys(q.params || {}).join(", ") || "–", "Owner · read-only"])} />}
    <p className="muted small">The AI can only choose one of these questions and fill in its parameters. The SQL itself is fixed in code and runs on a read-only database connection.</p></Card>;
}

function Backups({ x, reload }) {
  const [restore, setRestore] = useState(null);
  const [busy, setBusy] = useState(false);
  return <div className="grid two">
    <Card title="Encrypted backups" actions={x.can_edit && <Btn small kind="p" busy={busy} onClick={async () => { setBusy(true); try { const r = await api("/backups/run", { method: "POST" }); toast(r.ok ? `Backup saved: ${r.file}` : r.error, r.ok ? "ok" : "bad"); reload(); } finally { setBusy(false); } }}>Back up now</Btn>}>
      <p className="small">Runs automatically every night at 2 am. Keeps the last 14. Folder: <span className="mono">{x.backup_dir}</span></p>
      <p className="small">Last backup: <b>{x.last_backup ? fmtDateTime(x.last_backup) : "never"}</b></p>
      {!x.backups.length ? <Empty>No backups yet.</Empty> : x.backups.map(b => <div key={b.name} className="list-row"><span className="mono small">{b.name}<div className="muted">{b.size_kb} KB</div></span>
        {x.can_edit && <Btn small onClick={() => setRestore(b)}>Restore</Btn>}</div>)}
    </Card>
    <Card title="Data retention (PDPA)">
      <div className="list-row"><span>Deposit receipts deleted after</span><b>{x.retention.receipts_days} days</b></div>
      <div className="list-row"><span>Audit log kept for</span><b>{Math.round(x.retention.audit_days / 30)} months</b></div>
      <div className="list-row"><span>Booking chat history kept for</span><b>{x.retention.chat_days} days</b></div>
      <div className="list-row"><span>Email notifications</span><b>{x.smtp_configured ? "Configured" : "Not set up (in-app only)"}</b></div>
      <p className="muted small">Files and photos are stored encrypted (AES-256) on this laptop. Nothing is sent to cloud AI services.</p>
    </Card>
    {restore && <Confirm title="Restore backup" danger okText="Restore" text={`Replace all current data with ${restore.name}? A safety backup of the current data is taken first. Everyone will need to log in again.`}
      onClose={() => setRestore(null)} onOk={async () => { await api("/backups/restore", { method: "POST", body: { name: restore.name, confirm: true } }); toast("Restored – please log in again", "ok"); setTimeout(() => location.reload(), 1200); }} />}
  </div>;
}

// ================================================================== audit (UC-23)
function Audit() {
  const [f, setF] = useState({ action: "", user: "", from: "", to: "" });
  const qs = new URLSearchParams(Object.fromEntries(Object.entries(f).filter(([, v]) => v))).toString();
  const list = useApi(`/audit?${qs}`, [qs]);
  return <div>
    <div className="top"><h1>Audit log</h1><Btn small onClick={() => download(`/reports/audit?format=csv${f.from ? `&from=${f.from}` : ""}${f.to ? `&to=${f.to}` : ""}`, "audit.csv")}>⬇ Export CSV</Btn></div>
    <div className="filters">
      <Field label="Action"><input value={f.action} onChange={e => setF({ ...f, action: e.target.value })} placeholder="e.g. DEPOSIT, AI_ASSISTANT" /></Field>
      <Field label="User"><input value={f.user} onChange={e => setF({ ...f, user: e.target.value })} /></Field>
      <Field label="From"><input type="date" value={f.from} onChange={e => setF({ ...f, from: e.target.value })} /></Field>
      <Field label="To"><input type="date" value={f.to} onChange={e => setF({ ...f, to: e.target.value })} /></Field></div>
    <Card>{list.loading ? <Spinner /> : <DataTable columns={["time", "user", "action", "query", "detail"]} rows={list.data.map(r => [fmtDateTime(r.created_at), `${r.user_name}${r.role ? ` (${r.role.toLowerCase()})` : ""}`, r.action, r.query_id || "", r.detail])} empty="No entries." />}</Card>
  </div>;
}
