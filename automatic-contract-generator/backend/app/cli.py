"""Administrator commands, run on the server.

    python -m app.cli serve               # start the app (reads .env; HOST/PORT, default 127.0.0.1:8000)
    python -m app.cli check-config        # production configuration checks
    python -m app.cli reset-password EMAIL  # set a new password (prompts, not echoed)
    python -m app.cli disable-mfa EMAIL     # if the authenticator phone is lost
    python -m app.cli new-recovery-code EMAIL  # print a fresh recovery code (old one stops working)
    python -m app.cli seed-test-copy        # test copy only: test admin account + synthetic sample data
    python -m app.cli verify-template       # SHA-256/page checks of the blank form
    python -m app.cli setup-ocr [--skip-paddle]  # install PaddleOCR (optional) + models, Tesseract Arabic pack
    python -m app.cli check-ocr [--test]    # what's installed, model checksums, optional self-test
    python -m app.cli backup | verify-backup FILE | restore FILE --into NEW_FOLDER
    python -m app.cli copy-to-postgres --target URL   # see app/backup.py for details
"""
from __future__ import annotations

import getpass
import os
import sys

from sqlalchemy import delete, select

from . import auth, config
from .db import AuthSession, User, get_db, migrate


def _user(db, email):
    u = db.scalar(select(User).where(User.email == email.strip().lower()))
    if u is None:
        sys.exit("No account with that email.")
    return u


def main(argv: list[str]) -> None:
    if not argv:
        sys.exit(__doc__)
    cmd = argv[0]
    if cmd != "seed-test-copy":
        from . import envfile

        envfile.load()  # native runs (Windows/Mac) read .env; Docker already set the same values
    if cmd == "serve":
        import uvicorn

        s = config.settings
        if s.is_production and (probs := s.production_problems()):
            sys.exit("Not starting: fix these in .env first:\n" + "\n".join(f"- {p}" for p in probs))
        uvicorn.run("app.main:app", host=s.host, port=int(os.environ.get("PORT", "8000")),
                    proxy_headers=s.trust_proxy, forwarded_allow_ips="127.0.0.1" if s.trust_proxy else None,
                    workers=1, log_level="info", access_log=False)
        return
    if cmd == "check-config":
        probs = config.settings.production_problems()
        print("OK" if not probs else "\n".join(f"- {p}" for p in probs))
        if config.settings.deployment == "single-computer":
            from . import backup

            print(backup.last_backup_note())
        sys.exit(1 if probs else 0)
    if cmd in ("backup", "verify-backup", "restore", "copy-to-postgres"):
        from . import backup

        sys.exit(backup.cli(argv))
    if cmd in ("setup-ocr", "check-ocr"):
        from .ocr import setup as ocr_setup

        try:
            if cmd == "setup-ocr":
                rt = argv[argv.index("--runtime") + 1] if "--runtime" in argv else "onnxruntime"
                sys.exit(ocr_setup.setup(skip_paddle="--skip-paddle" in argv, runtime=rt))
            sys.exit(ocr_setup.check(run_test="--test" in argv))
        except ocr_setup.SetupError as exc:
            sys.exit(f"\nSetup stopped: {exc}\nTesseract and typing the details in still work.")
    if cmd == "verify-template":
        from .pdf.template_map import CURRENT, template_bytes

        template_bytes()
        print(f"OK: {CURRENT.version} sha256={CURRENT.sha256}")
        return
    migrate()
    db = next(get_db())
    if cmd == "reset-password" and len(argv) == 2:
        u = _user(db, argv[1])
        pw = getpass.getpass("New password: ")
        if pw != getpass.getpass("Repeat: "):
            sys.exit("Passwords differ.")
        prob = auth.password_problem(pw)
        if prob:
            sys.exit(prob)
        u.password_hash = auth.hash_password(pw)
        u.failed_logins, u.locked_until = 0, None
        db.execute(delete(AuthSession).where(AuthSession.user_id == u.id))
        db.commit()
        print("Password changed; all devices signed out.")
    elif cmd == "disable-mfa" and len(argv) == 2:
        u = _user(db, argv[1])
        u.mfa_enabled, u.mfa_secret = False, None
        db.commit()
        print("Two-step sign-in turned off.")
    elif cmd == "seed-test-copy" and len(argv) == 1:
        from . import devseed

        try:
            result = devseed.seed()
        except devseed.SeedRefused as e:
            sys.exit(str(e))
        if result == "already":
            print("The test copy already has its test admin account and sample data.")
        else:
            print(f"Test copy ready. Sign in with {devseed.TEST_EMAIL} / password: {devseed.TEST_PASSWORD}")
        return
    elif cmd == "new-recovery-code" and len(argv) == 2:
        u = _user(db, argv[1])
        code, u.recovery_hash = auth.new_recovery_code()
        db.commit()
        print(f"New recovery code: {code}\nKeep it somewhere safe. The old code no longer works.")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
