// Root: session handling and role-based route guard (SRS 3.2 – one app, four role portals).
import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, getUser, getToken, setSession, useRoute, go, getTheme } from "./lib.js";
import { Toasts, Spinner } from "./ui.jsx";
import { Login, Register, TokenPassword, Forgot } from "./auth.jsx";
import { ClientApp } from "./client.jsx";
import { StaffApp } from "./desk.jsx";
import { OwnerApp, AdminApp, DepositsQuotes, Reports } from "./owner.jsx";

const HOME = { CLIENT: "/c", STAFF: "/s", OWNER: "/o", ADMIN: "/a" };
const PUBLIC = ["/login", "/register", "/activate", "/reset", "/forgot"];

function App() {
  const route = useRoute();
  const [user, setUser] = useState(getUser());
  const [checked, setChecked] = useState(false);

  useEffect(() => {
    const on = () => setUser(getUser());
    window.addEventListener("mosn-session", on);
    return () => window.removeEventListener("mosn-session", on);
  }, []);

  // Validate the stored session once (8-hour tokens; disabled users are logged out).
  useEffect(() => {
    if (!getToken()) { setChecked(true); return; }
    api("/auth/me").then(u => setSession(getToken(), u)).catch(() => setSession(null, null)).finally(() => setChecked(true));
  }, []);

  const refreshUser = async () => { const u = await api("/auth/me"); setSession(getToken(), u); };

  if (!checked) return <Spinner />;
  const p = route.path;
  if (PUBLIC.includes(p)) {
    if (user && (p === "/login" || p === "/register")) { go(HOME[user.role]); return null; }
    if (p === "/register") return <Register />;
    if (p === "/activate" || p === "/reset") return <TokenPassword query={{ ...route.query, mode: p.slice(1) }} />;
    if (p === "/forgot") return <Forgot />;
    return <Login />;
  }
  if (!user) { go("/login"); return null; }

  // Route guard: each role only reaches its own portal.
  const prefix = HOME[user.role];
  const shared = ["/clients", "/search", "/deposits"];
  const ok = p === "/" || p.startsWith(prefix) || (user.role !== "CLIENT" && user.role !== "ADMIN" && shared.some(s => p.startsWith(s)));
  if (!ok) { go(prefix); return null; }
  if (p === "/") { go(prefix); return null; }

  if (user.role === "CLIENT") return <ClientApp user={user} route={route} refreshUser={refreshUser} />;
  if (user.role === "STAFF") return <StaffApp user={user} route={route} extra={{ DepositsQuotes, Reports }} />;
  if (user.role === "OWNER") return <OwnerApp user={user} route={route} />;
  return <AdminApp user={user} route={route} />;
}

document.documentElement.dataset.theme = getTheme();   // light / dark before first paint
const root = createRoot(document.getElementById("root"));
root.render(<><App /><Toasts /></>);
