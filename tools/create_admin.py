"""Create (or reset) the admin account from the command line.

usage:  .venv/bin/python tools/create_admin.py <email> "<Full name>"
        You are asked for the password twice (nothing is echoed or stored in shell history).
        Set DSP_DATA_DIR / DSP_DB_PATH the same way the server uses them.
"""
import getpass
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import db  # noqa: E402
from app.security import hash_password, password_problems  # noqa: E402


def main():
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    email, name = sys.argv[1].strip().lower(), sys.argv[2].strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        sys.exit("That email address does not look right")
    pw = os.environ.get("DSP_NEW_ADMIN_PASSWORD") or getpass.getpass("New admin password: ")
    if not os.environ.get("DSP_NEW_ADMIN_PASSWORD") and getpass.getpass("Repeat password: ") != pw:
        sys.exit("Passwords do not match")
    errs = password_problems(pw)
    if errs:
        sys.exit("; ".join(errs))
    u = db.q1("SELECT id, role FROM users WHERE lower(email)=?", (email,))
    if u:
        if u["role"] != "admin":
            sys.exit("An artist account already uses this email")
        db.ex("UPDATE users SET password_hash=?, name=?, status='active' WHERE id=?", (hash_password(pw), name, u["id"]))
        db.ex("DELETE FROM sessions WHERE user_id=?", (u["id"],))
        print(f"Admin {email}: password reset, other sessions signed out")
    else:
        db.ex("INSERT INTO users(email, name, password_hash, role, admin_cut_pct) VALUES (?,?,?, 'admin', 100)",
              (email, name, hash_password(pw)))
        print(f"Admin {email} created")


if __name__ == "__main__":
    main()
