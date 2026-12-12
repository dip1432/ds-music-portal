"""Validation rules and reference data (mirrors the distribution partner API rules found 2026-12-11)."""
import re
from datetime import date

ISRC_RE = re.compile(r"^[A-Z]{2}[A-Z0-9]{3}[0-9]{2}[0-9]{5}$")
ISWC_RE = re.compile(r"^T-?\d{3}\.?\d{3}\.?\d{3}-?\d$")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")

MAX_TITLE = 120

# Store catalog shown in the release form. id, display name, logo slug (Simple Icons, CC0; "" = text badge),
# brand colour, group. The exact list and platform keys must be checked against the partner's platform reference
# list once the sandbox app is approved (VERIFY) — distribution partner says it delivers to 450+ stores.
STORE_CATALOG = [
    ("spotify", "Spotify", "spotify", "#1DB954", "Major"),
    ("apple_music", "Apple Music", "applemusic", "#FA243C", "Major"),
    ("itunes", "iTunes Store", "itunes", "#FB5BC5", "Major"),
    ("youtube_music", "YouTube Music", "youtubemusic", "#FF0000", "Major"),
    ("amazon_music", "Amazon Music", "", "#25D1DA", "Major"),
    ("tiktok", "TikTok / CapCut", "tiktok", "#111111", "Social"),
    ("instagram_facebook", "Facebook & Instagram", "meta", "#0866FF", "Social"),
    ("snapchat", "Snapchat", "snapchat", "#E8D700", "Social"),
    ("triller", "Triller", "triller", "#FF0089", "Social"),
    ("kuaishou", "Kuaishou", "kuaishou", "#FF4906", "Social"),
    ("deezer", "Deezer", "deezer", "#A238FF", "Streaming"),
    ("tidal", "TIDAL", "tidal", "#000000", "Streaming"),
    ("pandora", "Pandora", "pandora", "#224099", "Streaming"),
    ("soundcloud", "SoundCloud", "soundcloud", "#FF5500", "Streaming"),
    ("audiomack", "Audiomack", "audiomack", "#FFA200", "Streaming"),
    ("napster", "Napster", "napster", "#2259FF", "Streaming"),
    ("iheartradio", "iHeartRadio", "iheartradio", "#C6002B", "Streaming"),
    ("qobuz", "Qobuz", "", "#1A1A1A", "Streaming"),
    ("anghami", "Anghami", "", "#A033FF", "Regional"),
    ("boomplay", "Boomplay", "", "#0BA5EC", "Regional"),
    ("jiosaavn", "JioSaavn", "", "#2BC5B4", "Regional"),
    ("gaana", "Gaana", "", "#E72C30", "Regional"),
    ("wynk", "Wynk Music", "", "#E41E26", "Regional"),
    ("tencent", "Tencent (QQ / Kugou / Kuwo)", "qq", "#1EBAFC", "Regional"),
    ("netease", "NetEase Cloud Music", "", "#C20C0C", "Regional"),
    ("yandex", "Yandex Music", "", "#FFCC00", "Regional"),
    ("vk", "VK Music", "vk", "#0077FF", "Regional"),
    ("kkbox", "KKBOX", "", "#00AEEF", "Regional"),
    ("joox", "JOOX", "", "#00C060", "Regional"),
    ("line_music", "LINE Music", "", "#06C755", "Regional"),
    ("melon", "Melon", "", "#00CD3C", "Regional"),
    ("claro_musica", "Claro Música", "", "#DA291C", "Regional"),
    ("shazam", "Shazam", "shazam", "#0088FF", "Discovery"),
    ("lyricfind", "LyricFind", "", "#6C3BD1", "Discovery"),
    ("peloton", "Peloton", "peloton", "#181A1D", "Fitness"),
    ("beatport", "Beatport", "beatport", "#01FF95", "DJ"),
    ("traxsource", "Traxsource", "traxsource", "#40A0FF", "DJ"),
    ("soundexchange", "SoundExchange", "", "#0F4C81", "Royalties"),
    ("hook", "Hook", "", "#FF3C6E", "Licensing"),
    ("tracklib", "Tracklib", "", "#111111", "Licensing"),
]
STORES = [(i, n) for i, n, *_ in STORE_CATALOG]
STORE_IDS = {s for s, _ in STORES}
STORE_NAMES = dict(STORES)

import json as _json
from pathlib import Path as _Path

_DATA = _Path(__file__).resolve().parent / "data"
_G = _json.loads((_DATA / "genres.json").read_text(encoding="utf-8"))
GENRE_TREE = _G["genres"]                       # [{"name": ..., "subgenres": [...]}]
GENRES = [g["name"] for g in GENRE_TREE]
SUBGENRES = {g["name"]: g["subgenres"] for g in GENRE_TREE}
ALL_SUBGENRES = {sg for g in GENRE_TREE for sg in g["subgenres"]}
_LEGACY_GENRES = {"Hip-Hop/Rap", "R&B/Soul", "Electronic", "Dance", "Rock", "Alternative", "Indie", "Folk", "Country",
                  "Jazz", "Blues", "Classical", "Ambient", "Lo-Fi", "Devotional", "Bollywood", "Indian Pop",
                  "Indian Classical", "Bengali", "Punjabi", "Latin", "Reggae", "K-Pop", "Soundtrack", "Children's Music",
                  "World", "Instrumental", "Metal", "Funk", "Phonk", "Pop"}
GENRES_ACCEPTED = set(GENRES) | ALL_SUBGENRES | _LEGACY_GENRES   # older releases keep working
LANGUAGE_LIST = _json.loads((_DATA / "languages.json").read_text(encoding="utf-8"))
LANGUAGES = sorted({l["name"] for l in LANGUAGE_LIST}) + ["Instrumental"]
COUNTRY_LIST = _json.loads((_DATA / "countries.json").read_text(encoding="utf-8"))
RELEASE_TYPES = ["single", "ep", "album"]

ISO2 = {c["code"] for c in COUNTRY_LIST}

RELEASE_STATUSES = ["draft", "in_review", "needs_documentation", "review_accepted", "exported", "live",
                    "edited", "takedown_pending", "taken_down", "rejected"]
# allowed transitions (distribution partner lifecycle, simulated in mock mode)
TRANSITIONS = {
    "draft": {"in_review"},
    "in_review": {"review_accepted", "needs_documentation", "rejected"},
    "needs_documentation": {"in_review", "draft", "exported"},   # exported = admin forwarded the answer to the stores
    "rejected": {"draft"},
    "review_accepted": {"exported"},
    "exported": {"live", "rejected", "needs_documentation"},     # store-side review result (polled)
    "live": {"edited", "takedown_pending"},
    "edited": {"in_review", "live"},
    "takedown_pending": {"taken_down"},
    "taken_down": set(),
}


def norm_code(s):
    return re.sub(r"[\s\-]", "", (s or "").upper())


def gtin_check_ok(code):
    digits = [int(c) for c in code]
    body, check = digits[:-1], digits[-1]
    total = 0
    for i, d in enumerate(reversed(body)):
        total += d * (3 if i % 2 == 0 else 1)
    return (10 - total % 10) % 10 == check


def validate_upc(upc):
    """Returns (normalized, error)."""
    code = norm_code(upc)
    if not code.isdigit() or len(code) not in (12, 13):
        return code, "UPC must be 12 or 13 digits"
    if not gtin_check_ok(code):
        return code, "UPC check digit is wrong (typo?)"
    return code, None


def validate_isrc(isrc):
    code = norm_code(isrc)
    if not ISRC_RE.match(code):
        return code, "ISRC must be 12 characters: CC-XXX-YY-NNNNN (e.g. INA1U2600001)"
    return code, None


def validate_date(s, field):
    if not s:
        return None
    try:
        date.fromisoformat(s)
    except ValueError:
        return f"{field} must be YYYY-MM-DD"
    return None


def release_errors(rel, tracks, for_submit=False):
    """Full validation. for_submit adds completeness checks required before review."""
    errs = []
    t = (rel.get("title") or "").strip()
    if not t:
        errs.append("Release title is required")
    elif len(t) > MAX_TITLE:
        errs.append(f"Release title max {MAX_TITLE} characters")
    if rel.get("release_type") and rel["release_type"] not in RELEASE_TYPES:
        errs.append("Release type must be single, ep or album")
    for f in ("release_date", "original_release_date", "preorder_date"):
        e = validate_date(rel.get(f), f.replace("_", " ").capitalize())
        if e:
            errs.append(e)
    if rel.get("release_time") and not TIME_RE.match(rel["release_time"]):
        errs.append("Release time must be HH:MM (24h)")
    if rel.get("preorder_enabled") and rel.get("preorder_date") and rel.get("release_date"):
        if rel["preorder_date"] >= rel["release_date"]:
            errs.append("Pre-order date must be before release date")
    if rel.get("upc_mode") == "own":
        _, e = validate_upc(rel.get("upc"))
        if e:
            errs.append(e)
    bad_stores = [s for s in (rel.get("stores") or []) if s not in STORE_IDS]
    if bad_stores:
        errs.append("Unknown stores: " + ", ".join(bad_stores))
    bad_ex = [c for c in (rel.get("excluded_territories") or []) if c not in ISO2]
    if bad_ex:
        errs.append("Unknown blocked-country codes: " + ", ".join(bad_ex))
    if len(rel.get("excluded_territories") or []) >= len(ISO2):
        errs.append("You blocked every country — leave at least one territory")
    if not rel.get("stores"):
        errs.append("Pick at least one store")
    terr = rel.get("territories") or []
    if terr != ["WORLD"]:
        bad = [c for c in terr if c not in ISO2]
        if bad:
            errs.append("Unknown territory codes: " + ", ".join(bad))
    seen_titles, seen_isrc = set(), set()
    for tr in tracks:
        n = tr.get("position")
        tt = (tr.get("title") or "").strip()
        if not tt:
            errs.append(f"Track {n}: title required")
        elif len(tt) > MAX_TITLE:
            errs.append(f"Track {n}: title max {MAX_TITLE} characters")
        key = (tt.lower(), (tr.get("version") or "").lower())
        if key in seen_titles:
            errs.append(f"Track {n}: title + version must be unique in the release")
        seen_titles.add(key)
        if tr.get("isrc_mode") == "own":
            code, e = validate_isrc(tr.get("isrc"))
            if e:
                errs.append(f"Track {n}: {e}")
            elif code in seen_isrc:
                errs.append(f"Track {n}: ISRC used twice in this release")
            seen_isrc.add(code)
        if tr.get("iswc") and not ISWC_RE.match(tr["iswc"].strip()):
            errs.append(f"Track {n}: ISWC format T-123.456.789-0")
        writers = tr.get("writers") or []
        if writers:
            total = round(sum(float(w.get("share", 0)) for w in writers), 2)
            if abs(total - 100) > 0.01:
                errs.append(f"Track {n}: writer shares must total 100% (now {total}%)")
    if rel.get("genre") and rel["genre"] not in GENRES_ACCEPTED:
        errs.append("Genre: choose one from the list")
    if rel.get("subgenre") and rel["subgenre"] not in GENRES_ACCEPTED:
        errs.append("Sub-genre: choose one from the list")
    _langs = set(LANGUAGES)
    if rel.get("language") and rel["language"] not in _langs:
        errs.append("Language: choose one from the list")
    for n_, tr_ in enumerate(tracks or [], 1):
        if tr_.get("language") and tr_["language"] not in _langs:
            errs.append(f"Track {n_}: lyrics language — choose one from the list")
    if for_submit:
        if not rel.get("primary_artists"):
            errs.append("At least one primary artist is required")
        for f, label in (("genre", "Genre"), ("language", "Language"), ("release_date", "Release date"),
                         ("label", "Label"), ("p_line", "℗ line"), ("c_line", "© line")):
            if not rel.get(f):
                errs.append(f"{label} is required")
        if not rel.get("cover_file"):
            errs.append("Cover artwork is required (3000–5000 px square JPG/PNG)")
        if not rel.get("stores"):
            errs.append("Select at least one store")
        if not tracks:
            errs.append("Add at least one track")
        rt = rel.get("release_type") or "single"
        if rt == "single" and len(tracks) > 3:
            errs.append("A single can have at most 3 tracks")
        for tr in tracks:
            if not tr.get("audio_file"):
                errs.append(f"Track {tr.get('position')}: audio file (WAV/FLAC/MP3) required")
    return errs


def check_artwork(path):
    """Reads only the header (no full decode) to keep RAM low."""
    from PIL import Image
    import os
    size = os.path.getsize(path)
    if size > 36 * 1024 * 1024:
        return None, "Artwork must be under 36 MB"
    try:
        with Image.open(path) as im:
            fmt, (w, h), mode = im.format, im.size, im.mode
    except Exception:
        return None, "Artwork is not a readable image"
    if fmt not in ("JPEG", "PNG"):
        return None, "Artwork must be JPG or PNG"
    if w != h:
        return None, f"Artwork must be square (got {w}×{h})"
    if not (3000 <= w <= 5000):
        return None, f"Artwork must be 3000–5000 px (got {w}×{h})"
    if mode not in ("RGB",):
        return None, f"Artwork must be RGB colour mode (got {mode})"
    return (w, h), None


def sniff_audio(head: bytes, filename: str):
    name = filename.lower()
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return "wav"
    if head[:4] == b"fLaC":
        return "flac"
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        if name.endswith(".mp3"):
            return "mp3"
    return None
