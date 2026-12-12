"""Music distribution backend (FastAPI), white-label.

Run:  DSP_DEMO=1 DSP_ADMIN_PASSWORD=<choose-a-strong-one> .venv/bin/uvicorn app.main:app --port 8090
Docs: /docs (Swagger) and /openapi.json
"""
import csv
import io
import json
import os
import re
import threading
import secrets
import shutil
import smtplib
from datetime import date, datetime, timedelta
from email.message import EmailMessage
from typing import Dict, List, Optional

from fastapi import Body, Depends, FastAPI, File, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import branding, config, db, distributor, emails, i18n, matcher, profiles, smartlinks, vault
from . import validation as V
from .security import (WRONG_HOST_MSG, admin_user, burn_time, clear_session_cookies, current_user, end_session,
                       hash_password, home_host, login_locked, needs_rehash, new_api_key, new_session,
                       password_problems, record_login, request_host, role_allowed_on_host, session_csrf,
                       set_session_cookies, verify_password)
from .security import _h as token_hash

TAGS = [
    {"name": "auth", "description": "Sign in. Browser: secure session cookie + CSRF header. Scripts: `X-API-Key: dsk_...` (or a bearer token from login with `want_token`)."},
    {"name": "users", "description": "Admin manages artist accounts and their revenue split."},
    {"name": "labels", "description": "Record labels. Every release goes out under a label; artists create and manage their own."},
    {"name": "payouts", "description": "Artist payout details (stored encrypted), withdrawal requests and the admin payout queue."},
    {"name": "artists", "description": "Artist profiles and store-profile linking (Spotify, Apple Music, YouTube, Audiomack)."},
    {"name": "releases", "description": "Create, validate, submit and track releases."},
    {"name": "analytics", "description": "Streams by store / country / day."},
    {"name": "accounting", "description": "Ledger: gross, admin cut, user share, payouts, balance."},
    {"name": "services", "description": "Claim release, OAC, mapping, reschedule, re-release, Greenlist -> tickets to the distribution partner."},
    {"name": "pitching", "description": "Playlist pitching to editors (Spotify, Apple Music, Amazon, Deezer, YouTube Music, JioSaavn...)."},
    {"name": "integrations", "description": "Distribution partner connection and API keys."},
]

app = FastAPI(title=f"{config.BRAND} API", version="0.9.0",
              description="White-label music distribution backend. "
                          "Everything in the dashboard is available through this API.",
              openapi_tags=TAGS, docs_url=None, redoc_url=None, openapi_url=None)

STATIC_DIR = config.BASE_DIR / "static"


@app.get("/healthz", include_in_schema=False)
def healthz():
    db.q1("SELECT 1 AS ok")
    return {"ok": True}

CSP_APP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
           "connect-src 'self'; font-src 'self' data:; object-src 'none'; base-uri 'none'; form-action 'self'; "
           "frame-ancestors 'none'")
# Swagger UI page loads its JS/CSS from jsdelivr and uses one inline script.
CSP_DOCS = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
            "object-src 'none'; base-uri 'none'; frame-ancestors 'none'")


def _host_gate(request: Request):
    """Separate admin/artist addresses (DSP_APP_HOST / DSP_ADMIN_HOST).

    Public pages (smart links, branding, static assets, health) work on every
    address. With both addresses configured, any other address only serves
    those public pages and sends dashboard visitors to the artist address.
    A signed-in visitor on the wrong address is redirected home; the API
    itself refuses wrong-address sessions in current_user/login.
    """
    path, host = request.url.path, request_host(request)
    if path.startswith(("/l/", "/static/", "/brand/", "/api/i18n/")) or \
            path in ("/healthz", "/api/health", "/api/branding", "/favicon.ico"):
        return None
    proto = request.headers.get("x-forwarded-proto", "") if config.TRUST_PROXY else ""
    scheme = "https" if proto == "https" or request.url.scheme == "https" or config.FORCE_SECURE_COOKIES else "http"
    if config.APP_HOSTS and config.ADMIN_HOSTS and \
            host not in config.APP_HOSTS and host not in config.ADMIN_HOSTS:
        if path == "/" and request.method == "GET":
            return RedirectResponse(f"{scheme}://{config.APP_HOSTS[0]}/", status_code=302)
        return JSONResponse({"detail": "Not found"}, status_code=404)
    if path == "/" and request.method == "GET":
        tok = request.cookies.get("dsp_session", "")
        if tok:
            row = db.q1("SELECT u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token_hash=?",
                        (token_hash(tok),))
            if row and not role_allowed_on_host(row["role"], host) and home_host(row["role"]):
                return RedirectResponse(f"{scheme}://{home_host(row['role'])}/", status_code=302)
    return None


@app.middleware("http")
async def security_headers(request: Request, call_next):
    cl = request.headers.get("content-length")
    limit = (config.MAX_AUDIO_MB + 1) * 1024 * 1024
    if cl and cl.isdigit() and int(cl) > limit:
        return JSONResponse({"detail": "File too large"}, status_code=413)
    if config.HOST_SEPARATION:
        gate = _host_gate(request)
        if gate is not None:
            return gate
    resp = await call_next(request)
    path = request.url.path
    if path.startswith("/api/") and getattr(request.state, "dsp_role", None) == "user" and \
            "application/json" in resp.headers.get("content-type", ""):
        resp = await _artist_filter(resp)
    h = resp.headers
    h["Content-Security-Policy"] = CSP_DOCS if path in ("/docs", "/redoc") else ("default-src 'none'; style-src 'unsafe-inline'; sandbox" if path.startswith("/brand/") else CSP_APP)
    h["X-Content-Type-Options"] = "nosniff"
    h["X-Frame-Options"] = "DENY"
    h["Referrer-Policy"] = "no-referrer"
    h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
    h["Cross-Origin-Opener-Policy"] = "same-origin"
    if request.url.scheme == "https" or config.FORCE_SECURE_COOKIES:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    if (path.startswith("/api/") and not path.startswith("/api/media/")) or path == "/":
        h["Cache-Control"] = "no-store"
    if "server" in h:
        del h["server"]
    return resp


# Fields an artist account must never receive, whatever endpoint they come from (defence in depth:
# endpoints already scope artist queries to their own rows; this filter removes admin-side bookkeeping).
ARTIST_HIDDEN_KEYS = frozenset({
    "owner_name", "owner_role", "user_name", "admin_note", "created_by", "by_user", "admin_cents", "gross_cents",
    "admin_cut_pct", "avg_cut_pct", "partner", "top_users", "owed_cents", "unpaid_users", "users", "email_to",
    "decided_by", "admin_id", "partner_release_id", "partner_artist_id", "partner_mode", "body", "delivery",
})


def _strip_hidden(o):
    if isinstance(o, dict):
        return {k: _strip_hidden(v) for k, v in o.items() if k not in ARTIST_HIDDEN_KEYS}
    if isinstance(o, list):
        return [_strip_hidden(v) for v in o]
    return o


async def _artist_filter(resp):
    body = b"".join([chunk async for chunk in resp.body_iterator])
    try:
        data = _strip_hidden(json.loads(body))
    except ValueError:
        return Response(body, status_code=resp.status_code, media_type=resp.media_type)
    out = JSONResponse(data, status_code=resp.status_code)
    for k, v in resp.raw_headers:  # keep every header, including several Set-Cookie lines
        if k.lower() not in (b"content-length", b"content-type"):
            out.raw_headers.append((k, v))
    return out


# ====================================================================== helpers
def cents(x):
    return int(round(float(x) * 100))


def split(gross_cents, pct):
    """Admin cut rounded half-up; user gets the remainder so parts always sum to gross."""
    admin = int((gross_cents * pct + 50) // 100) if gross_cents >= 0 else -int((-gross_cents * pct + 50) // 100)
    return admin, gross_cents - admin


def scope_owner(user, owner_id: Optional[int] = None):
    """Admin may look at anyone (or everyone = None); an artist account only ever sees itself."""
    if user["role"] == "admin":
        return owner_id
    return user["id"]


def get_release_for(user, rid):
    rel = db.decode(db.q1("SELECT * FROM releases WHERE id=?", (rid,)))
    if not rel or (user["role"] != "admin" and rel["owner_id"] != user["id"]):
        raise HTTPException(404, "Release not found")
    return rel


def tracks_of(rid):
    return [db.decode(t) for t in db.q("SELECT * FROM tracks WHERE release_id=? ORDER BY position", (rid,))]


def set_status(rid, status, note="", by=None):
    db.ex("UPDATE releases SET status=?, status_note=?, updated_at=datetime('now') WHERE id=?", (status, note, rid))
    db.ex("INSERT INTO status_history(release_id, status, note, by_user) VALUES (?,?,?,?)", (rid, status, note, by))


def public_user(u):
    return {k: u[k] for k in ("id", "email", "name", "artist_name", "role", "admin_cut_pct", "status",
                              "payout_method", "payout_details", "phone", "language", "country", "created_at") if k in u}


def self_view(u):
    """What an account may see about itself. Artists never see the admin's percentage."""
    if u["role"] == "admin":
        return public_user(u)
    return {k: u[k] for k in ("id", "email", "name", "artist_name", "role", "status", "phone", "language", "country", "created_at") if k in u}


# ====================================================================== models
class LoginIn(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    want_token: bool = Field(False, description="Scripts only: also return a bearer token in the body")


class PasswordIn(BaseModel):
    current_password: str = Field(max_length=200)
    new_password: str = Field(max_length=200)


class UserIn(BaseModel):
    email: str
    name: str
    password: str = Field(min_length=10, max_length=128)
    artist_name: str = ""
    admin_cut_pct: float = Field(ge=0, le=100, description="Company share in % (user receives the rest)")
    payout_method: str = ""
    payout_details: str = ""
    phone: str = ""
    artists: List[str] = Field(default_factory=list, max_length=50, description="Optional: artist names to create for this account now")


class UserPatch(BaseModel):
    name: Optional[str] = None
    artist_name: Optional[str] = None
    admin_cut_pct: Optional[float] = Field(default=None, ge=0, le=100)
    status: Optional[str] = None
    payout_method: Optional[str] = None
    payout_details: Optional[str] = None
    phone: Optional[str] = None
    password: Optional[str] = Field(default=None, min_length=10, max_length=128)


USER_EDITABLE = {"name", "artist_name", "admin_cut_pct", "status", "payout_method", "payout_details", "phone"}


class Writer(BaseModel):
    name: str
    role: str = "composer"
    share: float = 100
    ipi: str = ""
    pro: str = ""
    collecting: bool = True


class Credit(BaseModel):
    name: str
    role: str


class TrackIn(BaseModel):
    title: str
    version: str = ""
    isrc_mode: str = Field("auto", pattern="^(own|auto)$")
    isrc: str = ""
    iswc: str = ""
    artists: List[str] = []
    writers: List[Writer] = []
    credits: List[Credit] = []
    lyrics: str = ""
    explicit: bool = False
    content_disclosure: bool = False
    language: str = ""
    preview_start: int = 0
    youtube_url: str = ""


class ProfileChoice(BaseModel):
    mode: str = Field(pattern="^(existing|new)$", description="existing = artist already has a profile on this store")
    id: str = ""
    url: str = ""
    name: str = ""


class ReleaseIn(BaseModel):
    title: str
    version: str = ""
    release_type: str = "single"
    primary_artists: List[str] = []
    featured_artists: List[str] = []
    label: str = ""
    genre: str = ""
    subgenre: str = ""
    language: str = ""
    release_date: str = ""
    release_time: str = ""
    timezone: str = ""
    original_release_date: str = ""
    preorder_enabled: bool = False
    preorder_date: str = ""
    p_line: str = ""
    c_line: str = ""
    upc_mode: str = Field("auto", pattern="^(own|auto)$")
    upc: str = ""
    stores: List[str] = []
    territories: List[str] = Field(["WORLD"], description='["WORLD"] = all territories, or an include-list of ISO codes')
    excluded_territories: List[str] = Field([], description="Worldwide except these ISO codes (blocked countries)")
    youtube_content_id: bool = Field(False, description="YouTube Content ID monetisation (partner 'youtube' delivery flag — VERIFY)")
    facebook_content_id: bool = Field(False, description="Facebook / Instagram Rights Manager (partner 'facebook' flag — VERIFY)")
    artist_profiles: Dict[str, ProfileChoice] = {}
    tracks: List[TrackIn] = []
    label_id: Optional[int] = Field(None, description="Label the release goes out under (see /api/labels)")
    owner_id: Optional[int] = Field(None, description="Admin only: create on behalf of an artist account (default: admin's own catalog)")


class StatusIn(BaseModel):
    status: str = Field(max_length=40)
    note: str = Field("", max_length=500)
    include_match: bool = False   # attach the match report summary for the artist


class PayoutIn(BaseModel):
    user_id: int
    amount: float = Field(gt=0)
    method: str = ""
    reference: str = ""
    note: str = ""


class TicketIn(BaseModel):
    type: str
    release_id: int
    track_id: Optional[int] = None
    fields: Dict[str, object] = {}


class TicketPatch(BaseModel):
    status: Optional[str] = None
    admin_note: Optional[str] = None


class ArtistIn(BaseModel):
    name: str
    owner_id: Optional[int] = None
    spotify_url: str = ""
    apple_music_url: str = ""
    youtube_url: str = ""
    audiomack_url: str = ""
    links: Optional[dict] = Field(None, description="Other links: amazon_music, deezer, soundcloud, jiosaavn, gaana, instagram, facebook, tiktok, website, other=[{label,url}]")


class ArtistPatch(BaseModel):
    name: Optional[str] = None
    spotify_url: Optional[str] = None
    apple_music_url: Optional[str] = None
    youtube_url: Optional[str] = None
    audiomack_url: Optional[str] = None
    links: Optional[dict] = None


class KeyIn(BaseModel):
    name: str


# ====================================================================== auth
def client_ip(request: Request) -> str:
    """Real visitor IP. Behind a local tunnel/proxy (DSP_TRUST_PROXY=1) the proxy's header is trusted,
    but only when the connection itself comes from this machine."""
    host = request.client.host if request.client else "?"
    if config.TRUST_PROXY and host in ("127.0.0.1", "::1"):
        fwd = request.headers.get("cf-connecting-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
        if fwd.strip():
            return fwd.strip()[:64]
    return host


@app.post("/api/auth/login", tags=["auth"], summary="Sign in (sets a secure session cookie)")
def login(body: LoginIn, request: Request, response: Response):
    email, ip = body.email.strip(), client_ip(request)
    if login_locked(email, ip):
        raise HTTPException(429, "Too many failed attempts. Try again in 15 minutes.")
    u = db.q1("SELECT * FROM users WHERE lower(email)=lower(?)", (email,))
    if not u:
        burn_time(body.password)
    if not u or not verify_password(body.password, u["password_hash"]):
        record_login(email, ip, False)
        raise HTTPException(401, "Wrong email or password")
    if u["status"] != "active":
        raise HTTPException(403, "Account disabled — contact support")
    if not role_allowed_on_host(u["role"], request_host(request)):
        raise HTTPException(403, WRONG_HOST_MSG)
    record_login(email, ip, True)
    if needs_rehash(u["password_hash"]):
        db.ex("UPDATE users SET password_hash=? WHERE id=?", (hash_password(body.password), u["id"]))
    db.audit(u["id"], "login", ip)
    token, csrf = new_session(u["id"])
    set_session_cookies(response, request, token, csrf)
    out = {"user": self_view(u), "csrf": csrf}
    if body.want_token:
        out["token"] = token
    return out


@app.post("/api/auth/logout", tags=["auth"])
def logout(response: Response, user=Depends(current_user)):
    if user["_via"] == "session":
        end_session(user["_token"])
    clear_session_cookies(response)
    return {"ok": True}


@app.post("/api/auth/password", tags=["auth"], summary="Change your own password (signs out other sessions)")
def change_password(body: PasswordIn, request: Request, response: Response, user=Depends(current_user)):
    row = db.q1("SELECT password_hash FROM users WHERE id=?", (user["id"],))
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(422, {"errors": ["Current password is wrong"]})
    errs = password_problems(body.new_password)
    if errs:
        raise HTTPException(422, {"errors": errs})
    db.ex("UPDATE users SET password_hash=? WHERE id=?", (hash_password(body.new_password), user["id"]))
    db.ex("DELETE FROM sessions WHERE user_id=?", (user["id"],))
    db.ex("DELETE FROM setup_tokens WHERE user_id=? AND used_at IS NULL", (user["id"],))
    db.audit(user["id"], "password.change")
    emails.send(user["id"], "account", "Your password was changed",
                "The password for your account was just changed and other devices were signed out.\n\n"
                "If this was not you, reset your password from the sign-in page and contact support.")
    token, csrf = new_session(user["id"])
    set_session_cookies(response, request, token, csrf)
    return {"ok": True, "csrf": csrf}


@app.get("/api/auth/csrf", tags=["auth"], include_in_schema=False)
def get_csrf(user=Depends(current_user)):
    return {"csrf": session_csrf(user["_token"]) if user["_via"] == "session" else ""}


@app.post("/api/auth/adopt", include_in_schema=False)
def adopt_token(request: Request, response: Response, user=Depends(current_user)):
    """Local screenshot helper (DSP_DEV_TOKEN_LINKS=1 only): turn a bearer session into a cookie session."""
    if not config.DEV_TOKEN_LINKS or user["_via"] != "session":
        raise HTTPException(404, "Not found")
    set_session_cookies(response, request, user["_token"], session_csrf(user["_token"]))
    return {"ok": True}


@app.get("/api/me", tags=["auth"])
def me(user=Depends(current_user)):
    return self_view(user)


# ====================================================================== users (admin)
@app.get("/api/users", tags=["users"])
def list_users(admin=Depends(admin_user)):
    rows = db.q("""SELECT u.*, (SELECT COUNT(*) FROM releases r WHERE r.owner_id=u.id) AS releases
                   FROM users u WHERE role='user' ORDER BY u.created_at DESC""")
    return [dict(public_user(r), releases=r["releases"]) for r in rows]


@app.post("/api/users", tags=["users"], status_code=201)
def create_user(body: UserIn, admin=Depends(admin_user)):
    email = body.email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(422, "Invalid email")
    if db.q1("SELECT id FROM users WHERE lower(email)=?", (email,)):
        raise HTTPException(409, "Email already exists")
    errs = password_problems(body.password)
    if errs:
        raise HTTPException(422, {"errors": errs})
    uid = db.ex("""INSERT INTO users(email,name,artist_name,password_hash,role,admin_cut_pct,payout_method,
                   payout_details,phone) VALUES (?,?,?,?,'user',?,?,?,?)""",
                (email, body.name, body.artist_name, hash_password(body.password), body.admin_cut_pct,
                 body.payout_method, body.payout_details, body.phone))
    for nm in ([body.artist_name] if body.artist_name else []) + list(body.artists or []):
        if nm and nm.strip():
            db.ex("INSERT OR IGNORE INTO artists(owner_id, name) VALUES (?,?)", (uid, _artist_name_ok(nm)))
    db.audit(admin["id"], "user.create", f"{uid} {email} cut={body.admin_cut_pct}")
    send_welcome(uid)
    return public_user(db.q1("SELECT * FROM users WHERE id=?", (uid,)))


@app.patch("/api/users/{uid}", tags=["users"])
def patch_user(uid: int, body: UserPatch, admin=Depends(admin_user)):
    u = db.q1("SELECT * FROM users WHERE id=? AND role='user'", (uid,))
    if not u:
        raise HTTPException(404, "User not found")
    data = body.model_dump(exclude_none=True)
    if "status" in data and data["status"] not in ("active", "disabled"):
        raise HTTPException(422, "status must be active or disabled")
    reset = "password" in data
    if reset:
        errs = password_problems(data["password"])
        if errs:
            raise HTTPException(422, {"errors": errs})
        db.ex("UPDATE users SET password_hash=? WHERE id=?", (hash_password(data.pop("password")), uid))
    for k, v in data.items():
        if k not in USER_EDITABLE:  # column names come only from this fixed allow-list
            raise HTTPException(422, f"Field {k} cannot be changed")
        db.ex(f"UPDATE users SET {k}=? WHERE id=?", (v, uid))  # nosec B608
    if data.get("status") == "disabled" or reset:
        db.ex("DELETE FROM sessions WHERE user_id=?", (uid,))
    db.audit(admin["id"], "user.update", f"{uid} {json.dumps(data)}")
    return public_user(db.q1("SELECT * FROM users WHERE id=?", (uid,)))


# ====================================================================== reference
@app.get("/api/reference", tags=["releases"])
def reference(user=Depends(current_user)):
    return {
        "stores": [{"id": i, "name": n} for i, n in V.STORES],
        "genres": V.GENRES, "subgenres": V.SUBGENRES, "languages": V.LANGUAGES, "release_types": V.RELEASE_TYPES,
        "territories": sorted(V.ISO2), "countries": V.COUNTRY_LIST,
        "store_catalog": [{"id": i, "name": n, "logo": (f"/static/store-logos/{lg}.svg" if lg else ""), "color": c,
                           "group": g} for i, n, lg, c, g in V.STORE_CATALOG], "statuses": V.RELEASE_STATUSES,
        "service_types": SERVICE_TYPES, "profile_platforms": distributor.PROFILE_PLATFORMS,
        "brand": branding.get(), "currency": config.CURRENCY, "partner_mode": distributor.mode(),
    }


# ====================================================================== artists
PLAT_NAMES = {"spotify": "Spotify", "apple_music": "Apple Music", "youtube": "YouTube", "audiomack": "Audiomack"}
PLAT_COLS = {"spotify": "spotify", "apple_music": "apple_music", "youtube": "youtube", "audiomack": "audiomack"}


def artist_for(user, aid):
    a = db.q1("SELECT * FROM artists WHERE id=?", (aid,))
    if not a or (user["role"] != "admin" and a["owner_id"] != user["id"]):
        raise HTTPException(404, "Artist not found")
    return a


def _normalize_profile(p, url):
    """Pasted Spotify links/URIs/IDs and Apple Music links are turned into the standard artist link."""
    if p == "spotify":
        return profiles.normalize_spotify(url)[0] or url
    if p == "apple_music":
        return profiles.normalize_apple(url)[0] or url
    return url


def _apply_links(aid, links: dict, only_empty=False):
    """links = {platform: url}. Validates each URL and stores url + id."""
    a = db.q1("SELECT * FROM artists WHERE id=?", (aid,))
    for p, url in links.items():
        if url is None:
            continue
        col = PLAT_COLS[p]
        if only_empty and a.get(f"{col}_url"):
            continue
        if url == "":
            db.ex(f"UPDATE artists SET {col}_url='', {col}_id='', updated_at=datetime('now') WHERE id=?", (aid,))  # nosec B608
            continue
        url = _normalize_profile(p, url)
        pid = distributor.parse_profile_url(p, url)
        if not pid:
            raise HTTPException(422, f"{p.replace('_', ' ').title()} link is not a valid artist profile URL")
        db.ex(f"UPDATE artists SET {col}_url=?, {col}_id=?, updated_at=datetime('now') WHERE id=?", (url, pid, aid))  # nosec B608


WAIT_STALE_DAYS = 3


def artist_out(a):
    """Artist row for the API, with other links and a plain per-store link status."""
    a = db.decode(dict(a))
    if not isinstance(a.get("links"), dict):
        a["links"] = {}
    st = a.get("profile_status") if isinstance(a.get("profile_status"), dict) else {}
    out = {}
    for p in distributor.PROFILE_PLATFORMS:
        s_ = st.get(p) or {}
        if a.get(f"{PLAT_COLS[p]}_url"):
            out[p] = {"state": "linked", "auto": bool(s_.get("auto"))}
        elif s_.get("state") in ("new_requested", "waiting"):
            o = {"state": s_["state"], "since": s_.get("since"), "release_id": s_.get("release_id")}
            if s_["state"] == "waiting" and s_.get("since"):
                try:
                    o["stale"] = (datetime.utcnow() - datetime.fromisoformat(s_["since"])).days >= WAIT_STALE_DAYS
                except ValueError:
                    o["stale"] = False
            out[p] = o
        else:
            out[p] = {"state": "none"}
    a["profile_status"] = out
    return a


def _set_profile_state(aid, platform, state, **extra):
    a = db.decode(db.q1("SELECT profile_status FROM artists WHERE id=?", (aid,)))
    st = a.get("profile_status") if isinstance(a.get("profile_status"), dict) else {}
    if state is None:
        st.pop(platform, None)
    else:
        st[platform] = {"state": state, **extra}
    db.ex("UPDATE artists SET profile_status=?, updated_at=datetime('now') WHERE id=?", (json.dumps(st), aid))


def _apply_extra_links(aid, links):
    if links is None:
        return
    try:
        clean = profiles.clean_links(links)
    except ValueError as e:
        raise HTTPException(422, str(e))
    db.ex("UPDATE artists SET links=?, updated_at=datetime('now') WHERE id=?", (json.dumps(clean), aid))


def _artist_name_ok(name):
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not name or len(name) > 100 or re.search(r"[<>{}\\\x00-\x1f]", name):
        raise HTTPException(422, "Artist name: 1-100 characters, no < > { }")
    return name


@app.get("/api/artists", tags=["artists"])
def list_artists(owner_id: Optional[int] = None, user=Depends(current_user)):
    o = scope_owner(user, owner_id)
    if o is None:
        rows = db.q("SELECT a.*, u.name AS owner_name FROM artists a JOIN users u ON u.id=a.owner_id ORDER BY a.name COLLATE NOCASE")
    else:
        rows = db.q("SELECT a.*, u.name AS owner_name FROM artists a JOIN users u ON u.id=a.owner_id "
                    "WHERE owner_id=? ORDER BY a.name COLLATE NOCASE", (o,))
    return [artist_out(r) for r in rows]


@app.get("/api/artists/search-capabilities", tags=["artists"], summary="Which stores can be searched by artist name")
def artist_search_caps(user=Depends(current_user)):
    return profiles.search_capabilities()


@app.get("/api/artists/search-profiles", tags=["artists"],
         summary="Search a store for an existing artist profile by name (Apple Music; Spotify when switched on)")
def search_profiles(platform: str, q: str = Query("", max_length=100), user=Depends(current_user)):
    if platform not in distributor.PROFILE_PLATFORMS:
        raise HTTPException(422, "Unknown store")
    caps = profiles.search_capabilities()
    if not caps.get(platform):
        return {"platform": platform, "query": q, "search_available": False, "results": []}
    try:
        res = profiles.apple_search(q) if platform == "apple_music" else profiles.spotify_search(q)
    except profiles.StoreBusy:
        return {"platform": platform, "query": q, "search_available": True, "busy": True, "results": []}
    return {"platform": platform, "query": q, "search_available": True, "results": [_with_photo(dict(x)) for x in res]}


def _photo_url(u):
    """Store pictures go through our own server (strict page security, no visitor details sent to the stores)."""
    import urllib.parse as _up
    return "/api/media/store-photo?u=" + _up.quote(u, safe="") if u and profiles.PHOTO_HOSTS.match(u) else None


def _with_photo(x):
    x["image"] = _photo_url(x.get("image"))
    return x


@app.get("/api/artists/profile-preview", tags=["artists"],
         summary="Check a pasted Spotify / Apple Music artist link and show the artist's name and picture")
def profile_preview(platform: str, url: str = Query("", max_length=300), user=Depends(current_user)):
    if platform == "spotify":
        out = profiles.spotify_preview(url)
    elif platform == "apple_music":
        out = profiles.apple_preview(url)
    else:
        raise HTTPException(422, "Preview is available for Spotify and Apple Music links")
    return _with_photo(dict(out))


_PHOTO_DIR = config.DATA_DIR / "photo-cache"


@app.get("/api/media/store-photo", include_in_schema=False)
def store_photo(u: str = Query(..., max_length=400), user=Depends(current_user)):
    import hashlib
    if not profiles.PHOTO_HOSTS.match(u) or ".." in u:
        raise HTTPException(404, "Not found")
    _PHOTO_DIR.mkdir(parents=True, exist_ok=True)
    f = _PHOTO_DIR / (hashlib.sha256(u.encode()).hexdigest() + ".img")
    if not f.exists():
        try:
            data, ct = profiles.fetch_photo(u)
        except Exception:
            raise HTTPException(404, "Not found")
        if ct not in ("image/jpeg", "image/png", "image/webp"):
            raise HTTPException(404, "Not found")
        f.write_bytes(data)
    head = f.read_bytes()[:12]
    ct = "image/png" if head.startswith(b"\x89PNG") else "image/webp" if head[8:12] == b"WEBP" else "image/jpeg"
    return FileResponse(f, media_type=ct, headers={"Cache-Control": "private, max-age=86400"})


@app.get("/api/artists/{aid}", tags=["artists"])
def get_artist(aid: int, user=Depends(current_user)):
    a = artist_for(user, aid)
    a = dict(a)
    a["owner_name"] = (db.q1("SELECT name FROM users WHERE id=?", (a["owner_id"],)) or {}).get("name", "")
    out = artist_out(a)
    out["releases"] = [db.decode(r) for r in db.q("SELECT id, title, status, release_date FROM releases WHERE artist_id=? ORDER BY id DESC LIMIT 20", (aid,))]
    return out


@app.post("/api/artists", tags=["artists"], status_code=201)
def create_artist(body: ArtistIn, user=Depends(current_user)):
    """Artist accounts can add as many artists as they like - no approval needed."""
    owner = body.owner_id if (user["role"] == "admin" and body.owner_id) else user["id"]
    if not db.q1("SELECT id FROM users WHERE id=?", (owner,)):
        raise HTTPException(422, "Account not found")
    name = _artist_name_ok(body.name)
    if db.q1("SELECT id FROM artists WHERE owner_id=? AND lower(name)=lower(?)", (owner, name)):
        raise HTTPException(409, "Artist already exists")
    aid = db.ex("INSERT INTO artists(owner_id, name) VALUES (?,?)", (owner, name))
    _apply_links(aid, {"spotify": body.spotify_url, "apple_music": body.apple_music_url,
                       "youtube": body.youtube_url, "audiomack": body.audiomack_url})
    _apply_extra_links(aid, body.links)
    db.audit(user["id"], "artist.create", f"{aid} owner={owner}")
    return artist_out(db.q1("SELECT * FROM artists WHERE id=?", (aid,)))


@app.patch("/api/artists/{aid}", tags=["artists"])
def patch_artist(aid: int, body: ArtistPatch, user=Depends(current_user)):
    a = artist_for(user, aid)
    d = body.model_dump(exclude_none=True)
    if "name" in d:
        name = _artist_name_ok(d.pop("name"))
        if db.q1("SELECT id FROM artists WHERE owner_id=? AND lower(name)=lower(?) AND id!=?", (a["owner_id"], name, aid)):
            raise HTTPException(409, "Artist already exists")
        db.ex("UPDATE artists SET name=? WHERE id=?", (name, aid))
    links = d.pop("links", None)
    plat = {k[:-4]: v for k, v in d.items()}
    _apply_links(aid, plat)
    for p, v in plat.items():
        if v:
            _set_profile_state(aid, p, None)
    _apply_extra_links(aid, links)
    db.audit(user["id"], "artist.update", str(aid))
    return artist_out(db.q1("SELECT * FROM artists WHERE id=?", (aid,)))


@app.delete("/api/artists/{aid}", tags=["artists"], summary="Delete an artist that has no releases")
def delete_artist(aid: int, user=Depends(current_user)):
    artist_for(user, aid)
    if db.q1("SELECT id FROM releases WHERE artist_id=?", (aid,)):
        raise HTTPException(409, "This artist has releases and can't be deleted")
    db.ex("DELETE FROM artists WHERE id=?", (aid,))
    db.audit(user["id"], "artist.delete", str(aid))
    return {"ok": True}


def ensure_artist(owner_id, name):
    a = db.q1("SELECT * FROM artists WHERE owner_id=? AND lower(name)=lower(?)", (owner_id, name))
    if a:
        return a
    aid = db.ex("INSERT INTO artists(owner_id, name) VALUES (?,?)", (owner_id, name))
    return db.q1("SELECT * FROM artists WHERE id=?", (aid,))


def resolve_profiles(owner_id, primary_artists, choices: dict):
    """Validate per-store profile answers; prefill from saved artist profile when not given."""
    if not primary_artists:
        return None, {}
    artist = ensure_artist(owner_id, primary_artists[0])
    out = {}
    for p in distributor.PROFILE_PLATFORMS:
        ch = choices.get(p)
        saved_url = artist.get(f"{PLAT_COLS[p]}_url")
        if ch is None:
            out[p] = ({"mode": "existing", "url": saved_url, "id": artist.get(f"{PLAT_COLS[p]}_id"), "name": artist["name"],
                       "from_saved_profile": True} if saved_url else {"mode": "new"})
            continue
        ch = dict(ch)
        if ch["mode"] == "existing":
            if ch.get("url"):
                ch["url"] = _normalize_profile(p, ch["url"])
                pid = distributor.parse_profile_url(p, ch["url"])
                if not pid:
                    raise HTTPException(422, f"{p.replace('_', ' ').title()}: pasted link is not a valid artist profile URL")
                ch["id"] = ch.get("id") or pid
            elif ch.get("id"):
                ch["url"] = distributor.PROFILE_URL[p].format(id=ch["id"])
            else:
                raise HTTPException(422, f"{p.replace('_', ' ').title()}: pick a profile from search or paste the link")
        else:
            ch = {"mode": "new"}
        out[p] = ch
        now = datetime.utcnow().isoformat(timespec="seconds")
        if ch["mode"] == "new" and not artist.get(f"{PLAT_COLS[p]}_url"):
            cur = (db.decode(db.q1("SELECT profile_status FROM artists WHERE id=?", (artist["id"],))).get("profile_status") or {})
            if (cur.get(p) or {}).get("state") not in ("new_requested", "waiting"):
                _set_profile_state(artist["id"], p, "new_requested", since=now)
        elif ch["mode"] == "existing" and ch.get("url"):
            _apply_links(artist["id"], {p: ch["url"]}, only_empty=True)
            _set_profile_state(artist["id"], p, None)
    return artist, out


# ====================================================================== labels
class LabelIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    owner_id: Optional[int] = Field(None, description="Admin only: create the label for an artist account")


class LabelPatch(BaseModel):
    name: str = Field(min_length=1, max_length=100)


LABEL_RE = re.compile(r"^[^<>{}\\\x00-\x1f]{1,100}$")
PRE_DELIVERY = ("draft", "needs_documentation", "rejected")


def house_label():
    return db.q1("SELECT * FROM labels WHERE is_house=1 ORDER BY id LIMIT 1")


def ensure_house_label():
    if house_label():
        return house_label()
    admin = db.q1("SELECT id FROM users WHERE role='admin' ORDER BY id LIMIT 1")
    if not admin:
        return None
    db.ex("INSERT OR IGNORE INTO labels(owner_id, name, is_house) VALUES (?,?,1)", (admin["id"], branding.name()))
    db.ex("UPDATE labels SET is_house=1 WHERE owner_id=? AND name=?", (admin["id"], branding.name()))
    return house_label()


def _clean_label_name(name):
    name = re.sub(r"\s+", " ", (name or "").strip())
    if not LABEL_RE.match(name):
        raise HTTPException(422, "Label name: 1-100 characters, no < > { } or control characters")
    return name


def label_for(user, lid, write=False):
    lab = db.q1("SELECT * FROM labels WHERE id=?", (lid,))
    if not lab:
        raise HTTPException(404, "Label not found")
    if user["role"] == "admin":
        return lab
    if lab["owner_id"] == user["id"] or (lab["is_house"] and not write):
        return lab
    raise HTTPException(404, "Label not found")


def create_label_row(owner_id, name, status="approved"):
    name = _clean_label_name(name)
    old = db.q1("SELECT id, status FROM labels WHERE (owner_id=? OR is_house=1) AND lower(name)=lower(?)", (owner_id, name))
    if old and old["status"] == "declined":
        db.ex("UPDATE labels SET status=?, decline_reason='', reviewed_at=NULL, name=? WHERE id=?", (status, name, old["id"]))
        return old["id"]
    if old:
        raise HTTPException(409, "A label with this name already exists")
    return db.ex("INSERT INTO labels(owner_id, name, status) VALUES (?,?,?)", (owner_id, name, status))


def _label_requested(lid, owner_id, name, renamed=False):
    who = (db.q1("SELECT name FROM users WHERE id=?", (owner_id,)) or {}).get("name", "An artist")
    notify_admins(None, "label", f"New label request: {name}",
                  f"{who} {'renamed a label to' if renamed else 'asked for a new label'} \u201c{name}\u201d. Accept or decline it under Labels.")


def resolve_label(owner_id, label_id, label_text):
    """Pick the label a release goes out under. Allowed: the owner's own labels or the house label."""
    if label_id:
        lab = db.q1("SELECT * FROM labels WHERE id=?", (label_id,))
        if not lab or not (lab["owner_id"] == owner_id or lab["is_house"]):
            raise HTTPException(422, {"errors": ["Choose one of your own labels"]})
        if lab["status"] != "approved":
            raise HTTPException(422, {"errors": [f"Label \u201c{lab['name']}\u201d is {'waiting for approval' if lab['status'] == 'pending' else 'not approved'} \u2014 choose an approved label for now"]})
        return lab
    text = re.sub(r"\s+", " ", (label_text or "").strip())
    if not text:
        return ensure_house_label()
    lab = db.q1("SELECT * FROM labels WHERE (owner_id=? OR is_house=1) AND lower(name)=lower(?) ORDER BY is_house DESC",
                (owner_id, text))
    if lab:
        if lab["status"] != "approved":
            raise HTTPException(422, {"errors": [f"Label \u201c{lab['name']}\u201d is waiting for approval \u2014 choose an approved label for now"]})
        return lab
    owner = db.q1("SELECT role FROM users WHERE id=?", (owner_id,)) or {}
    if owner.get("role") == "admin":
        return db.q1("SELECT * FROM labels WHERE id=?", (create_label_row(owner_id, text),))
    lid = create_label_row(owner_id, text, "pending")
    _label_requested(lid, owner_id, text)
    raise HTTPException(422, {"errors": [f"New label \u201c{text}\u201d has been sent to the team for approval. Choose an approved label for now."]})


def label_stats(lid, owner=None, money="gross_cents"):
    """Counts and money for one label. owner=None -> everyone (admin); otherwise only that account's releases."""
    w, a = "r.label_id=?", [lid]
    if owner is not None:
        w += " AND r.owner_id=?"
        a.append(owner)
    rel = db.q1(f"SELECT COUNT(*) n, COALESCE(SUM(r.status='live'),0) live FROM releases r WHERE {w}", a)  # nosec B608
    trk = db.q1(f"SELECT COUNT(*) n FROM tracks t JOIN releases r ON r.id=t.release_id WHERE {w}", a)  # nosec B608
    st = db.q1(f"""SELECT COALESCE(SUM(s.streams),0) streams, COALESCE(SUM(s.{money}),0) revenue_cents
                   FROM streams s JOIN releases r ON r.id=s.release_id WHERE {w}""", a)  # nosec B608
    return {"releases": rel["n"], "live": rel["live"], "tracks": trk["n"], "streams": st["streams"],
            "revenue_cents": st["revenue_cents"]}


def _money_col(user):
    return "gross_cents" if user["role"] == "admin" else "user_cents"


@app.get("/api/labels", tags=["labels"],
         summary="Labels you can release under, with releases / tracks / streams / earnings (admin: every label, with owner)")
def list_labels(owner_id: Optional[int] = None, user=Depends(current_user)):
    o = scope_owner(user, owner_id)
    if o is None:
        rows = db.q("""SELECT l.id, l.name, l.is_house, l.owner_id, l.created_at, l.status, l.decline_reason, l.reviewed_at,
                       u.name AS owner_name, u.role AS owner_role
                       FROM labels l JOIN users u ON u.id=l.owner_id
                       ORDER BY (l.status='pending') DESC, l.is_house DESC, l.name COLLATE NOCASE""")
        for r in rows:
            r.update(label_stats(r["id"]))
        return rows
    rows = db.q("""SELECT l.id, l.name, l.is_house, l.created_at, l.status, l.decline_reason, l.reviewed_at FROM labels l
                   WHERE l.owner_id=? OR l.is_house=1 ORDER BY l.is_house DESC, l.name COLLATE NOCASE""", (o,))
    stat_owner = o
    for r in rows:
        r.update(label_stats(r["id"], stat_owner, _money_col(user)))
    return rows


@app.get("/api/labels/{lid}/report", tags=["labels"],
         summary="Label report: releases, tracks, streams and earnings by month, store and country")
def label_report(lid: int, frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None,
                 user=Depends(current_user)):
    lab = label_for(user, lid)
    owner = None if user["role"] == "admin" else user["id"]
    money = _money_col(user)
    w, a = ["r.label_id=?"], [lid]
    if owner is not None:
        w.append("r.owner_id=?")
        a.append(owner)
    for col, val, op in (("s.date", frm, ">="), ("s.date", to, "<=")):
        if val:
            if not re.match(r"^\d{4}-\d{2}(-\d{2})?$", val):
                raise HTTPException(422, "Dates must look like 2026-12-01")
            w.append(f"{col}{op}?")
            a.append(val)
    ws = " AND ".join(w)
    extra = ", SUM(s.admin_cents) admin_cents, SUM(s.user_cents) user_cents" if owner is None else ""
    def grp(key, order):
        return db.q(f"""SELECT {key} k, SUM(s.streams) streams, SUM(s.{money}) revenue_cents{extra}
                        FROM streams s JOIN releases r ON r.id=s.release_id WHERE {ws}
                        GROUP BY k ORDER BY {order}""", a)  # nosec B608 - key/order from fixed literals
    months = grp("substr(s.date,1,7)", "k")
    stores = grp("s.store", "streams DESC")
    for x in stores:
        x["name"] = V.STORE_NAMES.get(x["k"], x["k"])
    countries = grp("s.country", "streams DESC")
    rw, ra = ["r.label_id=?"], [lid]
    if owner is not None:
        rw.append("r.owner_id=?")
        ra.append(owner)
    rels = db.q(f"""SELECT r.id, r.title, r.primary_artists, r.status, r.release_date, r.upc, u.name owner_name,
                    (SELECT COUNT(*) FROM tracks t WHERE t.release_id=r.id) tracks,
                    (SELECT COALESCE(SUM(s.streams),0) FROM streams s WHERE s.release_id=r.id) streams,
                    (SELECT COALESCE(SUM(s.{money}),0) FROM streams s WHERE s.release_id=r.id) revenue_cents
                    FROM releases r JOIN users u ON u.id=r.owner_id WHERE {' AND '.join(rw)}
                    ORDER BY streams DESC, r.id DESC""", ra)  # nosec B608
    rels = [db.decode(x) for x in rels]
    if owner is not None:
        for x in rels:
            x.pop("owner_name", None)
    tot = label_stats(lid, owner, money)
    if frm or to:
        tot["streams"] = sum(m["streams"] for m in months)
        tot["revenue_cents"] = sum(m["revenue_cents"] for m in months)
    out = {"label": {"id": lab["id"], "name": lab["name"], "is_house": lab["is_house"]}, "totals": tot,
           "by_month": months, "by_store": stores, "by_country": countries, "releases": rels,
           "money_basis": "gross" if owner is None else "your earnings"}
    if owner is None:
        out["label"]["owner_name"] = (db.q1("SELECT name FROM users WHERE id=?", (lab["owner_id"],)) or {}).get("name")
        out["totals"]["admin_cents"] = sum(m["admin_cents"] or 0 for m in months)
        out["totals"]["user_cents"] = sum(m["user_cents"] or 0 for m in months)
    return out


@app.post("/api/labels", tags=["labels"], status_code=201)
def create_label(body: LabelIn, user=Depends(current_user)):
    owner = body.owner_id if (user["role"] == "admin" and body.owner_id) else user["id"]
    if not db.q1("SELECT id FROM users WHERE id=?", (owner,)):
        raise HTTPException(422, "Owner not found")
    status = "approved" if user["role"] == "admin" else "pending"
    lid = create_label_row(owner, body.name, status)
    if status == "pending":
        _label_requested(lid, owner, _clean_label_name(body.name))
    db.audit(user["id"], "label.create" if status == "approved" else "label.request", f"{lid} owner={owner}")
    return db.q1("SELECT id, name, is_house, created_at, status, decline_reason FROM labels WHERE id=?", (lid,))


class LabelDecline(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


@app.get("/api/admin/label-requests", tags=["labels"], summary="Admin: label requests waiting for a decision")
def label_requests(admin=Depends(admin_user)):
    return db.q("""SELECT l.id, l.name, l.created_at, l.owner_id, u.name owner_name, u.email owner_email,
                   (SELECT COUNT(*) FROM labels x WHERE x.owner_id=l.owner_id AND x.status='approved') owner_labels
                   FROM labels l JOIN users u ON u.id=l.owner_id WHERE l.status='pending' ORDER BY l.created_at, l.id""")


@app.post("/api/labels/{lid}/approve", tags=["labels"], summary="Admin: accept a label request")
def approve_label(lid: int, admin=Depends(admin_user)):
    lab = db.q1("SELECT * FROM labels WHERE id=?", (lid,))
    if not lab:
        raise HTTPException(404, "Label not found")
    if lab["status"] == "approved":
        return {"ok": True, "status": "approved"}
    db.ex("UPDATE labels SET status='approved', decline_reason='', reviewed_at=datetime('now') WHERE id=?", (lid,))
    notify(lab["owner_id"], None, "label", f"Label approved: {lab['name']}",
           f"Your label \u201c{lab['name']}\u201d is approved. You can now pick it when you create a release.")
    db.audit(admin["id"], "label.approve", str(lid))
    return {"ok": True, "status": "approved"}


@app.post("/api/labels/{lid}/decline", tags=["labels"], summary="Admin: decline a label request with a reason")
def decline_label(lid: int, body: LabelDecline, admin=Depends(admin_user)):
    lab = db.q1("SELECT * FROM labels WHERE id=?", (lid,))
    if not lab:
        raise HTTPException(404, "Label not found")
    if lab["is_house"]:
        raise HTTPException(409, "The main label can't be declined")
    if db.q1("SELECT id FROM releases WHERE label_id=? AND status NOT IN ('draft','rejected')", (lid,)):
        raise HTTPException(409, "This label already has releases in review or in stores")
    reason = re.sub(r"\s+", " ", body.reason.strip())
    db.ex("UPDATE labels SET status='declined', decline_reason=?, reviewed_at=datetime('now') WHERE id=?", (reason, lid))
    notify(lab["owner_id"], None, "label", f"Label not approved: {lab['name']}", f"Reason: {reason}")
    db.audit(admin["id"], "label.decline", f"{lid}: {reason}")
    return {"ok": True, "status": "declined"}


@app.patch("/api/labels/{lid}", tags=["labels"], summary="Rename a label (releases not yet delivered follow the new name)")
def rename_label(lid: int, body: LabelPatch, user=Depends(current_user)):
    lab = label_for(user, lid, write=True)
    name = _clean_label_name(body.name)
    if db.q1("SELECT id FROM labels WHERE id!=? AND (owner_id=? OR is_house=1) AND lower(name)=lower(?)",
             (lid, lab["owner_id"], name)):
        raise HTTPException(409, "A label with this name already exists")
    if user["role"] != "admin" and name != lab["name"]:
        db.ex("UPDATE labels SET name=?, status='pending', decline_reason='', reviewed_at=NULL WHERE id=?", (name, lid))
        _label_requested(lid, lab["owner_id"], name, renamed=True)
    else:
        db.ex("UPDATE labels SET name=? WHERE id=?", (name, lid))
    db.ex(f"UPDATE releases SET label=?, updated_at=datetime('now') WHERE label_id=? AND status IN {PRE_DELIVERY}",  # nosec B608
          (name, lid))
    db.audit(user["id"], "label.rename", f"{lid} -> {name}")
    return db.q1("SELECT id, name, is_house, created_at, status, decline_reason FROM labels WHERE id=?", (lid,))


@app.delete("/api/labels/{lid}", tags=["labels"], summary="Delete an unused label")
def delete_label(lid: int, user=Depends(current_user)):
    lab = label_for(user, lid, write=True)
    if lab["is_house"]:
        raise HTTPException(409, "The main company label cannot be deleted")
    if db.q1("SELECT id FROM releases WHERE label_id=?", (lid,)):
        raise HTTPException(409, "This label has releases. Move them to another label first")
    db.ex("DELETE FROM labels WHERE id=?", (lid,))
    db.audit(user["id"], "label.delete", str(lid))
    return {"ok": True}


# ====================================================================== releases
EDITABLE = {"draft", "needs_documentation", "rejected", "live", "edited"}
REL_COLS = ["title", "version", "release_type", "primary_artists", "featured_artists", "label", "genre", "subgenre",
            "language", "release_date", "release_time", "timezone", "original_release_date", "preorder_enabled",
            "preorder_date", "p_line", "c_line", "upc_mode", "upc", "stores", "territories", "excluded_territories",
            "youtube_content_id", "facebook_content_id"]


def _norm_release(data):
    if data.get("upc_mode") == "own":
        data["upc"] = V.norm_code(data.get("upc"))
    else:
        data["upc"] = ""
    excl = sorted({t.strip().upper() for t in (data.get("excluded_territories") or []) if t.strip()})
    data["excluded_territories"] = excl
    if excl:  # worldwide minus blocked countries -> explicit include list for the distributor
        data["territories"] = sorted(V.ISO2 - set(excl)) if not set(excl) - V.ISO2 else ["WORLD"]
    else:
        data["territories"] = [t.strip().upper() for t in (data.get("territories") or ["WORLD"]) if t.strip()] or ["WORLD"]
        if "WORLD" in data["territories"]:
            data["territories"] = ["WORLD"]
    data["stores"] = list(dict.fromkeys(data.get("stores") or []))
    return data


def _default_lines(data):
    """Label flows into the delivery: blank ℗/© lines become "℗ <year> <Label>" / "© <year> <Label>"."""
    year = (data.get("original_release_date") or data.get("release_date") or date.today().isoformat())[:4]
    if not (data.get("p_line") or "").strip():
        data["p_line"] = f"℗ {year} {data['label']}"
    if not (data.get("c_line") or "").strip():
        data["c_line"] = f"© {year} {data['label']}"


def _norm_tracks(tracks):
    out = []
    for i, t in enumerate(tracks, 1):
        t = dict(t, position=i)
        t["isrc"] = V.norm_code(t.get("isrc")) if t.get("isrc_mode") == "own" else ""
        out.append(t)
    return out


def _dup_code_errors(rel, tracks, exclude_release=None):
    errs = []
    if rel.get("upc_mode") == "own" and rel.get("upc"):
        r = db.q1("SELECT id FROM releases WHERE upc=? AND id IS NOT ?", (rel["upc"], exclude_release))
        if r:
            errs.append(f"UPC {rel['upc']} is already used by release #{r['id']}")
    for t in tracks:
        if t.get("isrc_mode") == "own" and t.get("isrc"):
            r = db.q1("SELECT release_id FROM tracks WHERE isrc=? AND release_id IS NOT ?", (t["isrc"], exclude_release))
            if r:
                errs.append(f"ISRC {t['isrc']} is already used by release #{r['release_id']} (allowed only for re-release)")
    return errs


def _save_tracks(rid, tracks, keep_files=None):
    keep_files = keep_files or {}
    db.ex("DELETE FROM tracks WHERE release_id=?", (rid,))
    for t in tracks:
        prev = keep_files.get(t["position"], {})
        db.ex("""INSERT INTO tracks(release_id, position, title, version, isrc, isrc_mode, iswc, artists, writers,
                 credits, lyrics, explicit, content_disclosure, language, preview_start, audio_file, audio_format, youtube_url)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (rid, t["position"], t["title"].strip(), t.get("version", ""), t.get("isrc", ""), t.get("isrc_mode", "auto"),
               t.get("iswc", ""), json.dumps(t.get("artists", [])), json.dumps(t.get("writers", [])),
               json.dumps(t.get("credits", [])), t.get("lyrics", ""), int(bool(t.get("explicit"))),
               int(bool(t.get("content_disclosure"))), t.get("language", ""), t.get("preview_start", 0),
               prev.get("audio_file", ""), prev.get("audio_format", ""), t.get("youtube_url", "")))


@app.get("/api/releases", tags=["releases"])
def list_releases(status: Optional[str] = None, q: Optional[str] = None, owner_id: Optional[int] = None,
                  label_id: Optional[int] = None, user=Depends(current_user)):
    sql = ("SELECT r.*, u.name AS owner_name, (SELECT COUNT(*) FROM tracks t WHERE t.release_id=r.id) AS track_count, "
           "(SELECT COALESCE(SUM(streams),0) FROM streams s WHERE s.release_id=r.id) AS total_streams "
           "FROM releases r JOIN users u ON u.id=r.owner_id WHERE 1=1")
    args = []
    o = scope_owner(user, owner_id)
    if o is not None:
        sql += " AND r.owner_id=?"
        args.append(o)
    if status:
        sql += " AND r.status=?"
        args.append(status)
    if label_id:
        sql += " AND r.label_id=?"
        args.append(label_id)
    if q:
        sql += " AND (r.title LIKE ? OR r.primary_artists LIKE ? OR r.upc LIKE ? OR r.label LIKE ?)"
        args += [f"%{q}%"] * 4
    sql += " ORDER BY r.updated_at DESC, r.id DESC"
    return [db.decode(r) for r in db.q(sql, args)]


@app.post("/api/releases", tags=["releases"], status_code=201)
def create_release(body: ReleaseIn, user=Depends(current_user)):
    owner = body.owner_id if (user["role"] == "admin" and body.owner_id) else user["id"]
    if not db.q1("SELECT id FROM users WHERE id=? AND status='active'", (owner,)):
        raise HTTPException(422, "Owner not found or disabled")
    data = _norm_release(body.model_dump(exclude={"tracks", "owner_id", "artist_profiles", "label_id"}))
    lab = resolve_label(owner, body.label_id, data.get("label"))
    data["label"] = lab["name"]
    _default_lines(data)
    tracks = _norm_tracks([t.model_dump() for t in body.tracks])
    errs = V.release_errors(data, tracks) + _dup_code_errors(data, tracks)
    if errs:
        raise HTTPException(422, {"errors": errs})
    artist, profiles = resolve_profiles(owner, data["primary_artists"],
                                        {k: v.model_dump() for k, v in body.artist_profiles.items()})
    with db.tx():
        cols = REL_COLS + ["owner_id", "artist_id", "artist_profiles", "label_id"]
        vals = [json.dumps(data[c]) if isinstance(data[c], list) else (int(data[c]) if isinstance(data[c], bool) else data[c])
                for c in REL_COLS] + [owner, artist["id"] if artist else None, json.dumps(profiles), lab["id"]]
        rid = db.ex(f"INSERT INTO releases({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)  # nosec B608
        _save_tracks(rid, tracks)
        db.ex("INSERT INTO status_history(release_id, status, note, by_user) VALUES (?,?,?,?)",
              (rid, "draft", "created", user["id"]))
    db.audit(user["id"], "release.create", str(rid))
    return get_release(rid, user)


@app.get("/api/releases/{rid}", tags=["releases"])
def get_release(rid: int, user=Depends(current_user)):
    rel = get_release_for(user, rid)
    rel["tracks"] = tracks_of(rid)
    rel["history"] = db.q("SELECT status, note, at FROM status_history WHERE release_id=? ORDER BY id", (rid,))
    if user["role"] != "admin":  # internal partner notes stay on the admin side
        for h in rel["history"]:
            if "partner" in (h["note"] or "").lower() or h["note"] in ("demo", "created"):
                h["note"] = ""
        if "partner" in (rel.get("status_note") or "").lower():
            rel["status_note"] = ""
    rel["validation"] = V.release_errors(rel, rel["tracks"], for_submit=True)
    ev = db.q("SELECT * FROM provider_events WHERE release_id=? ORDER BY id DESC", (rid,))
    if user["role"] == "admin":
        rel["provider_events"] = [db.decode(e) for e in ev]
    else:
        if rel["status"] not in ("rejected", "needs_documentation"):
            rel["match_summary"] = []
        rel["review_requests"] = [{"id": e["id"], "kind": e["kind"], "stores": json.loads(e["stores"]), "message": e["message"],
                                   "status": e["status"], "artist_reply": e["artist_reply"], "created_at": e["created_at"]}
                                  for e in ev]
    for t in rel["tracks"]:
        t["has_audio"] = bool(t.get("audio_file"))
        if user["role"] != "admin":
            t.pop("partner_track_id", None)
    return rel


@app.put("/api/releases/{rid}", tags=["releases"])
def update_release(rid: int, body: ReleaseIn, user=Depends(current_user)):
    rel = get_release_for(user, rid)
    if rel["status"] not in EDITABLE:
        raise HTTPException(409, f"Release is '{rel['status']}' and cannot be edited now")
    data = _norm_release(body.model_dump(exclude={"tracks", "owner_id", "artist_profiles", "label_id"}))
    lab = resolve_label(rel["owner_id"], body.label_id, data.get("label"))
    data["label"] = lab["name"]
    _default_lines(data)
    tracks = _norm_tracks([t.model_dump() for t in body.tracks])
    errs = V.release_errors(data, tracks) + _dup_code_errors(data, tracks, exclude_release=rid)
    if errs:
        raise HTTPException(422, {"errors": errs})
    artist, profiles = resolve_profiles(rel["owner_id"], data["primary_artists"],
                                        {k: v.model_dump() for k, v in body.artist_profiles.items()})
    old = {t["position"]: t for t in tracks_of(rid)}
    with db.tx():
        sets = ",".join(f"{c}=?" for c in REL_COLS)
        vals = [json.dumps(data[c]) if isinstance(data[c], list) else (int(data[c]) if isinstance(data[c], bool) else data[c])
                for c in REL_COLS]
        db.ex(f"UPDATE releases SET {sets}, artist_id=?, artist_profiles=?, label_id=?, updated_at=datetime('now') WHERE id=?",  # nosec B608
              vals + [artist["id"] if artist else None, json.dumps(profiles), lab["id"], rid])
        _save_tracks(rid, tracks, keep_files=old)
    if rel["status"] == "live":
        set_status(rid, "edited", "metadata edited — will need re-review", user["id"])
    return get_release(rid, user)


@app.post("/api/releases/{rid}/artwork", tags=["releases"])
def upload_artwork(rid: int, file: UploadFile = File(...), user=Depends(current_user)):
    rel = get_release_for(user, rid)
    if rel["status"] not in EDITABLE:
        raise HTTPException(409, "Release locked")
    d = config.UPLOAD_DIR / str(rid)
    d.mkdir(parents=True, exist_ok=True)
    ext = ".png" if (file.filename or "").lower().endswith(".png") else ".jpg"
    tmp = d / f"cover_upload{ext}"
    _save_limited(file.file, tmp, config.MAX_ARTWORK_MB, b"")
    dims, err = V.check_artwork(tmp)
    if err:
        tmp.unlink(missing_ok=True)
        raise HTTPException(422, err)
    final = d / f"cover{ext}"
    tmp.replace(final)
    _thumb(final, d / "cover_thumb.jpg")
    db.ex("UPDATE releases SET cover_file=?, cover_width=?, cover_height=?, updated_at=datetime('now') WHERE id=?",
          (str(final.relative_to(config.DATA_DIR)), dims[0], dims[1], rid))
    return {"ok": True, "width": dims[0], "height": dims[1]}


def _save_limited(src, dst, max_mb, head=b""):
    """Stream an upload to disk, refusing anything larger than max_mb."""
    limit, total = max_mb * 1024 * 1024, len(head)
    with open(dst, "wb") as f:
        f.write(head)
        while True:
            chunk = src.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                f.close()
                dst.unlink(missing_ok=True)
                raise HTTPException(413, f"File too large (max {max_mb} MB)")
            f.write(chunk)


def _thumb(src, dst):
    from PIL import Image
    with Image.open(src) as im:
        im.draft("RGB", (600, 600))  # JPEG fast downscale on decode = low RAM
        im = im.convert("RGB")
        im.thumbnail((600, 600))
        im.save(dst, "JPEG", quality=85)


@app.get("/api/releases/{rid}/cover", tags=["releases"])
def cover(rid: int, user=Depends(current_user)):
    get_release_for(user, rid)  # owner or admin only
    p = config.UPLOAD_DIR / str(rid) / "cover_thumb.jpg"
    if not p.exists():
        raise HTTPException(404, "No cover")
    return FileResponse(p, media_type="image/jpeg")


@app.post("/api/releases/{rid}/tracks/{position}/audio", tags=["releases"])
def upload_audio(rid: int, position: int, file: UploadFile = File(...), user=Depends(current_user)):
    rel = get_release_for(user, rid)
    if rel["status"] not in EDITABLE:
        raise HTTPException(409, "Release locked")
    tr = db.q1("SELECT * FROM tracks WHERE release_id=? AND position=?", (rid, position))
    if not tr:
        raise HTTPException(404, "Track not found")
    head = file.file.read(16)
    fmt = V.sniff_audio(head, file.filename or "")
    if not fmt:
        raise HTTPException(422, "Audio must be WAV, FLAC or MP3")
    d = config.UPLOAD_DIR / str(rid)
    d.mkdir(parents=True, exist_ok=True)
    dst = d / f"track{position}.{fmt}"
    tmp = d / f".upload-track{position}-{secrets.token_hex(4)}"
    _save_limited(file.file, tmp, config.MAX_AUDIO_MB, head)   # a cancelled/failed upload never replaces the old file
    tmp.replace(dst)
    for old in d.glob(f"track{position}.*"):                  # replaced with another format: drop the old file
        if old != dst:
            old.unlink(missing_ok=True)
    db.ex("UPDATE tracks SET audio_file=?, audio_format=? WHERE id=?",
          (str(dst.relative_to(config.DATA_DIR)), fmt, tr["id"]))
    db.ex("DELETE FROM track_matches WHERE track_id=?", (tr["id"],))
    db.ex("DELETE FROM track_fingerprints WHERE track_id=?", (tr["id"],))
    if matcher.available():
        matcher.check_track_async(tr["id"])
    return {"ok": True, "format": fmt, "size": dst.stat().st_size}


@app.post("/api/releases/{rid}/validate", tags=["releases"])
def validate_release(rid: int, user=Depends(current_user)):
    rel = get_release_for(user, rid)
    tr = tracks_of(rid)
    errs = V.release_errors(rel, tr, for_submit=True) + _dup_code_errors(rel, tr, exclude_release=rid)
    if rel.get("label_id"):
        lab = db.q1("SELECT name, status FROM labels WHERE id=?", (rel["label_id"],))
        if lab and lab["status"] != "approved":
            errs.append(f"Label \u201c{lab['name']}\u201d is waiting for approval \u2014 choose an approved label or wait for approval")
    return {"ok": not errs, "errors": errs}


@app.post("/api/releases/{rid}/submit", tags=["releases"], summary="Validate and send the release to the distribution partner for review")
def submit_release(rid: int, user=Depends(current_user)):
    rel = get_release_for(user, rid)
    if rel["status"] not in ("draft", "needs_documentation", "rejected", "edited"):
        raise HTTPException(409, f"Cannot submit a release that is '{rel['status']}'")
    tr = tracks_of(rid)
    errs = V.release_errors(rel, tr, for_submit=True) + _dup_code_errors(rel, tr, exclude_release=rid)
    if errs:
        raise HTTPException(422, {"errors": errs})
    try:
        tl_id = distributor.push_release(rel, tr)
    except distributor.DistributorError as e:
        raise HTTPException(502, f"The distribution partner rejected the submission: {e.message}")
    db.ex("UPDATE releases SET partner_release_id=?, submitted_at=datetime('now') WHERE id=?", (tl_id, rid))
    # remember profiles the artist picked so the next release is prefilled
    if rel.get("artist_id"):
        _apply_links(rel["artist_id"], {p: c.get("url") for p, c in (rel.get("artist_profiles") or {}).items()
                                        if c.get("mode") == "existing" and c.get("url")}, only_empty=True)
    set_status(rid, "in_review", "submitted for review", user["id"])
    db.ex("UPDATE releases SET match_summary='[]' WHERE id=?", (rid,))
    db.audit(user["id"], "release.submit", f"{rid} -> {tl_id}")
    auto_match_check(rid, user)
    notify_admins(rid, "review", f"New release to review: {rel['title']}", "Submitted by the artist.")
    if rel["owner_id"] != user["id"] or user["role"] != "admin":
        notify(rel["owner_id"], rid, "submitted", f"Submitted: {rel['title']}",
               "We received your release. Our team will review it and you will hear from us here and by email.")
    return get_release(rid, user)


def _mock_codes(rid):
    """Sandbox/mock only: fill auto UPC/ISRC with clearly-marked test codes. Real codes come from the distributor."""
    rel = db.q1("SELECT * FROM releases WHERE id=?", (rid,))
    if rel["upc_mode"] == "auto" and not rel["upc"]:
        body = f"19{rid:09d}"
        chk = next(d for d in range(10) if V.gtin_check_ok(body + str(d)))
        db.ex("UPDATE releases SET upc=?, codes_source='mock' WHERE id=?", (body + str(chk), rid))
    for t in db.q("SELECT * FROM tracks WHERE release_id=?", (rid,)):
        if t["isrc_mode"] == "auto" and not t["isrc"]:
            db.ex("UPDATE tracks SET isrc=? WHERE id=?", (f"QZMCK26{rid % 100:02d}{t['position']:03d}", t["id"]))


def _find_profile(platform, artist_name, rel):
    """Look up the profile a store created for a 'new profile' release."""
    if not distributor.live_enabled():
        f = distributor.fetch_live_profile_links(rel, artist_name)  # sample mode: simulated
        return f.get(platform)
    if platform in ("apple_music", "spotify"):
        hit = profiles.find_new_profile(platform, artist_name, rel.get("title"))
        if hit:
            return hit
    try:
        return distributor.fetch_live_profile_links(rel, artist_name).get(platform)
    except Exception:  # noqa: BLE001
        return None


def link_new_profiles(rid):
    """After live: fill in store profile links for every store where a new profile was requested."""
    rel = db.decode(db.q1("SELECT * FROM releases WHERE id=?", (rid,)))
    profs = rel.get("artist_profiles") or {}
    need = [p for p, c in profs.items() if (c or {}).get("mode") == "new"]
    if not rel.get("artist_id") or not need:
        return []
    artist = db.q1("SELECT * FROM artists WHERE id=?", (rel["artist_id"],))
    added, changed = [], False
    for p in need:
        if artist.get(f"{PLAT_COLS[p]}_url"):
            profs[p] = {"mode": "existing", "url": artist[f"{PLAT_COLS[p]}_url"], "id": artist.get(f"{PLAT_COLS[p]}_id") or "",
                        "name": artist["name"], "auto_fetched": True}
            changed = True
            continue
        found = _find_profile(p, artist["name"], rel)
        now = datetime.utcnow().isoformat(timespec="seconds")
        if found and found.get("url") and distributor.parse_profile_url(p, found["url"]):
            _apply_links(artist["id"], {p: found["url"]}, only_empty=True)
            _set_profile_state(artist["id"], p, "linked", auto=True, since=now)
            profs[p] = {"mode": "existing", "url": found["url"], "id": found.get("id", ""), "name": artist["name"], "auto_fetched": True}
            added.append(p)
        else:
            cur = (db.decode(db.q1("SELECT profile_status FROM artists WHERE id=?", (artist["id"],))).get("profile_status") or {}).get(p) or {}
            if cur.get("state") != "waiting":
                _set_profile_state(artist["id"], p, "waiting", since=now, release_id=rid)
    if added or changed:
        db.ex("UPDATE releases SET artist_profiles=? WHERE id=?", (json.dumps(profs), rid))
    if added:
        names = ", ".join(PLAT_NAMES.get(p, p) for p in added)
        notify(artist["owner_id"], rid, "success", f"Profile link added: {names}",
               f"We found the new {names} profile for {artist['name']} and saved it to the artist profile.")
    return added


def retry_waiting_profiles():
    """Poller: try again for every store still waiting for its new profile link."""
    for a in db.q("SELECT id, profile_status FROM artists WHERE profile_status LIKE '%waiting%'"):
        st = db.decode(a).get("profile_status") or {}
        for p, s_ in st.items():
            if (s_ or {}).get("state") == "waiting" and s_.get("release_id"):
                try:
                    link_new_profiles(s_["release_id"])
                except Exception:  # noqa: BLE001
                    pass


def on_live(rid):
    """Release went live: assign codes (sample mode) and harvest new store profile links into the artist profile."""
    if not distributor.live_enabled():
        _mock_codes(rid)
    link_new_profiles(rid)
    try:
        smartlinks.ensure(rid)
    except Exception:  # noqa: BLE001 - a promo page must never block going live
        pass


@app.post("/api/releases/{rid}/status", tags=["releases"],
          summary="Admin: record a status change from the distribution partner (in mock mode this simulates the review)")
def change_status(rid: int, body: StatusIn, admin=Depends(admin_user)):
    rel = get_release_for(admin, rid)
    if body.status not in V.RELEASE_STATUSES:
        raise HTTPException(422, "Unknown status")
    if body.status not in V.TRANSITIONS.get(rel["status"], set()):
        raise HTTPException(409, f"Cannot go from '{rel['status']}' to '{body.status}'")
    if body.status in ("rejected", "needs_documentation") and len(body.note.strip()) < 5:
        raise HTTPException(422, "Write a short reason for the artist")
    if rel["status"] == "needs_documentation" and body.status == "exported" and not db.q1(
            "SELECT id FROM provider_events WHERE release_id=? AND status IN ('open','artist_replied','answered')", (rid,)):
        raise HTTPException(409, "Only a store-side request can be answered this way")
    if body.status == "exported":
        try:
            distributor.deliver_release(rel, tracks_of(rid))
        except distributor.DistributorError as e:
            raise HTTPException(502, f"Could not send the release to the stores: {e.message}")
        db.ex("UPDATE releases SET store_status=? WHERE id=?", (json.dumps({s_: {"state": "delivering"} for s_ in rel["stores"]}), rid))
    summary = []
    if body.include_match and body.status in ("rejected", "needs_documentation"):
        summary = matcher.artist_summary(matcher.release_report(rid), rel["owner_id"])
    set_status(rid, body.status, body.note.strip(), admin["id"])
    db.ex("UPDATE releases SET match_summary=? WHERE id=?", (json.dumps(summary), rid))
    if body.status == "live":
        on_live(rid)
        _all_stores_live(rid)
    if body.status in ("rejected", "needs_documentation"):
        notify(rel["owner_id"], rid, "returned" if body.status == "rejected" else "info",
               ("Returned: " if body.status == "rejected" else "More information needed: ") + rel["title"], body.note.strip())
    elif body.status == "live":
        notify(rel["owner_id"], rid, "live", f"Live: {rel['title']}", "Your release is now live on the stores.")
    elif body.status == "review_accepted":
        notify(rel["owner_id"], rid, "approved", f"Approved: {rel['title']}", "Your release passed review and is being sent to the stores.")
    return get_release(rid, admin)


@app.post("/api/releases/{rid}/takedown", tags=["releases"])
def takedown(rid: int, user=Depends(current_user)):
    rel = get_release_for(user, rid)
    if rel["status"] not in ("live", "edited"):
        raise HTTPException(409, "Only live releases can be taken down")
    set_status(rid, "takedown_pending", "takedown requested", user["id"])
    return get_release(rid, user)


@app.get("/api/catalog/tracks", tags=["releases"])
def catalog(q: Optional[str] = None, owner_id: Optional[int] = None, label_id: Optional[int] = None,
            user=Depends(current_user)):
    sql = ("SELECT t.*, r.title AS release_title, r.status AS release_status, r.upc, r.owner_id, r.label, r.label_id, "
           "r.primary_artists, r.release_date, (SELECT COALESCE(SUM(s.streams),0) FROM streams s WHERE s.track_id=t.id) AS streams "
           "FROM tracks t JOIN releases r ON r.id=t.release_id WHERE 1=1")
    args = []
    o = scope_owner(user, owner_id)
    if o is not None:
        sql += " AND r.owner_id=?"
        args.append(o)
    if label_id:
        sql += " AND r.label_id=?"
        args.append(label_id)
    if q:
        sql += " AND (t.title LIKE ? OR t.isrc LIKE ? OR r.title LIKE ?)"
        args += [f"%{q}%"] * 3
    return [db.decode(r) for r in db.q(sql + " ORDER BY r.id DESC, t.position", args)]


# ====================================================================== ingestion + analytics
@app.post("/api/admin/ingest", tags=["accounting"],
          summary="Pull streams & revenue from the distribution partner for all live releases and post them to the ledger (idempotent)")
def ingest(days: int = Body(90, embed=True), admin=Depends(admin_user)):
    rels = [db.decode(r) for r in db.q("SELECT * FROM releases WHERE status IN ('live','edited','takedown_pending')")]
    for r in rels:
        r["_track_ids"] = [t["id"] for t in db.q("SELECT id FROM tracks WHERE release_id=?", (r["id"],))] or [None]
        lv = db.q1("SELECT at FROM status_history WHERE release_id=? AND status='live' ORDER BY id LIMIT 1", (r["id"],))
        start = r.get("release_date") or (lv["at"][:10] if lv else None)
        if start:
            try:
                r["_live_from"] = date.fromisoformat(start[:10])
            except ValueError:
                pass
    rows = distributor.fetch_daily_sales(rels, days=days)
    owners = {r["id"]: r["owner_id"] for r in rels}
    pct = {u["id"]: u["admin_cut_pct"] for u in db.q("SELECT id, admin_cut_pct FROM users")}
    inserted = 0
    src = "partner" if distributor.live_enabled() else "mock"
    with db.tx() as conn:
        for row in rows:
            o = owners[row["release_id"]]
            a, u = split(row["gross_cents"], pct[o])
            cur = conn.execute("""INSERT OR IGNORE INTO streams(release_id, track_id, owner_id, date, store, country,
                     streams, gross_cents, admin_cut_pct, admin_cents, user_cents, source)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                               (row["release_id"], row["track_id"], o, row["date"], row["store"], row["country"],
                                row["streams"], row["gross_cents"], pct[o], a, u, src))
            inserted += cur.rowcount
    db.audit(admin["id"], "ingest", f"rows={len(rows)} new={inserted}")
    return {"releases": len(rels), "rows_received": len(rows), "rows_new": inserted, "source": src}


def _where(user, owner_id, frm, to, alias="", label_id=None):
    p = alias + "." if alias else ""
    w, a = ["1=1"], []
    if label_id:
        label_for(user, label_id)
        w.append(f"{p}release_id IN (SELECT id FROM releases WHERE label_id=?)")  # nosec B608 - alias is a fixed literal
        a.append(label_id)
    o = scope_owner(user, owner_id)
    if o is not None:
        w.append(f"{p}owner_id=?")
        a.append(o)
    if frm:
        w.append(f"{p}date>=?")
        a.append(frm)
    if to:
        w.append(f"{p}date<=?")
        a.append(to)
    return " AND ".join(w), a


@app.get("/api/analytics", tags=["analytics"])
def analytics(frm: Optional[str] = Query(None, alias="from"), to: Optional[str] = None,
              owner_id: Optional[int] = None, label_id: Optional[int] = None, user=Depends(current_user)):
    w, a = _where(user, owner_id, frm, to, label_id=label_id)
    money = "user_cents" if user["role"] != "admin" else "gross_cents"
    tot = db.q1(f"SELECT COALESCE(SUM(streams),0) streams, COALESCE(SUM({money}),0) revenue_cents FROM streams WHERE {w}", a)  # nosec B608
    by_day = db.q(f"SELECT date, SUM(streams) streams, SUM({money}) revenue_cents FROM streams WHERE {w} GROUP BY date ORDER BY date", a)  # nosec B608
    by_store = db.q(f"SELECT store, SUM(streams) streams, SUM({money}) revenue_cents FROM streams WHERE {w} GROUP BY store ORDER BY streams DESC", a)  # nosec B608
    for s in by_store:
        s["name"] = V.STORE_NAMES.get(s["store"], s["store"])
    by_country = db.q(f"SELECT country, SUM(streams) streams, SUM({money}) revenue_cents FROM streams WHERE {w} GROUP BY country ORDER BY streams DESC", a)  # nosec B608
    wr, ar = _where(user, owner_id, frm, to, "s", label_id=label_id)
    top = db.q(f"""SELECT r.id, r.title, r.primary_artists, SUM(s.streams) streams, SUM(s.{money}) revenue_cents
                   FROM streams s JOIN releases r ON r.id=s.release_id WHERE {wr}
                   GROUP BY r.id ORDER BY streams DESC LIMIT 10""", ar)  # nosec B608
    return {"totals": tot, "by_day": by_day, "by_store": by_store, "by_country": by_country,
            "top_releases": [db.decode(t) for t in top], "money_basis": "your earnings" if money == "user_cents" else "gross"}


# ====================================================================== accounting
def ledger_rows(owner=None):
    sql = """SELECT u.id user_id, u.name, u.artist_name, u.email, u.admin_cut_pct, u.status, u.payout_method,
               COALESCE(s.streams,0) streams, COALESCE(s.gross,0) gross_cents, COALESCE(s.adm,0) admin_cents,
               COALESCE(s.usr,0) user_cents, COALESCE(p.paid,0) paid_cents
             FROM users u
             LEFT JOIN (SELECT owner_id, SUM(streams) streams, SUM(gross_cents) gross, SUM(admin_cents) adm,
                        SUM(user_cents) usr FROM streams GROUP BY owner_id) s ON s.owner_id=u.id
             LEFT JOIN (SELECT user_id, SUM(amount_cents) paid FROM payouts GROUP BY user_id) p ON p.user_id=u.id
             WHERE u.role='user'"""
    args = []
    if owner is not None:
        sql += " AND u.id=?"
        args.append(owner)
    rows = db.q(sql + " ORDER BY gross_cents DESC", args)
    for r in rows:
        r["balance_cents"] = r["user_cents"] - r["paid_cents"]
    return rows


@app.get("/api/accounting/summary", tags=["accounting"])
def accounting_summary(user=Depends(current_user)):
    if user["role"] == "admin":
        rows = ledger_rows()
        tot = {k: sum(r[k] for r in rows) for k in ("streams", "gross_cents", "admin_cents", "user_cents", "paid_cents",
                                                     "balance_cents")}
        months = db.q("""SELECT substr(date,1,7) month, SUM(gross_cents) gross_cents, SUM(admin_cents) admin_cents,
                         SUM(user_cents) user_cents, SUM(streams) streams FROM streams GROUP BY month ORDER BY month""")
        return {"scope": "admin", "totals": tot, "users": rows, "months": months}
    r = ledger_rows(user["id"])[0]
    months = db.q("""SELECT substr(date,1,7) month, SUM(user_cents) user_cents, SUM(streams) streams
                     FROM streams WHERE owner_id=? GROUP BY month ORDER BY month""", (user["id"],))
    mine = {k: r[k] for k in ("streams", "user_cents", "paid_cents", "balance_cents")}
    mine["pending_cents"] = pending_withdrawals(user["id"])
    mine["available_cents"] = max(r["balance_cents"] - mine["pending_cents"], 0)
    return {"scope": "user", "totals": mine, "months": months}


@app.get("/api/accounting/statement", tags=["accounting"])
def statement(user_id: Optional[int] = None, month: Optional[str] = None, user=Depends(current_user)):
    o = scope_owner(user, user_id)
    if o is None:
        raise HTTPException(422, "user_id is required for admin statements")
    w, a = ["s.owner_id=?"], [o]
    if month:
        w.append("substr(s.date,1,7)=?")
        a.append(month)
    cols = "SUM(s.user_cents) user_cents" if user["role"] != "admin" else \
        "SUM(s.gross_cents) gross_cents, SUM(s.admin_cents) admin_cents, SUM(s.user_cents) user_cents"
    rows = db.q(f"""SELECT substr(s.date,1,7) month, r.title release, r.upc, s.store, SUM(s.streams) streams, {cols}
                    FROM streams s JOIN releases r ON r.id=s.release_id WHERE {' AND '.join(w)}
                    GROUP BY month, r.id, s.store ORDER BY month DESC, streams DESC""", a)  # nosec B608
    for r in rows:
        r["store"] = V.STORE_NAMES.get(r["store"], r["store"])
    return rows


@app.get("/api/accounting/export.csv", tags=["accounting"], response_class=PlainTextResponse)
def export_csv(user_id: Optional[int] = None, month: Optional[str] = None, user=Depends(current_user)):
    if user["role"] == "admin" and not user_id:
        rows = ledger_rows()
        fields = ["user_id", "name", "artist_name", "email", "admin_cut_pct", "streams", "gross_cents", "admin_cents",
                  "user_cents", "paid_cents", "balance_cents"]
    else:
        rows = statement(user_id, month, user)
        fields = list(rows[0].keys()) if rows else ["month", "release", "store", "streams", "user_cents"]
    buf = io.StringIO()
    wr = csv.writer(buf)
    money = [f for f in fields if f.endswith("_cents")]
    wr.writerow([f.replace("_cents", "_usd") for f in fields])
    for r in rows:
        wr.writerow([f"{r[f] / 100:.2f}" if f in money else r[f] for f in fields])
    return PlainTextResponse(buf.getvalue(), media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=ds-music-portal-statement.csv"})


@app.post("/api/payouts", tags=["accounting"], status_code=201,
          summary="Admin: record a payment made to an artist (money is sent outside the portal)")
def add_payout(body: PayoutIn, admin=Depends(admin_user)):
    rows = ledger_rows(body.user_id)
    if not rows:
        raise HTTPException(404, "User not found")
    amt = cents(body.amount)
    if amt > rows[0]["balance_cents"]:
        raise HTTPException(422, f"Amount is more than the balance owed (${rows[0]['balance_cents'] / 100:.2f})")
    pid = db.ex("INSERT INTO payouts(user_id, amount_cents, method, reference, note, created_by) VALUES (?,?,?,?,?,?)",
                (body.user_id, amt, body.method, body.reference, body.note, admin["id"]))
    db.audit(admin["id"], "payout", f"{body.user_id} {amt}")
    return db.q1("SELECT * FROM payouts WHERE id=?", (pid,))


@app.get("/api/payouts", tags=["accounting"])
def list_payouts(user=Depends(current_user)):
    o = scope_owner(user)
    if o is None:
        return db.q("SELECT p.*, u.name FROM payouts p JOIN users u ON u.id=p.user_id ORDER BY p.paid_at DESC, p.id DESC")
    return db.q("SELECT * FROM payouts WHERE user_id=? ORDER BY paid_at DESC, id DESC", (o,))


# ====================================================================== artist payout details + withdrawals
UPI_RE = re.compile(r"^[A-Za-z0-9._-]{2,64}@[A-Za-z][A-Za-z0-9.-]{1,40}$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
EMAIL_RE = re.compile(r"^[^@\s<>]{1,64}@[^@\s<>]{1,190}\.[A-Za-z]{2,}$")
PAY_METHODS = ("upi", "bank", "paypal")


class PayoutDetailsIn(BaseModel):
    preferred: str = Field(pattern="^(upi|bank|paypal)$")
    upi_id: str = Field("", max_length=100)
    bank_holder: str = Field("", max_length=100)
    bank_account: str = Field("", max_length=34)
    bank_ifsc: str = Field("", max_length=11)
    bank_name: str = Field("", max_length=100)
    bank_country: str = Field("", max_length=2)
    bank_swift: str = Field("", max_length=11)
    paypal_email: str = Field("", max_length=200)


class WithdrawIn(BaseModel):
    amount: float = Field(gt=0, le=10_000_000)
    method: Optional[str] = Field(None, pattern="^(upi|bank|paypal)$")


class WithdrawAction(BaseModel):
    status: str = Field(pattern="^(approved|paid|rejected)$")
    reference: str = Field("", max_length=120)
    note: str = Field("", max_length=500)


class SettingsIn(BaseModel):
    min_withdrawal: Optional[float] = Field(None, ge=0, le=100_000)
    partner_support_email: Optional[str] = Field(None, max_length=200)


class PartnerSettingsIn(BaseModel):
    partner_support_email: str = Field("", max_length=200)


def get_setting(key, default):
    r = db.q1("SELECT value FROM settings WHERE key=?", (key,))
    return r["value"] if r else default


def min_withdrawal_cents():
    try:
        return int(get_setting("min_withdrawal_cents", "1000"))
    except ValueError:
        return 1000


def pending_withdrawals(uid):
    return db.q1("SELECT COALESCE(SUM(amount_cents),0) n FROM withdrawals WHERE user_id=? AND status IN ('requested','approved')",
                 (uid,))["n"]


def _validate_details(d: dict):
    out, errs = {}, []
    if d.get("upi_id"):
        if not UPI_RE.match(d["upi_id"].strip()):
            errs.append("UPI ID looks wrong (example: name@okbank)")
        out["upi_id"] = d["upi_id"].strip()
    acct = re.sub(r"[\s-]", "", d.get("bank_account") or "")
    country = (d.get("bank_country") or "IN").strip().upper()
    if acct or d.get("bank_ifsc") or d.get("bank_swift"):
        if country not in V.ISO2:
            errs.append("Bank country: choose one from the list")
        ifsc = (d.get("bank_ifsc") or "").strip().upper()
        swift = (d.get("bank_swift") or "").strip().upper()
        if country == "IN":
            if not re.fullmatch(r"\d{6,18}", acct):
                errs.append("Bank account number: 6-18 digits")
            if not IFSC_RE.match(ifsc):
                errs.append("IFSC looks wrong (example: SBIN0001234)")
        else:
            acct = acct.upper()
            if not re.fullmatch(r"[A-Z0-9]{6,34}", acct):
                errs.append("Account number / IBAN: 6-34 letters or digits")
            if not re.fullmatch(r"[A-Z]{6}[A-Z0-9]{2}([A-Z0-9]{3})?", swift):
                errs.append("SWIFT / BIC looks wrong (8 or 11 characters, example: DEUTDEFF)")
            out.update(bank_swift=swift)
        if not (d.get("bank_holder") or "").strip():
            errs.append("Account holder name is required for bank transfer")
        out.update(bank_account=acct, bank_ifsc=ifsc if country == "IN" else "", bank_country=country, bank_holder=(d.get("bank_holder") or "").strip(),
                   bank_name=(d.get("bank_name") or "").strip())
    if d.get("paypal_email"):
        if not EMAIL_RE.match(d["paypal_email"].strip()):
            errs.append("PayPal email looks wrong")
        out["paypal_email"] = d["paypal_email"].strip()
    need = {"upi": "upi_id", "bank": "bank_account", "paypal": "paypal_email"}[d["preferred"]]
    if need not in out:
        errs.append("Fill in the details for your preferred method")
    return out, errs


def masked_details(det: dict):
    m = {}
    if det.get("upi_id"):
        m["upi"] = vault.mask(det["upi_id"])
    if det.get("bank_account"):
        m["bank"] = f"{det.get('bank_name') or 'Bank'} {vault.mask(det['bank_account'])} · {(det.get('bank_ifsc') or det.get('bank_swift') or '')[:4]}•••••••" + (f" · {det['bank_country']}" if det.get("bank_country", "IN") != "IN" else "")
        m["bank_holder"] = det.get("bank_holder", "")
    if det.get("paypal_email"):
        m["paypal"] = vault.mask(det["paypal_email"])
    return m


def _payout_account(uid):
    row = db.q1("SELECT * FROM payout_accounts WHERE user_id=?", (uid,))
    det = vault.unseal(row["enc_details"]) if row else {}
    return (row["preferred"] if row else ""), det


def _wallet(uid):
    led = ledger_rows(uid)
    r = led[0] if led else {"user_cents": 0, "paid_cents": 0, "balance_cents": 0}
    pend = pending_withdrawals(uid)
    return {"earned_cents": r["user_cents"], "paid_cents": r["paid_cents"], "pending_cents": pend,
            "available_cents": max(r["balance_cents"] - pend, 0), "min_withdrawal_cents": min_withdrawal_cents()}


@app.get("/api/wallet", tags=["payouts"], summary="My balance, payout details (masked) and withdrawal history")
def wallet(user=Depends(current_user)):
    pref, det = _payout_account(user["id"])
    out = _wallet(user["id"]) if user["role"] != "admin" else {"min_withdrawal_cents": min_withdrawal_cents()}
    out.update(preferred=pref, details=masked_details(det),
               withdrawals=db.q("""SELECT id, amount_cents, method, masked, status, reference, created_at, updated_at
                                   FROM withdrawals WHERE user_id=? ORDER BY id DESC""", (user["id"],)))
    return out


@app.put("/api/wallet/details", tags=["payouts"], summary="Save my payout details (stored encrypted, shown masked)")
def save_details(body: PayoutDetailsIn, user=Depends(current_user)):
    _, old = _payout_account(user["id"])
    merged = {k: v for k, v in old.items() if v}  # keep other saved methods unless re-entered
    groups = {"upi": ("upi_id",), "bank": ("bank_holder", "bank_account", "bank_ifsc", "bank_name", "bank_country", "bank_swift"), "paypal": ("paypal_email",)}
    new = body.model_dump()
    for keys in groups.values():
        if any((new.get(k) or "").strip() for k in keys):
            for k in keys:
                merged.pop(k, None)
            merged.update({k: new.get(k, "") for k in keys})
    merged["preferred"] = body.preferred
    clean, errs = _validate_details(merged)
    if errs:
        raise HTTPException(422, {"errors": errs})
    db.ex("""INSERT INTO payout_accounts(user_id, preferred, enc_details, updated_at) VALUES (?,?,?,datetime('now'))
             ON CONFLICT(user_id) DO UPDATE SET preferred=excluded.preferred, enc_details=excluded.enc_details,
             updated_at=excluded.updated_at""", (user["id"], body.preferred, vault.seal(clean)))
    db.ex("UPDATE users SET payout_method=?, payout_details=? WHERE id=?",
          (body.preferred, masked_details(clean).get(body.preferred, ""), user["id"]))
    db.audit(user["id"], "payout.details", body.preferred)
    return {"preferred": body.preferred, "details": masked_details(clean)}


@app.post("/api/wallet/withdraw", tags=["payouts"], status_code=201, summary="Ask for a payout of my balance")
def request_withdrawal(body: WithdrawIn, user=Depends(current_user)):
    if user["role"] == "admin":
        raise HTTPException(422, "The admin account does not request withdrawals")
    pref, det = _payout_account(user["id"])
    method = body.method or pref
    if not method or method not in masked_details(det):
        raise HTTPException(422, "Save your payout details first")
    amt = cents(body.amount)
    with db.tx():
        w = _wallet(user["id"])
        if amt < w["min_withdrawal_cents"]:
            raise HTTPException(422, f"Minimum withdrawal is ${w['min_withdrawal_cents'] / 100:.2f}")
        if amt > w["available_cents"]:
            raise HTTPException(422, f"Amount is more than your available balance (${w['available_cents'] / 100:.2f})")
        keep = {k: v for k, v in det.items() if k.startswith({"upi": "upi", "bank": "bank", "paypal": "paypal"}[method])}
        wid = db.ex("INSERT INTO withdrawals(user_id, amount_cents, method, enc_details, masked) VALUES (?,?,?,?,?)",
                    (user["id"], amt, method, vault.seal(keep), masked_details(keep).get(method, "")))
    db.audit(user["id"], "withdraw.request", f"{wid} {amt}")
    notify(user["id"], None, "payout", f"Payout request received: ${amt / 100:.2f}",
           "We received your withdrawal request. You will get an email when it is paid.")
    notify_admins(None, "payout", f"New payout request: ${amt / 100:.2f}", f"From {user['name']}. Review it under Payouts.")
    return db.q1("SELECT id, amount_cents, method, masked, status, created_at FROM withdrawals WHERE id=?", (wid,))


@app.post("/api/wallet/withdraw/{wid}/cancel", tags=["payouts"], summary="Cancel my withdrawal request (before approval)")
def cancel_withdrawal(wid: int, user=Depends(current_user)):
    w = db.q1("SELECT * FROM withdrawals WHERE id=? AND user_id=?", (wid, user["id"]))
    if not w:
        raise HTTPException(404, "Request not found")
    if w["status"] != "requested":
        raise HTTPException(409, "Only a request that is still waiting can be cancelled")
    db.ex("UPDATE withdrawals SET status='cancelled', updated_at=datetime('now') WHERE id=?", (wid,))
    return {"ok": True}


@app.get("/api/admin/withdrawals", tags=["payouts"], summary="Admin: payout request queue")
def admin_withdrawals(status: Optional[str] = None, admin=Depends(admin_user)):
    sql = """SELECT w.id, w.user_id, u.name, u.artist_name, u.email, w.amount_cents, w.method, w.masked, w.status,
                    w.reference, w.admin_note, w.created_at, w.updated_at FROM withdrawals w JOIN users u ON u.id=w.user_id"""
    args = []
    if status:
        sql += " WHERE w.status=?"
        args.append(status)
    return db.q(sql + " ORDER BY (w.status IN ('requested','approved')) DESC, w.id DESC", args)


@app.get("/api/admin/withdrawals/{wid}/details", tags=["payouts"],
         summary="Admin: full payout details for one request (to make the transfer). Logged.")
def admin_withdrawal_details(wid: int, admin=Depends(admin_user)):
    w = db.q1("SELECT * FROM withdrawals WHERE id=?", (wid,))
    if not w:
        raise HTTPException(404, "Request not found")
    db.audit(admin["id"], "withdraw.reveal", str(wid))
    return {"id": wid, "method": w["method"], "details": vault.unseal(w["enc_details"])}


@app.patch("/api/admin/withdrawals/{wid}", tags=["payouts"], summary="Admin: approve, mark paid (with reference) or reject")
def admin_withdrawal_action(wid: int, body: WithdrawAction, admin=Depends(admin_user)):
    w = db.q1("SELECT * FROM withdrawals WHERE id=?", (wid,))
    if not w:
        raise HTTPException(404, "Request not found")
    allowed = {"requested": ("approved", "paid", "rejected"), "approved": ("paid", "rejected")}
    if body.status not in allowed.get(w["status"], ()):
        raise HTTPException(409, f"A {w['status']} request cannot be marked {body.status}")
    with db.tx():
        pid = None
        if body.status == "paid":
            ref = body.reference.strip()
            if not ref:
                raise HTTPException(422, "Enter the payment reference number (UTR / transaction ID)")
            pid = db.ex("""INSERT INTO payouts(user_id, amount_cents, method, reference, note, created_by)
                           VALUES (?,?,?,?,?,?)""", (w["user_id"], w["amount_cents"], w["method"], ref,
                                                    body.note or f"Withdrawal #{wid}", admin["id"]))
        db.ex("""UPDATE withdrawals SET status=?, reference=COALESCE(NULLIF(?, ''), reference), admin_note=?,
                 payout_id=COALESCE(?, payout_id), updated_at=datetime('now') WHERE id=?""",
              (body.status, body.reference.strip(), body.note, pid, wid))
    db.audit(admin["id"], f"withdraw.{body.status}", str(wid))
    amt_s = f"${w['amount_cents'] / 100:.2f}"
    msg = {"approved": (f"Payout approved: {amt_s}", "Your withdrawal was approved and will be paid soon."),
           "paid": (f"Payout sent: {amt_s}", f"Your withdrawal was paid. Reference: {body.reference.strip()}"),
           "rejected": (f"Payout not approved: {amt_s}", f"Reason: {body.note or 'contact support'}. The amount is back in your balance.")}[body.status]
    notify(w["user_id"], None, "payout", msg[0], msg[1])
    return db.q1("SELECT id, user_id, amount_cents, method, masked, status, reference, admin_note FROM withdrawals WHERE id=?",
                 (wid,))


@app.get("/api/admin/settings", tags=["payouts"])
def admin_settings(admin=Depends(admin_user)):
    return {"min_withdrawal": min_withdrawal_cents() / 100}


@app.put("/api/admin/settings", tags=["payouts"], summary="Admin: minimum withdrawal amount")
def save_settings(body: SettingsIn, admin=Depends(admin_user)):
    if body.min_withdrawal is not None:
        db.ex("INSERT INTO settings(key, value) VALUES ('min_withdrawal_cents', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
              (str(cents(body.min_withdrawal)),))
        db.audit(admin["id"], "settings", f"min_withdrawal={body.min_withdrawal}")
    return {"min_withdrawal": min_withdrawal_cents() / 100}


def _partner_settings_view():
    custom = get_setting("partner_support_email", "")
    return {"partner_support_email": custom, "server_default_set": bool(config.DIST_SUPPORT_EMAIL),
            "recipient_ready": bool(custom or config.DIST_SUPPORT_EMAIL)}


@app.get("/api/admin/partner-settings", tags=["integrations"])
def partner_settings(admin=Depends(admin_user)):
    return _partner_settings_view()


@app.put("/api/admin/partner-settings", tags=["integrations"],
         summary="Admin: mailbox that receives Services tickets and playlist pitches")
def save_partner_settings(body: PartnerSettingsIn, admin=Depends(admin_user)):
    v = body.partner_support_email.strip()
    if v and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}", v):
        raise HTTPException(422, "Enter a valid email address")
    db.ex("INSERT INTO settings(key, value) VALUES ('partner_support_email', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (v,))
    db.audit(admin["id"], "settings", "partner_support_email")
    return _partner_settings_view()


# ====================================================================== one-time password setup links
class SetupIn(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    password: str = Field(max_length=200)


def mint_setup_token(user_id, hours=24, created_by=None, minutes=None, purpose="setup"):
    tok = secrets.token_urlsafe(32)
    exp = (datetime.utcnow() + (timedelta(minutes=minutes) if minutes else timedelta(hours=hours))).replace(microsecond=0)
    db.ex("INSERT INTO setup_tokens(token_hash, user_id, expires_at, created_by, purpose) VALUES (?,?,?,?,?)",
          (token_hash(tok), user_id, exp.isoformat(), created_by, purpose))
    return tok, exp


def _setup_row(tok):
    r = db.q1("""SELECT t.*, u.email, u.name, u.status FROM setup_tokens t JOIN users u ON u.id=t.user_id
                 WHERE t.token_hash=?""", (token_hash(tok),))
    if not r or r["used_at"] or r["expires_at"] < datetime.utcnow().isoformat() or r["status"] != "active":
        raise HTTPException(410, "This link has expired or was already used. Request a new one.")
    return r


@app.post("/api/users/{uid}/setup-link", tags=["users"], status_code=201,
          summary="Admin: one-time link (24 h) that lets the person set their own password")
def admin_setup_link(uid: int, admin=Depends(admin_user)):
    target = db.q1("SELECT role FROM users WHERE id=?", (uid,))
    if not target:
        raise HTTPException(404, "User not found")
    tok, exp = mint_setup_token(uid, 24, admin["id"])
    db.audit(admin["id"], "setup_link", str(uid))
    return {"url": f"{config.base_url_for(target['role'])}/#/setup?token={tok}", "expires_at_utc": exp.isoformat() + "Z"}


@app.post("/api/auth/setup/check", tags=["auth"], summary="Check a password-setup link")
def setup_check(token: str = Body(..., embed=True, max_length=200)):
    r = _setup_row(token)
    return {"email": r["email"], "name": r["name"], "expires_at_utc": r["expires_at"] + "Z", "purpose": r["purpose"]}


@app.post("/api/auth/setup", tags=["auth"], summary="Set your password with a one-time link, then sign in")
def setup_password(body: SetupIn, request: Request, response: Response):
    errs = password_problems(body.password)
    if errs:
        raise HTTPException(422, {"errors": errs})
    # Wrong address: refuse before consuming the one-time link, so the same
    # link still works when opened on the account's own dashboard address.
    _r = _setup_row(body.token)
    _role = (db.q1("SELECT role FROM users WHERE id=?", (_r["user_id"],)) or {}).get("role", "user")
    if not role_allowed_on_host(_role, request_host(request)):
        raise HTTPException(403, WRONG_HOST_MSG)
    with db.tx():
        r = _setup_row(body.token)
        n = db.ex_count("UPDATE setup_tokens SET used_at=datetime('now') WHERE token_hash=? AND used_at IS NULL",
                        (token_hash(body.token),))
        if n != 1:
            raise HTTPException(410, "This link has expired or was already used.")
        db.ex("UPDATE users SET password_hash=? WHERE id=?", (hash_password(body.password), r["user_id"]))
        db.ex("DELETE FROM sessions WHERE user_id=?", (r["user_id"],))
        db.ex("DELETE FROM setup_tokens WHERE user_id=? AND used_at IS NULL", (r["user_id"],))
        db.ex("DELETE FROM login_attempts WHERE lower(email)=lower(?)", (r["email"],))
    db.audit(r["user_id"], "password.reset" if r["purpose"] == "reset" else "password.setup", client_ip(request))
    if r["purpose"] == "reset":
        emails.send(r["user_id"], "account", "Your password was changed",
                    "The password for your account was just reset and every other device was signed out.\n\n"
                    "If this was not you, contact support right away.")
    u = db.q1("SELECT * FROM users WHERE id=?", (r["user_id"],))
    token, csrf = new_session(u["id"])
    set_session_cookies(response, request, token, csrf)
    return {"user": self_view(u), "csrf": csrf}


# ====================================================================== services / tickets
SERVICE_TYPES = [
    {"id": "claim_release", "name": "Claim Release", "icon": "shield",
     "desc": "Remove a YouTube Content ID claim from a video that legally uses this song.",
     "fields": [{"key": "video_urls", "label": "YouTube video link(s)", "type": "urls", "required": True},
                {"key": "channel_url", "label": "Channel link", "type": "url"},
                {"key": "reason", "label": "Why should the claim be released?", "type": "text"}]},
    {"id": "oac_claim", "name": "Official Artist Channel", "icon": "star",
     "desc": "Merge the artist's Topic channel into their own YouTube channel (OAC).",
     "fields": [{"key": "youtube_channel_url", "label": "Artist's YouTube channel", "type": "url", "required": True},
                {"key": "topic_channel_url", "label": "Topic channel link", "type": "url", "required": True},
                {"key": "notes", "label": "Notes", "type": "text"}]},
    {"id": "release_mapping", "name": "Release Mapping", "icon": "link",
     "desc": "Song went to the wrong artist page? Move it to the correct profile.",
     "fields": [{"key": "platform", "label": "Store", "type": "select",
                 "options": ["Spotify", "Apple Music", "YouTube Music", "Audiomack", "Amazon Music", "Other"], "required": True},
                {"key": "correct_profile_url", "label": "Correct artist profile link", "type": "url", "required": True},
                {"key": "wrong_profile_url", "label": "Wrong profile link (where it shows now)", "type": "url"}]},
    {"id": "reschedule", "name": "Reschedule", "icon": "calendar",
     "desc": "Change the release date of an upcoming release.",
     "fields": [{"key": "new_release_date", "label": "New release date", "type": "date", "required": True},
                {"key": "reason", "label": "Reason", "type": "text"}]},
    {"id": "re_release", "name": "Re-release", "icon": "repeat",
     "desc": "Release the song again (new date, fixes, new stores) keeping the same ISRC.",
     "fields": [{"key": "new_release_date", "label": "New release date", "type": "date", "required": True},
                {"key": "changes", "label": "What changes?", "type": "text", "required": True}]},
    {"id": "greenlist", "name": "Greenlist / Whitelist", "icon": "check",
     "desc": "Allow a YouTube channel to use the song without copyright claims.",
     "fields": [{"key": "youtube_channel_url", "label": "YouTube channel link", "type": "url", "required": True},
                {"key": "channel_name", "label": "Channel name", "type": "text"}]},
]
SERVICE_TYPES.append({"id": "playlist_pitch", "name": "Playlist Pitching", "icon": "music", "custom": "pitch",
                      "desc": "Pitch an upcoming song to playlist editors (submit 7+ days before release).", "fields": []})
SERVICE_BY_ID = {s["id"]: s for s in SERVICE_TYPES}
TICKET_STATUSES = ["open", "sent", "in_progress", "resolved", "rejected"]
YT_RE = re.compile(r"^https://(www\.|m\.|music\.)?(youtube\.com|youtu\.be)/\S+$")


@app.get("/api/services/prefill", tags=["services"])
def prefill(release_id: int, track_id: Optional[int] = None, type: Optional[str] = None, user=Depends(current_user)):
    rel = get_release_for(user, release_id)
    tr = tracks_of(release_id)
    track = next((t for t in tr if t["id"] == track_id), tr[0] if tr else None)
    artist = db.q1("SELECT * FROM artists WHERE id=?", (rel["artist_id"],)) if rel.get("artist_id") else None
    out = {
        "release_title": rel["title"] + (f" ({rel['version']})" if rel.get("version") else ""),
        "artists": ", ".join(rel.get("primary_artists") or []), "label": rel.get("label"),
        "upc": rel.get("upc") or "(assigned by distributor)", "release_date": rel.get("release_date"),
        "status": rel["status"], "partner_release_id": rel.get("partner_release_id") or "",
        "track_title": track["title"] if track else "", "isrc": (track or {}).get("isrc") or "",
        "track_id": track["id"] if track else None, "youtube_url": (track or {}).get("youtube_url", ""),
        "artist_profiles": {p: (artist or {}).get(f"{c}_url", "") for p, c in PLAT_COLS.items()},
    }
    if type == "oac_claim" and artist:
        out["suggest"] = {"youtube_channel_url": artist.get("youtube_url", "")}
    if type == "release_mapping" and artist:
        out["suggest"] = {"correct_profile_url": artist.get("spotify_url", "")}
    return out


def compose_ticket(stype, user, pre, fields):
    s = SERVICE_BY_ID[stype]
    subject = f"[{branding.name()}] {s['name']} request — {pre['release_title']} — UPC {pre['upc']}"
    lines = [
        "Hello Support team,", "",
        f"{branding.name()} is requesting: {s['name']}.", "",
        "Release details",
        f"  Release: {pre['release_title']}", f"  Artist(s): {pre['artists']}", f"  Label: {pre['label']}",
        f"  UPC: {pre['upc']}", f"  Track: {pre['track_title']}", f"  ISRC: {pre['isrc'] or '(assigned by distributor)'}",
        f"  Release date: {pre['release_date']}", f"  Partner release ID: {pre['partner_release_id'] or '—'}", "",
        "Request details",
    ]
    for f in s["fields"]:
        v = fields.get(f["key"])
        if v in (None, "", []):
            continue
        if isinstance(v, list):
            v = "\n    " + "\n    ".join(v)
        lines.append(f"  {f['label']}: {v}")
    lines += ["", f"Requested by: {user['name']} ({user['email']}) via {branding.name()}", "", "Thank you,",
              f"{branding.name()} Support"]
    return subject, "\n".join(lines)


def _send_or_queue(tid, subject, body):
    to_addr = distributor.support_email()
    if not config.MAIL_ENABLED or not to_addr:
        db.ex("INSERT INTO outbox(ticket_id, to_addr, subject, body, status, detail) VALUES (?,?,?,?,?,?)",
              (tid, to_addr or "(recipient not set)", subject, body, "dry_run",
               "Sending disabled until the support mailbox (SMTP) and the partner support address are set"))
        return "dry_run"
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = config.SUPPORT_FROM, to_addr, subject
    msg.set_content(body)
    try:
        with smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30) as s:
            s.starttls()
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.send_message(msg)
        db.ex("INSERT INTO outbox(ticket_id, to_addr, subject, body, status) VALUES (?,?,?,?, 'sent')",
              (tid, to_addr, subject, body))
        db.ex("UPDATE tickets SET status='sent', updated_at=datetime('now') WHERE id=?", (tid,))
        return "sent"
    except Exception as e:  # keep the ticket, admin can retry
        db.ex("INSERT INTO outbox(ticket_id, to_addr, subject, body, status, detail) VALUES (?,?,?,?, 'failed', ?)",
              (tid, to_addr, subject, body, str(e)[:300]))
        return "failed"


@app.post("/api/tickets", tags=["services"], status_code=201,
          summary="Create a Services request; it is queued for partner support automatically")
def create_ticket(body: TicketIn, user=Depends(current_user)):
    s = SERVICE_BY_ID.get(body.type)
    if not s:
        raise HTTPException(422, "Unknown service type")
    rel = get_release_for(user, body.release_id)
    if body.track_id and not db.q1("SELECT id FROM tracks WHERE id=? AND release_id=?", (body.track_id, rel["id"])):
        raise HTTPException(422, "Track does not belong to this release")
    fields = dict(body.fields)
    errs = []
    for f in s["fields"]:
        v = fields.get(f["key"])
        if f["type"] == "urls" and isinstance(v, str):
            v = [x.strip() for x in re.split(r"[\s,]+", v) if x.strip()]
            fields[f["key"]] = v
        if f.get("required") and v in (None, "", []):
            errs.append(f"{f['label']} is required")
            continue
        if not v:
            continue
        if f["type"] == "urls" and any(not YT_RE.match(x) for x in v):
            errs.append(f"{f['label']}: only YouTube links")
        if f["type"] == "url" and not str(v).startswith("https://"):
            errs.append(f"{f['label']} must be an https:// link")
        if f["type"] == "date":
            if V.validate_date(v, f["label"]):
                errs.append(f"{f['label']} must be YYYY-MM-DD")
            elif v <= date.today().isoformat():
                errs.append(f"{f['label']} must be in the future")
        if f["type"] == "select" and v not in f["options"]:
            errs.append(f"{f['label']}: choose one of the options")
    if body.type in ("oac_claim", "greenlist") and fields.get("youtube_channel_url") and \
            not YT_RE.match(fields["youtube_channel_url"]):
        errs.append("Channel link must be a youtube.com link")
    if body.type == "reschedule" and rel["status"] in ("live", "taken_down"):
        errs.append("Release is already live — use Re-release instead")
    if body.type in ("claim_release", "oac_claim", "release_mapping", "greenlist") and \
            rel["status"] not in ("live", "edited", "exported"):
        errs.append("This service is available after the release is delivered/live")
    if errs:
        raise HTTPException(422, {"errors": errs})
    pre = prefill(rel["id"], body.track_id, body.type, user)
    subject, text = compose_ticket(body.type, user, pre, fields)
    tid = db.ex("""INSERT INTO tickets(user_id, release_id, track_id, type, subject, body, payload)
                   VALUES (?,?,?,?,?,?,?)""",
                (rel["owner_id"], rel["id"], pre["track_id"], body.type, subject, text, json.dumps(fields)))
    delivery = _send_or_queue(tid, subject, text)
    db.audit(user["id"], "ticket.create", f"{tid} {body.type} {delivery}")
    notify(rel["owner_id"], rel["id"], "ticket", f"Request received: {s['name']}",
           f"We received your request for \u201c{rel['title']}\u201d and will update you here.")
    notify_admins(rel["id"], "ticket", f"New service request: {rel['title']}", subject)
    t = db.decode(db.q1("SELECT * FROM tickets WHERE id=?", (tid,)))
    t["delivery"] = delivery
    return t


@app.get("/api/tickets", tags=["services"])
def list_tickets(status: Optional[str] = None, user=Depends(current_user)):
    sql = ("SELECT t.*, r.title release_title, u.name user_name, "
           "(SELECT status FROM outbox o WHERE o.ticket_id=t.id ORDER BY o.id DESC LIMIT 1) AS delivery "
           "FROM tickets t JOIN releases r ON r.id=t.release_id JOIN users u ON u.id=t.user_id WHERE 1=1")
    args = []
    o = scope_owner(user)
    if o is not None:
        sql += " AND t.user_id=?"
        args.append(o)
    if status:
        sql += " AND t.status=?"
        args.append(status)
    return [db.decode(r) for r in db.q(sql + " ORDER BY t.id DESC", args)]


@app.patch("/api/tickets/{tid}", tags=["services"])
def patch_ticket(tid: int, body: TicketPatch, admin=Depends(admin_user)):
    if not db.q1("SELECT id FROM tickets WHERE id=?", (tid,)):
        raise HTTPException(404, "Ticket not found")
    if body.status and body.status not in TICKET_STATUSES:
        raise HTTPException(422, "Unknown ticket status")
    if body.status:
        db.ex("UPDATE tickets SET status=?, updated_at=datetime('now') WHERE id=?", (body.status, tid))
        t0 = db.q1("SELECT t.user_id, t.release_id, t.subject FROM tickets t WHERE t.id=?", (tid,))
        notify(t0["user_id"], t0["release_id"], "ticket", f"Request update: {body.status.replace('_', ' ')}",
               (body.admin_note or "") + f"\n\n{t0['subject']}")
    if body.admin_note is not None:
        db.ex("UPDATE tickets SET admin_note=?, updated_at=datetime('now') WHERE id=?", (body.admin_note, tid))
    return db.decode(db.q1("SELECT * FROM tickets WHERE id=?", (tid,)))


@app.post("/api/tickets/{tid}/resend", tags=["services"])
def resend_ticket(tid: int, admin=Depends(admin_user)):
    t = db.q1("SELECT * FROM tickets WHERE id=?", (tid,))
    if not t:
        raise HTTPException(404, "Ticket not found")
    return {"delivery": _send_or_queue(tid, t["subject"], t["body"])}


@app.get("/api/outbox", tags=["services"])
def outbox(admin=Depends(admin_user)):
    rows = db.q("SELECT * FROM outbox WHERE kind='ticket' ORDER BY id DESC LIMIT 200")
    for r in rows:   # the server-default partner mailbox is never shown in the dashboard
        if config.DIST_SUPPORT_EMAIL and r.get("to_addr") == config.DIST_SUPPORT_EMAIL:
            r["to_addr"] = "partner support (server setting)"
    return rows


# ====================================================================== playlist pitching
PITCH_PLATFORMS = ["Spotify", "Apple Music", "Amazon Music", "Deezer", "YouTube Music", "JioSaavn", "Gaana",
                   "Wynk Music", "TIDAL", "Audiomack", "Boomplay", "Anghami", "Pandora"]
MOODS = ["Happy", "Sad", "Romantic", "Chill", "Energetic", "Dark", "Dreamy", "Epic", "Peaceful", "Party", "Motivational",
         "Nostalgic", "Spiritual", "Angry", "Sensual"]
INSTRUMENTS = ["Vocals", "Acoustic guitar", "Electric guitar", "Piano", "Synth", "Drums", "808 / Bass", "Strings",
               "Flute / Bansuri", "Tabla", "Sitar", "Harmonium", "Dhol", "Brass", "Saxophone", "Ukulele"]
PITCH_STATUSES = ["submitted", "sent_to_distributor", "pitched", "playlisted", "not_selected", "withdrawn"]
SPOTIFY_GUIDE = [
    "Open Spotify for Artists (artists.spotify.com) and sign in with the artist's account.",
    "Your upcoming release appears under Music › Upcoming once the distributor has delivered it (usually a few days after approval).",
    "Click 'Pitch a song', choose ONE track, fill genre, mood, instruments, culture and the story — copy the description you wrote here.",
    "Pitch at least 7 days before release day so the song also reaches followers' Release Radar.",
    "Apple Music / Amazon / Deezer / JioSaavn editors are reached through our distribution network — we forward this pitch for you.",
]


class PitchIn(BaseModel):
    release_id: int
    track_id: Optional[int] = None
    primary_genre: str
    secondary_genre: str = ""
    moods: List[str] = Field(default_factory=list, max_length=3)
    instruments: List[str] = []
    culture_language: str = ""
    description: str = Field(min_length=20, max_length=500, description="Song story / why editors should care (≤500 chars)")
    marketing_plans: str = Field("", max_length=1000)
    target_platforms: List[str] = Field(min_length=1)
    socials: str = ""


class PitchPatch(BaseModel):
    status: Optional[str] = None
    admin_note: Optional[str] = None


@app.get("/api/pitches/options", tags=["pitching"])
def pitch_options():
    return {"platforms": PITCH_PLATFORMS, "moods": MOODS, "instruments": INSTRUMENTS, "genres": V.GENRES,
            "languages": V.LANGUAGES, "statuses": PITCH_STATUSES, "spotify_guide": SPOTIFY_GUIDE, "min_days": 7}


def pitch_warnings(rel):
    w = []
    if not rel.get("release_date"):
        return ["Set a release date first — editors need it"]
    days = (date.fromisoformat(rel["release_date"]) - date.today()).days
    if days < 7:
        w.append(f"Release is in {days} day(s). Spotify needs pitches at least 7 days before release — "
                 "editors may not consider it and it may miss Release Radar. Consider rescheduling.")
    if days < 21:
        w.append("Tip: 3–4 weeks before release gives editors the best chance.")
    return w


@app.post("/api/pitches", tags=["pitching"], status_code=201,
          summary="Submit a playlist pitch; forwarded to the distributor (the partner API has no pitching endpoint)")
def create_pitch(body: PitchIn, user=Depends(current_user)):
    rel = get_release_for(user, body.release_id)
    tr = tracks_of(rel["id"])
    if body.track_id and not any(t["id"] == body.track_id for t in tr):
        raise HTTPException(422, "Track does not belong to this release")
    errs = []
    if rel["status"] in ("live", "edited", "takedown_pending", "taken_down"):
        errs.append("Release is already out — editors only take unreleased songs")
    if rel["status"] in ("rejected",):
        errs.append("Fix and resubmit the release first")
    if rel.get("release_date") and rel["release_date"] <= date.today().isoformat():
        errs.append("Release date has passed — pitching is only for upcoming releases")
    if not rel.get("release_date"):
        errs.append("Set a release date first")
    bad = [p for p in body.target_platforms if p not in PITCH_PLATFORMS]
    if bad:
        errs.append("Unknown platforms: " + ", ".join(bad))
    badm = [m for m in body.moods if m not in MOODS]
    if badm:
        errs.append("Unknown moods: " + ", ".join(badm))
    if body.primary_genre not in V.GENRES_ACCEPTED:
        errs.append("Choose a primary genre from the list")
    eff_tid = body.track_id or (tr[0]["id"] if tr else None)
    if db.q1("SELECT id FROM pitches WHERE release_id=? AND IFNULL(track_id,0)=IFNULL(?,0) AND status!='withdrawn'",
             (rel["id"], eff_tid)):
        errs.append("This song was already pitched")
    if errs:
        raise HTTPException(422, {"errors": errs})
    warnings = pitch_warnings(rel)
    pre = prefill(rel["id"], body.track_id, "playlist_pitch", user)
    d = body.model_dump()
    subject = f"[{branding.name()}] Playlist pitch — {pre['track_title']} — {pre['artists']} — release {pre['release_date']}"
    text = "\n".join([
        "Hello Support / Editorial team,", "",
        f"{branding.name()} would like to pitch this upcoming song for editorial playlists.", "",
        f"  Track: {pre['track_title']}   Release: {pre['release_title']}", f"  Artist(s): {pre['artists']}",
        f"  Release date: {pre['release_date']}   UPC: {pre['upc']}   ISRC: {pre['isrc'] or '(assigned by distributor)'}",
        f"  Partner release ID: {pre['partner_release_id'] or '—'}", "",
        f"  Target platforms: {', '.join(body.target_platforms)}",
        f"  Genre: {body.primary_genre}" + (f" / {body.secondary_genre}" if body.secondary_genre else ""),
        f"  Mood: {', '.join(body.moods) or '—'}", f"  Instruments: {', '.join(body.instruments) or '—'}",
        f"  Culture / language: {body.culture_language or '—'}", "",
        "Song story:", f"  {body.description}", "",
        "Marketing plans:", f"  {body.marketing_plans or '—'}",
        f"  Socials: {body.socials or '—'}", "",
        f"Requested by {user['name']} via {branding.name()}.", "Thank you!", f"{branding.name()} Support"])
    tid = db.ex("""INSERT INTO tickets(user_id, release_id, track_id, type, subject, body, payload)
                   VALUES (?,?,?, 'playlist_pitch', ?,?,?)""",
                (rel["owner_id"], rel["id"], pre["track_id"], subject, text, json.dumps(d)))
    delivery = _send_or_queue(tid, subject, text)
    pid = db.ex("""INSERT INTO pitches(user_id, release_id, track_id, ticket_id, data, platforms, status, warnings)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (rel["owner_id"], rel["id"], pre["track_id"], tid, json.dumps(d), json.dumps(body.target_platforms),
                 "sent_to_distributor" if delivery == "sent" else "submitted", json.dumps(warnings)))
    db.audit(user["id"], "pitch.create", f"{pid} ticket={tid} {delivery}")
    p = db.decode(db.q1("SELECT * FROM pitches WHERE id=?", (pid,)))
    p.update(delivery=delivery, spotify_guide=SPOTIFY_GUIDE)
    return p


@app.get("/api/pitches", tags=["pitching"])
def list_pitches(user=Depends(current_user)):
    sql = ("SELECT p.*, r.title release_title, r.release_date, t.title track_title, u.name user_name FROM pitches p "
           "JOIN releases r ON r.id=p.release_id LEFT JOIN tracks t ON t.id=p.track_id JOIN users u ON u.id=p.user_id")
    o = scope_owner(user)
    rows = db.q(sql + (" WHERE p.user_id=?" if o is not None else "") + " ORDER BY p.id DESC", (o,) if o is not None else ())
    return [db.decode(r) for r in rows]


@app.patch("/api/pitches/{pid}", tags=["pitching"])
def patch_pitch(pid: int, body: PitchPatch, user=Depends(current_user)):
    p = db.q1("SELECT * FROM pitches WHERE id=?", (pid,))
    if not p or (user["role"] != "admin" and p["user_id"] != user["id"]):
        raise HTTPException(404, "Pitch not found")
    if body.status:
        if body.status not in PITCH_STATUSES:
            raise HTTPException(422, "Unknown status")
        if user["role"] != "admin" and body.status != "withdrawn":
            raise HTTPException(403, "Only admin can change pitch results")
        db.ex("UPDATE pitches SET status=?, updated_at=datetime('now') WHERE id=?", (body.status, pid))
    if body.admin_note is not None and user["role"] == "admin":
        db.ex("UPDATE pitches SET admin_note=? WHERE id=?", (body.admin_note, pid))
    return db.decode(db.q1("SELECT * FROM pitches WHERE id=?", (pid,)))


# ====================================================================== dashboard
@app.get("/api/badges", tags=["analytics"], summary="Counters for the menu badges")
def badges(user=Depends(current_user)):
    if user["role"] == "admin":
        return {"tickets_open": db.q1("SELECT COUNT(*) n FROM tickets WHERE status IN ('open','sent','in_progress')")["n"],
                "unpaid_users": sum(1 for r in ledger_rows() if r["balance_cents"] > 0),
                "withdraw_requests": db.q1("SELECT COUNT(*) n FROM withdrawals WHERE status IN ('requested','approved')")["n"],
                "inbox": db.q1("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read_at IS NULL", (user["id"],))["n"],
                "in_review": db.q1("SELECT COUNT(*) n FROM releases WHERE status IN ('in_review','needs_documentation')")["n"]}
    return {"tickets_open": db.q1("SELECT COUNT(*) n FROM tickets WHERE user_id=? AND status IN ('open','sent','in_progress')",
                                  (user["id"],))["n"],
            "inbox": db.q1("SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read_at IS NULL", (user["id"],))["n"]}


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=3, max_length=120)
    body: str = Field("", max_length=1000)
    kind: str = Field("info", pattern="^(info|important|success)$")


@app.get("/api/announcements", tags=["analytics"], summary="Company news shown on every dashboard")
def list_announcements(user=Depends(current_user)):
    return db.q("SELECT id, title, body, kind, created_at FROM announcements ORDER BY id DESC LIMIT 10")


@app.post("/api/announcements", tags=["analytics"], status_code=201)
def add_announcement(body: AnnouncementIn, admin=Depends(admin_user)):
    aid = db.ex("INSERT INTO announcements(title, body, kind) VALUES (?,?,?)", (body.title.strip(), body.body.strip(), body.kind))
    for u_ in db.q("SELECT id FROM users WHERE role='user' AND status='active'"):
        emails.send(u_["id"], "announcements", body.title.strip(), body.body.strip() or body.title.strip(), "Open dashboard", "/#/")
    return db.q1("SELECT id, title, body, kind, created_at FROM announcements WHERE id=?", (aid,))


@app.delete("/api/announcements/{aid}", tags=["analytics"])
def del_announcement(aid: int, admin=Depends(admin_user)):
    if not db.q1("SELECT id FROM announcements WHERE id=?", (aid,)):
        raise HTTPException(404, "Not found")
    db.ex("DELETE FROM announcements WHERE id=?", (aid,))
    return {"ok": True}


@app.get("/api/admin/pending", tags=["analytics"], summary="Admin home: everything waiting for an action")
def admin_pending(admin=Depends(admin_user)):
    n = lambda sql, a=(): db.q1(sql, a)["n"]  # noqa: E731
    soon = (date.today() + timedelta(days=7)).isoformat()
    return {
        "releases_in_review": n("SELECT COUNT(*) n FROM releases WHERE status IN ('in_review','needs_documentation')"),
        "payout_requests": n("SELECT COUNT(*) n FROM withdrawals WHERE status IN ('requested','approved')"),
        "tickets_open": n("SELECT COUNT(*) n FROM tickets WHERE status IN ('open','sent','in_progress') AND type!='playlist_pitch'"),
        "pitches_new": n("SELECT COUNT(*) n FROM pitches WHERE status IN ('submitted','sent_to_distributor')"),
        "artists_without_payout": n("""SELECT COUNT(*) n FROM users u WHERE u.role='user' AND u.status='active'
                                       AND NOT EXISTS (SELECT 1 FROM payout_accounts p WHERE p.user_id=u.id)"""),
        "releasing_7_days": n("SELECT COUNT(*) n FROM releases WHERE status NOT IN ('draft','live','taken_down','rejected') "
                              "AND release_date BETWEEN date('now') AND ?", (soon,)),
        "drafts": n("SELECT COUNT(*) n FROM releases WHERE status='draft'"),
        "store_requests": n("SELECT COUNT(*) n FROM provider_events WHERE status IN ('open','artist_replied')"),
        "label_requests": n("SELECT COUNT(*) n FROM labels WHERE status='pending'"),
        "artist_replies": n("SELECT COUNT(*) n FROM provider_events WHERE status='artist_replied'"),
        "match_flags": n("""SELECT COUNT(DISTINCT t.release_id) n FROM track_matches m JOIN tracks t ON t.id=m.track_id
                            JOIN releases r ON r.id=t.release_id WHERE r.status='in_review'"""),
    }


SERIES_PRESETS = {"30d", "3m", "6m", "12m", "ytd", "all", "custom"}


def _add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    return date(d.year + y, m + 1, 1)


@app.get("/api/dashboard/series", tags=["analytics"], summary="Revenue and streams for a chosen date range")
def dashboard_series(range: str = Query("12m", max_length=10), start: Optional[str] = Query(None, alias="from", max_length=10),
                     end: Optional[str] = Query(None, alias="to", max_length=10), owner_id: Optional[int] = None,
                     user=Depends(current_user)):
    """Admin sees all artists (or one with owner_id); an artist account only ever sees its own numbers."""
    if range not in SERIES_PRESETS:
        raise HTTPException(422, "Unknown period")
    o = scope_owner(user, owner_id)
    w, a = ("owner_id=?", [o]) if o is not None else ("1=1", [])
    money_col = "gross_cents" if user["role"] == "admin" else "user_cents"
    bounds = db.q1(f"SELECT MIN(date) lo, MAX(date) hi FROM streams WHERE {w}", a) or {}  # nosec B608
    today = date.today()
    if range == "custom":
        try:
            d1, d2 = date.fromisoformat(start or ""), date.fromisoformat(end or "")
        except ValueError:
            raise HTTPException(422, "Pick a valid From and To date")
        if d1 > d2:
            raise HTTPException(422, "From date must be before To date")
        if (d2 - d1).days > 3700:
            raise HTTPException(422, "Please pick 10 years or less")
    else:
        d2 = today
        if range == "30d":
            d1 = today - timedelta(days=29)
        elif range == "ytd":
            d1 = date(today.year, 1, 1)
        elif range == "all":
            d1 = date.fromisoformat(bounds["lo"]) if bounds.get("lo") else today.replace(day=1)
        else:
            d1 = _add_months(today.replace(day=1), -(int(range[:-1]) - 1))
    daily = (d2 - d1).days <= 62
    key = "date" if daily else "substr(date,1,7)"
    rows = db.q(f"""SELECT {key} k, COALESCE(SUM({money_col}),0) revenue_cents, COALESCE(SUM(streams),0) streams
                   FROM streams WHERE {w} AND date BETWEEN ? AND ? GROUP BY k ORDER BY k""",
                a + [d1.isoformat(), d2.isoformat()])  # nosec B608
    have = {r["k"]: r for r in rows}
    points = []
    if daily:
        d = d1
        while d <= d2:
            r = have.get(d.isoformat()) or {}
            points.append({"key": d.isoformat(), "revenue_cents": r.get("revenue_cents", 0), "streams": r.get("streams", 0)})
            d += timedelta(days=1)
    else:
        m = d1.replace(day=1)
        while m <= d2:
            k = m.strftime("%Y-%m")
            r = have.get(k) or {}
            points.append({"key": k, "revenue_cents": r.get("revenue_cents", 0), "streams": r.get("streams", 0)})
            m = _add_months(m, 1)
    return {"range": range, "from": d1.isoformat(), "to": d2.isoformat(), "unit": "day" if daily else "month",
            "points": points, "totals": {"revenue_cents": sum(p["revenue_cents"] for p in points),
                                          "streams": sum(p["streams"] for p in points)},
            "data_from": bounds.get("lo"), "data_to": bounds.get("hi"), "partial_key": today.isoformat() if daily else today.strftime("%Y-%m")}


@app.get("/api/dashboard", tags=["analytics"])
def dashboard(user=Depends(current_user)):
    o = scope_owner(user)
    w, a = ("owner_id=?", [o]) if o is not None else ("1=1", [])
    money = "gross_cents" if o is None else "user_cents"
    k = db.q1(f"SELECT COALESCE(SUM(streams),0) streams, COALESCE(SUM({money}),0) revenue_cents FROM streams WHERE {w}", a)  # nosec B608
    rel = db.q1(f"""SELECT COUNT(*) n, SUM(status='live') live, SUM(status IN ('in_review','review_accepted','exported')) review,
                    SUM(status='draft') drafts FROM releases WHERE {w}""", a)  # nosec B608
    tracks = db.q1(f"SELECT COUNT(*) n FROM tracks t JOIN releases r ON r.id=t.release_id WHERE {w.replace('owner_id', 'r.owner_id')}", a)  # nosec B608
    last30 = db.q(f"""SELECT date, SUM(streams) streams, SUM({money}) revenue_cents FROM streams WHERE {w}
                      AND date >= date((SELECT MAX(date) FROM streams), '-29 day') GROUP BY date ORDER BY date""", a)  # nosec B608
    months = db.q(f"SELECT substr(date,1,7) month, SUM({money}) revenue_cents, SUM(streams) streams FROM streams WHERE {w} GROUP BY month ORDER BY month", a)  # nosec B608
    stores = db.q(f"SELECT store, SUM(streams) streams FROM streams WHERE {w} GROUP BY store ORDER BY streams DESC LIMIT 6", a)  # nosec B608
    for s in stores:
        s["name"] = V.STORE_NAMES.get(s["store"], s["store"])
    recent = [db.decode(r) for r in db.q(f"SELECT id, title, primary_artists, status, release_date, upc FROM releases WHERE {w} ORDER BY updated_at DESC, id DESC LIMIT 6", a)]  # nosec B608
    tickets_open = db.q1(f"SELECT COUNT(*) n FROM tickets WHERE status IN ('open','sent','in_progress') AND {w.replace('owner_id', 'user_id')}", a)["n"]  # nosec B608
    out = {"scope": "admin" if o is None else "user", "streams": k["streams"], "revenue_cents": k["revenue_cents"],
           "releases": rel["n"], "live": rel["live"] or 0, "in_review": rel["review"] or 0, "drafts": rel["drafts"] or 0,
           "tracks": tracks["n"], "last30": last30, "months": months, "stores": stores, "recent": recent,
           "tickets_open": tickets_open, "partner": distributor.connection_status()}
    # month-over-month change for the KPI cards
    mm = {m["month"]: m for m in months}
    this_m = date.today().strftime("%Y-%m")
    prev_m = (date.today().replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    def _chg(key):
        a_, b_ = (mm.get(this_m) or {}).get(key, 0), (mm.get(prev_m) or {}).get(key, 0)
        # compare month-to-date with the same number of days of last month
        days_now = date.today().day
        prev_days = (date.today().replace(day=1) - timedelta(days=1)).day
        b_scaled = b_ * min(days_now, prev_days) / prev_days if prev_days else 0
        return round((a_ - b_scaled) / b_scaled * 100, 1) if b_scaled else None
    out["months"] = months[-12:]
    out["revenue_change_pct"], out["streams_change_pct"] = _chg("revenue_cents"), _chg("streams")
    out["period"] = date.today().strftime("%b %Y")
    out["period_month"] = this_m
    for r in out["recent"]:
        r["owner_name"] = (db.q1("SELECT u.name FROM releases x JOIN users u ON u.id=x.owner_id WHERE x.id=?", (r["id"],)) or {}).get("name", "")
    if o is None:
        led = ledger_rows()
        out.update(users=len(led), admin_cents=sum(r["admin_cents"] for r in led),
                   owed_cents=sum(r["balance_cents"] for r in led), paid_cents=sum(r["paid_cents"] for r in led),
                   avg_cut_pct=round(sum(r["admin_cut_pct"] for r in led) / len(led), 1) if led else 0,
                   unpaid_users=sum(1 for r in led if r["balance_cents"] > 0),
                   top_users=sorted(led, key=lambda r: -r["gross_cents"])[:5])
    else:
        r = ledger_rows(o)[0]
        last = db.q1("SELECT amount_cents, paid_at FROM payouts WHERE user_id=? ORDER BY paid_at DESC, id DESC LIMIT 1", (o,))
        out.update(balance_cents=r["balance_cents"], paid_cents=r["paid_cents"], last_payout=last,
                   available_cents=max(r["balance_cents"] - pending_withdrawals(o), 0),
                   countries=db.q("""SELECT country, SUM(streams) streams, SUM(user_cents) revenue_cents FROM streams
                                     WHERE owner_id=? GROUP BY country ORDER BY streams DESC LIMIT 5""", (o,)),
                   songs=[db.decode(x) for x in db.q("""SELECT t.id, t.title, r.status, r.id release_id,
                                     COALESCE(SUM(s.streams),0) streams, COALESCE(SUM(s.user_cents),0) revenue_cents
                                     FROM tracks t JOIN releases r ON r.id=t.release_id
                                     LEFT JOIN streams s ON s.track_id=t.id
                                     WHERE r.owner_id=? GROUP BY t.id ORDER BY streams DESC, t.id DESC LIMIT 5""", (o,))],
                   payments=db.q("SELECT amount_cents, paid_at, method FROM payouts WHERE user_id=? ORDER BY paid_at DESC, id DESC LIMIT 4", (o,)))
    return out


# ====================================================================== integrations
@app.get("/api/partner/status", tags=["integrations"])
def tl_status(admin=Depends(admin_user)):
    return distributor.connection_status()


@app.get("/api/partner/connect", tags=["integrations"], summary="Admin: get the partner sign-in link (OAuth + PKCE)")
def tl_connect(admin=Depends(admin_user)):
    url, _ = distributor.authorize_url()
    return {"authorize_url": url, "credentials_configured": distributor.live_enabled()}


@app.get(config.DIST_CALLBACK_PATH, include_in_schema=False)
def tl_callback(code: str = "", state: str = "", error: str = ""):
    if error:
        return RedirectResponse(f"/#/integrations?partner=error&msg={error}")
    try:
        distributor.exchange_code(code, state)
    except Exception as e:
        return RedirectResponse(f"/#/integrations?partner=error&msg={type(e).__name__}")
    return RedirectResponse("/#/integrations?partner=connected")


@app.get("/api/api-keys", tags=["integrations"])
def list_keys(admin=Depends(admin_user)):
    return db.q("SELECT id, name, prefix, revoked, last_used_at, created_at FROM api_keys WHERE user_id=? ORDER BY id DESC",
                (admin["id"],))


@app.post("/api/api-keys", tags=["integrations"], status_code=201,
          summary="Admin: create an API key (shown once). Send it as X-API-Key.")
def create_key(body: KeyIn, admin=Depends(admin_user)):
    kid, key = new_api_key(admin["id"], body.name)
    db.audit(admin["id"], "apikey.create", str(kid))
    return {"id": kid, "name": body.name, "key": key, "note": "Copy it now — it is not shown again."}


@app.delete("/api/api-keys/{kid}", tags=["integrations"])
def revoke_key(kid: int, admin=Depends(admin_user)):
    db.ex("UPDATE api_keys SET revoked=1 WHERE id=? AND user_id=?", (kid, admin["id"]))
    return {"ok": True}


@app.get("/api/health", tags=["integrations"])
def health():
    return {"ok": True, "brand": branding.name(), "time": datetime.utcnow().isoformat() + "Z"}


# ====================================================================== bootstrap + static
def bootstrap():
    if not db.q1("SELECT id FROM users WHERE role='admin'"):
        pw = config.ADMIN_PASSWORD or secrets.token_urlsafe(12)
        db.ex("INSERT INTO users(email, name, password_hash, role) VALUES (?,?,?, 'admin')",
              (config.ADMIN_EMAIL, config.ADMIN_NAME, hash_password(pw)))
        if not config.ADMIN_PASSWORD:
            print(f"[{branding.name()}] Admin created: {config.ADMIN_EMAIL} — one-time password: {pw}  (change it)")
    db.ex("UPDATE users SET admin_cut_pct=100 WHERE role='admin'")  # the house catalog is 100% the admin's
    ensure_house_label()
    if config.DEMO_SEED and not db.q1("SELECT id FROM releases"):
        from .seed import seed_demo
        seed_demo()
    house = house_label()
    if house:  # older rows without a label id: attach to a matching label of the owner, else the house label
        for r in db.q("SELECT id, owner_id, label FROM releases WHERE label_id IS NULL"):
            lab = db.q1("SELECT id, name FROM labels WHERE (owner_id=? OR is_house=1) AND lower(name)=lower(?)",
                        (r["owner_id"], r["label"] or ""))
            lab = lab or house
            db.ex("UPDATE releases SET label_id=?, label=? WHERE id=?", (lab["id"], lab["name"], r["id"]))


# ====================================================================== notifications
NOTIFY_EMAIL_KIND = {  # in-app notification kind -> email preference category
    "user": {"returned": "releases", "info": "releases", "live": "releases", "approved": "releases", "store": "releases",
             "success": "releases", "action": "labels", "label": "labels", "payout": "payouts", "ticket": "tickets",
             "submitted": "releases", "match": "releases"},
    "admin": {"review": "admin_releases", "match": "admin_releases", "store": "admin_store", "reply": "admin_store",
              "action": "admin_labels", "label": "admin_labels", "payout": "admin_payouts", "ticket": "admin_tickets"},
}


def notify(user_id, rid, kind, title, body="", email_kind=None):
    """In-app notification + (if the person wants it) a branded email."""
    db.ex("INSERT INTO notifications(user_id, release_id, kind, title, body) VALUES (?,?,?,?,?)",
          (user_id, rid, kind, title[:200], (body or "")[:1000]))
    u = db.q1("SELECT role FROM users WHERE id=?", (user_id,))
    if not u:
        return
    ek = email_kind or NOTIFY_EMAIL_KIND["admin" if u["role"] == "admin" else "user"].get(kind)
    if ek:
        path = (f"/#/releases/{rid}" if rid else "/#/")
        try:
            emails.send(user_id, ek, title, body or title, "Open dashboard", path)
        except Exception:  # noqa: BLE001 - an email problem never blocks the action
            pass


def notify_admins(rid, kind, title, body="", email_kind=None):
    for a in db.q("SELECT id FROM users WHERE role='admin' AND status='active'"):
        notify(a["id"], rid, kind, title, body, email_kind)


@app.get("/api/notifications", tags=["analytics"], summary="My inbox: release results, returns and store messages")
def list_notifications(user=Depends(current_user)):
    rows = db.q("SELECT id, release_id, kind, title, body AS text, read_at, created_at FROM notifications WHERE user_id=? "
                "ORDER BY id DESC LIMIT 100", (user["id"],))
    return {"unread": sum(1 for r in rows if not r["read_at"]), "items": rows}


class ReadIn(BaseModel):
    ids: list[int] = Field(default_factory=list, max_length=500)


@app.post("/api/notifications/read", tags=["analytics"])
def read_notifications(body: ReadIn, user=Depends(current_user)):
    if body.ids:
        for i in body.ids:
            db.ex("UPDATE notifications SET read_at=datetime('now') WHERE id=? AND user_id=? AND read_at IS NULL", (i, user["id"]))
    else:
        db.ex("UPDATE notifications SET read_at=datetime('now') WHERE user_id=? AND read_at IS NULL", (user["id"],))
    return {"ok": True}


# ====================================================================== release delete / audio preview
@app.delete("/api/releases/{rid}", tags=["releases"], summary="Delete a draft that was never submitted")
def delete_release(rid: int, user=Depends(current_user)):
    rel = get_release_for(user, rid)
    if rel["status"] != "draft" or rel.get("submitted_at"):
        raise HTTPException(409, "Only drafts that were never submitted can be deleted")
    if db.q1("SELECT id FROM tickets WHERE release_id=? UNION SELECT id FROM pitches WHERE release_id=? "
             "UNION SELECT id FROM streams WHERE release_id=? LIMIT 1", (rid, rid, rid)):
        raise HTTPException(409, "This draft has tickets or pitches attached and cannot be deleted")
    with db.tx() as conn:
        conn.execute("DELETE FROM track_matches WHERE track_id IN (SELECT id FROM tracks WHERE release_id=?)", (rid,))
        conn.execute("DELETE FROM track_fingerprints WHERE track_id IN (SELECT id FROM tracks WHERE release_id=?)", (rid,))
        conn.execute("DELETE FROM status_history WHERE release_id=?", (rid,))
        conn.execute("DELETE FROM notifications WHERE release_id=?", (rid,))
        conn.execute("DELETE FROM tracks WHERE release_id=?", (rid,))
        conn.execute("DELETE FROM releases WHERE id=?", (rid,))
    d = config.UPLOAD_DIR / str(rid)
    if d.is_dir() and d.parent == config.UPLOAD_DIR:
        shutil.rmtree(d, ignore_errors=True)
    db.audit(user["id"], "release.delete", str(rid))
    return {"ok": True}


AUDIO_MIME = {"wav": "audio/wav", "flac": "audio/flac", "mp3": "audio/mpeg"}


@app.get("/api/releases/{rid}/tracks/{position}/audio", tags=["releases"], summary="Play the uploaded audio (owner or admin)")
def track_audio(rid: int, position: int, user=Depends(current_user)):
    get_release_for(user, rid)
    t = db.q1("SELECT audio_file, audio_format FROM tracks WHERE release_id=? AND position=?", (rid, position))
    if not t or not t["audio_file"]:
        raise HTTPException(404, "No audio")
    p = (config.DATA_DIR / t["audio_file"]).resolve()
    if not str(p).startswith(str(config.UPLOAD_DIR.resolve())) or not p.exists():
        raise HTTPException(404, "No audio")
    return FileResponse(p, media_type=AUDIO_MIME.get(t["audio_format"], "application/octet-stream"),
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
                                 "Content-Disposition": "inline"})


# ====================================================================== match check
def match_settings():
    def num(k, d):
        try:
            return float(get_setting(k, d))
        except ValueError:
            return float(d)
    return {"auto_reject": get_setting("match_auto_reject", "0") == "1", "min_pct": num("match_auto_pct", "30"),
            "min_sec": num("match_auto_sec", "20"), "available": matcher.available(),
            "worldwide_lookup": matcher.external_enabled()}


class MatchSettingsIn(BaseModel):
    auto_reject: bool = False
    min_pct: float = Field(30, ge=1, le=100)
    min_sec: float = Field(20, ge=3, le=600)


@app.get("/api/admin/match-settings", tags=["releases"])
def get_match_settings(admin=Depends(admin_user)):
    return match_settings()


@app.put("/api/admin/match-settings", tags=["releases"], summary="Admin: auto-return releases with strong matches")
def put_match_settings(body: MatchSettingsIn, admin=Depends(admin_user)):
    for k, v in (("match_auto_reject", "1" if body.auto_reject else "0"), ("match_auto_pct", str(body.min_pct)),
                 ("match_auto_sec", str(body.min_sec))):
        db.ex("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (k, v))
    db.audit(admin["id"], "settings", f"match auto={body.auto_reject} pct={body.min_pct} sec={body.min_sec}")
    return match_settings()


def _is_strong(m, ms):
    return m["coverage_pct"] >= ms["min_pct"] or m["matched_sec"] >= ms["min_sec"]


def auto_match_check(rid, user):
    """Run the match check on submit. With auto-return on, strong matches send the release straight back."""
    if not matcher.available():
        return
    matcher.check_release(rid)
    ms = match_settings()
    if not ms["auto_reject"]:
        return
    rep = matcher.release_report(rid)
    strong = {"tracks": [dict(t, matches=[m for m in t["matches"] if _is_strong(m, ms)]) for t in rep["tracks"]]}
    if not any(t["matches"] for t in strong["tracks"]):
        return
    rel = db.q1("SELECT owner_id, title FROM releases WHERE id=?", (rid,))
    summary = matcher.artist_summary(strong, rel["owner_id"])
    reason = matcher.reason_text(summary)
    set_status(rid, "rejected", reason, None)
    db.ex("UPDATE releases SET match_summary=? WHERE id=?", (json.dumps(summary), rid))
    notify(rel["owner_id"], rid, "returned", f"Returned: {rel['title']}", reason)
    notify_admins(rid, "match", f"Auto-returned (match found): {rel['title']}", reason)
    db.audit(None, "release.auto_return_match", str(rid))


@app.get("/api/releases/{rid}/match-report", tags=["releases"], summary="Admin: per-track match report with timestamps")
def match_report(rid: int, admin=Depends(admin_user)):
    get_release_for(admin, rid)
    rep = matcher.release_report(rid)
    best = matcher.strongest(rep)
    rel = db.q1("SELECT owner_id FROM releases WHERE id=?", (rid,))
    summary = matcher.artist_summary(rep, rel["owner_id"])
    rep["suggested_reason"] = matcher.reason_text(summary) if best else ""
    rep["settings"] = match_settings()
    return rep


@app.post("/api/releases/{rid}/match-check", tags=["releases"], summary="Admin: run the match check again now")
def run_match_check(rid: int, admin=Depends(admin_user)):
    get_release_for(admin, rid)
    if not matcher.available():
        raise HTTPException(503, "Match check is not available on this server right now")
    matcher.check_release(rid)
    return match_report(rid, admin)


# ====================================================================== store-side results (polled; no webhooks)
def _all_stores_live(rid, rejected=None):
    rel = db.decode(db.q1("SELECT stores, store_status FROM releases WHERE id=?", (rid,)))
    cur = rel.get("store_status") or {}
    rejected = rejected or {}
    out = {}
    for s_ in rel["stores"]:
        if s_ in rejected:
            out[s_] = {"state": "rejected", "message": distributor.plain_reason(rejected[s_].get("reason_code"))}
        elif (cur.get(s_) or {}).get("state") == "rejected" and not rejected:
            out[s_] = {"state": "live"}
        else:
            out[s_] = {"state": "live"}
    db.ex("UPDATE releases SET store_status=? WHERE id=?", (json.dumps(out), rid))


def _open_event(rid, kind, stores, code, raw):
    msg = distributor.plain_reason(code, raw)
    db.ex("UPDATE provider_events SET status='resolved', updated_at=datetime('now') WHERE release_id=? AND status!='resolved'", (rid,))
    eid = db.ex("INSERT INTO provider_events(release_id, kind, stores, reason_code, raw_message, message) VALUES (?,?,?,?,?,?)",
                (rid, kind, json.dumps(stores), code or "", raw or "", msg))
    return eid, msg


def apply_store_result(rid, res):
    """Apply one polled result. Returns a short word for logs/tests."""
    rel = db.decode(db.q1("SELECT * FROM releases WHERE id=?", (rid,)))
    state = res.get("state")
    if rel["status"] != "exported" or state == "processing":
        return "unchanged"
    names = lambda ids: ", ".join(V.STORE_NAMES.get(i, i) for i in ids)  # noqa: E731
    if state == "live":
        bad = {k: v for k, v in (res.get("stores") or {}).items() if v.get("state") == "rejected" and k in rel["stores"]}
        set_status(rid, "live", "live on stores" + (f" (not on {names(bad)})" if bad else ""), None)
        on_live(rid)
        _all_stores_live(rid, bad)
        db.ex("UPDATE provider_events SET status='resolved', updated_at=datetime('now') WHERE release_id=? AND status!='resolved'", (rid,))
        if bad:
            codes = {v.get("reason_code") for v in bad.values()}
            code = codes.pop() if len(codes) == 1 else "OTHER"
            eid, msg = _open_event(rid, "store_rejected", list(bad), code, "; ".join(v.get("message", "") for v in bad.values()))
            notify(rel["owner_id"], rid, "store", f"Live, but not on {names(bad)}: {rel['title']}",
                   f"{branding.name()} review team: {msg}")
            notify_admins(rid, "store", f"Store rejected {rel['title']} on {names(bad)}", msg)
        else:
            notify(rel["owner_id"], rid, "live", f"Live: {rel['title']}", "Your release is now live on the stores.")
        return "live"
    if state in ("rejected", "info_requested"):
        kind = "rejected" if state == "rejected" else "info_requested"
        eid, msg = _open_event(rid, kind, [], res.get("reason_code"), res.get("message", ""))
        new = "rejected" if kind == "rejected" else "needs_documentation"
        set_status(rid, new, f"{branding.name()} review team: {msg}", None)
        db.ex("UPDATE releases SET store_status=? WHERE id=?",
              (json.dumps({s_: {"state": "on_hold", "message": msg} for s_ in rel["stores"]}), rid))
        title = ("Returned by the review team: " if kind == "rejected" else "Review team needs information: ") + rel["title"]
        notify(rel["owner_id"], rid, "returned" if kind == "rejected" else "info", title, f"{branding.name()} review team: {msg}")
        notify_admins(rid, "store", ("Stores rejected " if kind == "rejected" else "Stores asked for information on ") + rel["title"],
                      msg + (f" (code {res.get('reason_code')})" if res.get("reason_code") else ""))
        return kind
    return "unchanged"


def poll_store_results():
    done = {}
    for r in db.q("SELECT id, partner_release_id FROM releases WHERE status='exported' AND partner_release_id!=''"):
        try:
            done[r["id"]] = apply_store_result(r["id"], distributor.fetch_release_status(r["partner_release_id"]))
        except Exception as e:  # noqa: BLE001 - one bad release must not stop the others
            done[r["id"]] = f"error: {type(e).__name__}"
    db.ex("INSERT INTO settings(key, value) VALUES ('store_poll_last', datetime('now')) ON CONFLICT(key) DO UPDATE SET value=excluded.value")
    return done


@app.post("/api/admin/store-results/poll", tags=["releases"], summary="Admin: check delivered releases for store results now")
def poll_now(admin=Depends(admin_user)):
    return {"checked": poll_store_results(), "last": get_setting("store_poll_last", "")}


class SimulateIn(BaseModel):
    outcome: str = Field(pattern="^(approve|reject|info|store_reject)$")
    reason_code: str = Field("OTHER", max_length=40)
    stores: list[str] = Field(default_factory=list, max_length=60)


@app.post("/api/admin/releases/{rid}/simulate-store-result", tags=["releases"],
          summary="Sample mode only: decide what the stores answer at the next check")
def simulate_store_result(rid: int, body: SimulateIn, admin=Depends(admin_user)):
    if distributor.live_enabled():
        raise HTTPException(409, "Only available in sample mode")
    rel = db.decode(get_release_for(admin, rid))
    if rel["status"] != "exported" or not rel.get("partner_release_id"):
        raise HTTPException(409, "Send the release to the stores first")
    code = body.reason_code.upper() if body.reason_code.upper() in distributor.REASONS else "OTHER"
    if body.outcome == "approve":
        script = {"state": "live", "stores": {}}
    elif body.outcome == "store_reject":
        stores = [s_ for s_ in body.stores if s_ in rel["stores"]]
        if not stores:
            raise HTTPException(422, "Pick at least one store of this release")
        script = {"state": "live", "stores": {s_: {"state": "rejected", "reason_code": code, "message": "sample"} for s_ in stores}}
    else:
        script = {"state": "rejected" if body.outcome == "reject" else "info_requested", "reason_code": code, "message": "sample"}
    distributor.mock_queue(rel["partner_release_id"], script)
    return {"queued": script["state"], "result": apply_store_result(rid, distributor.fetch_release_status(rel["partner_release_id"]))}


class ReplyIn(BaseModel):
    message: str = Field(min_length=5, max_length=2000)


@app.post("/api/releases/{rid}/reply", tags=["releases"], summary="Artist: answer the review team's request")
def artist_reply(rid: int, body: ReplyIn, user=Depends(current_user)):
    rel = get_release_for(user, rid)
    ev = db.q1("SELECT * FROM provider_events WHERE release_id=? AND status IN ('open','artist_replied') ORDER BY id DESC", (rid,))
    if not ev:
        raise HTTPException(409, "There is no open request on this release")
    db.ex("UPDATE provider_events SET artist_reply=?, status='artist_replied', updated_at=datetime('now') WHERE id=?",
          (body.message.strip(), ev["id"]))
    notify_admins(rid, "reply", f"Artist replied: {rel['title']}", body.message.strip()[:300])
    return {"ok": True}


class AnswerIn(BaseModel):
    message: str = Field(min_length=5, max_length=2000)


@app.post("/api/admin/store-requests/{eid}/answer", tags=["releases"], summary="Admin: send the answer back to the stores")
def admin_answer(eid: int, body: AnswerIn, admin=Depends(admin_user)):
    ev = db.q1("SELECT * FROM provider_events WHERE id=?", (eid,))
    if not ev or ev["status"] == "resolved":
        raise HTTPException(404, "Request not found")
    rel = db.decode(db.q1("SELECT * FROM releases WHERE id=?", (ev["release_id"],)))
    how = distributor.send_reply(rel.get("partner_release_id") or "", body.message.strip())
    if how == "ticket":
        tid = db.ex("INSERT INTO tickets(user_id, release_id, type, status, subject, body) VALUES (?,?,?,?,?,?)",
                    (admin["id"], rel["id"], "store_request", "open", f"Answer for release {rel['title']}", body.message.strip()))
    db.ex("UPDATE provider_events SET admin_answer=?, status='answered', updated_at=datetime('now') WHERE id=?", (body.message.strip(), eid))
    if rel["status"] == "needs_documentation":
        set_status(rel["id"], "exported", "answer sent to the stores", admin["id"])
        db.ex("UPDATE releases SET store_status=? WHERE id=?", (json.dumps({s_: {"state": "delivering"} for s_ in rel["stores"]}), rel["id"]))
    notify(rel["owner_id"], rel["id"], "info", f"Your answer was sent: {rel['title']}",
           f"{branding.name()} review team received your answer and sent it to the stores.")
    return {"ok": True, "sent_by": how}


@app.get("/api/admin/store-requests", tags=["releases"], summary="Admin: open store-side rejections and requests")
def list_store_requests(admin=Depends(admin_user)):
    rows = db.q("""SELECT e.*, r.title, r.status AS release_status, u.name AS owner_name FROM provider_events e
                   JOIN releases r ON r.id=e.release_id JOIN users u ON u.id=r.owner_id
                   WHERE e.status!='resolved' ORDER BY e.id DESC""")
    return [db.decode(r) for r in rows]


def _poll_loop():
    import time as _t
    while True:
        try:
            sec = int(os.environ.get("DSP_STORE_POLL_SEC", "900"))
        except ValueError:
            sec = 900
        if sec <= 0:
            return
        _t.sleep(sec)
        try:
            poll_store_results()
        except Exception:  # noqa: BLE001
            pass
        try:
            retry_waiting_profiles()
        except Exception:  # noqa: BLE001
            pass


@app.on_event("startup")
def _startup():
    config.UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    bootstrap()
    threading.Thread(target=_poll_loop, daemon=True).start()


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")



# ====================================================================== smart links (promotion page per release)
class SmartLinkIn(BaseModel):
    slug: Optional[str] = Field(None, max_length=40)
    enabled: Optional[bool] = None
    links: Optional[Dict[str, str]] = None
    hidden: Optional[List[str]] = None


def _public_base(request: Request):
    # Smart links live on the artist/public address, never the admin address.
    if config.APP_HOSTS:
        return config.PUBLIC_BASE_URL.rstrip("/") if config.PUBLIC_BASE_URL_SET else f"https://{config.APP_HOSTS[0]}"
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or ""
    if not re.fullmatch(r"[A-Za-z0-9.\-]+(:\d+)?", host):
        return config.PUBLIC_BASE_URL.rstrip("/")
    proto = request.headers.get("x-forwarded-proto") or ("http" if host.startswith(("127.0.0.1", "localhost")) else "https")
    return f"{'https' if proto == 'https' else 'http'}://{host}"


def _sl_for(user, rid):
    rel = get_release_for(user, rid)
    row = smartlinks.ensure(rid)
    if not row:
        raise HTTPException(409, "The promotion link is ready once the release is approved for the stores")
    return rel, row


@app.get("/api/smart-links", tags=["releases"], summary="Promotion links for my live / upcoming releases (admin: all)")
def list_smart_links(request: Request, user=Depends(current_user)):
    if user["role"] == "admin":
        rels = db.q("SELECT r.*, u.name AS owner_name FROM releases r JOIN users u ON u.id=r.owner_id WHERE r.status IN ('live','exported','review_accepted') ORDER BY r.release_date DESC, r.id DESC")
    else:
        rels = db.q("SELECT * FROM releases WHERE owner_id=? AND status IN ('live','exported','review_accepted') ORDER BY release_date DESC, id DESC", (user["id"],))
    base, out = _public_base(request), []
    for r in rels:
        r = db.decode(r)
        row = smartlinks.ensure(r["id"])
        if row:
            o = smartlinks.out(row, r, base)
            if user["role"] == "admin":
                o["owner_name"] = r.get("owner_name", "")
            out.append(o)
    return out


@app.get("/api/releases/{rid}/smart-link", tags=["releases"])
def get_smart_link(rid: int, request: Request, user=Depends(current_user)):
    rel, row = _sl_for(user, rid)
    return smartlinks.out(row, db.decode(db.q1("SELECT * FROM releases WHERE id=?", (rid,))), _public_base(request))


@app.patch("/api/releases/{rid}/smart-link", tags=["releases"], summary="Change the short link, switch it on/off, or set store links")
def patch_smart_link(rid: int, body: SmartLinkIn, request: Request, user=Depends(current_user)):
    rel, row = _sl_for(user, rid)
    rel = db.decode(db.q1("SELECT * FROM releases WHERE id=?", (rid,)))
    if body.slug is not None:
        slug = body.slug.strip().lower()
        if not smartlinks.SLUG_RE.match(slug) or "--" in slug or slug in smartlinks.RESERVED:
            raise HTTPException(422, "Short link: 3–40 letters, numbers or dashes (no spaces)")
        if db.q1("SELECT id FROM smart_links WHERE slug=? AND id!=?", (slug, row["id"])):
            raise HTTPException(409, "That short link is already taken — try another")
        db.ex("UPDATE smart_links SET slug=?, updated_at=datetime('now') WHERE id=?", (slug, row["id"]))
    if body.enabled is not None:
        db.ex("UPDATE smart_links SET enabled=? WHERE id=?", (1 if body.enabled else 0, row["id"]))
    if body.links is not None:
        clean = {}
        for s_, u in list(body.links.items())[:40]:
            if s_ not in smartlinks.HOSTS or s_ not in (rel.get("stores") or []):
                raise HTTPException(422, "Unknown store for this release")
            try:
                v = smartlinks.check_url(s_, u)
            except ValueError as e:
                raise HTTPException(422, str(e))
            if v:
                clean[s_] = v
        db.ex("UPDATE smart_links SET links=?, updated_at=datetime('now') WHERE id=?", (json.dumps(clean), row["id"]))
    if body.hidden is not None:
        hid = [h for h in body.hidden[:40] if h in smartlinks.HOSTS]
        db.ex("UPDATE smart_links SET hidden=? WHERE id=?", (json.dumps(hid), row["id"]))
    db.audit(user["id"], "smart_link.update", f"release {rid}")
    return get_smart_link(rid, request, user)


@app.get("/api/releases/{rid}/smart-link/qr.svg", tags=["releases"], summary="QR code for the promotion link")
def smart_link_qr(rid: int, request: Request, user=Depends(current_user)):
    import qrcode
    import qrcode.image.svg
    _rel, row = _sl_for(user, rid)
    img = qrcode.make(f"{_public_base(request)}/l/{row['slug']}", image_factory=qrcode.image.svg.SvgPathFillImage, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml",
                    headers={"Content-Disposition": f'inline; filename="{row["slug"]}-qr.svg"'})


def _public_link(slug, request):
    if not smartlinks.SLUG_RE.match(slug or ""):
        return None, None
    if not smartlinks.allow(client_ip(request), "sl"):
        raise HTTPException(429, "Too many requests — please wait a minute")
    row = db.q1("SELECT * FROM smart_links WHERE slug=? AND enabled=1", (slug,))
    if not row:
        return None, None
    rel = db.decode(db.q1("SELECT * FROM releases WHERE id=?", (row["release_id"],)))
    if not rel or not smartlinks.eligible(rel):
        return None, None
    return row, rel


@app.get("/l/{slug}", include_in_schema=False, response_class=HTMLResponse)
def public_smart_link(slug: str, request: Request):
    row, rel = _public_link(slug, request)
    if not row:
        return HTMLResponse(smartlinks.not_found_html(), status_code=404)
    if smartlinks.first_time(client_ip(request), ("v", row["id"])):
        smartlinks.count_view(row["id"])
    link = smartlinks.out(row, rel)
    resp = HTMLResponse(smartlinks.render(link, rel, f"{_public_base(request)}/l/{row['slug']}"))
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/l/{slug}/go/{store}", include_in_schema=False)
def public_smart_go(slug: str, store: str, request: Request):
    row, rel = _public_link(slug, request)
    if not row or smartlinks.eligible(rel) != "live":
        return HTMLResponse(smartlinks.not_found_html(), status_code=404)
    link = smartlinks.out(row, rel)
    target = next((s["url"] for s in link["stores"] if s["id"] == store and not s["hidden"]), None)
    if not target:
        return HTMLResponse(smartlinks.not_found_html(), status_code=404)
    if smartlinks.first_time(client_ip(request), ("c", row["id"], store), seconds=600):
        smartlinks.count_click(row["id"], store)
    return RedirectResponse(target, status_code=302, headers={"Cache-Control": "no-store"})


@app.get("/l/{slug}/cover.jpg", include_in_schema=False)
def public_smart_cover(slug: str, request: Request):
    row, rel = _public_link(slug, request)
    p = config.UPLOAD_DIR / str(rel["id"]) / "cover_thumb.jpg" if row else None
    if not p or not p.exists():
        raise HTTPException(404, "Not found")
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})


UI_DIR = config.BASE_DIR / "app" / "ui"


@app.get("/ui/admin.js", include_in_schema=False)
def admin_bundle(admin=Depends(admin_user)):
    """The admin dashboard code is only ever sent to a signed-in admin."""
    return FileResponse(UI_DIR / "admin.js", media_type="text/javascript", headers={"Cache-Control": "no-store"})


@app.get("/openapi.json", include_in_schema=False)
def openapi_admin(admin=Depends(admin_user)):
    return JSONResponse(app.openapi())


@app.get("/docs", include_in_schema=False)
def docs_admin(admin=Depends(admin_user)):
    from fastapi.openapi.docs import get_swagger_ui_html
    return get_swagger_ui_html(openapi_url="/openapi.json", title=f"{branding.name()} API")


# ====================================================================== branding (white-label)
@app.get("/api/branding", tags=["branding"], summary="Public brand: name, logo, colours (used by the sign-in page)")
def public_branding():
    return branding.get()


@app.get("/brand/{kind}", include_in_schema=False)
def brand_asset(kind: str):
    f = branding.image_file(kind) if kind in branding.KINDS else None
    if not f:
        raise HTTPException(404, "Not found")
    path, media = f
    return FileResponse(path, media_type=media, headers={"Cache-Control": "public, max-age=300",
                                                         "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'"})


class BrandingIn(BaseModel):
    name: Optional[str] = Field(default=None, max_length=60)
    tagline: Optional[str] = Field(default=None, max_length=120)
    color1: Optional[str] = Field(default=None, max_length=7)
    color2: Optional[str] = Field(default=None, max_length=7)
    support_email: Optional[str] = Field(default=None, max_length=200)


@app.put("/api/admin/branding", tags=["branding"], summary="Admin: company name, tagline, colours, support email")
def admin_branding(body: BrandingIn, admin=Depends(admin_user)):
    try:
        out = branding.update(body.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0] if isinstance(e.args[0], list) else [str(e)]})
    db.audit(admin["id"], "branding.update", out["name"])
    return out


@app.post("/api/admin/branding/{kind}", tags=["branding"], summary="Admin: upload the logo or favicon (PNG, JPG, WEBP or SVG)")
async def admin_branding_upload(kind: str, file: UploadFile = File(...), admin=Depends(admin_user)):
    if kind not in branding.KINDS:
        raise HTTPException(404, "Unknown image")
    raw = await file.read(branding.MAX_BYTES[kind] + 1)
    try:
        out = branding.save_image(kind, raw, file.filename or "")
    except ValueError as e:
        raise HTTPException(422, {"errors": [str(e)]})
    db.audit(admin["id"], f"branding.{kind}", file.filename or "")
    return out


@app.delete("/api/admin/branding/{kind}", tags=["branding"])
def admin_branding_remove(kind: str, admin=Depends(admin_user)):
    if kind not in branding.KINDS:
        raise HTTPException(404, "Unknown image")
    db.audit(admin["id"], f"branding.{kind}.remove")
    return branding.remove_image(kind)


# ====================================================================== email notifications
def send_welcome(uid):
    tok, _exp = mint_setup_token(uid, 72, None)
    emails.send(uid, "account", f"Welcome to {branding.name()}",
                "Your account is ready. Use the button below to choose your password (the link works for 72 hours).\n\n"
                "After that you can sign in any time with your email address.",
                "Choose my password", f"/#/setup?token={tok}")


@app.get("/api/me/email-prefs", tags=["notifications"], summary="My email notification choices")
def my_email_prefs(user=Depends(current_user)):
    return {"items": emails.prefs(user), "mail": {"mode": emails.mail_status()["mode"]}}


@app.put("/api/me/email-prefs", tags=["notifications"])
def set_my_email_prefs(body: Dict[str, bool] = Body(...), user=Depends(current_user)):
    try:
        return {"items": emails.set_prefs(user, body)}
    except ValueError as e:
        raise HTTPException(422, {"errors": e.args[0]})


@app.get("/api/admin/email-log", tags=["notifications"], summary="Admin: every email the portal sent or queued")
def admin_email_log(status: Optional[str] = None, limit: int = Query(100, ge=1, le=500), admin=Depends(admin_user)):
    sql, args = "SELECT id, user_id, kind, to_addr, subject, body, status, detail, created_at FROM outbox", []
    if status:
        sql += " WHERE status=?"
        args.append(status)
    rows = db.q(sql + " ORDER BY id DESC LIMIT ?", args + [limit])
    for r in rows:   # the partner mailbox address stays a server secret
        if config.DIST_SUPPORT_EMAIL and r.get("to_addr") == config.DIST_SUPPORT_EMAIL:
            r["to_addr"] = "partner support (server setting)"
    return {"mail": emails.mail_status(), "items": rows}


@app.post("/api/admin/email-test", tags=["notifications"], summary="Admin: send a test email to yourself")
def admin_email_test(admin=Depends(admin_user)):
    st = emails.send(admin["id"], "account", "Test email",
                     "This is a test email from your dashboard. If you can read this, email sending works.", force=True)
    return {"status": st, "to": admin["email"], "mail": emails.mail_status()}


# ====================================================================== forgot password
RESET_MINUTES = 30
NEUTRAL_RESET = "If an account exists for that email, we have sent a link to reset the password. It works for 30 minutes."


class ForgotIn(BaseModel):
    email: str = Field(max_length=200)


@app.post("/api/auth/forgot", tags=["auth"], summary="Email a one-time password reset link (same answer for every email)")
def forgot_password(body: ForgotIn, request: Request):
    email, ip = body.email.strip().lower()[:200], client_ip(request)
    since = (datetime.utcnow() - timedelta(hours=1)).strftime("%Y-%m-%d %H:%M:%S")
    c = db.q1("SELECT SUM(email=?) e, SUM(ip=?) i FROM reset_requests WHERE created_at >= ?", (email, ip, since))
    if (c["e"] or 0) >= 3 or (c["i"] or 0) >= 10:
        raise HTTPException(429, "Too many reset requests. Try again in an hour.")
    db.ex("INSERT INTO reset_requests(email, ip) VALUES (?,?)", (email, ip[:64]))
    db.ex("DELETE FROM reset_requests WHERE created_at < datetime('now', '-2 days')")
    u = db.q1("SELECT id, status FROM users WHERE lower(email)=?", (email,))
    if u and u["status"] == "active":
        db.ex("DELETE FROM setup_tokens WHERE user_id=? AND used_at IS NULL AND purpose='reset'", (u["id"],))
        tok, _exp = mint_setup_token(u["id"], minutes=RESET_MINUTES, purpose="reset")
        emails.send(u["id"], "account", "Reset your password",
                    "Someone asked to reset the password for your account. Use the button below to choose a new password. "
                    f"The link works once, for {RESET_MINUTES} minutes.\n\nIf you did not ask for this, you can ignore this email; "
                    "your password stays the same.", "Reset password", f"/#/reset?token={tok}")
        db.audit(u["id"], "password.forgot", ip)
    else:
        burn_time("x" * 12)  # similar timing whether or not the account exists
    return {"ok": True, "message": NEUTRAL_RESET}


# ====================================================================== languages + reference lists
@app.get("/api/i18n/languages", tags=["i18n"], summary="All world languages (ISO 639-1) with native names; which have a translation")
def i18n_languages():
    return {"default": i18n.default_language(), "items": i18n.languages()}


@app.get("/api/i18n/{code}", tags=["i18n"], summary="UI translation for a language (English is used where a string is missing)")
def i18n_bundle(code: str):
    return JSONResponse(i18n.bundle(code), headers={"Cache-Control": "public, max-age=300"})


class LangIn(BaseModel):
    language: str = Field(max_length=12)


@app.put("/api/me/language", tags=["i18n"], summary="Choose my dashboard language")
def set_my_language(body: LangIn, user=Depends(current_user)):
    code = body.language.strip()
    if code and not i18n.valid(code):
        raise HTTPException(422, "Unknown language")
    db.ex("UPDATE users SET language=? WHERE id=?", (code, user["id"]))
    return {"language": code or i18n.default_language()}


class CountryIn(BaseModel):
    country: str = Field(max_length=2)


@app.put("/api/me/country", tags=["i18n"], summary="Set my country")
def set_my_country(body: CountryIn, user=Depends(current_user)):
    cc = body.country.strip().upper()
    if cc and cc not in V.ISO2:
        raise HTTPException(422, "Unknown country")
    db.ex("UPDATE users SET country=? WHERE id=?", (cc, user["id"]))
    return {"country": cc}


@app.put("/api/admin/language", tags=["i18n"], summary="Admin: default dashboard language for everyone")
def set_default_language(body: LangIn, admin=Depends(admin_user)):
    if not i18n.valid(body.language):
        raise HTTPException(422, "Unknown language")
    db.ex("INSERT INTO settings(key, value) VALUES ('default_language', ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
          (body.language,))
    return {"default": body.language}


@app.get("/", include_in_schema=False, response_class=HTMLResponse)
def index():
    tpl = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(branding.index_html(tpl), headers={"Cache-Control": "no-cache"})
