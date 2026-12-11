// Login, registration (with PDPA consent), activation and password reset (FR-USR-01/02/04/05).
import React, { useState } from "react";
import { api, setSession, go, useApi } from "./lib.js";
import { t, LANGS } from "./i18n.js";
import { Btn, Field, ErrorMsg, Modal, Spinner } from "./ui.jsx";

function useLang() {
  const [lang, setLang] = useState(() => { try { return localStorage.getItem("mosn_lang") || "en"; } catch { return "en"; } });
  const set = l => { setLang(l); try { localStorage.setItem("mosn_lang", l); } catch { /* ignore */ } };
  return [lang, set];
}

function LangPicker({ lang, setLang }) {
  return <div className="langs">{LANGS.map(([k, l]) => <button key={k} type="button" className={`tag ${lang === k ? "on" : ""}`} onClick={() => setLang(k)}>{l}</button>)}</div>;
}

export function AuthFrame({ children }) {
  return <div className="auth-bg">
    <section className="auth-brand">
      <div className="brand light"><img src="/assets/icon.svg" alt="" width="44" height="44" /><div><b>MOSN Nails</b><div className="small">Salon assistant</div></div></div>
      <div className="auth-pitch">
        <h2>Your nails, booked in a message.</h2>
        <ul>
          <li><span>✉</span>Chat to book in English, Bahasa Melayu or 中文</li>
          <li><span>✦</span>Get design ideas matched to the look you describe</li>
          <li><span>▦</span>See, move or cancel your appointments anytime</li>
          <li><span>🔒</span>Private: the AI runs on the salon's own computer</li>
          <li><span>✂</span>Staff & owner: schedule, client notes, deposits and reports</li>
        </ul>
      </div>
      <div className="small auth-foot">MOSN Nails · Salon Wi-Fi only</div>
    </section>
    <section className="auth-side"><div className="auth-card">
      <div className="brand phone-only"><img src="/assets/icon.svg" alt="" width="40" height="40" /><div><b>MOSN Nails</b><div className="muted small">Salon assistant</div></div></div>
      {children}
    </div></section>
  </div>;
}

export function Login() {
  const [lang, setLang] = useLang();
  const L = t(lang);
  const [f, setF] = useState({ login: "", password: "" });
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const submit = async e => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { const r = await api("/auth/login", { method: "POST", body: f }); setSession(r.token, r.user); go("/"); }
    catch (x) { setErr(x); } finally { setBusy(false); }
  };
  return <AuthFrame>
    <h1>{L.welcome}</h1>
    <p className="muted pad-b">Log in to book, chat with our assistant, or manage the salon.</p>
    <form onSubmit={submit} className="stack">
      <Field label={L.email_or_phone}><input autoComplete="username" value={f.login} onChange={e => setF({ ...f, login: e.target.value })} required /></Field>
      <Field label={L.password}><input type="password" autoComplete="current-password" value={f.password} onChange={e => setF({ ...f, password: e.target.value })} required /></Field>
      <div className="row end"><a href="#/forgot" className="small">{L.forgot}</a></div>
      <ErrorMsg error={err} />
      <Btn kind="p block" busy={busy} type="submit">{L.login}</Btn>
    </form>
    <div className="muted center pad">{L.new_client}</div>
    <Btn kind="block" onClick={() => go("/register")}>{L.create_account}</Btn>
    <div className="lbl pad-t">{L.language}</div>
    <LangPicker lang={lang} setLang={setLang} />
    <details className="demo"><summary>Demo accounts (prototype)</summary>
      <table><tbody>
        <tr><td>Owner</td><td>owner@mosn.local</td><td>Owner@1234</td></tr>
        <tr><td>Staff</td><td>farah@mosn.local</td><td>Staff@1234</td></tr>
        <tr><td>Client</td><td>aisyah@example.com</td><td>Client@1234</td></tr>
        <tr><td>Sys. admin</td><td>admin@mosn.local</td><td>Admin@1234</td></tr>
      </tbody></table></details>
  </AuthFrame>;
}

export function PrivacyNotice({ onClose }) {
  return <Modal title="PDPA privacy notice" onClose={onClose}>
    <div className="prose">
      <p><b>Who we are.</b> MOSN Nails ("the salon") collects your personal data to manage your appointments.</p>
      <p><b>What we collect.</b> Your name, mobile number, email, preferred language, allergy notes you choose to give, your bookings,
        deposit receipts, visit notes written by our technicians and messages you send us.</p>
      <p><b>Why.</b> To take and confirm bookings, remind you of appointments, keep you safe (allergies) and remember your preferences.
        We do not sell your data or use it for anything else without asking.</p>
      <p><b>Where it is kept.</b> On the salon's own computer. Our AI assistant runs on that computer too – your messages are <b>not</b> sent to
        any outside AI company. Reminder emails contain only your first name, service, date and time.</p>
      <p><b>How long.</b> Deposit receipts are deleted 90 days after your appointment; inactive accounts after 24 months (with notice).</p>
      <p><b>Your rights.</b> You may ask for a copy of your data, correct it, or ask us to delete it, by messaging the salon in the app.</p>
    </div>
    <div className="row end"><Btn kind="p" onClick={onClose}>Close</Btn></div>
  </Modal>;
}

export function Register() {
  const [lang, setLang] = useLang();
  const L = t(lang);
  const [f, setF] = useState({ full_name: "", phone: "", email: "", password: "", allergy_notes: "", pdpa_consent: false, marketing_consent: false });
  const [err, setErr] = useState(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState(false);
  const up = k => e => setF({ ...f, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value });
  const submit = async e => {
    e.preventDefault(); setBusy(true); setErr(null);
    try { const r = await api("/auth/register", { method: "POST", body: { ...f, preferred_language: lang } }); setSession(r.token, r.user); go("/"); }
    catch (x) { setErr(x); } finally { setBusy(false); }
  };
  return <AuthFrame>
    <div className="row"><a href="#/login" className="back">←</a><h1>{L.create_account}</h1></div>
    <form onSubmit={submit} className="stack">
      <Field label={L.full_name}><input value={f.full_name} onChange={up("full_name")} required autoComplete="name" /></Field>
      <Field label={L.mobile}><input value={f.phone} onChange={up("phone")} required inputMode="tel" placeholder="+60 12-345 6789" autoComplete="tel" /></Field>
      <Field label={L.email}><input type="email" value={f.email} onChange={up("email")} required autoComplete="email" /></Field>
      <Field label={L.password} hint="At least 8 characters"><input type="password" value={f.password} onChange={up("password")} required minLength={8} autoComplete="new-password" /></Field>
      <div><div className="lbl">{L.language}</div><LangPicker lang={lang} setLang={setLang} /></div>
      <Field label={L.allergy}><textarea value={f.allergy_notes} onChange={up("allergy_notes")} rows={2} placeholder="e.g. sensitive to acrylic" /></Field>
      <label className="check"><input type="checkbox" checked={f.pdpa_consent} onChange={up("pdpa_consent")} /><span>{L.pdpa_agree} <a href="#/register" onClick={e => { e.preventDefault(); setNotice(true); }}>{L.pdpa_link}</a></span></label>
      <label className="check"><input type="checkbox" checked={f.marketing_consent} onChange={up("marketing_consent")} /><span>{L.marketing}</span></label>
      <ErrorMsg error={err} />
      <Btn kind="p block" busy={busy} type="submit" disabled={!f.pdpa_consent}>{L.create_account}</Btn>
    </form>
    {notice && <PrivacyNotice onClose={() => setNotice(false)} />}
  </AuthFrame>;
}

export function TokenPassword({ query }) {
  const info = useApi(`/auth/token-info?token=${encodeURIComponent(query.token || "")}`);
  const [pw, setPw] = useState(""); const [pw2, setPw2] = useState("");
  const [err, setErr] = useState(null); const [done, setDone] = useState(false); const [busy, setBusy] = useState(false);
  if (info.loading) return <AuthFrame><Spinner /></AuthFrame>;
  if (info.error) return <AuthFrame><ErrorMsg error={info.error} /><a href="#/login">Back to login</a></AuthFrame>;
  const d = info.data;
  const submit = async e => {
    e.preventDefault(); setErr(null);
    if (pw !== pw2) return setErr(new Error("The two passwords do not match."));
    setBusy(true);
    try { await api(d.kind === "activate" ? "/auth/activate" : "/auth/reset", { method: "POST", body: { token: query.token, password: pw } }); setDone(true); }
    catch (x) { setErr(x); } finally { setBusy(false); }
  };
  return <AuthFrame>
    <h1>{d.kind === "activate" ? "Activate your account" : "Set a new password"}</h1>
    <p className="muted pad-b">{d.full_name} · {d.email}</p>
    {d.expired ? <div className="err">This link has expired. Please ask the salon owner to send a new one.</div> :
      done ? <><p className="ok-text pad-b">Done! You can now log in.</p><Btn kind="p block" onClick={() => go("/login")}>Go to login</Btn></> :
        <form onSubmit={submit} className="stack">
          <Field label="New password" hint="At least 8 characters"><input type="password" value={pw} onChange={e => setPw(e.target.value)} minLength={8} required /></Field>
          <Field label="Repeat password"><input type="password" value={pw2} onChange={e => setPw2(e.target.value)} minLength={8} required /></Field>
          <ErrorMsg error={err} /><Btn kind="p block" busy={busy} type="submit">Save password</Btn>
        </form>}
  </AuthFrame>;
}

export function Forgot() {
  const [v, setV] = useState(""); const [msg, setMsg] = useState(null); const [busy, setBusy] = useState(false);
  return <AuthFrame>
    <div className="row"><a href="#/login" className="back">←</a><h1>Reset password</h1></div>
    {msg ? <p className="pad-b">{msg}</p> :
      <form className="stack" onSubmit={async e => { e.preventDefault(); setBusy(true); try { setMsg((await api("/auth/forgot", { method: "POST", body: { login: v } })).message); } finally { setBusy(false); } }}>
        <Field label="Email or phone"><input value={v} onChange={e => setV(e.target.value)} required /></Field>
        <Btn kind="p block" busy={busy} type="submit">Send reset link</Btn>
      </form>}
    <a href="#/login">Back to login</a>
  </AuthFrame>;
}
