import { FormEvent, useState } from "react";
import { api, setCsrf } from "../api";
import type { Status } from "../App";
import { errorText } from "../components/ui";

type Mode = "login" | "register" | "mfa" | "forgot" | "forgot-email" | "reset" | "show-code";

export default function AuthScreen({
  status,
  resetToken,
  onDone,
}: {
  status: Status;
  resetToken: string | null;
  onDone: () => void;
}) {
  const initial: Mode = resetToken ? "reset" : status.mfa_pending ? "mfa" : status.has_account ? "login" : "register";
  const [mode, setMode] = useState<Mode>(initial);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [password2, setPassword2] = useState("");
  const [code, setCode] = useState("");
  const [recovery, setRecovery] = useState("");
  const [shownCode, setShownCode] = useState<{ code: string; signedIn: boolean; intro: string } | null>(null);
  const [savedIt, setSavedIt] = useState(false);
  const [copied, setCopied] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  function switchTo(m: Mode) {
    setErr(null);
    setMsg(null);
    setMode(m);
  }

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    setMsg(null);
    if (mode === "show-code") {
      if (shownCode?.signedIn) onDone();
      else switchTo(status.mfa_pending ? "mfa" : "login");
      return;
    }
    setBusy(true);
    try {
      if (mode === "register") {
        if (password !== password2) throw new Error("The two passwords don't match.");
        const r = await api.post("/api/auth/register", { email, password });
        setCsrf(r.csrf_token);
        if (r.recovery_code) {
          setShownCode({
            code: r.recovery_code,
            signedIn: true,
            intro: "Your account is ready. This is your recovery code: if you ever forget the password, it lets you choose a new one.",
          });
          setMode("show-code");
        } else onDone();
      } else if (mode === "login") {
        const r = await api.post("/api/auth/login", { email, password });
        setCsrf(r.csrf_token);
        if (r.mfa_required) setMode("mfa");
        else onDone();
      } else if (mode === "mfa") {
        const r = await api.post("/api/auth/login/mfa", { code });
        setCsrf(r.csrf_token);
        onDone();
      } else if (mode === "forgot") {
        if (password !== password2) throw new Error("The two passwords don't match.");
        const r = await api.post("/api/auth/reset/recovery", { email, recovery_code: recovery, new_password: password });
        if (r.csrf_token) setCsrf(r.csrf_token);
        setShownCode({
          code: r.recovery_code,
          signedIn: !!r.signed_in,
          intro: "Password changed. Your old recovery code has now been used up, so here is a new one. Keep it in place of the old one.",
        });
        setPassword("");
        setPassword2("");
        setRecovery("");
        setMode("show-code");
      } else if (mode === "forgot-email") {
        const r = await api.post("/api/auth/reset/request", { email });
        setMsg(r.message);
      } else if (mode === "reset") {
        if (password !== password2) throw new Error("The two passwords don't match.");
        await api.post("/api/auth/reset/confirm", { token: resetToken, new_password: password });
        window.location.hash = "#/new";
        setMode("login");
        setMsg("Password changed. Sign in with the new password.");
        onDone();
      }
    } catch (e) {
      setErr(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function copyCode() {
    if (!shownCode) return;
    try {
      await navigator.clipboard.writeText(shownCode.code);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  const title = {
    login: "Sign in",
    register: "Create your private account",
    mfa: "Two-step sign-in",
    forgot: "Forgot your password?",
    "forgot-email": "Reset by email",
    reset: "Choose a new password",
    "show-code": "Save your recovery code",
  }[mode];

  const button = {
    login: "Sign in",
    register: "Create account",
    mfa: "Verify",
    forgot: "Set new password",
    "forgot-email": "Send reset link",
    reset: "Save new password",
    "show-code": shownCode?.signedIn ? "Continue" : "Go to sign in",
  }[mode];

  const needsEmail = mode === "login" || mode === "register" || mode === "forgot" || mode === "forgot-email";
  const needsPassword = mode === "login" || mode === "register" || mode === "reset" || mode === "forgot";
  const needsRepeat = mode === "register" || mode === "reset" || mode === "forgot";

  return (
    <div className="auth-wrap">
      <form className="auth-card stack" onSubmit={submit}>
        <div className="brand">
          <span className="dot" style={{ background: "#b8872b", color: "#1f2a4d", width: 30, height: 30, borderRadius: 8, display: "grid", placeItems: "center" }}>G</span>
          <span>Golden Era · Tenancy contracts</span>
        </div>
        {status.test_copy && (
          <div className="testbar" style={{ borderRadius: 8 }}>
            TEST COPY · test admin: admin@example.test, password: test
          </div>
        )}
        <h1>{title}</h1>
        {mode === "register" && (
          <p className="muted small">
            This is a one-time setup. The app has a single private account, used on both the laptop and the iPhone.
            Nothing is pre-filled: you add your own people and properties after signing in.
          </p>
        )}
        {mode === "forgot" && (
          <p className="muted small">
            Enter your email, the recovery code you saved when the account was made, and a new password.
          </p>
        )}
        {mode === "show-code" && shownCode && (
          <>
            <p className="small">{shownCode.intro}</p>
            <div className="recovery-code" aria-label="Recovery code">{shownCode.code}</div>
            <div className="row">
              <button type="button" className="small" onClick={copyCode}>{copied ? "Copied" : "Copy code"}</button>
            </div>
            <div className="notice info small">
              Write it down or keep it in Notes or your password manager. It is shown only now. It works once; after
              using it you get a new one. If it is lost, you can make a new code in Settings while signed in.
            </div>
            <label className="row small" style={{ gap: 8 }}>
              <input type="checkbox" checked={savedIt} onChange={(e) => setSavedIt(e.target.checked)} />
              I've saved the recovery code
            </label>
          </>
        )}
        {needsEmail && (
          <label className="field">
            <span className="lbl">Email</span>
            <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
        )}
        {mode === "forgot" && (
          <label className="field">
            <span className="lbl">Recovery code</span>
            <input
              type="text"
              autoComplete="off"
              autoCapitalize="characters"
              spellCheck={false}
              placeholder="ABCD-EFGH-JKLM-NPQR"
              required
              value={recovery}
              onChange={(e) => setRecovery(e.target.value)}
            />
          </label>
        )}
        {needsPassword && (
          <label className="field">
            <span className="lbl">{mode === "login" ? "Password" : "New password"}</span>
            <input
              type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {mode !== "login" && <div className="help">Any password you like, short or long.</div>}
          </label>
        )}
        {needsRepeat && (
          <label className="field">
            <span className="lbl">Repeat password</span>
            <input type="password" autoComplete="new-password" required value={password2} onChange={(e) => setPassword2(e.target.value)} />
          </label>
        )}
        {mode === "mfa" && (
          <label className="field">
            <span className="lbl">6-digit code from your authenticator app</span>
            <input
              type="text"
              inputMode="numeric"
              autoComplete="one-time-code"
              pattern="[0-9 ]*"
              maxLength={7}
              required
              value={code}
              onChange={(e) => setCode(e.target.value)}
            />
          </label>
        )}
        {err && <div className="notice bad">{err}</div>}
        {msg && <div className="notice ok">{msg}</div>}
        <button className="primary" type="submit" disabled={busy || (mode === "show-code" && !savedIt)} style={{ width: "100%" }}>
          {busy ? "Please wait…" : button}
        </button>
        <div className="row between small">
          {mode === "login" && (
            <button type="button" className="ghost small" onClick={() => switchTo("forgot")}>
              Forgot password?
            </button>
          )}
          {mode === "forgot" && (
            <button type="button" className="ghost small" onClick={() => switchTo("forgot-email")}>
              No recovery code? Reset by email
            </button>
          )}
          {(mode === "forgot" || mode === "forgot-email") && (
            <button type="button" className="ghost small" onClick={() => switchTo("login")}>
              Back to sign in
            </button>
          )}
          {mode === "login" && status.registration_open && (
            <button type="button" className="ghost small" onClick={() => switchTo("register")}>
              Create account
            </button>
          )}
          {mode === "register" && status.has_account && (
            <button type="button" className="ghost small" onClick={() => switchTo("login")}>
              I already have an account
            </button>
          )}
        </div>
        {mode === "forgot-email" && !status.email_reset && (
          <p className="small muted" style={{ margin: 0 }}>
            Email sending isn't set up on this server yet. If no link arrives, whoever runs the server can reset the
            password or print a new recovery code with the commands in the README.
          </p>
        )}
      </form>
    </div>
  );
}
