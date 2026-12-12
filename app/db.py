import json
import sqlite3
import threading
from contextlib import contextmanager

from . import config

_local = threading.local()

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  email TEXT UNIQUE NOT NULL,
  name TEXT NOT NULL,
  artist_name TEXT DEFAULT '',
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('admin','user')),
  admin_cut_pct REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','disabled')),
  payout_method TEXT DEFAULT '',
  payout_details TEXT DEFAULT '',
  phone TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sessions (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL,
  csrf TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS login_attempts (
  id INTEGER PRIMARY KEY,
  email TEXT NOT NULL,
  ip TEXT NOT NULL,
  ok INTEGER NOT NULL,
  at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_login_attempts_at ON login_attempts(at);
CREATE TABLE IF NOT EXISTS api_keys (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  prefix TEXT NOT NULL,
  key_hash TEXT UNIQUE NOT NULL,
  revoked INTEGER NOT NULL DEFAULT 0,
  last_used_at TEXT,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS releases (
  id INTEGER PRIMARY KEY,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  title TEXT NOT NULL,
  version TEXT DEFAULT '',
  release_type TEXT DEFAULT 'single',
  primary_artists TEXT DEFAULT '[]',
  featured_artists TEXT DEFAULT '[]',
  label TEXT DEFAULT '',
  genre TEXT DEFAULT '',
  subgenre TEXT DEFAULT '',
  language TEXT DEFAULT '',
  release_date TEXT DEFAULT '',
  release_time TEXT DEFAULT '',
  timezone TEXT DEFAULT '',
  original_release_date TEXT DEFAULT '',
  preorder_enabled INTEGER DEFAULT 0,
  preorder_date TEXT DEFAULT '',
  p_line TEXT DEFAULT '',
  c_line TEXT DEFAULT '',
  upc TEXT DEFAULT '',
  upc_mode TEXT DEFAULT 'auto' CHECK(upc_mode IN ('own','auto')),
  cover_file TEXT DEFAULT '',
  cover_width INTEGER DEFAULT 0,
  cover_height INTEGER DEFAULT 0,
  stores TEXT DEFAULT '[]',
  territories TEXT DEFAULT '["WORLD"]',
  youtube_content_id INTEGER DEFAULT 0,
  facebook_content_id INTEGER DEFAULT 0,
  excluded_territories TEXT DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'draft',
  status_note TEXT DEFAULT '',
  partner_release_id TEXT DEFAULT '',
  codes_source TEXT DEFAULT '',
  artist_id INTEGER REFERENCES artists(id),
  artist_profiles TEXT DEFAULT '{}',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  submitted_at TEXT
);
CREATE TABLE IF NOT EXISTS tracks (
  id INTEGER PRIMARY KEY,
  release_id INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
  position INTEGER NOT NULL,
  title TEXT NOT NULL,
  version TEXT DEFAULT '',
  isrc TEXT DEFAULT '',
  isrc_mode TEXT DEFAULT 'auto' CHECK(isrc_mode IN ('own','auto')),
  iswc TEXT DEFAULT '',
  artists TEXT DEFAULT '[]',
  writers TEXT DEFAULT '[]',
  credits TEXT DEFAULT '[]',
  lyrics TEXT DEFAULT '',
  explicit INTEGER DEFAULT 0,
  content_disclosure INTEGER DEFAULT 0,
  language TEXT DEFAULT '',
  preview_start INTEGER DEFAULT 0,
  audio_file TEXT DEFAULT '',
  audio_format TEXT DEFAULT '',
  youtube_url TEXT DEFAULT '',
  partner_track_id TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS status_history (
  id INTEGER PRIMARY KEY,
  release_id INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
  status TEXT NOT NULL,
  note TEXT DEFAULT '',
  by_user INTEGER,
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS streams (
  id INTEGER PRIMARY KEY,
  release_id INTEGER NOT NULL REFERENCES releases(id),
  track_id INTEGER,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  date TEXT NOT NULL,
  store TEXT NOT NULL,
  country TEXT NOT NULL,
  streams INTEGER NOT NULL DEFAULT 0,
  gross_cents INTEGER NOT NULL DEFAULT 0,
  admin_cut_pct REAL NOT NULL,
  admin_cents INTEGER NOT NULL,
  user_cents INTEGER NOT NULL,
  source TEXT NOT NULL DEFAULT 'mock',
  ingested_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE(release_id, track_id, date, store, country)
);
CREATE INDEX IF NOT EXISTS ix_streams_owner_date ON streams(owner_id, date);
CREATE TABLE IF NOT EXISTS payouts (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
  method TEXT DEFAULT '',
  reference TEXT DEFAULT '',
  note TEXT DEFAULT '',
  paid_at TEXT NOT NULL DEFAULT (datetime('now')),
  created_by INTEGER
);
CREATE TABLE IF NOT EXISTS tickets (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  release_id INTEGER REFERENCES releases(id),
  track_id INTEGER REFERENCES tracks(id),
  type TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'open',
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  payload TEXT NOT NULL DEFAULT '{}',
  admin_note TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS outbox (
  id INTEGER PRIMARY KEY,
  ticket_id INTEGER REFERENCES tickets(id),
  to_addr TEXT NOT NULL,
  subject TEXT NOT NULL,
  body TEXT NOT NULL,
  status TEXT NOT NULL,
  detail TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS oauth_state (
  state TEXT PRIMARY KEY,
  code_verifier TEXT NOT NULL,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS artists (
  id INTEGER PRIMARY KEY,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  spotify_url TEXT DEFAULT '', spotify_id TEXT DEFAULT '',
  apple_music_url TEXT DEFAULT '', apple_music_id TEXT DEFAULT '',
  youtube_url TEXT DEFAULT '', youtube_id TEXT DEFAULT '',
  audiomack_url TEXT DEFAULT '', audiomack_id TEXT DEFAULT '',
  partner_artist_id TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE(owner_id, name)
);
CREATE TABLE IF NOT EXISTS pitches (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  release_id INTEGER NOT NULL REFERENCES releases(id),
  track_id INTEGER REFERENCES tracks(id),
  ticket_id INTEGER REFERENCES tickets(id),
  data TEXT NOT NULL DEFAULT '{}',
  platforms TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'submitted',
  warnings TEXT NOT NULL DEFAULT '[]',
  admin_note TEXT DEFAULT '',
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS labels (
  id INTEGER PRIMARY KEY,
  owner_id INTEGER NOT NULL REFERENCES users(id),
  name TEXT NOT NULL,
  is_house INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  UNIQUE(owner_id, name)
);
CREATE TABLE IF NOT EXISTS payout_accounts (
  user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  preferred TEXT NOT NULL DEFAULT '',
  enc_details TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS withdrawals (
  id INTEGER PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id),
  amount_cents INTEGER NOT NULL CHECK(amount_cents > 0),
  method TEXT NOT NULL,
  enc_details TEXT NOT NULL DEFAULT '',
  masked TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT 'requested' CHECK(status IN ('requested','approved','paid','rejected','cancelled')),
  reference TEXT DEFAULT '',
  admin_note TEXT DEFAULT '',
  payout_id INTEGER REFERENCES payouts(id),
  created_at TEXT NOT NULL DEFAULT (datetime('now')),
  updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS settings (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS setup_tokens (
  token_hash TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  expires_at TEXT NOT NULL,
  used_at TEXT,
  created_by INTEGER,
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS announcements (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  body TEXT DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'info',
  created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS audit_log (
  id INTEGER PRIMARY KEY,
  user_id INTEGER,
  action TEXT NOT NULL,
  detail TEXT DEFAULT '',
  at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""


def connect(path=None):
    path = str(path or config.DB_PATH)
    if path != ":memory:":
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn):
    """Additive column migrations for databases created by older builds."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(releases)").fetchall()}
    if "label_id" not in cols:
        conn.execute("ALTER TABLE releases ADD COLUMN label_id INTEGER REFERENCES labels(id)")
    if "store_status" not in cols:
        conn.execute("ALTER TABLE releases ADD COLUMN store_status TEXT DEFAULT '{}'")
    if "match_summary" not in cols:
        conn.execute("ALTER TABLE releases ADD COLUMN match_summary TEXT DEFAULT '[]'")
    acols = {r[1] for r in conn.execute("PRAGMA table_info(artists)").fetchall()}
    if "links" not in acols:
        conn.execute("ALTER TABLE artists ADD COLUMN links TEXT NOT NULL DEFAULT '{}'")
    if "profile_status" not in acols:
        conn.execute("ALTER TABLE artists ADD COLUMN profile_status TEXT NOT NULL DEFAULT '{}'")
    lcols = {r[1] for r in conn.execute("PRAGMA table_info(labels)").fetchall()}
    if "status" not in lcols:
        conn.execute("ALTER TABLE labels ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'")
        conn.execute("ALTER TABLE labels ADD COLUMN decline_reason TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE labels ADD COLUMN reviewed_at TEXT")
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS notifications (
      id INTEGER PRIMARY KEY,
      user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
      release_id INTEGER,
      kind TEXT NOT NULL DEFAULT 'info',
      title TEXT NOT NULL,
      body TEXT NOT NULL DEFAULT '',
      read_at TEXT,
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS ix_notifications_user ON notifications(user_id, read_at);
    CREATE TABLE IF NOT EXISTS provider_events (
      id INTEGER PRIMARY KEY,
      release_id INTEGER NOT NULL REFERENCES releases(id) ON DELETE CASCADE,
      kind TEXT NOT NULL,
      stores TEXT NOT NULL DEFAULT '[]',
      reason_code TEXT NOT NULL DEFAULT '',
      raw_message TEXT NOT NULL DEFAULT '',
      message TEXT NOT NULL DEFAULT '',
      status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','artist_replied','answered','resolved')),
      artist_reply TEXT NOT NULL DEFAULT '',
      admin_answer TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL DEFAULT (datetime('now')),
      updated_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    """)
    from . import matcher
    matcher.ensure_tables(conn)
    from . import smartlinks
    smartlinks.ensure_tables(conn)
    from . import emails
    emails.ensure_tables(conn)
    ucols = {r[1] for r in conn.execute("PRAGMA table_info(users)").fetchall()}
    if "language" not in ucols:
        conn.execute("ALTER TABLE users ADD COLUMN language TEXT NOT NULL DEFAULT ''")
    if "country" not in ucols:
        conn.execute("ALTER TABLE users ADD COLUMN country TEXT NOT NULL DEFAULT ''")


_conn = None
_lock = threading.RLock()


def get_conn():
    global _conn
    if _conn is None:
        _conn = connect()
    return _conn


def reset_conn(path=None):
    """Used by tests to point the app at a fresh database."""
    global _conn
    if _conn is not None:
        _conn.close()
    _conn = connect(path)
    return _conn


@contextmanager
def tx():
    conn = get_conn()
    with _lock:
        conn.execute("BEGIN")
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def q(sql, args=()):
    with _lock:
        return [dict(r) for r in get_conn().execute(sql, args).fetchall()]


def q1(sql, args=()):
    rows = q(sql, args)
    return rows[0] if rows else None


def ex(sql, args=()):
    with _lock:
        cur = get_conn().execute(sql, args)
        return cur.lastrowid


JSON_FIELDS = {"excluded_territories", "primary_artists", "featured_artists", "stores", "territories", "artists", "writers", "credits", "payload", "artist_profiles", "data", "platforms", "warnings", "store_status", "match_summary", "links", "profile_status"}


def decode(row):
    if row is None:
        return None
    out = dict(row)
    for k in JSON_FIELDS:
        if k in out and isinstance(out[k], str):
            try:
                out[k] = json.loads(out[k])
            except ValueError:
                pass
    return out


def audit(user_id, action, detail=""):
    ex("INSERT INTO audit_log(user_id, action, detail) VALUES (?,?,?)", (user_id, action, detail))


def ex_count(sql, args=()):
    """Execute and return the number of changed rows."""
    with _lock:
        return get_conn().execute(sql, args).rowcount
