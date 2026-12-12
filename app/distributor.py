"""Distribution partner API client (provider-neutral; all endpoints come from server-side env).

Modes
-----
mock        : default. No network. Deterministic sample data so the whole portal can be tested now.
sandbox     : partner sandbox API (needs DIST_API_BASE, DIST_AUTHORIZE_URL, DIST_TOKEN_URL,
              DIST_CLIENT_ID/SECRET + DSP_TOKEN_KEY env vars, kept in the server-only .env file)
production  : partner production API (same variables, production values)

Endpoints used (relative to DIST_API_BASE):
  GET  /v1/me, GET /v1/releases
  PATCH /v1/releases/{id}/metadata          (coverFileKey / coverUrl ...)
  POST /v1/releases/{id}/tracks/upload-url, PUT /v1/releases/{id}/tracks
  POST /v1/releases/{id}/artwork/upload-url
  GET  /v1/publishing/eligibility, POST /v1/publishing/registrations
Paths marked VERIFY below follow the partner API reference; confirm them against your sandbox
app before relying on them in production.
"""
import base64
import hashlib
import json
import random
import secrets
import time
from datetime import date, timedelta
from urllib.parse import urlencode

from . import config, db

PATHS = {
    "me": ("GET", "/me"),
    "list_releases": ("GET", "/releases"),
    "create_release": ("POST", "/releases"),                       # VERIFY
    "get_release": ("GET", "/releases/{id}"),                       # VERIFY
    "update_metadata": ("PATCH", "/releases/{id}/metadata"),
    "update_delivery": ("PATCH", "/releases/{id}/delivery"),        # VERIFY (stores/territories)
    "replace_tracks": ("PUT", "/releases/{id}/tracks"),
    "track_upload_url": ("POST", "/releases/{id}/tracks/upload-url"),
    "artwork_upload_url": ("POST", "/releases/{id}/artwork/upload-url"),
    "submit_release": ("POST", "/releases/{id}/submit"),            # VERIFY
    "takedown_release": ("POST", "/releases/{id}/takedown"),        # VERIFY
    "validate_codes": ("POST", "/releases/validate-codes"),         # VERIFY
    "sales_releases": ("GET", "/sales/releases"),                   # VERIFY
    "sales_channels": ("GET", "/sales/channels"),                   # VERIFY
    "sales_territories": ("GET", "/sales/territories"),             # VERIFY
    "analytics_daily": ("GET", "/analytics/daily"),                 # VERIFY
    "publishing_eligibility": ("GET", "/publishing/eligibility"),
    "publishing_register": ("POST", "/publishing/registrations"),
    "platforms": ("GET", "/reference/platforms"),                   # VERIFY
    "artist_profile_search": ("GET", "/preferences/artists/search"), # VERIFY (platform=spotify|apple|youtube|audiomack, q=)
    "artist_preferences": ("GET", "/preferences/artists/{id}"),      # VERIFY (linked store profiles)
    "release_links": ("GET", "/releases/{id}/links"),                # VERIFY (store URLs once live)
    "release_status": ("GET", "/releases/{id}/status"),              # VERIFY: no webhooks, so we poll this
    "release_reply": ("POST", "/releases/{id}/messages"),            # VERIFY: may not exist -> email ticket fallback
}

PROFILE_PLATFORMS = ["spotify", "apple_music", "youtube", "audiomack"]
PROFILE_URL = {
    "spotify": "https://open.spotify.com/artist/{id}",
    "apple_music": "https://music.apple.com/artist/{id}",
    "youtube": "https://www.youtube.com/channel/{id}",
    "audiomack": "https://audiomack.com/{id}",
}

def ensure_table():
    db.get_conn().execute(
        """CREATE TABLE IF NOT EXISTS partner_connection (
             id INTEGER PRIMARY KEY CHECK(id=1),
             enc_access TEXT, enc_refresh TEXT, expires_at INTEGER, account_name TEXT, connected_at TEXT)"""
    )


def live_enabled():
    return config.DIST_MODE in ("sandbox", "production") and bool(
        config.DIST_CLIENT_ID and config.DIST_CLIENT_SECRET)


def mode():
    if config.DIST_MODE in ("sandbox", "production") and not live_enabled():
        return "mock (credentials not set)"
    return config.DIST_MODE if live_enabled() else "mock"


# ---------------------------------------------------------------- token crypto
def _fernet():
    import os
    from cryptography.fernet import Fernet
    key = os.environ.get("DSP_TOKEN_KEY", "")
    if not key:
        raise RuntimeError("Set DSP_TOKEN_KEY (Fernet key) before connecting the distribution partner")
    return Fernet(key.encode())


def _save_tokens(tok, account_name=None):
    ensure_table()
    f = _fernet()
    exp = int(time.time()) + int(tok.get("expires_in", 1296000)) - 300
    db.ex(
        """INSERT INTO partner_connection(id, enc_access, enc_refresh, expires_at, account_name, connected_at)
           VALUES (1,?,?,?,?,datetime('now'))
           ON CONFLICT(id) DO UPDATE SET enc_access=excluded.enc_access, enc_refresh=excluded.enc_refresh,
             expires_at=excluded.expires_at, account_name=COALESCE(excluded.account_name, account_name)""",
        (f.encrypt(tok["access_token"].encode()).decode(),
         f.encrypt(tok.get("refresh_token", "").encode()).decode(), exp, account_name),
    )


def connection_status():
    ensure_table()
    row = db.q1("SELECT account_name, connected_at, expires_at FROM partner_connection WHERE id=1")
    return {
        "mode": mode(),
        "credentials_configured": live_enabled(),
        "connected": bool(row),
        "account_name": row["account_name"] if row else None,
        "connected_at": row["connected_at"] if row else None,
        "support_email_set": bool(support_email()),
    }


# ---------------------------------------------------------------- OAuth (PKCE + confidential)
def authorize_url():
    verifier = secrets.token_urlsafe(64)[:96]
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(24)
    db.ex("INSERT INTO oauth_state(state, code_verifier) VALUES (?,?)", (state, verifier))
    params = {
        "client_id": config.DIST_CLIENT_ID or "CLIENT_ID_NOT_SET",
        "redirect_uri": config.DIST_REDIRECT_URI,
        "response_type": "code",
        "scope": config.DIST_SCOPES,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return config.DIST_AUTHORIZE_URL + "?" + urlencode(params), state


def exchange_code(code, state):
    import httpx
    row = db.q1("SELECT code_verifier FROM oauth_state WHERE state=?", (state,))
    if not row:
        raise ValueError("Unknown or expired OAuth state")
    db.ex("DELETE FROM oauth_state WHERE state=?", (state,))
    if not live_enabled():
        raise RuntimeError("Distribution partner credentials are not configured")
    r = httpx.post(config.DIST_TOKEN_URL, data={
        "grant_type": "authorization_code", "client_id": config.DIST_CLIENT_ID,
        "client_secret": config.DIST_CLIENT_SECRET, "redirect_uri": config.DIST_REDIRECT_URI,
        "code": code, "code_verifier": row["code_verifier"]}, timeout=30)
    r.raise_for_status()
    tok = r.json()
    _save_tokens(tok)
    me = Client().call("me")
    name = (me.get("data") or me).get("name") if isinstance(me, dict) else None
    db.ex("UPDATE partner_connection SET account_name=? WHERE id=1", (name,))
    return True


def _access_token():
    ensure_table()
    row = db.q1("SELECT * FROM partner_connection WHERE id=1")
    if not row:
        raise RuntimeError("Distribution partner account not connected")
    f = _fernet()
    if row["expires_at"] < time.time():
        import httpx
        refresh = f.decrypt(row["enc_refresh"].encode()).decode()
        r = httpx.post(config.DIST_TOKEN_URL, data={
            "grant_type": "refresh_token", "client_id": config.DIST_CLIENT_ID,
            "client_secret": config.DIST_CLIENT_SECRET, "refresh_token": refresh}, timeout=30)
        r.raise_for_status()
        _save_tokens(r.json())
        row = db.q1("SELECT * FROM partner_connection WHERE id=1")
    return f.decrypt(row["enc_access"].encode()).decode()


class DistributorError(Exception):
    def __init__(self, status, message):
        super().__init__(f"Distribution partner {status}: {message}")
        self.status, self.message = status, message


class Client:
    """Thin REST wrapper. Respects the free plan's 60 req/min by spacing calls."""
    _last = 0.0

    def call(self, name, path_args=None, json_body=None, params=None):
        import httpx
        method, path = PATHS[name]
        path = path.format(**(path_args or {}))
        wait = 1.05 - (time.time() - Client._last)
        if wait > 0:
            time.sleep(wait)
        Client._last = time.time()
        r = httpx.request(method, config.DIST_API_BASE + path, json=json_body, params=params,
                          headers={"Authorization": "Bearer " + _access_token(), "Accept": "application/json"},
                          timeout=60)
        if r.status_code == 429:
            raise DistributorError(429, "Rate limited / monthly quota reached — stop and retry later")
        if r.status_code >= 400:
            try:
                msg = r.json().get("message", r.text)
            except ValueError:
                msg = r.text
            raise DistributorError(r.status_code, msg)
        return r.json() if r.content else {}


# ---------------------------------------------------------------- high level operations
def push_release(release, tracks, submit=False):
    """Create/update the release with the distribution partner. Only submits for delivery when submit=True
    (that happens when the admin approves, never directly from the artist). Returns the partner release id."""
    if not live_enabled():
        return release.get("partner_release_id") or f"MOCK-{release['id']:06d}"
    c = Client()
    rid = release.get("partner_release_id")
    payload = to_partner_metadata(release)
    if not rid:
        created = c.call("create_release", json_body=payload)
        rid = str((created.get("data") or created).get("id"))
    else:
        c.call("update_metadata", {"id": rid}, payload)
    c.call("update_delivery", {"id": rid}, {
        # VERIFY key names against the distribution partner API reference once the sandbox app is approved.
        "platforms": release["stores"],
        "territories": [] if release["territories"] == ["WORLD"] else release["territories"],
        "youtube": bool(release.get("youtube_content_id")),     # research notes: "youtube" delivery flag
        "facebook": bool(release.get("facebook_content_id"))})  # research notes: "facebook" delivery flag
    c.call("replace_tracks", {"id": rid}, {"tracks": [to_partner_track(t) for t in tracks]})
    if submit:
        c.call("submit_release", {"id": rid})
    return rid


def deliver_release(release, tracks):
    """Admin approved: send the release to the stores."""
    return push_release(release, tracks, submit=True)


# ---------------------------------------------------------------- store-side review results (polled)
# The provider has no webhooks, so the portal polls each delivered release. In mock mode a simulator
# answers instead. Everything marked VERIFY must be confirmed against the sandbox before going live.
REASONS = {  # provider reason code -> plain words for artists. VERIFY codes against real responses.
    "ARTWORK_TEXT": "The cover art has text, a logo or a website address that stores do not allow.",
    "ARTWORK_QUALITY": "The cover art is blurry or low quality. Please upload a sharp 3000×3000 image.",
    "METADATA_FORMAT": "Some titles or artist names are not formatted the way stores require (for example ALL CAPS, extra words or emojis).",
    "ARTIST_MISMATCH": "The artist name does not match the artist profile on the store.",
    "RIGHTS_PROOF": "Please send proof that you own the rights to this recording (for example a licence, contract or project files).",
    "SAMPLE_CLEARANCE": "The recording seems to contain a sample. Please send the sample licence.",
    "DUPLICATE": "This recording is already available on the stores under another release.",
    "GENERIC_CONTENT": "Stores did not accept this release as it looks like generic or repeated content.",
    "OTHER": "The stores need a change before this release can go live.",
}


def plain_reason(code, raw=""):
    return REASONS.get((code or "").upper(), REASONS["OTHER"])


def _mock_key(pid):
    return f"mock_provider:{pid}"


def mock_queue(pid, script):
    """Mock only: tell the simulator what the stores answer at the next status check."""
    db.ex("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
          (_mock_key(pid), json.dumps(script)))


def fetch_release_status(pid):
    """Return {"state": processing|live|rejected|info_requested, "reason_code", "message",
    "stores": {store_id: {"state": live|rejected, "reason_code", "message"}}}."""
    if not live_enabled():
        row = db.q1("SELECT value FROM settings WHERE key=?", (_mock_key(pid),))
        if not row:
            return {"state": "processing", "stores": {}}
        db.ex("DELETE FROM settings WHERE key=?", (_mock_key(pid),))
        return json.loads(row["value"])
    data = Client().call("release_status", {"id": pid})
    d = data.get("data") or data
    # VERIFY all field names below against the sandbox response.
    state = {"approved": "live", "live": "live", "delivered": "live", "rejected": "rejected",
             "action_required": "info_requested", "needs_info": "info_requested"}.get(str(d.get("status", "")).lower(), "processing")
    stores = {}
    for p in d.get("platforms") or []:
        st = str(p.get("status", "")).lower()
        if st in ("rejected", "failed"):
            stores[p.get("id") or p.get("platform")] = {"state": "rejected", "reason_code": p.get("reason_code", ""),
                                                      "message": p.get("reason", "")}
        elif st in ("live", "delivered"):
            stores[p.get("id") or p.get("platform")] = {"state": "live"}
    return {"state": state, "reason_code": d.get("reason_code", ""), "message": d.get("reason", ""), "stores": stores}


def send_reply(pid, message):
    """Forward the admin's answer to the provider. Returns 'sent', or 'ticket' when the API has no endpoint."""
    if not live_enabled():
        return "sent"
    try:
        Client().call("release_reply", {"id": pid}, {"message": message})   # VERIFY endpoint exists
        return "sent"
    except DistributorError:
        return "ticket"


def _line(sym, r):
    year = (r.get("original_release_date") or r.get("release_date") or "")[:4]
    return f"{sym} {year} {r.get('label') or ''}".replace("  ", " ").strip()


def to_partner_metadata(r):
    # Field names follow the API reference seen 2026-12-11; VERIFY exact keys in sandbox.
    return {
        "title": r["title"], "version": r.get("version") or None, "type": r.get("release_type"),
        "primaryArtists": r.get("primary_artists"), "featuredArtists": r.get("featured_artists"),
        # The release's chosen label (artists' own label or the house label). VERIFY exact key in sandbox:
        # the reference shows "label"; some distributor APIs use "labelName" / "recordLabel".
        "label": r.get("label"), "genre": r.get("genre"), "subgenre": r.get("subgenre") or None,
        "language": r.get("language"), "releaseDate": r.get("release_date"),
        "releaseTime": r.get("release_time") or None, "timezone": r.get("timezone") or None,
        "originalReleaseDate": r.get("original_release_date") or None,
        "preorder": bool(r.get("preorder_enabled")), "preorderDate": r.get("preorder_date") or None,
        # ℗ / © lines default to "℗ <year> <Label>" (set when the release is saved). VERIFY: key names
        # ("pLine"/"cLine" vs "pline"/"copyrightP") and whether year + holder are separate fields in sandbox.
        # NOTE: "Provided to YouTube by ..." on YouTube Art Tracks is written by the delivering distributor;
        # check in sandbox whether it shows the label, the company brand or distribution partner.
        "pLine": r.get("p_line") or _line("℗", r), "cLine": r.get("c_line") or _line("©", r),
        "upc": r.get("upc") if r.get("upc_mode") == "own" else None,
    }


def to_partner_track(t):
    return {
        "title": t["title"], "version": t.get("version") or None,
        "isrc": t.get("isrc") if t.get("isrc_mode") == "own" else None,
        "iswc": t.get("iswc") or None, "artists": t.get("artists"), "writers": t.get("writers"),
        "credits": t.get("credits"), "lyrics": {"text": t["lyrics"]} if t.get("lyrics") else None,
        "explicit": bool(t.get("explicit")), "aiAssisted": bool(t.get("content_disclosure")),
    }


def fetch_daily_sales(releases, days=90, end=None):
    """Returns rows: release_id, track_id, date, store, country, streams, gross_cents.

    Mock: deterministic per release so re-ingesting gives identical rows (idempotency test).
    Live: polls sales/analytics endpoints (no webhooks exist) and maps by partner release id.
    """
    if live_enabled():
        return _fetch_live_sales(releases, days, end)
    end = end or date.today()
    stores = [("spotify", 0.0034), ("apple_music", 0.0068), ("youtube_music", 0.0011), ("amazon_music", 0.0042),
              ("tiktok", 0.0009), ("deezer", 0.0030), ("jiosaavn", 0.0006)]
    # (country, revenue per stream multiplier, share of listeners)
    countries = [("US", 1.0, 1.0), ("GB", 0.8, 0.42), ("IN", 0.25, 0.85), ("CA", 0.9, 0.3), ("DE", 0.85, 0.24),
                 ("BD", 0.2, 0.38), ("AU", 0.9, 0.18)]
    rows = []
    for rel in releases:
        rng = random.Random(f"ds-{rel['id']}-{rel['title']}")  # nosec B311
        base = rng.randint(80, 900)
        tracks = rel.get("_track_ids") or [None]
        live_from = rel.get("_live_from") or (end - timedelta(days=days - 1))
        for d in range(days):
            day = end - timedelta(days=days - 1 - d)
            if day < live_from:
                continue
            growth = 1 + d / days
            for s, rate in stores:
                if rng.random() < 0.15:
                    continue
                for c, mult, share in countries:
                    if rng.random() < 0.35:
                        continue
                    st = int(base * growth * rng.uniform(0.05, 0.35) * share * (1.4 if s == "spotify" else 1))
                    if st <= 0:
                        continue
                    tid = tracks[rng.randrange(len(tracks))]
                    gross = int(round(st * rate * mult * 100))
                    rows.append({"release_id": rel["id"], "track_id": tid, "date": day.isoformat(), "store": s,
                                 "country": c, "streams": st, "gross_cents": gross})
    return rows


def _fetch_live_sales(releases, days, end):
    c = Client()
    by_tl = {str(r["partner_release_id"]): r for r in releases if r.get("partner_release_id")}
    end = end or date.today()
    start = end - timedelta(days=days - 1)
    rows = []
    page = 1
    while True:
        res = c.call("analytics_daily", params={"from": start.isoformat(), "to": end.isoformat(), "page": page,
                                                  "groupBy": "release,platform,country"})
        items = res.get("data") or []
        for it in items:  # VERIFY response keys in sandbox
            rel = by_tl.get(str(it.get("releaseId")))
            if not rel:
                continue
            rows.append({"release_id": rel["id"], "track_id": None, "date": it.get("date"),
                         "store": it.get("platform", "other"), "country": it.get("country", "ZZ"),
                         "streams": int(it.get("streams", 0)),
                         "gross_cents": int(round(float(it.get("revenue", 0)) * 100))})
        meta = res.get("meta") or {}
        if not items or page >= int(meta.get("last_page", page)):
            break
        page += 1
    return rows


# ---------------------------------------------------------------- artist profiles
def _mock_id(platform, name, n):
    h = hashlib.sha1(f"{platform}:{name.lower()}:{n}".encode(), usedforsecurity=False).hexdigest()  # mock ids only
    if platform == "spotify":
        return base64.b32encode(bytes.fromhex(h[:32])).decode().lower()[:22]
    if platform == "apple_music":
        return str(int(h[:10], 16))[:10]
    if platform == "youtube":
        return "UC" + base64.urlsafe_b64encode(bytes.fromhex(h[:32])).decode()[:22]
    return name.lower().replace(" ", "-") + (f"-{n}" if n else "")


def search_artist_profiles(platform, query):
    """Search a store for existing artist profiles (pick-your-profile step)."""
    if platform not in PROFILE_PLATFORMS:
        raise ValueError("platform must be one of " + ", ".join(PROFILE_PLATFORMS))
    query = (query or "").strip()
    if len(query) < 2:
        return []
    if live_enabled():
        res = Client().call("artist_profile_search", params={"platform": platform, "q": query})
        out = []
        for it in res.get("data") or []:  # VERIFY keys
            out.append({"id": str(it.get("id")), "name": it.get("name"), "url": it.get("url"),
                        "image": it.get("image"), "followers": it.get("followers"), "platform": platform})
        return out
    rng = random.Random(f"{platform}:{query.lower()}")  # nosec B311
    variants = [query, f"{query} Official", f"The {query}", f"{query} Music"]
    out = []
    for n, nm in enumerate(variants[: rng.randint(2, 4)]):
        pid = _mock_id(platform, query, n)
        out.append({"id": pid, "name": nm, "url": PROFILE_URL[platform].format(id=pid),
                    "image": None, "followers": rng.randint(10, 250000) // (n + 1), "platform": platform,
                    "mock": True})
    return out


def parse_profile_url(platform, url):
    """Validate a pasted profile link and pull out the id."""
    import re
    url = (url or "").strip()
    pats = {
        "spotify": r"^https://open\.spotify\.com/(?:intl-[a-z]+/)?artist/([A-Za-z0-9]{22})",
        "apple_music": r"^https://music\.apple\.com/(?:[a-z]{2}/)?artist/(?:[^/]+/)?(\d+)",
        "youtube": r"^https://(?:www\.|music\.)?youtube\.com/(?:channel/(UC[\w-]{22})|(@[\w.\-]+))",
        "audiomack": r"^https://audiomack\.com/([\w\-]+)/?$",
    }
    m = re.match(pats[platform], url)
    if not m:
        return None
    return next(g for g in m.groups() if g)


def fetch_live_profile_links(release, artist_name):
    """After a release is live, read the store profile links the stores created ("new profile" case)."""
    if live_enabled():
        res = Client().call("release_links", {"id": release["partner_release_id"]})
        data = res.get("data") or {}
        out = {}
        for p in PROFILE_PLATFORMS:  # VERIFY keys, e.g. data["artists"][0]["spotifyUrl"]
            u = data.get(f"{p}ArtistUrl") or data.get(p)
            if u:
                out[p] = {"url": u, "id": parse_profile_url(p, u) or ""}
        return out
    out = {}
    for p in PROFILE_PLATFORMS:
        pid = _mock_id(p, artist_name + "-new", 0)
        out[p] = {"id": pid, "url": PROFILE_URL[p].format(id=pid), "mock": True}
    return out


def support_email():
    """Partner support mailbox for service tickets: admin setting first, then server env."""
    try:
        r = db.q1("SELECT value FROM settings WHERE key='partner_support_email'")
        if r and r["value"]:
            return r["value"]
    except Exception:
        pass
    return config.DIST_SUPPORT_EMAIL
