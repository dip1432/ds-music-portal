"""Mint a one-time password-setup link (default 24 h) for an existing account.
usage: .venv/bin/python tools/setup_link.py <email> <public-base-url> [hours]
Only the SHA-256 of the token is stored; the link is printed once."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db  # noqa: E402
from app.main import mint_setup_token  # noqa: E402

email, base = sys.argv[1], sys.argv[2].rstrip("/")
hours = float(sys.argv[3]) if len(sys.argv) > 3 else 24
u = db.q1("SELECT id FROM users WHERE lower(email)=lower(?)", (email,))
if not u:
    sys.exit(f"no account {email}")
tok, exp = mint_setup_token(u["id"], hours)
print(f"{base}/#/setup?token={tok}\t(expires {exp.isoformat()}Z UTC)")
