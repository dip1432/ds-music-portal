"""Artist profile helpers: store search (Apple Music live, Spotify when configured) and link validation.

Only the typed artist name is ever sent to a store. Results are cached briefly to stay gentle on the store APIs.
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

APPLE_SEARCH = "https://itunes.apple.com/search"
APPLE_LOOKUP = "https://itunes.apple.com/lookup"
SPOTIFY_TOKEN = "https://accounts.spotify.com/api/token"  # nosec B105 - URL, not a secret
SPOTIFY_SEARCH = "https://api.spotify.com/v1/search"
TIMEOUT = 8
_cache = {}
_lock = threading.Lock()
_last_call = {"t": 0.0}
_sp_token = {"v": "", "exp": 0.0}
CACHE_SECONDS = 600


def spotify_enabled():
    return bool(os.environ.get("SPOTIFY_CLIENT_ID") and os.environ.get("SPOTIFY_CLIENT_SECRET"))


def search_capabilities():
    """Which stores can be searched by name right now (others: paste the link)."""
    return {"apple_music": True, "spotify": spotify_enabled(), "youtube": False, "audiomack": False}


def _http_json(url, data=None, headers=None):
    """Small JSON fetch with a timeout and a gentle pace (max ~5 requests / second overall)."""
    with _lock:
        wait = 0.2 - (time.monotonic() - _last_call["t"])
        if wait > 0:
            time.sleep(wait)
        _last_call["t"] = time.monotonic()
    req = urllib.request.Request(url, data=data, headers={"User-Agent": "MusicDistributionPortal/1.0", **(headers or {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # nosec B310 - fixed https endpoints only
        return json.loads(r.read().decode("utf-8"))


def _cached(key, fn):
    now = time.time()
    hit = _cache.get(key)
    if hit and now - hit[0] < CACHE_SECONDS:
        return hit[1]
    val = fn()
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (now, val)
    return val


def _clean_apple_url(u):
    u = (u or "").split("?")[0]
    return u.replace("https://music.apple.com/", "https://music.apple.com/", 1)


_COLLAB = re.compile(r"\s*(,|;|/|&|\+|\bx\b|\bfeat\.?|\bft\.?|\bfeaturing\b|\band\b|\bwith\b|\bvs\.?)\s*", re.I)
_norm = lambda s: re.sub(r"[^a-z0-9]+", "", (s or "").lower())  # noqa: E731


def _is_collab(name, query):
    """Store 'artists' like "A, B & C" are credit strings made from one song, not real artist profiles."""
    return bool(_COLLAB.search(name or "")) and not _COLLAB.search(query or "")


def _rank(name, query):
    n, q = _norm(name), _norm(query)
    return 0 if n == q else 1 if n.startswith(q) else 2 if q in n else 3


def apple_search(name, with_art=True, limit=8):
    """Artist PROFILES only: collaboration credit strings are dropped, exact names first, photo = the artist's own picture."""
    name = (name or "").strip()[:100]
    if len(name) < 2:
        return []

    def go():
        q = urllib.parse.urlencode({"term": name, "entity": "musicArtist", "attribute": "artistTerm", "limit": 25})
        res = _http_json(f"{APPLE_SEARCH}?{q}")
        out, seen = [], set()
        for it in res.get("results") or []:
            url = _clean_apple_url(it.get("artistLinkUrl"))
            aid = str(it.get("artistId") or "")
            nm = (it.get("artistName") or "").strip()
            if not url or not aid or aid in seen or not nm or _is_collab(nm, name):
                continue
            seen.add(aid)
            out.append({"id": aid, "name": nm, "url": url, "genre": it.get("primaryGenreName") or "",
                        "image": None, "followers": None, "platform": "apple_music"})
        out.sort(key=lambda x: _rank(x["name"], name))
        out = out[:limit]
        if with_art:
            _fill_photos(out)
        return out
    try:
        return _cached(("apple", name.lower()), go)
    except Exception:
        try:  # one quiet retry without photos
            time.sleep(0.5)
            return _cached(("apple", name.lower()), lambda: apple_search_plain(name, limit))
        except Exception:
            raise StoreBusy()


# ------------------------------------------------------------------ artist photos (never album covers)
# Apple Music artist pages carry the artist's own picture in og:image when the artist has one
# (paths "AMCArtistImages…" or "Features…"). Artists without a picture get an album cover or a
# generic logo there instead, so anything else is ignored and the UI shows initials.
_APPLE_PHOTO_OK = re.compile(r"^https://is\d-ssl\.mzstatic\.com/image/thumb/(AMCArtistImages|Features)\d*/")
_photo_cache = {}
PHOTO_SECONDS = 24 * 3600


def _read_head(url, max_bytes=450_000, headers=None):
    with _lock:
        wait = 0.2 - (time.monotonic() - _last_call["t"])
        if wait > 0:
            time.sleep(wait)
        _last_call["t"] = time.monotonic()
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; MusicDistributionPortal/1.0)", **(headers or {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # nosec B310 - fixed https hosts only
        buf = b""
        while len(buf) < max_bytes:
            chunk = r.read(32768)
            if not chunk:
                break
            buf += chunk
            if b"og:description" in buf and b"og:image" in buf and b"</head>" in buf:
                break
        return buf.decode("utf-8", "replace")


def _meta(html, prop):
    m = re.search(r'<meta[^>]+(?:property|name)="%s"[^>]+content="([^"]*)"' % re.escape(prop), html)
    return (m.group(1) if m else "").replace("&amp;", "&")


def apple_photo(artist_id):
    """The artist's own Apple Music picture (square 300px) or None. Cached for a day."""
    aid = re.sub(r"\D", "", str(artist_id or ""))
    if not aid:
        return None
    hit = _photo_cache.get(("am", aid))
    if hit and time.time() - hit[0] < PHOTO_SECONDS:
        return hit[1]
    img = None
    try:
        og = _meta(_read_head(f"https://music.apple.com/us/artist/{aid}"), "og:image")
        if _APPLE_PHOTO_OK.match(og):
            img = re.sub(r"/\d+x\d+[a-z]*\.(png|jpg|webp)$", "/300x300cc.jpg", og)
    except Exception:  # nosec B110 - picture is optional
        return None  # don't cache failures
    _photo_cache[("am", aid)] = (time.time(), img)
    return img


def _fill_photos(rows, budget=7.0):
    from concurrent.futures import ThreadPoolExecutor, wait
    t0 = time.monotonic()
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(apple_photo, x["id"]): x for x in rows}
        done, _ = wait(futs, timeout=budget)
        for f in done:
            try:
                futs[f]["image"] = f.result()
            except Exception:  # nosec B112
                continue
    return time.monotonic() - t0


# ------------------------------------------------------------------ pasted-link previews (no API key needed)
SPOTIFY_ID = re.compile(r"^[A-Za-z0-9]{22}$")


def normalize_spotify(raw):
    """Accept a Spotify artist link, spotify:artist:ID URI or bare ID -> canonical https://open.spotify.com/artist/ID."""
    s = (raw or "").strip()
    m = (re.match(r"^spotify:artist:([A-Za-z0-9]{22})$", s)
         or re.match(r"^(?:https?://)?open\.spotify\.com/(?:intl-[a-z]{2}(?:-[a-z]{2})?/)?(?:embed/)?artist/([A-Za-z0-9]{22})(?:[/?#].*)?$", s, re.I)
         or re.match(r"^([A-Za-z0-9]{22})$", s))
    return (f"https://open.spotify.com/artist/{m.group(1)}", m.group(1)) if m else (None, None)


def normalize_apple(raw):
    s = (raw or "").strip()
    m = re.match(r"^(?:https?://)?(?:music|itunes)\.apple\.com/(?:([a-z]{2})/)?artist/(?:[^/?#]+/)?(?:id)?(\d+)", s, re.I)
    if not m:
        return None, None
    return f"https://music.apple.com/{(m.group(1) or 'us').lower()}/artist/{m.group(2)}", m.group(2)


def spotify_preview(raw):
    url, sid = normalize_spotify(raw)
    if not url:
        return {"ok": False, "error": "This isn't a Spotify artist link. It should look like https://open.spotify.com/artist/…"}
    hit = _photo_cache.get(("sp", sid))
    if hit and time.time() - hit[0] < PHOTO_SECONDS:
        return hit[1]
    try:
        oe = _http_json("https://open.spotify.com/oembed?" + urllib.parse.urlencode({"url": url}))
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):
            return {"ok": False, "url": url, "id": sid, "error": "No Spotify artist found at this link — copy it again from Spotify."}
        return {"ok": True, "url": url, "id": sid, "name": "", "image": None, "subtitle": "", "unverified": True}
    except Exception:
        return {"ok": True, "url": url, "id": sid, "name": "", "image": None, "subtitle": "", "unverified": True}
    thumb = oe.get("thumbnail_url") or ""
    img = thumb if re.match(r"^https://(i\.scdn\.co|image-cdn-[a-z]+\.spotifycdn\.com)/image/ab676161", thumb) else None
    sub = ""
    try:
        sub = _meta(_read_head(url), "og:description").rstrip(".")
    except Exception:  # nosec B110
        pass
    out = {"ok": True, "url": url, "id": sid, "name": oe.get("title") or "", "image": img, "subtitle": sub}
    _photo_cache[("sp", sid)] = (time.time(), out)
    return out


def apple_preview(raw):
    url, aid = normalize_apple(raw)
    if not url:
        return {"ok": False, "error": "This isn't an Apple Music artist link. It should look like https://music.apple.com/…/artist/…"}
    try:
        lk = _http_json(f"{APPLE_LOOKUP}?" + urllib.parse.urlencode({"id": aid}))
        it = next((r for r in lk.get("results") or [] if r.get("wrapperType") == "artist"), None)
    except Exception:
        return {"ok": True, "url": url, "id": aid, "name": "", "image": None, "subtitle": "", "unverified": True}
    if not it:
        return {"ok": False, "url": url, "id": aid, "error": "No Apple Music artist found at this link."}
    return {"ok": True, "url": _clean_apple_url(it.get("artistLinkUrl")) or url, "id": aid, "name": it.get("artistName") or "",
            "image": apple_photo(aid), "subtitle": it.get("primaryGenreName") or ""}


PHOTO_HOSTS = re.compile(r"^https://(is\d-ssl\.mzstatic\.com|i\.scdn\.co|image-cdn-[a-z]+\.spotifycdn\.com)/[\w\-./%:]+$")


def fetch_photo(url, max_bytes=1_500_000):
    """Download an allowed store picture (used by the server-side image proxy)."""
    if not PHOTO_HOSTS.match(url or "") or ".." in url:
        raise ValueError("not allowed")
    req = urllib.request.Request(url, headers={"User-Agent": "MusicDistributionPortal/1.0"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:  # nosec B310 - allow-listed hosts
        ct = r.headers.get("Content-Type", "")
        if not ct.startswith("image/"):
            raise ValueError("not an image")
        data = r.read(max_bytes + 1)
        if len(data) > max_bytes:
            raise ValueError("too big")
        return data, ct.split(";")[0]


class StoreBusy(Exception):
    pass


def apple_search_plain(name, limit=8):
    q = urllib.parse.urlencode({"term": name, "entity": "musicArtist", "attribute": "artistTerm", "limit": 25})
    res = _http_json(f"{APPLE_SEARCH}?{q}")
    out, seen = [], set()
    for it in res.get("results") or []:
        aid = str(it.get("artistId") or "")
        if not aid or aid in seen or not it.get("artistLinkUrl") or _is_collab(it.get("artistName"), name):
            continue
        seen.add(aid)
        out.append({"id": aid, "name": it.get("artistName") or "", "url": _clean_apple_url(it.get("artistLinkUrl")),
                    "genre": it.get("primaryGenreName") or "", "image": None, "followers": None, "platform": "apple_music"})
    out.sort(key=lambda x: _rank(x["name"], name))
    return out[:limit]


def apple_albums(artist_id, limit=50):
    try:
        lk = _http_json(f"{APPLE_LOOKUP}?" + urllib.parse.urlencode({"id": artist_id, "entity": "album", "limit": limit}))
        return [r.get("collectionName") or "" for r in lk.get("results") or [] if r.get("wrapperType") == "collection"]
    except Exception:
        return []


def _spotify_token():
    if _sp_token["v"] and time.time() < _sp_token["exp"] - 60:
        return _sp_token["v"]
    import base64
    cid, sec = os.environ.get("SPOTIFY_CLIENT_ID", ""), os.environ.get("SPOTIFY_CLIENT_SECRET", "")
    auth = base64.b64encode(f"{cid}:{sec}".encode()).decode()
    res = _http_json(SPOTIFY_TOKEN, data=b"grant_type=client_credentials",
                     headers={"Authorization": "Basic " + auth, "Content-Type": "application/x-www-form-urlencoded"})
    _sp_token.update(v=res.get("access_token", ""), exp=time.time() + int(res.get("expires_in", 3600)))
    return _sp_token["v"]


def spotify_search(name, limit=10):
    name = (name or "").strip()[:100]
    if not spotify_enabled() or len(name) < 2:
        return []

    def go():
        tok = _spotify_token()
        q = urllib.parse.urlencode({"type": "artist", "q": name, "limit": min(limit, 10)})
        res = _http_json(f"{SPOTIFY_SEARCH}?{q}", headers={"Authorization": "Bearer " + tok})
        out = []
        for it in (res.get("artists") or {}).get("items") or []:
            imgs = it.get("images") or []
            out.append({"id": it.get("id"), "name": it.get("name"), "url": f"https://open.spotify.com/artist/{it.get('id')}",
                        "genre": ", ".join((it.get("genres") or [])[:2]), "image": imgs[-1]["url"] if imgs else None,
                        "followers": (it.get("followers") or {}).get("total"), "platform": "spotify"})
        return out
    try:
        return _cached(("spotify", name.lower()), go)
    except Exception:
        return []


def find_new_profile(platform, artist_name, release_title):
    """After a release is live: look for the profile the store created, matched on artist name + release title."""
    norm = lambda s: re.sub(r"[^a-z0-9]+", "", (s or "").lower())  # noqa: E731
    if platform == "apple_music":
        try:
            cands = apple_search(artist_name, with_art=False)
        except StoreBusy:
            return None
        for c in cands:
            if norm(c["name"]) != norm(artist_name):
                continue
            if any(norm(release_title) and norm(release_title) in norm(a) for a in apple_albums(c["id"])):
                return {"id": c["id"], "url": c["url"]}
    if platform == "spotify":
        for c in spotify_search(artist_name):
            if norm(c["name"]) == norm(artist_name):
                return {"id": c["id"], "url": c["url"]}  # first exact-name match; album check needs a second call
    return None


# ---------------------------------------------------------------- extra profile links (artist profile page)
EXTRA_LINKS = {
    # key: (display name, allowed host regex)
    "amazon_music": ("Amazon Music", r"(music\.amazon\.[a-z.]+|www\.amazon\.[a-z.]+)"),
    "deezer": ("Deezer", r"(www\.)?deezer\.com|deezer\.page\.link"),
    "soundcloud": ("SoundCloud", r"(www\.|m\.)?soundcloud\.com"),
    "jiosaavn": ("JioSaavn", r"(www\.)?jiosaavn\.com"),
    "gaana": ("Gaana", r"(www\.)?gaana\.com"),
    "instagram": ("Instagram", r"(www\.)?instagram\.com"),
    "facebook": ("Facebook", r"(www\.|m\.|web\.)?facebook\.com|fb\.com"),
    "tiktok": ("TikTok", r"(www\.)?tiktok\.com"),
    "website": ("Website", r"[a-z0-9.-]+\.[a-z]{2,}"),
}


def check_link(key, url):
    """Return the cleaned URL or raise ValueError with a plain message."""
    url = (url or "").strip()
    if not url:
        return ""
    if len(url) > 500 or not url.lower().startswith("https://") or re.search(r"[\s<>\"']", url):
        raise ValueError(f"{EXTRA_LINKS.get(key, (key,))[0]}: link must start with https://")
    host = urllib.parse.urlsplit(url).hostname or ""
    pat = EXTRA_LINKS[key][1] if key in EXTRA_LINKS else r"[a-z0-9.-]+\.[a-z]{2,}"
    if not re.fullmatch(pat, host.lower()):
        nm = EXTRA_LINKS[key][0] if key in EXTRA_LINKS else "Other"
        raise ValueError(f"{nm}: this doesn't look like a {nm} link" if key in EXTRA_LINKS and key != "website" else f"{nm}: please paste a full web address")
    return url


def clean_links(d):
    """{key: url, other: [{label, url}]} -> validated dict."""
    out = {}
    for k, v in (d or {}).items():
        if k == "other":
            others = []
            for o in (v or [])[:10]:
                label = re.sub(r"\s+", " ", str((o or {}).get("label") or "").strip())[:40]
                u = check_link("other", (o or {}).get("url"))
                if not u:
                    continue
                if not label or re.search(r"[<>{}]", label):
                    raise ValueError("Other link: give it a short name (no < > { })")
                others.append({"label": label, "url": u})
            if others:
                out["other"] = others
        elif k in EXTRA_LINKS:
            u = check_link(k, v)
            if u:
                out[k] = u
        else:
            raise ValueError("Unknown link type")
    return out
