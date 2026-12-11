// WhatsApp-style conversation thread, shared by the client Inbox, the staff Messages page and the owner's Chats.
import React, { useEffect, useRef, useState } from "react";
import { api } from "./lib.js";
import { Btn, toast } from "./ui.jsx";

const KIND_LABEL = { NOTIFICATION: "Booking update", REMINDER: "Reminder" };

function dayLabel(iso) {
  const d = new Date(iso.replace(" ", "T"));
  const today = new Date(); const y = new Date(); y.setDate(today.getDate() - 1);
  if (d.toDateString() === today.toDateString()) return "Today";
  if (d.toDateString() === y.toDateString()) return "Yesterday";
  return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", year: d.getFullYear() === today.getFullYear() ? undefined : "numeric" });
}
const hhmm = iso => new Date(iso.replace(" ", "T")).toLocaleTimeString("en-GB", { hour: "numeric", minute: "2-digit", hour12: true });

export function ChatThread({ peerId, canSend = true, placeholder = "Type a message", appointment, onClearAppointment, onSent, header }) {
  const [data, setData] = useState(null);
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef(null);
  const count = useRef(0);
  const load = () => api(`/conversations/${peerId}`).then(d => { setData(d); window.dispatchEvent(new Event("mosn-unread")); }).catch(() => {});
  useEffect(() => { setData(null); count.current = 0; load(); const t = setInterval(load, 5000); return () => clearInterval(t); }, [peerId]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { const n = data?.messages.length || 0; if (n !== count.current) { count.current = n; end.current?.scrollIntoView({ block: "end" }); } }, [data]);
  const send = async () => {
    const body = text.trim(); if (!body) return;
    setBusy(true);
    try {
      await api("/messages", { method: "POST", body: { recipient_id: peerId || null, body, appointment_id: appointment?.appointment_id || null, subject: appointment ? `About ${appointment.reference}` : "" } });
      setText(""); onClearAppointment && onClearAppointment(); await load(); onSent && onSent();
    } catch (e) { toast(e.message, "bad"); } finally { setBusy(false); }
  };
  let lastDay = "";
  return <div className="wa">
    {header && <div className="wa-head">{header(data?.peer)}</div>}
    <div className="wa-body">
      {!data ? <div className="muted pad">Loading…</div> : !data.messages.length ? <div className="wa-empty">No messages yet. Say hello 👋</div> :
        data.messages.map(m => {
          const day = dayLabel(m.at); const sep = day !== lastDay; lastDay = day;
          return <React.Fragment key={m.message_id}>
            {sep && <div className="wa-day"><span>{day}</span></div>}
            <div className={`wa-row ${m.mine ? "me" : "them"}`}>
              <div className={`wa-b ${m.kind !== "MESSAGE" ? "sys" : ""}`}>
                {m.kind !== "MESSAGE" && <div className="wa-tag">{m.kind === "REMINDER" ? "⏰" : "🔔"} {KIND_LABEL[m.kind]}{m.ai_drafted ? " · AI-drafted" : ""}</div>}
                {m.kind !== "MESSAGE" && m.subject && <b className="wa-subj">{m.subject}</b>}
                {m.appointment && m.kind === "MESSAGE" && <div className="wa-ref">📅 {m.appointment.reference}</div>}
                <span className="wa-text">{m.body}</span>
                <span className="wa-meta">{hhmm(m.at)}{m.mine && <i className={m.read_at ? "read" : ""}>{m.read_at ? " ✓✓" : " ✓"}</i>}</span>
                {m.status === "FAILED" && m.whatsapp_link && <a className="wa-fail" href={m.whatsapp_link} target="_blank" rel="noreferrer">Email failed – send via WhatsApp</a>}
              </div>
            </div>
          </React.Fragment>;
        })}
      <div ref={end} />
    </div>
    {canSend ? <div className="wa-foot">
      {appointment && <div className="wa-attach">📅 About booking {appointment.reference} <button onClick={onClearAppointment} aria-label="Remove">×</button></div>}
      <form className="wa-input" onSubmit={e => { e.preventDefault(); send(); }}>
        <textarea rows={1} value={text} placeholder={placeholder} onChange={e => setText(e.target.value)}
          onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
        <Btn kind="p" type="submit" busy={busy} disabled={!text.trim()}>Send</Btn>
      </form>
    </div> : <div className="wa-foot muted small center">Automatic notices – no replies.</div>}
  </div>;
}
