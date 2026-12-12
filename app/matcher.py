"""Audio match check: local fingerprint comparison against the whole portal catalog.

Uses the open-source Chromaprint command line tool (``fpcalc``) to make raw fingerprints
(one 32-bit item every ~0.1238 s) and aligns them segment by segment so that a short copied
section inside a longer song is found, with timestamps on both sides.

Limits (be honest in the UI): this only knows songs uploaded to this portal. It is not a
worldwide check. An optional external lookup can be switched on in config, see
``external_lookup`` below (off by default).
"""
import json
import os
import shutil
import subprocess  # nosec B404 - fixed argv, no shell, files are never executed
import threading

import numpy as np

from . import config, db

ITEM_SEC = 4096 / 3 / 11025          # chromaprint default: hop of 1365.33 samples at 11025 Hz ~ 0.12383 s
WINDOW = 16                          # ~2 s smoothing window when deciding if a stretch matches
MAX_BER = 0.30                       # mean bit-error rate under which a window counts as matching (random audio ~0.5)
MIN_SEG_SEC = 6.0                    # ignore matching stretches shorter than this
GAP_SEC = 1.5                        # merge segments separated by gaps shorter than this
KEY_SHIFT = 12                       # use the top 20 bits as a lookup key to find candidate offsets
MIN_VOTES = 8
EDGE_BER = 0.12                      # per-item error used to sharpen segment edges
END_PAD = 8                          # ~1 s: each item also 'hears' a little audio after its start

_lock = threading.Lock()


def available():
    return bool(shutil.which("fpcalc"))


def ensure_tables(conn=None):
    conn = conn or db.get_conn()
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS track_fingerprints (
      track_id INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
      duration REAL NOT NULL,
      fp BLOB NOT NULL,
      file_sig TEXT NOT NULL DEFAULT '',
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE TABLE IF NOT EXISTS track_matches (
      id INTEGER PRIMARY KEY,
      track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
      other_track_id INTEGER NOT NULL,
      source TEXT NOT NULL DEFAULT 'catalog',
      segments TEXT NOT NULL DEFAULT '[]',
      matched_sec REAL NOT NULL DEFAULT 0,
      coverage_pct REAL NOT NULL DEFAULT 0,
      confidence REAL NOT NULL DEFAULT 0,
      created_at TEXT NOT NULL DEFAULT (datetime('now'))
    );
    CREATE INDEX IF NOT EXISTS ix_track_matches_track ON track_matches(track_id);
    """)


# ------------------------------------------------------------------ fingerprints
def fingerprint_file(path):
    """Return (duration_seconds, np.uint32 array). Raises RuntimeError if the tool is missing or fails."""
    exe = shutil.which("fpcalc")
    if not exe:
        raise RuntimeError("match check unavailable")
    out = subprocess.run([exe, "-raw", "-json", "-length", "0", str(path)],  # nosec B603
                         capture_output=True, timeout=180, check=False)
    if out.returncode != 0:
        raise RuntimeError("could not read the audio for the match check")
    data = json.loads(out.stdout)
    return float(data.get("duration") or 0), np.array(data.get("fingerprint") or [], dtype=np.uint32)


def _sig(path):
    st = os.stat(path)
    return f"{st.st_size}:{int(st.st_mtime)}"


def store_fingerprint(track_id, path):
    dur, fp = fingerprint_file(path)
    db.ex("INSERT OR REPLACE INTO track_fingerprints(track_id, duration, fp, file_sig, created_at) "
          "VALUES (?,?,?,?,datetime('now'))", (track_id, dur, fp.tobytes(), _sig(path)))
    return dur, fp


def get_fingerprint(track_id):
    r = db.q1("SELECT duration, fp FROM track_fingerprints WHERE track_id=?", (track_id,))
    if not r:
        return None
    return r["duration"], np.frombuffer(r["fp"], dtype=np.uint32)


def ensure_fingerprint(track):
    """Fingerprint a track row if it has audio and no (fresh) fingerprint yet."""
    if not track.get("audio_file"):
        return None
    path = config.DATA_DIR / track["audio_file"]
    if not path.exists():
        return None
    r = db.q1("SELECT file_sig FROM track_fingerprints WHERE track_id=?", (track["id"],))
    if r and r["file_sig"] == _sig(path):
        return get_fingerprint(track["id"])
    return store_fingerprint(track["id"], path)


# ------------------------------------------------------------------ alignment
_POP = np.array([bin(i).count("1") for i in range(256)], dtype=np.uint8)


def _popcount(x):
    b = x.view(np.uint8).reshape(-1, 4)
    return _POP[b].sum(axis=1)


def _candidate_offsets(a, b, top=4):
    """Offsets (index in b minus index in a) where many fingerprint keys agree."""
    ka, kb = a >> KEY_SHIFT, b >> KEY_SHIFT
    pos = {}
    for j, k in enumerate(kb.tolist()):
        pos.setdefault(k, []).append(j)
    votes = {}
    for i, k in enumerate(ka.tolist()):
        js = pos.get(k)
        if js and len(js) < 50:       # skip keys that repeat everywhere (silence etc.)
            for j in js:
                votes[j - i] = votes.get(j - i, 0) + 1
    # pool neighbouring offsets (fractional alignment of re-encoded or trimmed copies)
    pooled = {}
    for off, v in votes.items():
        pooled[off] = v + votes.get(off - 1, 0) + votes.get(off + 1, 0)
    best = sorted(pooled.items(), key=lambda x: -x[1])
    out = []
    for off, v in best:
        if v < MIN_VOTES or len(out) >= top:
            break
        if all(abs(off - o) > 3 for o in out):
            out.append(off)
    return out


def _segments_at(a, b, off):
    """Matching stretches of a against b shifted by off. Returns list of (a_start, a_end, ber) in items."""
    i0, i1 = max(0, -off), min(len(a), len(b) - off)
    if i1 - i0 < WINDOW:
        return []
    best_err = None
    for d in (-1, 0, 1):              # allow +-1 item jitter, keep the best per position
        j0, j1 = i0 + off + d, i1 + off + d
        if j0 < 0 or j1 > len(b):
            continue
        e = _popcount(a[i0:i1] ^ b[j0:j1]).astype(np.float32) / 32.0
        best_err = e if best_err is None else np.minimum(best_err, e)
    if best_err is None:
        return []
    k = np.ones(WINDOW, dtype=np.float32) / WINDOW
    sm = np.convolve(best_err, k, mode="same")
    good = sm < MAX_BER
    segs, start = [], None
    for idx, g in enumerate(good.tolist() + [False]):
        if g and start is None:
            start = idx
        elif not g and start is not None:
            segs.append([start, idx])
            start = None
    gap = int(GAP_SEC / ITEM_SEC)
    merged = []
    for s in segs:
        if merged and s[0] - merged[-1][1] <= gap:
            merged[-1][1] = s[1]
        else:
            merged.append(s)
    out = []
    n = len(best_err)
    med = np.array([np.median(best_err[max(0, i - 2):i + 3]) for i in range(n)], dtype=np.float32)
    for s, e in merged:
        # sharpen the edges with the unsmoothed error, then pad the end by the fingerprint's look-ahead
        lo, hi = max(0, s - WINDOW), min(n, e + WINDOW)
        ok = np.where(med[lo:hi] < EDGE_BER)[0]
        if len(ok):
            s, e = lo + int(ok[0]), min(n, lo + int(ok[-1]) + 1 + END_PAD)
        if (e - s) * ITEM_SEC >= MIN_SEG_SEC:
            out.append((i0 + s, i0 + e, float(best_err[s:e].mean())))
    return out


def compare(fa, fb):
    """Compare fingerprint a (the new upload) with b (an existing song).

    Returns None or {segments:[{ours:[s,e], theirs:[s,e], seconds, similarity}], matched_sec, confidence}.
    """
    a, b = fa, fb
    if len(a) < WINDOW or len(b) < WINDOW:
        return None
    found = []
    for off in _candidate_offsets(a, b):
        for s, e, ber in _segments_at(a, b, off):
            found.append((s, e, off, ber))
    if not found:
        return None
    # keep non-overlapping segments (best similarity first)
    found.sort(key=lambda x: x[3])
    chosen = []
    for s, e, off, ber in found:
        if all(e <= cs or s >= ce for cs, ce, _, _ in chosen):
            chosen.append((s, e, off, ber))
    chosen.sort()
    segs, total, wsum = [], 0.0, 0.0
    for s, e, off, ber in chosen:
        sec = (e - s) * ITEM_SEC
        sim = max(0.0, min(100.0, (0.5 - ber) / 0.5 * 100))
        segs.append({"ours": [round(s * ITEM_SEC, 1), round(e * ITEM_SEC, 1)],
                     "theirs": [round((s + off) * ITEM_SEC, 1), round((e + off) * ITEM_SEC, 1)],
                     "seconds": round(sec, 1), "similarity": round(sim)})
        total += sec
        wsum += sim * sec
    return {"segments": segs, "matched_sec": round(total, 1), "confidence": round(wsum / total) if total else 0}


# ------------------------------------------------------------------ catalog check
def _earlier_tracks(track):
    """Songs that already existed before this track: tracks of older releases, or earlier tracks of this release."""
    rel = db.q1("SELECT id FROM releases WHERE id=?", (track["release_id"],))
    return db.q("""SELECT t.* FROM tracks t JOIN releases r ON r.id=t.release_id
                   WHERE t.audio_file!='' AND t.id!=? AND (r.id < ? OR (r.id=? AND t.position < ?))""",
                (track["id"], rel["id"], rel["id"], track["position"]))


def check_track(track):
    """Fingerprint (if needed) and compare one track with every earlier song in the catalog. Stores results."""
    with _lock:
        mine = ensure_fingerprint(track)
        if not mine:
            return []
        dur, fp = mine
        results = []
        for other in _earlier_tracks(track):
            try:
                theirs = ensure_fingerprint(other)
            except RuntimeError:
                continue
            if not theirs:
                continue
            m = compare(fp, theirs[1])
            if m:
                m["other_track_id"] = other["id"]
                m["coverage_pct"] = round(min(100.0, m["matched_sec"] / dur * 100), 1) if dur else 0
                results.append(m)
        db.ex("DELETE FROM track_matches WHERE track_id=? AND source='catalog'", (track["id"],))
        for m in results:
            db.ex("""INSERT INTO track_matches(track_id, other_track_id, source, segments, matched_sec, coverage_pct, confidence)
                     VALUES (?,?,?,?,?,?,?)""", (track["id"], m["other_track_id"], "catalog", json.dumps(m["segments"]),
                                               m["matched_sec"], m["coverage_pct"], m["confidence"]))
        return results


def check_release(rid):
    out = {}
    for t in db.q("SELECT * FROM tracks WHERE release_id=? ORDER BY position", (rid,)):
        try:
            out[t["id"]] = check_track(t)
        except RuntimeError:
            out[t["id"]] = None
    return out


def check_track_async(track_id):
    def run():
        t = db.q1("SELECT * FROM tracks WHERE id=?", (track_id,))
        if t:
            try:
                check_track(t)
            except Exception:  # noqa: BLE001 - background best effort; the submit step re-runs it
                pass
    threading.Thread(target=run, daemon=True).start()


def fmt_t(sec):
    sec = int(round(sec))
    return f"{sec // 60}:{sec % 60:02d}"


def release_report(rid):
    """Full per-track report for the admin."""
    tracks = db.q("SELECT * FROM tracks WHERE release_id=? ORDER BY position", (rid,))
    out = []
    for t in tracks:
        fp = db.q1("SELECT duration, created_at FROM track_fingerprints WHERE track_id=?", (t["id"],))
        ms = []
        for m in db.q("SELECT * FROM track_matches WHERE track_id=? ORDER BY coverage_pct DESC, matched_sec DESC", (t["id"],)):
            o = db.q1("""SELECT t.title, t.position, t.release_id, r.title AS release_title, r.primary_artists, r.status,
                                r.owner_id, u.name AS owner_name FROM tracks t JOIN releases r ON r.id=t.release_id
                         JOIN users u ON u.id=r.owner_id WHERE t.id=?""", (m["other_track_id"],))
            if not o:
                continue
            o = db.decode(o)
            other_fp = db.q1("SELECT duration FROM track_fingerprints WHERE track_id=?", (m["other_track_id"],))
            ms.append({"other_track_id": m["other_track_id"], "title": o["title"], "artist": ", ".join(o["primary_artists"] or []),
                       "release_id": o["release_id"], "release_title": o["release_title"], "release_status": o["status"],
                       "owner_id": o["owner_id"], "owner_name": o["owner_name"],
                       "same_owner": o["owner_id"] == db.q1("SELECT owner_id FROM releases WHERE id=?", (rid,))["owner_id"],
                       "source": "Our catalog" if m["source"] == "catalog" else "Worldwide database",
                       "segments": json.loads(m["segments"]), "matched_sec": m["matched_sec"],
                       "coverage_pct": m["coverage_pct"], "confidence": m["confidence"],
                       "other_duration": other_fp["duration"] if other_fp else None,
                       "part": "Whole track" if m["coverage_pct"] >= 80 else "Part of the track (section copied)"})
        out.append({"track_id": t["id"], "position": t["position"], "title": t["title"],
                    "has_audio": bool(t["audio_file"]), "checked": bool(fp),
                    "duration": fp["duration"] if fp else None, "matches": ms})
    return {"available": available(), "tracks": out,
            "scope": "Compared with every song uploaded to this platform (all artists). Not a worldwide check."}


def strongest(report):
    best = None
    for t in report["tracks"]:
        for m in t["matches"]:
            if not best or (m["coverage_pct"], m["matched_sec"]) > (best[1]["coverage_pct"], best[1]["matched_sec"]):
                best = (t, m)
    return best


def artist_summary(report, viewer_owner_id):
    """What the artist may see: their track, timestamps, matched song title/artist and %, nothing internal.

    A song that is not yet public and belongs to someone else is never named. The same song uploaded several
    times in the catalog is listed once (strongest match).
    """
    lines = []
    for t in report["tracks"]:
        seen = set()
        for m in sorted(t["matches"], key=lambda x: (-x["coverage_pct"], -x["matched_sec"])):
            public = m["release_status"] in ("live", "edited", "takedown_pending", "taken_down")
            named = public or m["owner_id"] == viewer_owner_id
            song, artist = (m["title"], m["artist"]) if named else ("a song already in our catalog", "")
            key = (song.lower(), artist.lower(), tuple(tuple(x["ours"]) for x in m["segments"]) if not named else ())
            if key in seen:
                continue
            seen.add(key)
            lines.append({"track": t["title"], "position": t["position"], "song": song, "artist": artist,
                          "segments": [{"ours": x["ours"], "theirs": x["theirs"], "seconds": x["seconds"]} for x in m["segments"]],
                          "matched_sec": m["matched_sec"], "coverage_pct": m["coverage_pct"], "duration": t["duration"]})
    return lines


def reason_text(summary):
    """Plain-words return reason for the artist."""
    if not summary:
        return ""
    first = summary[0]
    if first["artist"]:
        head = f"Returned: this track matches an existing song ({first['song']} by {first['artist']})."
    else:
        head = "Returned: this track matches a song that is already in our catalog."
    parts = [head + " Please upload only your own original music."]
    for s in summary[:3]:
        who = f" with {s['song']}" + (f" by {s['artist']}" if s["artist"] else "") if len(summary) > 1 else ""
        segs = "; ".join(f"your {fmt_t(x['ours'][0])}–{fmt_t(x['ours'][1])} ↔ their {fmt_t(x['theirs'][0])}–{fmt_t(x['theirs'][1])}"
                         for x in s["segments"][:3])
        parts.append(f"Track {s['position']} \"{s['track']}\"{who}: {segs} ({int(round(s['matched_sec']))} s, {s['coverage_pct']:.0f}% of your track).")
    return " ".join(parts)[:500]


# ------------------------------------------------------------------ optional external lookup (OFF by default)
def external_enabled():
    """Worldwide lookup through an external fingerprint database. Off unless explicitly configured.

    The free public service we researched allows free use for non-commercial projects only; a commercial
    portal needs a paid plan. Keep this off until a commercial key is bought (see research notes).
    """
    return os.environ.get("DSP_EXT_LOOKUP", "0") == "1" and bool(os.environ.get("DSP_EXT_LOOKUP_KEY")) \
        and bool(os.environ.get("DSP_EXT_LOOKUP_URL"))


def external_lookup(duration, compressed_fp):
    """Never called unless external_enabled(). Returns [] on any error. VERIFY response fields before enabling."""
    if not external_enabled():
        return []
    import requests
    try:
        r = requests.post(os.environ["DSP_EXT_LOOKUP_URL"], timeout=15, data={
            "client": os.environ["DSP_EXT_LOOKUP_KEY"], "duration": int(duration), "fingerprint": compressed_fp,
            "meta": "recordings"})
        res = r.json().get("results") or []
    except Exception:  # noqa: BLE001
        return []
    out = []
    for x in res:
        for rec in x.get("recordings") or []:
            out.append({"score": x.get("score"), "title": rec.get("title", ""),
                        "artist": ", ".join(a.get("name", "") for a in rec.get("artists") or [])})
    return out
