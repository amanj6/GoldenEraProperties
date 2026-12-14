"""Authentication: password hashing, server-side sessions, CSRF, MFA, resets.

* Passwords are hashed with Argon2id.
* A session is a random 256-bit token in an HttpOnly cookie; only its SHA-256
  hash is stored, so a database leak does not reveal live sessions.
* Every state-changing request must carry the session's CSRF token in the
  `X-CSRF-Token` header (synchronizer token, checked server-side).
* Optional TOTP MFA (any authenticator app).
* Repeated failed sign-ins lock the account for a while.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
import smtplib
import time
from collections import defaultdict, deque
from datetime import timedelta
from email.message import EmailMessage

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import config
from .db import AuthSession, PasswordReset, User, get_db, utcnow

SESSION_COOKIE = "gep_session"
CSRF_COOKIE = "gep_csrf"
_ph = PasswordHasher()
_DUMMY_HASH = _ph.hash("not-a-real-password-just-timing")

MAX_FAILED = 8
LOCK_MINUTES = 15


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, hashed: str) -> bool:
    try:
        return _ph.verify(hashed, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def password_problem(pw: str) -> str | None:
    """Any password the owner chooses is accepted, simple or complex. Guessing is slowed by the
    sign-in rate limits and the 15-minute lock after repeated wrong attempts."""
    if not pw:
        return "Enter a password."
    if len(pw) > 200:
        return "That password is too long."
    return None


# --- recovery code (password reset without email) ------------------------------------

_RC_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I to misread


def normalise_recovery(code: str) -> str:
    return "".join(c for c in code.upper() if c.isalnum())


def new_recovery_code() -> tuple[str, str]:
    """A 16-character code shown once (about 80 bits), and the hash that is stored."""
    raw = "".join(secrets.choice(_RC_ALPHABET) for _ in range(16))
    shown = "-".join(raw[i:i + 4] for i in range(0, 16, 4))
    return shown, _ph.hash(raw)


# --- simple in-memory rate limiting (per process) -------------------------------
_hits: dict[str, deque] = defaultdict(deque)


def rate_limit(key: str, limit: int, window_s: int) -> None:
    now = time.monotonic()
    q = _hits[key]
    while q and now - q[0] > window_s:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many attempts. Please wait a few minutes and try again.")
    q.append(now)


def reset_rate_limits() -> None:
    _hits.clear()


def client_ip(request: Request) -> str:
    if config.settings.trust_proxy:
        fwd = request.headers.get("x-forwarded-for", "")
        if fwd:
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


# --- sessions -------------------------------------------------------------------

def _set_cookies(response: Response, token: str, csrf: str, max_age: int) -> None:
    secure = config.settings.secure_cookies
    response.set_cookie(SESSION_COOKIE, token, max_age=max_age, httponly=True, secure=secure,
                        samesite="lax", path="/")
    # The CSRF value is also returned in JSON; the cookie is a convenience for reloads.
    response.set_cookie(CSRF_COOKIE, csrf, max_age=max_age, httponly=False, secure=secure,
                        samesite="strict", path="/")


def clear_cookies(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def create_session(db: Session, user: User, request: Request, response: Response,
                   kind: str = "session") -> AuthSession:
    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    if kind == "session":
        lifetime = timedelta(days=config.settings.session_days)
    else:
        lifetime = timedelta(minutes=5)
    s = AuthSession(
        user_id=user.id,
        token_hash=hash_token(token),
        csrf_token=csrf,
        kind=kind,
        user_agent=(request.headers.get("user-agent") or "")[:200],
        expires_at=utcnow() + lifetime,
    )
    db.add(s)
    db.commit()
    _set_cookies(response, token, csrf, int(lifetime.total_seconds()))
    return s


def _load_session(request: Request, db: Session) -> AuthSession | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or len(token) > 200:
        return None
    s = db.scalar(select(AuthSession).where(AuthSession.token_hash == hash_token(token)))
    if s is None:
        return None
    if _aware(s.expires_at) < utcnow():
        db.delete(s)
        db.commit()
        return None
    return s


def _aware(dt):
    from datetime import timezone

    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def check_csrf(request: Request, s: AuthSession) -> None:
    if request.method in {"GET", "HEAD", "OPTIONS"}:
        return
    sent = request.headers.get("x-csrf-token", "")
    if not sent or not hmac.compare_digest(sent, s.csrf_token):
        raise HTTPException(403, "Security check failed. Reload the page and try again.")


def current_session(request: Request, db: Session = Depends(get_db)) -> AuthSession:
    s = _load_session(request, db)
    if s is None or s.kind != "session":
        raise HTTPException(401, "Please sign in.")
    check_csrf(request, s)
    now = utcnow()
    if (now - _aware(s.last_seen_at)).total_seconds() > 300:
        s.last_seen_at = now
        db.commit()
    return s


def current_user(s: AuthSession = Depends(current_session), db: Session = Depends(get_db)) -> User:
    user = db.get(User, s.user_id)
    if user is None:
        raise HTTPException(401, "Please sign in.")
    return user


def pending_mfa_session(request: Request, db: Session) -> AuthSession:
    s = _load_session(request, db)
    if s is None or s.kind != "mfa_pending":
        raise HTTPException(401, "Your sign-in expired. Enter your email and password again.")
    check_csrf(request, s)
    return s


def destroy_session(request: Request, db: Session) -> None:
    s = _load_session(request, db)
    if s is not None:
        db.delete(s)
        db.commit()


# --- login bookkeeping ------------------------------------------------------------

def authenticate(db: Session, email: str, password: str) -> User | None:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        verify_password(password, _DUMMY_HASH)  # keep timing similar
        return None
    if user.locked_until and _aware(user.locked_until) > utcnow():
        raise HTTPException(423, "Too many failed sign-ins. The account is locked for a few minutes.")
    if not verify_password(password, user.password_hash):
        user.failed_logins += 1
        if user.failed_logins >= MAX_FAILED:
            user.locked_until = utcnow() + timedelta(minutes=LOCK_MINUTES)
            user.failed_logins = 0
        db.commit()
        return None
    user.failed_logins = 0
    user.locked_until = None
    if _ph.check_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    db.commit()
    return user


def verify_totp(secret: str, code: str) -> bool:
    code = "".join(ch for ch in code if ch.isdigit())
    if len(code) != 6:
        return False
    return pyotp.TOTP(secret).verify(code, valid_window=1)


# --- password reset ----------------------------------------------------------------

def create_reset(db: Session, user: User) -> str:
    token = secrets.token_urlsafe(32)
    db.add(PasswordReset(user_id=user.id, token_hash=hash_token(token),
                         expires_at=utcnow() + timedelta(minutes=30)))
    db.commit()
    return token


def deliver_reset(email: str, link: str) -> str:
    """Send the reset link. Returns how it was delivered (never logs the link)."""
    s = config.settings
    if s.smtp_host and s.smtp_from:
        msg = EmailMessage()
        msg["Subject"] = "Reset your Golden Era contracts password"
        msg["From"] = s.smtp_from
        msg["To"] = email
        msg.set_content(
            "Someone asked to reset the password for your Golden Era tenancy contracts account.\n\n"
            f"Open this link within 30 minutes to choose a new password:\n{link}\n\n"
            "If this wasn't you, ignore this email."
        )
        with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20) as smtp:
            smtp.starttls()
            if s.smtp_user:
                smtp.login(s.smtp_user, s.smtp_password)
            smtp.send_message(msg)
        return "email"
    if not s.is_production:
        # Development only: write the message to a private local folder, not the log.
        path = s.dev_mail_dir / f"reset-{int(time.time())}.txt"
        path.write_text(f"To: {email}\n\n{link}\n")
        try:
            path.chmod(0o600)
        except OSError:
            pass
        return "dev-file"
    return "not-configured"
