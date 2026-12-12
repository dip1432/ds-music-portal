"""Branded email notifications.

Every email goes through `send()`: it checks the recipient's preferences, writes a row to the `outbox`
table (the email log) and, when SMTP is configured (DSP_MAIL_ENABLED=1 + DSP_SMTP_HOST + DSP_SUPPORT_FROM),
sends it in a background thread. Until then every email stays in the log as `dry_run`.
"""
import html
import smtplib
import threading
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from . import branding, config, db

# key: (label shown in Settings, audience, always-on)
CATEGORIES = {
    "account": ("Account & security (welcome, password reset, password changed)", "all", True),
    "releases": ("Release updates (submitted, approved, live, returned, store messages)", "user", False),
    "payouts": ("Payouts (request received, paid, rejected)", "user", False),
    "labels": ("Label requests (accepted or declined)", "user", False),
    "tickets": ("Service requests / tickets", "user", False),
    "announcements": ("News and announcements", "user", False),
    "admin_releases": ("New releases to review, match-check results", "admin", False),
    "admin_store": ("Store rejections, information requests and artist replies", "admin", False),
    "admin_payouts": ("New payout requests", "admin", False),
    "admin_labels": ("New label requests", "admin", False),
    "admin_tickets": ("New service requests / tickets", "admin", False),
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS email_prefs (
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  PRIMARY KEY (user_id, kind)
);
CREATE TABLE IF NOT EXISTS reset_requests (
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL,
  ip TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS ix_reset_requests ON reset_requests(created_at);
"""


def ensure_tables(conn):
    conn.executescript(SCHEMA)
    ocols = {r[1] for r in conn.execute("PRAGMA table_info(outbox)").fetchall()}
    if "user_id" not in ocols:
        conn.execute("ALTER TABLE outbox ADD COLUMN user_id INTEGER")
        conn.execute("ALTER TABLE outbox ADD COLUMN kind TEXT NOT NULL DEFAULT 'ticket'")
    scols = {r[1] for r in conn.execute("PRAGMA table_info(setup_tokens)").fetchall()}
    if "purpose" not in scols:
        conn.execute("ALTER TABLE setup_tokens ADD COLUMN purpose TEXT NOT NULL DEFAULT 'setup'")


def categories_for(role):
    return {k: v for k, v in CATEGORIES.items() if v[1] == "all" or (v[1] == "admin") == (role == "admin")}


def prefs(user):
    rows = {r["kind"]: r["enabled"] for r in db.q("SELECT kind, enabled FROM email_prefs WHERE user_id=?", (user["id"],))}
    out = []
    for k, (label, _aud, locked) in categories_for(user["role"]).items():
        out.append({"kind": k, "label": label, "locked": locked, "enabled": True if locked else bool(rows.get(k, 1))})
    return out


def set_prefs(user, values: dict):
    allowed = categories_for(user["role"])
    bad = [k for k in values if k not in allowed]
    if bad:
        raise ValueError([f"Unknown email type: {k}" for k in bad])
    for k, v in values.items():
        if allowed[k][2]:
            continue  # security emails cannot be switched off
        db.ex("INSERT INTO email_prefs(user_id, kind, enabled) VALUES (?,?,?) "
              "ON CONFLICT(user_id, kind) DO UPDATE SET enabled=excluded.enabled", (user["id"], k, 1 if v else 0))
    return prefs(user)


def wants(user, kind):
    cat = CATEGORIES.get(kind)
    if not cat:
        return False
    if cat[1] != "all" and (cat[1] == "admin") != (user["role"] == "admin"):
        return False  # never send admin alerts to artists or artist mail to admins by mistake
    if cat[2]:
        return True
    r = db.q1("SELECT enabled FROM email_prefs WHERE user_id=? AND kind=?", (user["id"], kind))
    return bool(r["enabled"]) if r else True


def mail_status():
    return {"enabled": bool(config.MAIL_ENABLED), "from": config.SUPPORT_FROM if config.MAIL_ENABLED else "",
            "smtp_host": config.SMTP_HOST if config.MAIL_ENABLED else "",
            "mode": "live" if config.MAIL_ENABLED else "dry_run"}


def _link(path, role=None):
    # Dashboard links in email go to the recipient's own address when
    # separate admin/artist addresses are configured.
    return config.base_url_for(role) + path


def render(subject, text, cta_label=None, cta_path=None, footer_note=None, role=None):
    """(plain text, html) for one email, in the company's branding."""
    b = branding.get()
    cta = _link(cta_path, role) if cta_path else None
    plain = text.strip() + "\n"
    if cta:
        plain += f"\n{cta_label or 'Open'}: {cta}\n"
    plain += f"\n— {b['name']}\n"
    if b["support_email"]:
        plain += f"Questions? {b['support_email']}\n"
    if footer_note:
        plain += f"\n{footer_note}\n"
    e = html.escape
    logo = (f'<img src="{e(_link(b["logo_url"]))}" alt="{e(b["name"])}" height="40" style="height:40px;max-width:200px;border:0">'
            if b["logo_url"] else
            f'<span style="display:inline-block;width:40px;height:40px;line-height:40px;border-radius:10px;text-align:center;'
            f'font-weight:800;color:#fff;background:{e(b["color1"])}">{e(b["initials"])}</span>')
    paras = "".join(f'<p style="margin:0 0 12px">{e(p).replace(chr(10), "<br>")}</p>' for p in text.strip().split("\n\n"))
    btn = (f'<p style="margin:20px 0"><a href="{e(cta)}" style="background:{e(b["color1"])};color:#fff;text-decoration:none;'
           f'padding:12px 20px;border-radius:10px;font-weight:700;display:inline-block">{e(cta_label or "Open")}</a></p>'
           if cta else "")
    foot = (f'<p style="color:#888;font-size:12px;margin-top:24px">{e(b["name"])}'
            + (f' · <a href="mailto:{e(b["support_email"])}" style="color:#888">{e(b["support_email"])}</a>' if b["support_email"] else "")
            + (f'<br>{e(footer_note)}' if footer_note else "") + "</p>")
    body = (f'<!doctype html><html><body style="margin:0;background:#f4f4f8;font-family:Arial,Helvetica,sans-serif;color:#222">'
            f'<div style="max-width:560px;margin:0 auto;padding:24px"><div style="margin-bottom:16px">{logo} '
            f'<b style="font-size:18px;vertical-align:middle;margin-left:8px">{e(b["name"])}</b></div>'
            f'<div style="background:#fff;border-radius:14px;padding:24px"><h2 style="margin:0 0 16px;font-size:20px">{e(subject)}</h2>'
            f'{paras}{btn}</div>{foot}</div></body></html>')
    return plain, body


PREFS_NOTE = "You can choose which emails you get under Settings → Email notifications."


def send(user_id, kind, subject, text, cta_label=None, cta_path=None, force=False):
    """Queue one email to a user if their preferences allow it. Returns outbox status or None if skipped."""
    u = db.q1("SELECT id, email, name, role, status FROM users WHERE id=?", (user_id,))
    if not u or u["status"] != "active" or not u["email"]:
        return None
    if not force and not wants(u, kind):
        return None
    b = branding.get()
    subj = f"{subject} — {b['name']}"[:200]
    note = None if CATEGORIES.get(kind, ("", "", True))[2] else PREFS_NOTE
    plain, body_html = render(subject, text, cta_label, cta_path, note, role=u["role"])
    return _deliver(u["email"], subj, plain, body_html, user_id=u["id"], kind=kind)


def send_to_address(to_addr, kind, subject, text, cta_label=None, cta_path=None):
    b = branding.get()
    plain, body_html = render(subject, text, cta_label, cta_path)
    return _deliver(to_addr, f"{subject} — {b['name']}"[:200], plain, body_html, user_id=None, kind=kind)


def _deliver(to_addr, subject, plain, body_html, user_id, kind):
    if not config.MAIL_ENABLED:
        db.ex("INSERT INTO outbox(user_id, kind, to_addr, subject, body, status, detail) VALUES (?,?,?,?,?, 'dry_run', ?)",
              (user_id, kind, to_addr, subject, plain, "Email sending is off until SMTP is configured"))
        return "dry_run"
    oid = db.ex("INSERT INTO outbox(user_id, kind, to_addr, subject, body, status) VALUES (?,?,?,?,?, 'queued')",
                (user_id, kind, to_addr, subject, plain))
    threading.Thread(target=_smtp_send, args=(oid, to_addr, subject, plain, body_html), daemon=True).start()
    return "queued"


def _smtp_send(oid, to_addr, subject, plain, body_html):
    b = branding.get()
    msg = EmailMessage()
    msg["From"] = formataddr((b["name"], config.SUPPORT_FROM))
    msg["To"], msg["Subject"] = to_addr, subject
    msg["Message-ID"] = make_msgid(domain=(config.SUPPORT_FROM.split("@")[-1] or None))
    if b["support_email"]:
        msg["Reply-To"] = b["support_email"]
    msg.set_content(plain)
    msg.add_alternative(body_html, subtype="html")
    try:
        if config.SMTP_PORT == 465:
            s = smtplib.SMTP_SSL(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
        else:
            s = smtplib.SMTP(config.SMTP_HOST, config.SMTP_PORT, timeout=30)
            s.starttls()
        with s:
            if config.SMTP_USER:
                s.login(config.SMTP_USER, config.SMTP_PASSWORD)
            s.send_message(msg)
        db.ex("UPDATE outbox SET status='sent', detail='' WHERE id=?", (oid,))
    except Exception as e:  # noqa: BLE001 - keep the row, admin can see why
        db.ex("UPDATE outbox SET status='failed', detail=? WHERE id=?", (type(e).__name__ + ": " + str(e)[:250], oid))


def send_admins(kind, subject, text, cta_label=None, cta_path=None):
    for a in db.q("SELECT id FROM users WHERE role='admin' AND status='active'"):
        send(a["id"], kind, subject, text, cta_label, cta_path)
