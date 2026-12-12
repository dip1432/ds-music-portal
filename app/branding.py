"""White-label branding: company name, logo, favicon, colours, support email, house label.

Defaults come from environment variables (BRAND_NAME, BRAND_TAGLINE, BRAND_COLOR_1, BRAND_COLOR_2,
BRAND_SUPPORT_EMAIL, BRAND_LOGO_FILE, BRAND_FAVICON_FILE). An admin can override everything in
Settings -> Branding; overrides are stored in the `settings` table and uploaded images in <data dir>/brand/.
"""
import html
import io
import json
import os
import re
from pathlib import Path

from . import config, db

HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
EMAIL_RE = re.compile(r"^[^@\s<>\"']{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,}$")
NAME_RE = re.compile(r"^[^<>{}\"\\]{2,60}$")
KINDS = ("logo", "favicon")
MAX_BYTES = {"logo": 2 * 1024 * 1024, "favicon": 512 * 1024}
RASTER = {"PNG": ("png", "image/png"), "JPEG": ("jpg", "image/jpeg"), "WEBP": ("webp", "image/webp"),
          "ICO": ("ico", "image/x-icon")}
SVG_BAD = re.compile(r"<\s*script|<\s*foreignObject|\son[a-z]+\s*=|javascript:|<!ENTITY|xlink:href\s*=\s*[\"'](?!#)"
                     r"|href\s*=\s*[\"'](?!#)|@import|<\s*iframe|<\s*embed|<\s*object", re.I)
DEFAULT_C1, DEFAULT_C2 = "#7c5cff", "#ff4fa3"


def brand_dir() -> Path:
    d = config.DATA_DIR / "brand"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get(key, default=""):
    try:
        r = db.q1("SELECT value FROM settings WHERE key=?", (key,))
    except Exception:  # table not ready yet (very first start)
        return default
    return r["value"] if r and r["value"] != "" else default


def _set(key, value):
    db.ex("INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
          (key, value))


def name() -> str:
    return _get("brand_name", config.BRAND)


def initials(n: str = None) -> str:
    words = [w for w in re.split(r"[\s\-_.]+", n or name()) if w and w[0].isalnum()]
    if not words:
        return "M"
    if len(words) == 1:
        return words[0][:2].upper()
    return (words[0][0] + words[1][0]).upper()


def _file_for(kind):
    meta = _get(f"brand_{kind}_file", "")
    if meta:
        p = brand_dir() / meta
        if p.is_file():
            return p
    env = os.environ.get("BRAND_LOGO_FILE" if kind == "logo" else "BRAND_FAVICON_FILE", "")
    if env and Path(env).is_file():
        return Path(env)
    return None


def asset_url(kind):
    p = _file_for(kind)
    if not p:
        return ""
    return f"/brand/{kind}?v={int(p.stat().st_mtime)}"


def get() -> dict:
    n = name()
    return {
        "name": n,
        "initials": initials(n),
        "tagline": _get("brand_tagline", os.environ.get("BRAND_TAGLINE", "Music distribution")),
        "color1": _get("brand_color1", os.environ.get("BRAND_COLOR_1", DEFAULT_C1)),
        "color2": _get("brand_color2", os.environ.get("BRAND_COLOR_2", DEFAULT_C2)),
        "support_email": _get("brand_support_email", os.environ.get("BRAND_SUPPORT_EMAIL", "")),
        "logo_url": asset_url("logo"),
        "favicon_url": asset_url("favicon") or asset_url("logo"),
        "default_language": _default_lang(),
    }


def _default_lang():
    from . import i18n
    return i18n.default_language()


def update(data: dict) -> dict:
    errs = []
    if "name" in data and data["name"] is not None:
        v = re.sub(r"\s+", " ", data["name"].strip())
        if not NAME_RE.match(v):
            errs.append("Company name: 2–60 characters, no < > { } \" or \\")
        else:
            data["name"] = v
    for k in ("color1", "color2"):
        if data.get(k) and not HEX_RE.match(data[k]):
            errs.append(f"{'Main' if k == 'color1' else 'Second'} colour must look like #7c5cff")
    if data.get("support_email") and not EMAIL_RE.match(data["support_email"].strip()):
        errs.append("Support email is not valid")
    if data.get("tagline") is not None and len(data["tagline"]) > 80:
        errs.append("Tagline: max 80 characters")
    if errs:
        raise ValueError(errs)
    old = name()
    for k in ("name", "tagline", "color1", "color2", "support_email"):
        if data.get(k) is not None:
            _set(f"brand_{k}", data[k].strip())
    new = name()
    if new != old:
        _rename_house_label(old, new)
    return get()


def _rename_house_label(old, new):
    lab = db.q1("SELECT * FROM labels WHERE is_house=1 ORDER BY id LIMIT 1")
    if not lab:
        return
    clash = db.q1("SELECT id FROM labels WHERE owner_id=? AND lower(name)=lower(?) AND id<>?",
                  (lab["owner_id"], new, lab["id"]))
    if not clash:
        db.ex("UPDATE labels SET name=? WHERE id=?", (new, lab["id"]))


def save_image(kind: str, raw: bytes, filename: str = "") -> dict:
    if kind not in KINDS:
        raise ValueError(["Unknown image type"])
    if not raw:
        raise ValueError(["The file is empty"])
    if len(raw) > MAX_BYTES[kind]:
        raise ValueError([f"File too large (max {MAX_BYTES[kind] // 1024} KB)"])
    head = raw[:600].lstrip().lower()
    if head.startswith(b"<?xml") or head.startswith(b"<svg") or b"<svg" in head:
        try:
            txt = raw.decode("utf-8")
        except UnicodeDecodeError:
            raise ValueError(["SVG must be UTF-8 text"])
        if "<svg" not in txt.lower() or SVG_BAD.search(txt):
            raise ValueError(["This SVG contains scripts, links or embedded content. Please export a plain SVG or a PNG."])
        ext, data = "svg", raw
    else:
        from PIL import Image, UnidentifiedImageError
        try:
            im = Image.open(io.BytesIO(raw))
            im.verify()
            im = Image.open(io.BytesIO(raw))
        except (UnidentifiedImageError, OSError, SyntaxError):
            raise ValueError(["Please upload a PNG, JPG, WEBP, SVG or ICO image"])
        if im.format not in RASTER:
            raise ValueError(["Please upload a PNG, JPG, WEBP, SVG or ICO image"])
        w, h = im.size
        if w < 32 or h < 32:
            raise ValueError(["Image is too small (min 32×32 px)"])
        if w > 4000 or h > 4000:
            raise ValueError(["Image is too large (max 4000×4000 px)"])
        # re-encode to strip metadata and anything hidden after the image data
        out = io.BytesIO()
        if im.format == "ICO":
            ext, data = "ico", raw
        else:
            im = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
            if max(w, h) > 1024:
                im.thumbnail((1024, 1024))
            im.save(out, "PNG", optimize=True)
            ext, data = "png", out.getvalue()
    for old in brand_dir().glob(f"{kind}.*"):
        old.unlink(missing_ok=True)
    p = brand_dir() / f"{kind}.{ext}"
    tmp = p.with_suffix(".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, p)
    _set(f"brand_{kind}_file", p.name)
    return get()


def remove_image(kind: str) -> dict:
    if kind not in KINDS:
        raise ValueError(["Unknown image type"])
    for old in brand_dir().glob(f"{kind}.*"):
        old.unlink(missing_ok=True)
    _set(f"brand_{kind}_file", "")
    return get()


def image_file(kind):
    """(path, media_type) or None."""
    if kind not in KINDS:
        return None
    p = _file_for(kind)
    if not p:
        return None
    mt = {"svg": "image/svg+xml", "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
          "webp": "image/webp", "ico": "image/x-icon"}.get(p.suffix.lower().lstrip("."), "application/octet-stream")
    return p, mt


def index_html(template: str) -> str:
    """Put the brand into the page shell: title, favicon, colours and a JSON meta tag the app reads."""
    b = get()
    t = html.escape(b["name"])
    fav = b["favicon_url"]
    css = (f":root{{--grad:linear-gradient(135deg,{b['color1']} 0%,{b['color2']} 60%,{b['color2']} 100%);"
           f"--brand-initials:{json.dumps(b['initials'])}}}")
    head = (f"<title>{t}</title>\n"
            f"<meta name=\"dsp-brand\" content=\"{html.escape(json.dumps(b), quote=True)}\">\n"
            + (f"<link rel=\"icon\" href=\"{html.escape(fav)}\">\n" if fav else "")
            + f"<style>{css}</style>\n")
    return re.sub(r"<title>.*?</title>\n?", head, template, count=1, flags=re.S)
