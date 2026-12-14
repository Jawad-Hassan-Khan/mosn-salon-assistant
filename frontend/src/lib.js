// API client, hash router, formatting helpers.
import { useEffect, useState, useCallback } from "react";

const TOKEN_KEY = "mosn_token";
const USER_KEY = "mosn_user";

export function getToken() { try { return localStorage.getItem(TOKEN_KEY); } catch { return null; } }
export function getUser() { try { return JSON.parse(localStorage.getItem(USER_KEY) || "null"); } catch { return null; } }
export function setSession(token, user) {
  try {
    if (token) localStorage.setItem(TOKEN_KEY, token); else localStorage.removeItem(TOKEN_KEY);
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user)); else localStorage.removeItem(USER_KEY);
  } catch { /* private mode */ }
  window.dispatchEvent(new Event("mosn-session"));
}

export class ApiError extends Error {
  constructor(status, detail) {
    super(typeof detail === "string" ? detail : (detail && detail.message) || "Something went wrong");
    this.status = status; this.detail = detail;
  }
}

export async function api(path, { method = "GET", body, form, raw } = {}) {
  const headers = {};
  const t = getToken();
  if (t) headers.Authorization = "Bearer " + t;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) { headers["Content-Type"] = "application/json"; payload = JSON.stringify(body); }
  let res;
  try {
    res = await fetch("/api" + path, { method, headers, body: payload });
  } catch {
    throw new ApiError(0, "Cannot reach the salon system. Check that you are on the salon Wi-Fi and the laptop is on.");
  }
  if (res.status === 401 && t) { setSession(null, null); }
  if (!res.ok) {
    let detail = res.statusText;
    try { detail = (await res.json()).detail; } catch { /* not json */ }
    throw new ApiError(res.status, detail);
  }
  if (raw) return res;
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}

export async function download(path, fallbackName) {
  const res = await api(path, { raw: true });
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") || "";
  const m = cd.match(/filename="([^"]+)"/);
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = m ? m[1] : fallbackName;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export async function downloadPost(path, body, name) {
  const t = getToken();
  const res = await fetch("/api" + path, { method: "POST", headers: { "Content-Type": "application/json", Authorization: "Bearer " + t }, body: JSON.stringify(body) });
  if (!res.ok) throw new ApiError(res.status, "Export failed");
  const blob = await res.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = name; document.body.appendChild(a); a.click(); a.remove();
}

// ---- data hook
export function useApi(path, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  const load = useCallback(async () => {
    if (!path) return;
    setState(s => ({ ...s, loading: true }));
    try { setState({ data: await api(path), error: null, loading: false }); }
    catch (e) { setState({ data: null, error: e, loading: false }); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => { load(); }, [load]);
  return { ...state, reload: load };
}

// ---- hash router
function parseHash() {
  const h = window.location.hash.replace(/^#/, "") || "/";
  const [p, qs] = h.split("?");
  return { path: p || "/", query: Object.fromEntries(new URLSearchParams(qs || "")) };
}
export function useRoute() {
  const [r, setR] = useState(parseHash());
  useEffect(() => {
    const on = () => { setR(parseHash()); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return r;
}
export function go(to) { window.location.hash = to; }

// ---- formatting (server times are salon-local ISO strings without a timezone)
export function parseLocal(iso) { return iso ? new Date(iso.length === 10 ? iso + "T00:00:00" : iso) : null; }
const pad = n => String(n).padStart(2, "0");
export function isoDate(d) { return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`; }
export function fmtDate(iso, opts = { weekday: "short", day: "numeric", month: "short" }) {
  const d = parseLocal(iso); return d ? d.toLocaleDateString("en-GB", opts) : "";
}
export function fmtTime(iso) {
  const d = parseLocal(iso); if (!d) return "";
  return d.toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit" });
}
export function fmtDateTime(iso) { return iso ? `${fmtDate(iso)} · ${fmtTime(iso)}` : ""; }
export function rm(v) { return v === null || v === undefined ? "–" : "RM" + Number(v).toLocaleString("en-MY", { maximumFractionDigits: 2 }); }
export function since(iso) {
  const d = parseLocal(iso); if (!d) return "";
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  if (mins < 1) return "just now"; if (mins < 60) return `${mins} min ago`;
  if (mins < 1440) return `${Math.round(mins / 60)} h ago`; return fmtDate(iso);
}
export function until(iso) {
  const d = parseLocal(iso); if (!d) return "";
  const mins = Math.round((d.getTime() - Date.now()) / 60000);
  if (mins <= 0) return "expired";
  if (mins < 60) return `${mins} min`; return `${Math.floor(mins / 60)} h ${mins % 60} min`;
}
export function imgUrl(path) {
  const t = getToken();
  return path + (path.includes("?") ? "&" : "?") + "token=" + encodeURIComponent(t || "");
}

// ---------- light / dark mode (remembered per browser; first visit follows the device setting)
export function getTheme() {
  try { const t = localStorage.getItem("mosn_theme"); if (t === "dark" || t === "light") return t; } catch { /* ignore */ }
  return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}
export function setTheme(t) {
  document.documentElement.dataset.theme = t;
  const m = document.querySelector('meta[name="theme-color"]'); if (m) m.setAttribute("content", t === "dark" ? "#000000" : "#e4e2dd");
  try { localStorage.setItem("mosn_theme", t); } catch { /* ignore */ }
  window.dispatchEvent(new Event("mosn-theme"));
}
