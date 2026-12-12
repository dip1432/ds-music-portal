"""Smart links: one short public page per release that lists every store where the song can be played.

Public pages show only what a fan needs (cover, title, artist, store buttons). Clicks go through
/l/<slug>/go/<store>, which counts the click and forwards to the saved store link only (no open redirect).
"""
import html
import json
import re
import secrets
import threading
import time
import urllib.parse
from datetime import date

from . import db


def _brand():
    from . import branding
    return branding.name()


def not_found_html():
    return NOT_FOUND.replace("__BRAND__", html.escape(_brand()))
from . import validation as V

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,38}[a-z0-9])$")
RESERVED = {"api", "admin", "static", "ui", "login", "docs", "new", "go", "cover"}

# Store link templates. Real store links come from the stores after the release is live; until then (and in
# sample mode) a store search link for "artist title" is used, which always lands on the right song once live.
SEARCH = {
    "spotify": "https://open.spotify.com/search/{q}",
    "apple_music": "https://music.apple.com/us/search?term={q}",
    "itunes": "https://music.apple.com/us/search?term={q}",
    "youtube_music": "https://music.youtube.com/search?q={q}",
    "amazon_music": "https://music.amazon.com/search/{q}",
    "deezer": "https://www.deezer.com/search/{q}",
    "tidal": "https://listen.tidal.com/search?q={q}",
    "soundcloud": "https://soundcloud.com/search?q={q}",
    "audiomack": "https://audiomack.com/search?q={q}",
    "pandora": "https://www.pandora.com/search/{q}/all",
    "jiosaavn": "https://www.jiosaavn.com/search/{q}",
    "gaana": "https://gaana.com/search/{q}",
    "wynk": "https://wynk.in/music/search?q={q}",
    "anghami": "https://play.anghami.com/search/{q}",
    "boomplay": "https://www.boomplay.com/search/default/{q}",
    "napster": "https://web.napster.com/search?query={q}",
    "iheartradio": "https://www.iheart.com/search/?q={q}",
    "qobuz": "https://www.qobuz.com/us-en/search?q={q}",
    "yandex": "https://music.yandex.com/search?text={q}",
    "kkbox": "https://www.kkbox.com/search?q={q}",
    "joox": "https://www.joox.com/search?keyword={q}",
    "beatport": "https://www.beatport.com/search?q={q}",
    "traxsource": "https://www.traxsource.com/search?term={q}",
    "shazam": "https://www.shazam.com/search?query={q}",
}
# Stores a fan can listen on, in the order fans expect to see them.
ORDER = ["spotify", "apple_music", "youtube_music", "amazon_music", "jiosaavn", "gaana", "wynk", "deezer", "tidal",
         "soundcloud", "audiomack", "pandora", "itunes", "anghami", "boomplay", "napster", "iheartradio", "qobuz",
         "yandex", "kkbox", "joox", "beatport", "traxsource", "shazam"]
HOSTS = {
    "spotify": r"open\.spotify\.com|spotify\.link", "apple_music": r"music\.apple\.com", "itunes": r"(music|itunes)\.apple\.com",
    "youtube_music": r"(music|www)\.youtube\.com|youtu\.be", "amazon_music": r"music\.amazon\.[a-z.]+|www\.amazon\.[a-z.]+",
    "deezer": r"(www\.)?deezer\.com|deezer\.page\.link", "tidal": r"(listen\.|www\.)?tidal\.com", "soundcloud": r"(www\.|m\.)?soundcloud\.com",
    "audiomack": r"(www\.)?audiomack\.com", "pandora": r"(www\.)?pandora\.com", "jiosaavn": r"(www\.)?jiosaavn\.com",
    "gaana": r"(www\.)?gaana\.com", "wynk": r"(www\.)?wynk\.in", "anghami": r"(play\.)?anghami\.com",
    "boomplay": r"(www\.)?boomplay\.com|boomplay\.page\.link", "napster": r"(web\.|www\.)?napster\.com", "iheartradio": r"(www\.)?iheart\.com",
    "qobuz": r"(www\.|play\.|open\.)?qobuz\.com", "yandex": r"music\.yandex\.[a-z]+", "kkbox": r"(www\.)?kkbox\.com",
    "joox": r"(www\.)?joox\.com", "beatport": r"(www\.)?beatport\.com", "traxsource": r"(www\.)?traxsource\.com", "shazam": r"(www\.)?shazam\.com",
}
VERB = {"itunes": "Buy", "beatport": "Buy", "traxsource": "Buy", "qobuz": "Listen", "shazam": "Open"}


def ensure_tables(conn):
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS smart_links (
      id INTEGER PRIMARY KEY,
      release_id INTEGER NOT NULL UNIQUE REFERENCES releases(id) ON DELETE CASCADE,
      slug TEXT NOT NULL UNIQUE,
      enabled INTEGER NOT NULL DEFAULT 1,
      links TEXT NOT NULL DEFAULT '{}',
      hidden TEXT NOT NULL DEFAULT '[]',
      views INTEGER NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      updated_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS smart_clicks (
      link_id INTEGER NOT NULL REFERENCES smart_links(id) ON DELETE CASCADE,
      store TEXT NOT NULL,
      day TEXT NOT NULL,
      n INTEGER NOT NULL DEFAULT 0,
      PRIMARY KEY (link_id, store, day)
    );
    """)


def _slugify(s):
    s = re.sub(r"[^a-z0-9]+", "-", (s or "").lower()).strip("-")
    return s[:30].strip("-")


def new_slug(rel):
    base = _slugify(f"{(rel.get('primary_artists') or [''])[0]} {rel.get('title', '')}") or "release"
    for i in range(20):
        cand = base if i == 0 else f"{base[:25]}-{secrets.token_hex(2)}"
        if len(cand) >= 3 and cand not in RESERVED and not db.q1("SELECT id FROM smart_links WHERE slug=?", (cand,)):
            return cand
    return secrets.token_hex(5)


def eligible(rel):
    """Live releases get a smart link; approved releases with a future date get a 'coming soon' page."""
    if rel["status"] == "live":
        return "live"
    if rel["status"] in ("exported", "review_accepted", "sent_to_distributor") and (rel.get("release_date") or "") > date.today().isoformat():
        return "upcoming"
    return None


def store_links(rel, saved):
    """Final store -> url map for the page: saved/overridden links first, then search links for live stores."""
    q = urllib.parse.quote(f"{(rel.get('primary_artists') or [''])[0]} {rel['title']}".strip())
    status = rel.get("store_status") or {}
    out = {}
    for s in ORDER:
        if s not in (rel.get("stores") or []):
            continue
        st = (status.get(s) or {}).get("state")
        if rel["status"] == "live" and st and st != "live":
            continue  # store rejected / still delivering: don't send fans to a dead end
        if saved.get(s):
            out[s] = saved[s]
        elif s in SEARCH:
            out[s] = SEARCH[s].format(q=q)
    return out


def ensure(rid):
    rel = db.decode(db.q1("SELECT * FROM releases WHERE id=?", (rid,)))
    if not rel or not eligible(rel):
        return None
    row = db.q1("SELECT * FROM smart_links WHERE release_id=?", (rid,))
    if not row:
        db.ex("INSERT OR IGNORE INTO smart_links(release_id, slug) VALUES (?,?)", (rid, new_slug(rel)))
        row = db.q1("SELECT * FROM smart_links WHERE release_id=?", (rid,))
    return row


def check_url(store, url):
    url = (url or "").strip()
    if not url:
        return ""
    if len(url) > 500 or not url.startswith("https://") or re.search(r"[\s<>\"'`]", url):
        raise ValueError(f"{V.STORE_NAMES.get(store, store)}: link must start with https://")
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    if store not in HOSTS or not re.fullmatch(HOSTS[store], host):
        raise ValueError(f"{V.STORE_NAMES.get(store, store)}: this doesn't look like a {V.STORE_NAMES.get(store, store)} link")
    return url


def stats(link_id):
    rows = db.q("SELECT store, SUM(n) AS n FROM smart_clicks WHERE link_id=? GROUP BY store", (link_id,))
    return {r["store"]: r["n"] for r in rows}


def out(row, rel, base=""):
    row = db.decode(dict(row))
    saved = json.loads(row["links"]) if isinstance(row["links"], str) else (row["links"] or {})
    hidden = json.loads(row["hidden"]) if isinstance(row["hidden"], str) else (row["hidden"] or [])
    links = store_links(rel, saved)
    clicks = stats(row["id"])
    return {"id": row["id"], "release_id": rel["id"], "slug": row["slug"], "enabled": bool(row["enabled"]),
            "mode": eligible(rel) or "off", "url": f"{base}/l/{row['slug']}", "views": row["views"],
            "clicks_total": sum(clicks.values()), "title": rel["title"], "artist": (rel.get("primary_artists") or [""])[0],
            "release_date": rel.get("release_date") or "", "has_cover": bool(rel.get("cover_file")),
            "stores": [{"id": s, "name": V.STORE_NAMES.get(s, s), "url": u, "custom": bool(saved.get(s)),
                        "hidden": s in hidden, "clicks": clicks.get(s, 0)} for s, u in links.items()]}


# ------------------------------------------------------------------ gentle limits for the public page
_hits = {}
_hl = threading.Lock()


def allow(ip, key, per_min=90):
    now = time.time()
    with _hl:
        if len(_hits) > 5000:
            _hits.clear()
        lst = [t for t in _hits.get((ip, key), []) if now - t < 60]
        lst.append(now)
        _hits[(ip, key)] = lst
        return len(lst) <= per_min


_counted = {}


def first_time(ip, key, seconds=1800):
    """Count a view/click once per visitor per half hour so refreshes don't inflate numbers."""
    now = time.time()
    with _hl:
        if len(_counted) > 20000:
            _counted.clear()
        t = _counted.get((ip, key))
        if t and now - t < seconds:
            return False
        _counted[(ip, key)] = now
        return True


def count_view(link_id):
    db.ex("UPDATE smart_links SET views=views+1 WHERE id=?", (link_id,))


def count_click(link_id, store):
    db.ex("INSERT INTO smart_clicks(link_id, store, day, n) VALUES (?,?,date('now'),1) "
          "ON CONFLICT(link_id, store, day) DO UPDATE SET n=n+1", (link_id, store))


# ------------------------------------------------------------------ public page
LOGOS = {s: lg for s, _n, lg, *_ in V.STORE_CATALOG if lg}
COLORS = {s: c for s, _n, _l, c, *_ in V.STORE_CATALOG}


def _e(s):
    return html.escape(str(s or ""), quote=True)


def _fmt_date(d):
    try:
        return date.fromisoformat(d).strftime("%-d %B %Y")
    except Exception:
        return d


def render(link, rel, page_url):
    title, artist = _e(rel["title"] + (f" ({rel['version']})" if rel.get("version") else "")), _e((rel.get("primary_artists") or [""])[0])
    feat = ", ".join(rel.get("featured_artists") or [])
    mode = eligible(rel)
    cover = f'<img class="cv" src="/l/{_e(link["slug"])}/cover.jpg" alt="{title} cover" width="320" height="320">' if rel.get("cover_file") \
        else f'<div class="cv ph">{_e((rel["title"] or "?")[:1].upper())}</div>'
    rows = []
    for s in link["stores"]:
        if s["hidden"]:
            continue
        logo = f'<img src="/static/store-logos/{LOGOS[s["id"]]}.svg" alt="" width="26" height="26">' if s["id"] in LOGOS \
            else f'<span class="lt">{_e(s["name"][:1])}</span>'
        if mode == "live":
            rows.append(f'<a class="st" href="/l/{_e(link["slug"])}/go/{_e(s["id"])}" rel="nofollow noopener">'
                        f'<span class="lg" style="background:{COLORS.get(s["id"], "#555")}">{logo}</span><b>{_e(s["name"])}</b><span class="go">{VERB.get(s["id"], "Play")}</span></a>')
        else:
            rows.append(f'<div class="st soon"><span class="lg" style="background:{COLORS.get(s["id"], "#555")}">{logo}</span><b>{_e(s["name"])}</b><span class="go">Soon</span></div>')
    head = (f'<p class="when">Out {_e(_fmt_date(rel.get("release_date")))}</p>' if mode == "upcoming" else
            '<p class="when">Choose your music service</p>')
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{title} — {artist}</title>
<meta name="description" content="Listen to {title} by {artist} on your favourite music service.">
<meta property="og:title" content="{title} — {artist}"><meta property="og:type" content="music.song">
<meta property="og:url" content="{_e(page_url)}"><meta property="og:image" content="{_e(page_url)}/cover.jpg">
<meta name="twitter:card" content="summary_large_image"><meta name="robots" content="noindex">
<style>
*{{box-sizing:border-box}}html,body{{margin:0}}
body{{font-family:Inter,"Segoe UI",system-ui,-apple-system,Roboto,sans-serif;color:#eef0ff;background:#0b0b1a;min-height:100vh;
display:flex;justify-content:center;padding:max(24px,env(safe-area-inset-top)) 16px max(24px,env(safe-area-inset-bottom))}}
.bg{{position:fixed;inset:-40px;z-index:-1;background-size:cover;background-position:center;filter:blur(48px) brightness(.45) saturate(1.3);transform:scale(1.15)}}
.bg.none{{background:radial-gradient(900px 500px at 20% 0%,rgba(124,92,255,.45),transparent 60%),radial-gradient(800px 500px at 100% 100%,rgba(255,79,163,.3),transparent 60%)}}
.card{{width:100%;max-width:440px;background:rgba(18,18,40,.72);backdrop-filter:blur(18px);-webkit-backdrop-filter:blur(18px);
border:1px solid rgba(255,255,255,.1);border-radius:24px;overflow:hidden;box-shadow:0 30px 60px -20px rgba(0,0,0,.8);align-self:flex-start}}
.cv{{display:block;width:100%;height:auto;aspect-ratio:1;object-fit:cover;background:#222}}
.cv.ph{{display:grid;place-items:center;font-size:96px;font-weight:800;background:linear-gradient(135deg,#7c5cff,#ff4fa3 60%,#ffb35c)}}
.meta{{padding:18px 20px 6px;text-align:center}}h1{{margin:0;font-size:22px;letter-spacing:-.3px;line-height:1.25;overflow-wrap:anywhere}}
.ar{{margin:4px 0 0;color:#c7cbef;font-size:15px}}.when{{margin:12px 0 4px;color:#9aa0c8;font-size:12px;letter-spacing:1px;text-transform:uppercase}}
.list{{padding:6px 12px 12px}}.st{{display:flex;align-items:center;gap:14px;padding:12px;border-top:1px solid rgba(255,255,255,.08);color:#eef0ff;text-decoration:none;min-height:56px}}
.st:first-child{{border-top:0}}.st b{{flex:1;font-weight:600;font-size:15px}}
.lg{{width:34px;height:34px;border-radius:9px;box-shadow:inset 0 0 0 1px rgba(255,255,255,.14);display:grid;place-items:center;flex:none}}.lg img{{width:22px;height:22px}}
.lt{{width:34px;height:34px;border-radius:9px;display:grid;place-items:center;color:#fff;font-weight:800}}
.go{{border:1px solid rgba(255,255,255,.25);border-radius:999px;padding:7px 16px;font-size:13px;font-weight:700}}
a.st:hover .go,a.st:focus-visible .go{{background:#fff;color:#111}}a.st:focus-visible{{outline:2px solid #22d3ee;outline-offset:-2px;border-radius:12px}}
.soon .go{{opacity:.55}}.ft{{text-align:center;color:#8a8fb8;font-size:11.5px;padding:12px 0 18px}}.ft b{{color:#c7cbef}}
.empty{{padding:20px;text-align:center;color:#9aa0c8}}
</style></head><body>
<div class="bg {'' if rel.get('cover_file') else 'none'}" {f'style="background-image:url(/l/{_e(link["slug"])}/cover.jpg)"' if rel.get('cover_file') else ''}></div>
<main class="card">{cover}<div class="meta"><h1>{title}</h1><p class="ar">{artist}{(' feat. ' + _e(feat)) if feat else ''}</p>{head}</div>
<div class="list">{''.join(rows) or '<p class="empty">Links will appear here soon.</p>'}</div>
<div class="ft">Released through <b>{_e(_brand())}</b></div></main></body></html>"""


NOT_FOUND = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Link not found</title><style>body{font-family:system-ui,sans-serif;background:#0b0b1a;color:#eef0ff;display:grid;place-items:center;min-height:100vh;margin:0;text-align:center;padding:20px}
p{color:#9aa0c8}</style></head><body><div><h1>This link isn't available</h1><p>It may have been switched off or changed.<br>__BRAND__</p></div></body></html>"""
