from __future__ import annotations

import io

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .. import auth, config
from ..db import AuthSession, PasswordReset, User, get_db, utcnow
from ..ocr import engines
from ..ocr.extract import ocr_available

router = APIRouter(prefix="/api/auth", tags=["auth"])


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class MfaCode(BaseModel):
    code: str = Field(max_length=12)


class ChangePassword(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class ResetRequest(BaseModel):
    email: str = Field(max_length=254)


class RecoveryReset(BaseModel):
    email: str = Field(max_length=254)
    recovery_code: str = Field(max_length=64)
    new_password: str = Field(max_length=200)


class PasswordOnly(BaseModel):
    password: str = Field(max_length=200)


class ResetConfirm(BaseModel):
    token: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


def _me(user: User, s: AuthSession) -> dict:
    return {"email": user.email, "mfa_enabled": user.mfa_enabled, "csrf_token": s.csrf_token,
            "has_recovery_code": bool(user.recovery_hash)}


@router.get("/status")
def status(request: Request, db: Session = Depends(get_db)):
    has_account = (db.scalar(select(func.count()).select_from(User)) or 0) > 0
    s = auth._load_session(request, db)
    signed_in = bool(s and s.kind == "session")
    return {
        "has_account": has_account,
        "registration_open": (not has_account) or config.settings.allow_registration,
        "signed_in": signed_in,
        "mfa_pending": bool(s and s.kind == "mfa_pending"),
        "csrf_token": s.csrf_token if s else None,
        "ocr_available": engines.choose("auto")[0] is not None,
        "ocr": engines.summary(),
        "secure_origin": config.settings.secure_cookies,
        "production": config.settings.is_production,
        "test_copy": config.settings.test_copy and not config.settings.is_production,
        "email_reset": bool(config.settings.smtp_host and config.settings.smtp_from),
    }


@router.post("/register")
def register(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    auth.rate_limit(f"register:{auth.client_ip(request)}", 10, 3600)
    has_account = (db.scalar(select(func.count()).select_from(User)) or 0) > 0
    if has_account and not config.settings.allow_registration:
        raise HTTPException(403, "This app has one private account and it already exists. Sign in instead.")
    email = body.email.strip().lower()
    if "@" not in email or len(email) < 5:
        raise HTTPException(422, "Enter a valid email address.")
    problem = auth.password_problem(body.password)
    if problem:
        raise HTTPException(422, problem)
    if db.scalar(select(User).where(User.email == email)):
        raise HTTPException(409, "An account with this email already exists.")
    code, code_hash = auth.new_recovery_code()
    user = User(email=email, password_hash=auth.hash_password(body.password), recovery_hash=code_hash)
    db.add(user)
    db.commit()
    s = auth.create_session(db, user, request, response)
    # Shown once, so the owner can reset the password later without email.
    return {**_me(user, s), "recovery_code": code}


@router.post("/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)):
    ip = auth.client_ip(request)
    auth.rate_limit(f"login-ip:{ip}", 20, 600)
    auth.rate_limit(f"login-email:{body.email.strip().lower()}", 10, 600)
    user = auth.authenticate(db, body.email, body.password)
    if user is None:
        raise HTTPException(401, "Email or password is wrong.")
    auth.destroy_session(request, db)
    if user.mfa_enabled:
        s = auth.create_session(db, user, request, response, kind="mfa_pending")
        return {"mfa_required": True, "csrf_token": s.csrf_token}
    s = auth.create_session(db, user, request, response)
    return {"mfa_required": False, **_me(user, s)}


@router.post("/login/mfa")
def login_mfa(body: MfaCode, request: Request, response: Response, db: Session = Depends(get_db)):
    auth.rate_limit(f"mfa:{auth.client_ip(request)}", 10, 600)
    pending = auth.pending_mfa_session(request, db)
    user = db.get(User, pending.user_id)
    if user is None or not user.mfa_secret or not auth.verify_totp(user.mfa_secret, body.code):
        raise HTTPException(401, "That code didn't work. Check the time on your phone and try the newest code.")
    db.delete(pending)
    db.commit()
    s = auth.create_session(db, user, request, response)
    return _me(user, s)


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db),
           _s: AuthSession = Depends(auth.current_session)):
    auth.destroy_session(request, db)
    auth.clear_cookies(response)
    return {"ok": True}


@router.get("/me")
def me(s: AuthSession = Depends(auth.current_session), user: User = Depends(auth.current_user)):
    return _me(user, s)


@router.post("/password")
def change_password(body: ChangePassword, request: Request, db: Session = Depends(get_db),
                    s: AuthSession = Depends(auth.current_session), user: User = Depends(auth.current_user)):
    auth.rate_limit(f"pw:{user.id}", 10, 600)
    if not auth.verify_password(body.current_password, user.password_hash):
        raise HTTPException(401, "Your current password is wrong.")
    problem = auth.password_problem(body.new_password)
    if problem:
        raise HTTPException(422, problem)
    user.password_hash = auth.hash_password(body.new_password)
    # Sign out every other device.
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.id != s.id))
    db.commit()
    return {"ok": True}


@router.get("/sessions")
def sessions(s: AuthSession = Depends(auth.current_session), user: User = Depends(auth.current_user),
             db: Session = Depends(get_db)):
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.kind == "session")
                      .order_by(AuthSession.last_seen_at.desc())).all()
    return [{"id": r.id, "current": r.id == s.id, "device": r.user_agent[:120],
             "last_seen_at": r.last_seen_at, "created_at": r.created_at} for r in rows]


@router.post("/sessions/revoke-others")
def revoke_others(s: AuthSession = Depends(auth.current_session), user: User = Depends(auth.current_user),
                  db: Session = Depends(get_db)):
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id, AuthSession.id != s.id))
    db.commit()
    return {"ok": True}


@router.post("/mfa/setup")
def mfa_setup(user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    if user.mfa_enabled:
        raise HTTPException(409, "Two-step sign-in is already on.")
    secret = pyotp.random_base32()
    user.mfa_secret = secret
    db.commit()
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="Golden Era Contracts")
    svg = ""
    try:
        import qrcode
        import qrcode.image.svg

        img = qrcode.make(uri, image_factory=qrcode.image.svg.SvgPathImage, box_size=8)
        buf = io.BytesIO()
        img.save(buf)
        svg = buf.getvalue().decode()
    except Exception:
        svg = ""
    return {"secret": secret, "otpauth_uri": uri, "qr_svg": svg}


@router.post("/mfa/enable")
def mfa_enable(body: MfaCode, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    if not user.mfa_secret or not auth.verify_totp(user.mfa_secret, body.code):
        raise HTTPException(422, "That code didn't match. Try the newest code from your authenticator app.")
    user.mfa_enabled = True
    db.commit()
    return {"ok": True}


@router.post("/mfa/disable")
def mfa_disable(body: Credentials, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    if not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Your password is wrong.")
    user.mfa_enabled = False
    user.mfa_secret = None
    db.commit()
    return {"ok": True}


@router.post("/reset/request")
def reset_request(body: ResetRequest, request: Request, db: Session = Depends(get_db)):
    auth.rate_limit(f"reset:{auth.client_ip(request)}", 5, 3600)
    user = db.scalar(select(User).where(User.email == body.email.strip().lower()))
    delivered = None
    if user is not None:
        token = auth.create_reset(db, user)
        link = f"{config.settings.public_url.rstrip('/')}/#/reset?token={token}"
        delivered = auth.deliver_reset(user.email, link)
    # Same answer whether or not the account exists.
    msg = "If that email has an account, a reset link has been sent. It works for 30 minutes."
    if delivered == "dev-file":
        msg += " (Development mode: the link was saved in data/dev-mail on the server.)"
    if delivered == "not-configured":
        msg = ("Email isn't set up on this server, so no link could be sent. Use your recovery code instead, "
               "or ask whoever runs the server to run the reset command in the README.")
    return {"message": msg}


@router.post("/reset/recovery")
def reset_with_recovery(body: RecoveryReset, request: Request, response: Response, db: Session = Depends(get_db)):
    """Forgot password, without email: the email plus the recovery code sets a new password.
    The code is single-use: a new one is issued and shown straight away."""
    email = body.email.strip().lower()
    auth.rate_limit(f"recovery-ip:{auth.client_ip(request)}", 10, 3600)
    auth.rate_limit(f"recovery-email:{email}", 10, 86400)
    user = db.scalar(select(User).where(User.email == email))
    code = auth.normalise_recovery(body.recovery_code)
    ok = bool(user and user.recovery_hash and auth.verify_password(code, user.recovery_hash))
    if not user or not user.recovery_hash:
        auth.verify_password(code, auth._DUMMY_HASH)  # keep timing similar
    if not ok:
        raise HTTPException(400, "That email and recovery code don't match. Check the code (letters and numbers, "
                                 "dashes optional) or use the emailed link instead.")
    problem = auth.password_problem(body.new_password)
    if problem:
        raise HTTPException(422, problem)
    new_code, new_hash = auth.new_recovery_code()
    user.password_hash = auth.hash_password(body.new_password)
    user.recovery_hash = new_hash
    user.failed_logins = 0
    user.locked_until = None
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    db.commit()
    if user.mfa_enabled:  # the code replaces the password, not the two-step check
        return {"signed_in": False, "recovery_code": new_code}
    s = auth.create_session(db, user, request, response)
    return {"signed_in": True, "recovery_code": new_code, **_me(user, s)}


@router.post("/recovery-code")
def regenerate_recovery(body: PasswordOnly, user: User = Depends(auth.current_user), db: Session = Depends(get_db)):
    """Make a new recovery code (the old one stops working). Needs the current password."""
    auth.rate_limit(f"recovery-new:{user.id}", 10, 3600)
    if not auth.verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Your password is wrong.")
    code, user.recovery_hash = auth.new_recovery_code()
    db.commit()
    return {"recovery_code": code}


@router.post("/reset/confirm")
def reset_confirm(body: ResetConfirm, request: Request, db: Session = Depends(get_db)):
    auth.rate_limit(f"reset-confirm:{auth.client_ip(request)}", 10, 3600)
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == auth.hash_token(body.token)))
    if row is None or row.used_at is not None or auth._aware(row.expires_at) < utcnow():
        raise HTTPException(400, "This reset link is invalid or has expired. Ask for a new one.")
    problem = auth.password_problem(body.new_password)
    if problem:
        raise HTTPException(422, problem)
    user = db.get(User, row.user_id)
    user.password_hash = auth.hash_password(body.new_password)
    user.failed_logins = 0
    user.locked_until = None
    row.used_at = utcnow()
    db.execute(delete(AuthSession).where(AuthSession.user_id == user.id))
    db.commit()
    return {"ok": True}
