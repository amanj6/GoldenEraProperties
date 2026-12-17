import { useCallback, useEffect, useState } from "react";
import { api, setCsrf } from "./api";
import AuthScreen from "./pages/Auth";
import ContractsPage from "./pages/Contracts";
import CreatePage from "./pages/Create";
import RenewPage from "./pages/Renew";
import KeptContractPage from "./renew/KeptContract";
import StandardAddendumPage from "./pages/StandardAddendum";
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
  { href: "#/new", label: "Create a contract", short: "Create", ico: "＋" },
  { href: "#/renew", label: "Renew a contract", short: "Renew", ico: "↻" },
  { href: "#/people", label: "Saved people", short: "People", ico: "☺" },
  { href: "#/properties", label: "Saved properties", short: "Properties", ico: "⌂" },
  { href: "#/contracts", label: "Contracts", short: "Contracts", ico: "▤" },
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
  let keptMatch: RegExpMatchArray | null = null;
  const draftMatch = path.match(/^\/draft\/([a-f0-9]+)(?:\/(\w+))?/);
  if (draftMatch) {
    page = <Wizard key={draftMatch[1]} draftId={draftMatch[1]} step={draftMatch[2] as any} status={status} />;
    active = "#/contracts";
  } else if ((keptMatch = path.match(/^\/kept\/([a-f0-9]+)(?:\/(\w+))?/))) {
    page = <KeptContractPage key={keptMatch[1] + (keptMatch[2] || "")} id={keptMatch[1]} step={keptMatch[2]} />;
    active = "#/contracts";
  } else if (path.startsWith("/drafts") || path.startsWith("/contracts")) {
    page = <ContractsPage />;
    active = "#/contracts";
  } else if (path.startsWith("/standard-addendum")) {
    page = <StandardAddendumPage />;
    active = "#/new";
  } else if (path.startsWith("/renew")) {
    page = <RenewPage />;
    active = "#/renew";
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
    page = <CreatePage />;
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
        <a href="#/settings" className={"gear" + (active === "#/settings" ? " active" : "")} aria-label="Settings" title="Settings">
          ⚙
        </a>
      </header>
      {status.test_copy && <div className="testbar">TEST COPY · synthetic data only · never enter real tenant details here</div>}
      {!status.secure_origin && !status.production && !status.test_copy && (
        <div className="devbar">Development mode (no HTTPS): fine on this computer; the iPhone camera needs the HTTPS address in the README.</div>
      )}
      <main className={"main" + (draftMatch ? " in-wizard" : "")}>{page}</main>
      <nav className={"bottomnav" + (draftMatch ? " hide-in-wizard" : "")} aria-label="Main">
        {NAV.map((n) => (
          <a key={n.href} href={n.href} className={active === n.href ? "active" : ""}>
            <span className="ico" aria-hidden>
              {n.ico}
            </span>
            {n.short}
          </a>
        ))}
      </nav>
    </>
  );
}
