import { useCallback, useEffect, useState } from "react";
import { api, setCsrf } from "./api";
import AuthScreen from "./pages/Auth";
import DraftsPage from "./pages/Drafts";
import PeoplePage from "./pages/People";
import PropertiesPage from "./pages/Properties";
import SettingsPage from "./pages/Settings";
import Wizard from "./wizard/Wizard";

export interface Status {
  has_account: boolean;
  registration_open: boolean;
  signed_in: boolean;
  mfa_pending: boolean;
  csrf_token: string | null;
  ocr_available: boolean;
  ocr?: { default: string; tesseract: boolean; paddle: boolean; paddle_note: string };
  secure_origin: boolean;
  production: boolean;
  email_reset?: boolean;
  test_copy?: boolean;
}

function useHash() {
  const [hash, setHash] = useState(window.location.hash || "#/new");
  useEffect(() => {
    const f = () => setHash(window.location.hash || "#/new");
    window.addEventListener("hashchange", f);
    return () => window.removeEventListener("hashchange", f);
  }, []);
  return hash;
}

export function go(path: string) {
  window.location.hash = path;
}

const NAV = [
  { href: "#/new", label: "New Tenancy", ico: "＋" },
  { href: "#/drafts", label: "Saved Drafts", ico: "▤" },
  { href: "#/people", label: "People", ico: "☺" },
  { href: "#/properties", label: "Properties", ico: "⌂" },
  { href: "#/settings", label: "Settings", ico: "⚙" },
];

export default function App() {
  const [status, setStatus] = useState<Status | null>(null);
  const [email, setEmail] = useState("");
  const hash = useHash();

  const refresh = useCallback(async () => {
    const s: Status = await api.get("/api/auth/status");
    setCsrf(s.csrf_token);
    setStatus(s);
    if (s.signed_in) {
      const me = await api.get("/api/auth/me");
      setEmail(me.email);
    }
  }, []);

  useEffect(() => {
    refresh().catch(() => setStatus(null));
    const onExpired = () => refresh();
    window.addEventListener("auth-expired", onExpired);
    return () => window.removeEventListener("auth-expired", onExpired);
  }, [refresh]);

  if (!status) return <div className="auth-wrap"><div className="auth-card">Loading…</div></div>;

  const resetMatch = hash.match(/^#\/reset\?token=(.+)$/);
  if (!status.signed_in || resetMatch) {
    return <AuthScreen status={status} resetToken={resetMatch ? decodeURIComponent(resetMatch[1]) : null} onDone={refresh} />;
  }

  const path = hash.replace(/^#/, "");
  let page;
  let active = "#/new";
  const draftMatch = path.match(/^\/draft\/([a-f0-9]+)(?:\/(\w+))?/);
  if (draftMatch) {
    page = <Wizard key={draftMatch[1]} draftId={draftMatch[1]} step={draftMatch[2] as any} status={status} />;
    active = "#/drafts";
  } else if (path.startsWith("/drafts")) {
    page = <DraftsPage />;
    active = "#/drafts";
  } else if (path.startsWith("/people")) {
    page = <PeoplePage />;
    active = "#/people";
  } else if (path.startsWith("/properties")) {
    page = <PropertiesPage />;
    active = "#/properties";
  } else if (path.startsWith("/settings")) {
    page = <SettingsPage email={email} onSignedOut={refresh} status={status} />;
    active = "#/settings";
  } else {
    page = <Wizard key="new" draftId={null} step="intake" status={status} />;
  }

  return (
    <>
      <header className="topbar">
        <a className="brand" href="#/new" aria-label="Golden Era Tenancy: start page">
          <span className="dot" aria-hidden>
            G
          </span>
          <span>Golden Era · Tenancy</span>
        </a>
        <nav className="nav" aria-label="Main">
          {NAV.map((n) => (
            <a key={n.href} href={n.href} className={active === n.href ? "active" : ""}>
              {n.label}
            </a>
          ))}
        </nav>
      </header>
      {status.test_copy && <div className="testbar">TEST COPY · synthetic data only · never enter real tenant details here</div>}
      {!status.secure_origin && !status.production && !status.test_copy && (
        <div className="devbar">Development mode (no HTTPS): fine on this computer; the iPhone camera needs the HTTPS address in the README.</div>
      )}
      <main className={"main" + (draftMatch || path === "" || path.startsWith("/new") ? " in-wizard" : "")}>{page}</main>
      <nav className={"bottomnav" + (draftMatch ? " hide-in-wizard" : "")} aria-label="Main">
        {NAV.map((n) => (
          <a key={n.href} href={n.href} className={active === n.href ? "active" : ""}>
            <span className="ico" aria-hidden>
              {n.ico}
            </span>
            {n.label.replace("Saved ", "").replace("New Tenancy", "New")}
          </a>
        ))}
      </nav>
    </>
  );
}
