import { useEffect, useRef, useState } from "react";
import { api, saveBlob } from "../api";
import type { Status } from "../App";
import { Choice, errorText, useConfirm, useToast } from "../components/ui";
import { timeAgo } from "../format";

export default function SettingsPage({ email, onSignedOut, status }: { email: string; onSignedOut: () => void; status: Status }) {
  const toast = useToast();
  const confirm = useConfirm();
  const [prefs, setPrefs] = useState<any>(null);
  const [sessions, setSessions] = useState<any[]>([]);
  const [mfaOn, setMfaOn] = useState(false);
  const [mfaSetup, setMfaSetup] = useState<any>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [pw, setPw] = useState({ current: "", next: "" });
  const [delPw, setDelPw] = useState("");
  const [hasRecovery, setHasRecovery] = useState(true);
  const [rcPw, setRcPw] = useState("");
  const [newCode, setNewCode] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const load = async () => {
    setPrefs(await api.get("/api/settings"));
    setSessions(await api.get("/api/auth/sessions"));
    const me = await api.get("/api/auth/me");
    setMfaOn(me.mfa_enabled);
    setHasRecovery(!!me.has_recovery_code);
  };
  useEffect(() => {
    load().catch((e) => toast({ text: errorText(e), bad: true }));
  }, []);

  const savePrefs = async (next: any) => {
    setPrefs(next);
    try {
      setPrefs(await api.put("/api/settings", next));
      toast({ text: "Settings saved." });
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  };

  const act = (fn: () => Promise<any>, ok: string) => async () => {
    try {
      await fn();
      toast({ text: ok });
      load();
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  };

  async function exportData() {
    try {
      const { blob, filename } = await api.download("/api/account/export", null, "GET");
      saveBlob(blob, filename);
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  async function importData(file: File) {
    try {
      const json = JSON.parse(await file.text());
      const r = await api.post("/api/account/import", json);
      const c = r.restored;
      toast({ text: `Restored ${c.people} people, ${c.properties} properties, ${c.drafts} drafts, ${c.saved_clauses} clauses.`, info: true });
    } catch (e) {
      toast({ text: e instanceof SyntaxError ? "That file isn't a backup file." : errorText(e), bad: true });
    }
  }

  async function deleteAll(deleteAccount: boolean) {
    const ok = await confirm({
      title: deleteAccount ? "Delete the account and all data?" : "Delete all saved data?",
      body: (
        <p>
          This permanently deletes every draft, person, property and saved clause{deleteAccount ? ", and the account itself" : ""}. It can't be
          undone. Download a backup first if you might need anything.
        </p>
      ),
      confirmLabel: deleteAccount ? "Delete account" : "Delete all data",
      danger: true,
    });
    if (!ok) return;
    try {
      await api.post("/api/account/delete", { password: delPw, delete_account: deleteAccount });
      setDelPw("");
      toast({ text: deleteAccount ? "Account deleted." : "All data deleted." });
      if (deleteAccount) onSignedOut();
    } catch (e) {
      toast({ text: errorText(e), bad: true });
    }
  }

  return (
    <div>
      <h1>Settings</h1>
      <div className="card stack">
        <h2>Account</h2>
        <p className="small muted" style={{ margin: 0 }}>
          Signed in as <strong>{email}</strong>. One private account, the same on the laptop and the iPhone.
        </p>
        <div className="grid2">
          <label className="field">
            <span className="lbl">Current password</span>
            <input type="password" autoComplete="current-password" value={pw.current} onChange={(e) => setPw({ ...pw, current: e.target.value })} />
          </label>
          <label className="field">
            <span className="lbl">New password</span>
            <input type="password" autoComplete="new-password" value={pw.next} onChange={(e) => setPw({ ...pw, next: e.target.value })} />
          </label>
        </div>
        <div className="row">
          <button
            onClick={act(async () => {
              await api.post("/api/auth/password", { current_password: pw.current, new_password: pw.next });
              setPw({ current: "", next: "" });
            }, "Password changed. Other devices were signed out.")}
            disabled={!pw.current || !pw.next}
          >
            Change password
          </button>
          <span className="spacer" />
          <button
            onClick={async () => {
              await api.post("/api/auth/logout");
              onSignedOut();
            }}
          >
            Sign out
          </button>
        </div>
        <hr />
        <h3>Recovery code</h3>
        <p className="small muted" style={{ margin: 0 }}>
          If you forget the password, “Forgot password?” on the sign-in page asks for this code and lets you choose a new
          password. {hasRecovery ? "You have one. Make a new one if it is lost; the old code then stops working." : "You don't have one yet: make one now and keep it safe."}
        </p>
        {newCode ? (
          <div className="stack">
            <div className="recovery-code" aria-label="New recovery code">{newCode}</div>
            <p className="small" style={{ margin: 0 }}>Save it now (Notes, a password manager or on paper). It won't be shown again.</p>
            <div className="row">
              <button className="small" onClick={() => navigator.clipboard?.writeText(newCode).then(() => toast({ text: "Copied." }))}>Copy code</button>
              <button className="small" onClick={() => setNewCode(null)}>I've saved it</button>
            </div>
          </div>
        ) : (
          <div className="row" style={{ alignItems: "flex-end" }}>
            <label className="field" style={{ flex: 1, minWidth: 180 }}>
              <span className="lbl">Your password</span>
              <input type="password" autoComplete="current-password" value={rcPw} onChange={(e) => setRcPw(e.target.value)} />
            </label>
            <button
              disabled={!rcPw}
              onClick={async () => {
                try {
                  const r = await api.post("/api/auth/recovery-code", { password: rcPw });
                  setRcPw("");
                  setNewCode(r.recovery_code);
                  setHasRecovery(true);
                } catch (e) {
                  toast({ text: errorText(e), bad: true });
                }
              }}
            >
              Make a new recovery code
            </button>
          </div>
        )}
        <hr />
        <h3>Two-step sign-in (optional)</h3>
        {mfaOn ? (
          <div className="row">
            <span className="badge ok">On</span>
            <span className="small muted">Turning it off needs your password (enter it in “Delete data” below first).</span>
            <button className="small" disabled={!delPw} onClick={act(() => api.post("/api/auth/mfa/disable", { email, password: delPw }), "Two-step sign-in turned off.")}>
              Turn off
            </button>
          </div>
        ) : mfaSetup ? (
          <div className="stack">
            <p className="small">Scan this with an authenticator app (e.g. Microsoft Authenticator or Google Authenticator), then type the 6-digit code.</p>
            {mfaSetup.qr_svg && (
              <img
                alt="QR code for your authenticator app"
                style={{ width: 180, height: 180, background: "#fff" }}
                src={"data:image/svg+xml;utf8," + encodeURIComponent(mfaSetup.qr_svg)}
              />
            )}
            <p className="small muted">
              Or enter this key by hand: <span className="mono">{mfaSetup.secret}</span>
            </p>
            <div className="row">
              <input style={{ maxWidth: 160 }} inputMode="numeric" autoComplete="one-time-code" value={mfaCode} onChange={(e) => setMfaCode(e.target.value)} placeholder="123456" />
              <button
                className="primary"
                onClick={act(async () => {
                  await api.post("/api/auth/mfa/enable", { code: mfaCode });
                  setMfaSetup(null);
                }, "Two-step sign-in is on.")}
              >
                Turn on
              </button>
            </div>
          </div>
        ) : (
          <button onClick={async () => setMfaSetup(await api.post("/api/auth/mfa/setup"))}>Set up two-step sign-in</button>
        )}
        <hr />
        <h3>Signed-in devices</h3>
        {sessions.map((s) => (
          <div key={s.id} className="list-item small">
            <div className="grow">
              <div>{s.device || "Unknown device"}</div>
              <div className="muted">Last used {timeAgo(s.last_seen_at)}</div>
            </div>
            {s.current && <span className="badge info">This device</span>}
          </div>
        ))}
        <button className="small" onClick={act(() => api.post("/api/auth/sessions/revoke-others"), "Other devices signed out.")}>
          Sign out other devices
        </button>
      </div>

      {prefs && (
        <div className="card stack">
          <h2>Defaults for new drafts</h2>
          <div>
            <span className="lbl">Date of contract</span>
            <Choice
              name="cdd"
              label="Default contract date"
              value={prefs.contract_date_default}
              onChange={(v) => savePrefs({ ...prefs, contract_date_default: v })}
              options={[
                { value: "blank", label: "Leave blank" },
                { value: "today", label: "Today's date (you still confirm it)" },
              ]}
            />
          </div>
          <div>
            <span className="lbl">Page 3 “Additional Terms” box</span>
            <Choice
              name="p3"
              label="Default for the page 3 box"
              value={prefs.page3_mode_default}
              onChange={(v) => savePrefs({ ...prefs, page3_mode_default: v })}
              options={[
                { value: "note", label: "Short note that an addendum is attached" },
                { value: "lines", label: "I'll type short lines" },
                { value: "blank", label: "Leave blank" },
              ]}
            />
          </div>
          <p className="small muted">Dates are always shown as DD/MM/YYYY and amounts in AED.</p>
        </div>
      )}

      {prefs && (
        <details className="card">
          <summary>
            <strong>Advanced: reading engine</strong>
          </summary>
          <div className="stack" style={{ marginTop: 10 }}>
            <p className="small muted" style={{ margin: 0 }}>
              Which program reads photos and scans on this computer. Only one runs for each document. Digital PDFs are read directly either way.
            </p>
            <Choice
              name="eng"
              label="Reading engine"
              value={prefs.ocr_engine || "auto"}
              onChange={(v) => savePrefs({ ...prefs, ocr_engine: v })}
              options={[
                { value: "auto", label: `Automatic (this computer's default: ${status?.ocr?.default === "paddle" ? "PaddleOCR" : "Tesseract"})` },
                { value: "tesseract", label: `Tesseract${status?.ocr?.tesseract === false ? " (not installed)" : ""}` },
                { value: "paddle", label: `PaddleOCR${status?.ocr && !status.ocr.paddle ? " (not available here)" : ""}` },
              ]}
            />
            {status?.ocr && !status.ocr.paddle && prefs.ocr_engine === "paddle" && (
              <div className="notice warn small">{status.ocr.paddle_note} Documents will be read with Tesseract until it's set up.</div>
            )}
          </div>
        </details>
      )}

      <div className="card stack">
        <h2>Your data</h2>
        <p className="small">
          Download a backup of everything (people, properties, drafts, saved clauses, settings) as a file. It contains personal
          details and <strong>isn't encrypted</strong>: anyone who gets the file can read it, so store it somewhere private (for
          an encrypted backup of the whole app, see the setup guide). Restoring adds the items back; restored drafts need
          reviewing again.
        </p>
        <div className="row">
          <button onClick={exportData}>Download backup</button>
          <button onClick={() => fileRef.current?.click()}>Restore from backup…</button>
          <input
            ref={fileRef}
            type="file"
            accept="application/json,.json"
            hidden
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) importData(f);
              e.target.value = "";
            }}
          />
        </div>
        <hr />
        <h3>Delete data</h3>
        <label className="field">
          <span className="lbl">Your password (needed to delete)</span>
          <input type="password" autoComplete="current-password" value={delPw} onChange={(e) => setDelPw(e.target.value)} />
        </label>
        <div className="row">
          <button className="danger" disabled={!delPw} onClick={() => deleteAll(false)}>
            Delete all saved data
          </button>
          <button className="danger solid" disabled={!delPw} onClick={() => deleteAll(true)}>
            Delete account
          </button>
        </div>
      </div>

      <div className="card stack small">
        <h2>Privacy and limits</h2>
        <ul style={{ paddingLeft: 18, lineHeight: 1.6, margin: 0 }}>
          <li>
            Uploaded photos and PDFs are read by text recognition <strong>on this app's own server</strong>
            {status.ocr_available ? "" : " (not installed on this server right now)"}. They are not sent to any outside text-reading or AI
            service, and the files are deleted as soon as reading finishes. Only the details you accept are saved.
          </li>
          <li>Generated PDFs are created when you download them and aren't stored on the server.</li>
          <li>
            Every output is an unsigned draft for the parties to check and sign. Generating it does not register anything with
            Ejari or the Dubai Land Department.
          </li>
          <li>
            The addendum wording comes from earlier samples and is not legal advice. Have a qualified Dubai professional review it,
            and check the current official tenancy template, before real use.
          </li>
          <li>Only tenancy contracts are supported in this version. Sale contracts are not available.</li>
        </ul>
      </div>
    </div>
  );
}
