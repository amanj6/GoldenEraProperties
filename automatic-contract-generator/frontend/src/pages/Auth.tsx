import { FormEvent, useState } from "react";
import { api, setCsrf } from "../api";
import type { Status } from "../App";
import { errorText } from "../components/ui";

type Mode = "login" | "register" | "mfa" | "forgot" | "reset";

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
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setErr(null);
    setMsg(null);
    setBusy(true);
    try {
      if (mode === "register") {
        if (password !== password2) throw new Error("The two passwords don't match.");
        const r = await api.post("/api/auth/register", { email, password });
        setCsrf(r.csrf_token);
        onDone();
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

  const title = {
    login: "Sign in",
    register: "Create your private account",
    mfa: "Two-step sign-in",
    forgot: "Reset your password",
    reset: "Choose a new password",
  }[mode];

  return (
    <div className="auth-wrap">
      <form className="auth-card stack" onSubmit={submit}>
        <div className="brand">
          <span className="dot" style={{ background: "#b8872b", color: "#1f2a4d", width: 30, height: 30, borderRadius: 8, display: "grid", placeItems: "center" }}>G</span>
          <span>Golden Era · Tenancy contracts</span>
        </div>
        <h1>{title}</h1>
        {mode === "register" && (
          <p className="muted small">
            This is a one-time setup. The app has a single private account, used on both the laptop and the iPhone.
            Nothing is pre-filled: you add your own people and properties after signing in.
          </p>
        )}
        {(mode === "login" || mode === "register" || mode === "forgot") && (
          <label className="field">
            <span className="lbl">Email</span>
            <input type="email" autoComplete="username" required value={email} onChange={(e) => setEmail(e.target.value)} />
          </label>
        )}
        {(mode === "login" || mode === "register" || mode === "reset") && (
          <label className="field">
            <span className="lbl">{mode === "login" ? "Password" : "New password"}</span>
            <input
              type="password"
              autoComplete={mode === "login" ? "current-password" : "new-password"}
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
            {mode !== "login" && <div className="help">At least 10 characters, with upper- and lower-case letters and a number.</div>}
          </label>
        )}
        {(mode === "register" || mode === "reset") && (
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
        <button className="primary" type="submit" disabled={busy} style={{ width: "100%" }}>
          {busy ? "Please wait…" : { login: "Sign in", register: "Create account", mfa: "Verify", forgot: "Send reset link", reset: "Save new password" }[mode]}
        </button>
        <div className="row between small">
          {mode === "login" && (
            <button type="button" className="ghost small" onClick={() => setMode("forgot")}>
              Forgot password?
            </button>
          )}
          {mode === "forgot" && (
            <button type="button" className="ghost small" onClick={() => setMode("login")}>
              Back to sign in
            </button>
          )}
          {mode === "login" && status.registration_open && (
            <button type="button" className="ghost small" onClick={() => setMode("register")}>
              Create account
            </button>
          )}
          {mode === "register" && status.has_account && (
            <button type="button" className="ghost small" onClick={() => setMode("login")}>
              I already have an account
            </button>
          )}
        </div>
      </form>
    </div>
  );
}
