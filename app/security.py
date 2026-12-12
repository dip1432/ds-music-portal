"""Authentication, sessions, CSRF, API keys and login throttling.

- Passwords: Argon2id (argon2-cffi). Old PBKDF2 hashes still verify and are upgraded on next login.
- Browser sessions: random token in an HttpOnly, SameSite=Strict cookie (Secure on HTTPS). Only a SHA-256
  hash of the token is stored. Cookie-authenticated writes need a matching CSRF token (double-submit).
- API: `Authorization: Bearer <token>` or `X-API-Key: dsk_...`. Keys are stored hashed and can be revoked.
- Login: 5 failed attempts per email (20 per IP) within 15 minutes -> locked for 15 minutes.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Depends, Header, HTTPException, Request

from . import config, db

_ph = PasswordHasher(time_cost=3, memory_cost=19456, parallelism=1)  # OWASP Argon2id baseline, low RAM
_DUMMY = _ph.hash("timing-equaliser-value")

SESSION_COOKIE = "dsp_session"
CSRF_COOKIE = "dsp_csrf"
CSRF_HEADER = "x-csrf-token"
MAX_FAILS = 5
WINDOW_MIN = 15


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(pw: str, stored: str) -> bool:
    if not stored:
        return False
    if stored.startswith("pbkdf2$"):  # legacy prototype hashes
        try:
            _, salt, hx = stored.split("$")
        except ValueError:
            return False
        dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 200_000)
        return hmac.compare_digest(dk.hex(), hx)
    try:
        return _ph.verify(stored, pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def burn_time(pw: str):
    """Equalise timing when the email does not exist (no account enumeration)."""
    try:
        _ph.verify(_DUMMY, pw)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        pass


def needs_rehash(stored: str) -> bool:
    return stored.startswith("pbkdf2$") or _ph.check_needs_rehash(stored)


def password_problems(pw: str):
    errs = []
    if len(pw) < 10:
        errs.append("Password must be at least 10 characters")
    if len(pw) > 128:
        errs.append("Password is too long")
    if not any(c.isalpha() for c in pw) or not any(c.isdigit() for c in pw):
        errs.append("Use letters and numbers")
    return errs


def _h(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ------------------------------------------------------------------ login throttling
def login_locked(email: str, ip: str) -> bool:
    since = (datetime.utcnow() - timedelta(minutes=WINDOW_MIN)).isoformat()
    row = db.q1("""SELECT SUM(lower(email)=lower(?)) by_email, SUM(ip=?) by_ip FROM login_attempts
                   WHERE ok=0 AND at >= ?""", (email, ip, since))
    return (row["by_email"] or 0) >= MAX_FAILS or (row["by_ip"] or 0) >= MAX_FAILS * 4


def record_login(email: str, ip: str, ok: bool):
    db.ex("INSERT INTO login_attempts(email, ip, ok, at) VALUES (?,?,?,?)",
          (email[:200], ip[:64], int(ok), datetime.utcnow().isoformat()))
    if ok:  # a successful login clears that account's failure streak
        db.ex("DELETE FROM login_attempts WHERE lower(email)=lower(?) AND ok=0", (email,))


# ------------------------------------------------------------------ sessions / keys
def new_session(user_id: int):
    token = "dss_" + secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    exp = (datetime.utcnow() + timedelta(hours=config.SESSION_HOURS)).isoformat()
    db.ex("INSERT INTO sessions(token_hash, user_id, expires_at, csrf) VALUES (?,?,?,?)",
          (_h(token), user_id, exp, csrf))
    return token, csrf


def end_session(token: str):
    db.ex("DELETE FROM sessions WHERE token_hash=?", (_h(token),))


def session_csrf(token: str) -> str:
    row = db.q1("SELECT csrf FROM sessions WHERE token_hash=?", (_h(token),))
    return row["csrf"] if row else ""


def set_session_cookies(response, request: Request, token: str, csrf: str):
    secure = config.FORCE_SECURE_COOKIES or request.url.scheme == "https" or \
        request.headers.get("x-forwarded-proto", "") == "https"
    age = config.SESSION_HOURS * 3600
    response.set_cookie(SESSION_COOKIE, token, max_age=age, httponly=True, samesite="strict", secure=secure, path="/")
    response.set_cookie(CSRF_COOKIE, csrf, max_age=age, httponly=False, samesite="strict", secure=secure, path="/")


def clear_session_cookies(response):
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


def new_api_key(user_id: int, name: str):
    key = "dsk_" + secrets.token_urlsafe(36)
    kid = db.ex("INSERT INTO api_keys(user_id, name, prefix, key_hash) VALUES (?,?,?,?)",
                (user_id, name, key[:10], _h(key)))
    return kid, key


def _user_from_token(token: str):
    if token.startswith("dsk_"):
        row = db.q1("SELECT u.* FROM api_keys k JOIN users u ON u.id=k.user_id WHERE k.key_hash=? AND k.revoked=0",
                    (_h(token),))
        if row:
            db.ex("UPDATE api_keys SET last_used_at=datetime('now') WHERE key_hash=?", (_h(token),))
            row["_via"] = "api_key"
        return row
    row = db.q1("""SELECT u.*, s.expires_at AS _exp, s.csrf AS _csrf FROM sessions s JOIN users u ON u.id=s.user_id
                   WHERE s.token_hash=?""", (_h(token),))
    if row and row["_exp"] < datetime.utcnow().isoformat():
        end_session(token)
        return None
    if row:
        row["_via"] = "session"
    return row


UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}


def request_host(request: Request) -> str:
    """Hostname the visitor used (no port). X-Forwarded-Host is honoured only
    behind a trusted local reverse proxy (DSP_TRUST_PROXY=1)."""
    raw = ""
    client = request.client.host if request.client else ""
    if config.TRUST_PROXY and client in ("127.0.0.1", "::1"):
        raw = request.headers.get("x-forwarded-host", "").split(",")[0]
    raw = raw or request.headers.get("host", "")
    return raw.strip().lower().split(":")[0].rstrip(".")


def role_allowed_on_host(role: str, host: str) -> bool:
    """With DSP_APP_HOST / DSP_ADMIN_HOST set, each account type only works on
    its own address. An address listed for both, or no separation configured,
    allows everyone (classic single-domain behaviour)."""
    if not config.HOST_SEPARATION:
        return True
    if host in config.ADMIN_HOSTS and host in config.APP_HOSTS:
        return True
    if host in config.ADMIN_HOSTS:
        return role == "admin"
    if host in config.APP_HOSTS:
        return role != "admin"
    # Some other address (e.g. the bare domain): a role whose address is
    # configured must use it; a role without one may sign in anywhere else.
    return not config.ADMIN_HOSTS if role == "admin" else not config.APP_HOSTS


def home_host(role: str):
    hosts = config.ADMIN_HOSTS if role == "admin" else config.APP_HOSTS
    return hosts[0] if hosts else None


WRONG_HOST_MSG = "This account signs in on a different address. Please use your own dashboard link."


def current_user(request: Request, authorization: str = Header(default=""), x_api_key: str = Header(default="")):
    from_cookie = False
    if x_api_key:
        token = x_api_key.strip()
    elif authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    else:
        token = request.cookies.get(SESSION_COOKIE, "")
        from_cookie = bool(token)
    if not token:
        raise HTTPException(401, "Not signed in")
    user = _user_from_token(token)
    if not user:
        raise HTTPException(401, "Invalid or expired session")
    if from_cookie and request.method in UNSAFE:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not user.get("_csrf") or not hmac.compare_digest(sent, user["_csrf"]):
            raise HTTPException(403, "Security check failed. Reload the page and try again.")
    if user["status"] != "active":
        raise HTTPException(403, "Account disabled")
    if request.url.path != "/api/auth/logout" and not role_allowed_on_host(user["role"], request_host(request)):
        raise HTTPException(403, WRONG_HOST_MSG)
    user.pop("password_hash", None)
    user.pop("_csrf", None)
    request.state.dsp_role = user["role"]  # lets the response filter strip admin-only fields for artist accounts
    user["_token"] = token
    user["_cookie"] = from_cookie
    return user


def admin_user(user=Depends(current_user)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin only")
    return user
