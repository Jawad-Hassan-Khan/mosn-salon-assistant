// Shared UI components.
import React, { useEffect, useRef, useState, createContext, useContext } from "react";
import { api, getToken } from "./lib.js";
import { getTheme, setTheme } from "./lib.js";

export const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

export function Btn({ kind = "", small, children, busy, ...p }) {
  return <button className={`btn ${kind} ${small ? "s" : ""}`} disabled={busy || p.disabled} {...p}>{busy ? "…" : children}</button>;
}

const PILL = { CONFIRMED: "ok", COMPLETED: "ok", VERIFIED: "ok", SENT: "ok", ACTIVE: "ok", ACCEPTED: "ok",
  PENDING_DEPOSIT: "warn", SUBMITTED: "warn", AWAITING: "warn", DRAFT: "warn", PENDING: "warn",
  PENDING_QUOTE: "info", APPROVED: "info", CANCELLED: "bad", NO_SHOW: "bad", REJECTED: "bad", FAILED: "bad", DISABLED: "bad", EXPIRED: "bad", DECLINED: "bad" };
const LABEL = { PENDING_DEPOSIT: "Deposit needed", PENDING_QUOTE: "Awaiting quote", NO_SHOW: "No-show" };
export function Pill({ s, label, kind }) {
  return <span className={`pill ${kind || PILL[s] || "info"}`}>{label || LABEL[s] || (s || "").charAt(0) + (s || "").slice(1).toLowerCase().replace(/_/g, " ")}</span>;
}

export function Card({ title, actions, children, className = "", ...p }) {
  return <div className={`card ${className}`} {...p}>
    {(title || actions) && <div className="card-h"><h2>{title}</h2><div>{actions}</div></div>}
    {children}
  </div>;
}

export function AIBox({ label, children, className = "" }) {
  return <div className={`ai ${className}`}><div className="ailbl">{label}</div>{children}</div>;
}

export function Field({ label, children, hint }) {
  return <label className="field"><span className="lbl">{label}</span>{children}{hint && <span className="hint">{hint}</span>}</label>;
}

export function Spinner({ text = "Loading…" }) { return <div className="muted pad">{text}</div>; }
export function Empty({ children }) { return <div className="empty">{children}</div>; }
export function ErrorMsg({ error }) { return error ? <div className="err">{error.message || String(error)}</div> : null; }

export function Modal({ title, onClose, children, wide }) {
  useEffect(() => {
    const k = e => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k); return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return <div className="modal-bg" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-label={title}>
      <div className="card-h"><h2>{title}</h2><button className="x" onClick={onClose} aria-label="Close">×</button></div>
      {children}
    </div>
  </div>;
}

export function Tabs({ tabs, value, onChange }) {
  return <div className="tabs">{tabs.map(([k, l]) => <button key={k} className={`tab ${value === k ? "on" : ""}`} onClick={() => onChange(k)}>{l}</button>)}</div>;
}

export function Toasts() {
  const [items, setItems] = useState([]);
  useEffect(() => {
    const on = e => {
      const id = Math.random();
      setItems(i => [...i, { id, ...e.detail }]);
      setTimeout(() => setItems(i => i.filter(x => x.id !== id)), 4200);
    };
    window.addEventListener("mosn-toast", on); return () => window.removeEventListener("mosn-toast", on);
  }, []);
  return <div className="toasts">{items.map(t => <div key={t.id} className={`toast ${t.kind || ""}`}>{t.text}</div>)}</div>;
}
export function toast(text, kind = "") { window.dispatchEvent(new CustomEvent("mosn-toast", { detail: { text, kind } })); }

// Images that need the login token (receipts, visit photos) are fetched with the Authorization header.
export function AuthImg({ src, alt, className, style }) {
  const [url, setUrl] = useState(null);
  const [type, setType] = useState("");
  useEffect(() => {
    let u; let live = true;
    fetch(src, { headers: { Authorization: "Bearer " + getToken() } }).then(r => r.ok ? r.blob() : null).then(b => {
      if (b && live) { u = URL.createObjectURL(b); setType(b.type); setUrl(u); }
    });
    return () => { live = false; if (u) URL.revokeObjectURL(u); };
  }, [src]);
  if (!url) return <div className={`img ph ${className || ""}`} style={style} />;
  if (type === "application/pdf") return <a className="btn" href={url} target="_blank" rel="noreferrer">Open PDF receipt</a>;
  return <img src={url} alt={alt} className={className} style={style} />;
}

export function DesignImg({ d, className = "dimg" }) {
  return d && d.image_path ? <img className={className} src={`/api/designs/${d.design_id}/image`} alt={d.title} loading="lazy" /> : <div className={`img ph ${className}`} />;
}

export function KPI({ label, value, note, tone }) {
  return <div className="card kpi-card"><div className="muted">{label}</div><div className={`kpi ${tone || ""}`}>{value}</div>{note && <div className="muted small">{note}</div>}</div>;
}

export function Bars({ labels = [], values = [], label }) {
  const max = Math.max(1, ...values);
  return <div className="bars" aria-label={label}>
    {values.map((v, i) => <div key={i} className="bar-col" title={`${labels[i]}: ${v}`}>
      <div className="bar-v">{typeof v === "number" && v % 1 ? v.toFixed(0) : v}</div>
      <div className="bar" style={{ height: `${Math.max(3, (v / max) * 100)}%` }} />
      <div className="bar-l">{labels[i]}</div>
    </div>)}
  </div>;
}

export function DataTable({ columns, rows, empty = "No results." }) {
  if (!rows || !rows.length) return <Empty>{empty}</Empty>;
  return <div className="tbl-wrap"><table><thead><tr>{columns.map(c => <th key={c}>{String(c).replace(/_/g, " ")}</th>)}</tr></thead>
    <tbody>{rows.map((r, i) => <tr key={i}>{r.map((c, j) => <td key={j}>{c === null || c === undefined ? "" : String(c)}</td>)}</tr>)}</tbody></table></div>;
}

export function useInterval(fn, ms) {
  const ref = useRef(fn); ref.current = fn;
  useEffect(() => { const id = setInterval(() => ref.current(), ms); return () => clearInterval(id); }, [ms]);
}

export function useUnread() {
  const [n, setN] = useState({ unread: 0, drafts: 0 });
  const load = () => api("/messages/unread").then(setN).catch(() => {});
  useEffect(() => { load(); window.addEventListener("mosn-unread", load); return () => window.removeEventListener("mosn-unread", load); }, []);
  useInterval(load, 15000);
  return n;
}

export function Confirm({ title, text, okText = "Confirm", danger, onOk, onClose, children }) {
  const [busy, setBusy] = useState(false);
  return <Modal title={title} onClose={onClose}>
    <p className="pad-b">{text}</p>{children}
    <div className="row end gap"><Btn onClick={onClose}>Back</Btn>
      <Btn kind={danger ? "r" : "p"} busy={busy} onClick={async () => { setBusy(true); try { await onOk(); onClose(); } catch (e) { toast(e.message, "bad"); } finally { setBusy(false); } }}>{okText}</Btn></div>
  </Modal>;
}

export function ThemeToggle({ compact = false }) {
  const [t, setT] = useState(getTheme());
  useEffect(() => { const on = () => setT(getTheme()); window.addEventListener("mosn-theme", on); return () => window.removeEventListener("mosn-theme", on); }, []);
  const next = t === "dark" ? "light" : "dark";
  return <button type="button" className={`theme-btn ${compact ? "compact" : ""}`} onClick={() => setTheme(next)} aria-label={`Switch to ${next} mode`} title={`Switch to ${next} mode`}>
    <span className="theme-ic">{t === "dark" ? "☀" : "☾"}</span>{!compact && <span>{t === "dark" ? "Light mode" : "Dark mode"}</span>}</button>;
}

export function LLMBadge({ light = false }) {
  return <span className={`llm-badge ${light ? "on-dark" : ""}`}><i />Private Local LLM</span>;
}
