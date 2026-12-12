"""Dashboard languages.

UI text is written in English in the source. Each translation lives in `static/locales/<code>.json` as
{"English text": "translated text", ...}; `{0}`, `{1}` mark numbers/names that change. Any string missing
from a file is shown in English, and a language without a file falls back to English completely.
"""
import json
from functools import lru_cache
from pathlib import Path

from . import config, db

DATA = Path(__file__).resolve().parent / "data"
LOCALES = config.BASE_DIR / "static" / "locales"


@lru_cache(maxsize=1)
def _langs():
    return json.loads((DATA / "languages.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def countries():
    return json.loads((DATA / "countries.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def genres():
    return json.loads((DATA / "genres.json").read_text(encoding="utf-8"))


def translated():
    return {p.stem for p in LOCALES.glob("*.json")} | {"en"}


def languages():
    have = translated()
    return [dict(l, translated=l["code"] in have) for l in _langs()]


def valid(code: str) -> bool:
    return any(l["code"] == code for l in _langs())


def rtl(code: str) -> bool:
    return any(l["code"] == code and l["rtl"] for l in _langs())


def default_language() -> str:
    try:
        r = db.q1("SELECT value FROM settings WHERE key='default_language'")
    except Exception:  # noqa: BLE001
        r = None
    code = (r or {}).get("value") or config.DEFAULT_LANGUAGE
    return code if valid(code) else "en"


def bundle(code: str) -> dict:
    code = code if valid(code) else "en"
    msgs = {}
    f = LOCALES / f"{code}.json"
    if code != "en" and f.is_file():
        try:
            msgs = {k: v for k, v in json.loads(f.read_text(encoding="utf-8")).items()
                    if isinstance(v, str) and v.strip() and not k.startswith("@")}
        except ValueError:
            msgs = {}
    native = next((l["native"] for l in _langs() if l["code"] == code), code)
    return {"code": code, "native": native, "rtl": rtl(code), "complete": bool(msgs) or code == "en", "messages": msgs}
