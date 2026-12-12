"""Encryption at rest for payout details (UPI ID, bank account, PayPal email).

Key: env DSP_DATA_KEY (Fernet key) or, if absent, a key file `<data dir>/.data.key` created with mode 600.
Back the key up together with the database: without it saved payout details cannot be read.
"""
import json
import os

from cryptography.fernet import Fernet, InvalidToken

from . import config

_f = None


def _fernet():
    global _f
    if _f is None:
        key = os.environ.get("DSP_DATA_KEY", "").encode()
        if not key:
            p = config.DATA_DIR / ".data.key"
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
            if not p.exists():
                fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(Fernet.generate_key())
            key = p.read_bytes().strip()
        _f = Fernet(key)
    return _f


def reset():
    global _f
    _f = None


def seal(obj) -> str:
    return _fernet().encrypt(json.dumps(obj).encode()).decode() if obj else ""


def unseal(token: str):
    if not token:
        return {}
    try:
        return json.loads(_fernet().decrypt(token.encode()))
    except (InvalidToken, ValueError):
        return {}


def mask(value: str, keep: int = 4) -> str:
    v = str(value or "")
    if not v:
        return ""
    if "@" in v:
        name, dom = v.split("@", 1)
        return (name[:2] + "•" * max(len(name) - 2, 2)) + "@" + dom
    return "•" * max(len(v) - keep, 2) + v[-keep:]
