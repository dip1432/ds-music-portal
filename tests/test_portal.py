"""End-to-end tests for Example Distribution (mock delivery mode). Run: .venv/bin/pytest -q tests"""
import io
import os
import shutil
import struct
import tempfile
from datetime import date, timedelta

import pytest

TMP = tempfile.mkdtemp(prefix="dsp-test-")
os.environ.update(BRAND_NAME="Example Distribution", DSP_DATA_DIR=TMP, DSP_DEMO="0", DSP_ADMIN_PASSWORD="Test-Admin-Pass-1", DIST_MODE="mock",
                  DSP_MAIL_ENABLED="0", DSP_STORE_POLL_SEC="0", DIST_SUPPORT_EMAIL="support@example-partner.test",
                  DIST_AUTHORIZE_URL="https://auth.example-partner.test/oauth/authorize")

from fastapi.testclient import TestClient  # noqa: E402

from app import validation as V  # noqa: E402
from app.main import app  # noqa: E402

FUT = lambda d: (date.today() + timedelta(days=d)).isoformat()  # noqa: E731


def upc_with_check(body11_or_12):
    return body11_or_12 + next(str(d) for d in range(10) if V.gtin_check_ok(body11_or_12 + str(d)))


@pytest.fixture(scope="session")
def c():
    with TestClient(app) as client:
        yield client
    shutil.rmtree(TMP, ignore_errors=True)


@pytest.fixture(scope="session")
def files():
    from PIL import Image
    d = tempfile.mkdtemp()
    good = os.path.join(d, "good.jpg")
    Image.new("RGB", (3000, 3000), (120, 60, 200)).save(good, "JPEG", quality=70)
    small = os.path.join(d, "small.jpg")
    Image.new("RGB", (1000, 1000)).save(small, "JPEG")
    rect = os.path.join(d, "rect.png")
    Image.new("RGB", (3000, 3200)).save(rect, "PNG")
    cmyk = os.path.join(d, "cmyk.jpg")
    Image.new("CMYK", (3000, 3000)).save(cmyk, "JPEG", quality=50)
    wav = b"RIFF" + struct.pack("<I", 36 + 800) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16) + \
        b"data" + struct.pack("<I", 800) + b"\x00" * 800
    yield {"good": good, "small": small, "rect": rect, "cmyk": cmyk, "wav": wav}
    shutil.rmtree(d, ignore_errors=True)


S = {}


def H(tok):
    return {"Authorization": "Bearer " + tok}


def login(c, email, pw):
    r = c.post("/api/auth/login", json={"email": email, "password": pw, "want_token": True})
    assert r.status_code == 200, r.text
    c.cookies.clear()  # the shared test client authenticates with bearer tokens only
    return r.json()["token"]


def release_body(**kw):
    b = dict(title="Test Song", release_type="single", primary_artists=["Riya Sen"], label="Example Distribution",
             genre="Pop", language="Bengali", release_date=FUT(30), release_time="00:00", timezone="Asia/Kolkata",
             p_line="2026 Riya Sen", c_line="2026 Example Distribution", upc_mode="auto",
             stores=["spotify", "apple_music", "youtube_music", "jiosaavn"], territories=["WORLD"],
             tracks=[dict(title="Test Song", isrc_mode="auto", writers=[{"name": "Riya Sen", "share": 100}])])
    b.update(kw)
    return b


# ------------------------------------------------------------------ auth & users
def test_01_admin_login_and_wrong_password(c):
    assert c.post("/api/auth/login", json={"email": "admin@example.com", "password": "nope"}).status_code == 401
    S["admin"] = login(c, "admin@example.com", "Test-Admin-Pass-1")
    assert c.get("/api/me", headers=H(S["admin"])).json()["role"] == "admin"
    assert c.get("/api/me").status_code == 401


def test_02_create_sub_users(c):
    a = H(S["admin"])
    r = c.post("/api/users", headers=a, json=dict(email="riya@t.com", name="Riya Sen", artist_name="Riya Sen",
                                                password="Riya-Pass-12345", admin_cut_pct=20))
    assert r.status_code == 201, r.text
    S["ua"] = r.json()["id"]
    r = c.post("/api/users", headers=a, json=dict(email="arjun@t.com", name="Arjun Das", artist_name="Arjun Das",
                                                password="Arjun-Pass-12345", admin_cut_pct=35))
    S["ub"] = r.json()["id"]
    assert c.post("/api/users", headers=a, json=dict(email="x@t.com", name="X", password="Xxxxxxxxxx1",
                                                   admin_cut_pct=150)).status_code == 422
    assert c.post("/api/users", headers=a, json=dict(email="riya@t.com", name="dup", password="Xxxxxxxxxx1",
                                                   admin_cut_pct=10)).status_code == 409
    S["a"] = login(c, "riya@t.com", "Riya-Pass-12345")
    S["b"] = login(c, "arjun@t.com", "Arjun-Pass-12345")
    assert c.get("/api/users", headers=H(S["a"])).status_code == 403


# ------------------------------------------------------------------ releases & validation
def test_03_validation_failures(c):
    a = H(S["a"])
    bad = [
        release_body(upc_mode="own", upc="123456789013"),            # wrong check digit
        release_body(upc_mode="own", upc="12345"),                   # too short
        release_body(title="x" * 121),
        release_body(tracks=[dict(title="T", isrc_mode="own", isrc="IN-ABC-26")]),
        release_body(tracks=[dict(title="T", writers=[{"name": "A", "share": 60}, {"name": "B", "share": 30}])]),
        release_body(stores=["spotify", "myspace"]),
        release_body(territories=["IN", "XX"]),
        release_body(release_time="25:00"),
        release_body(tracks=[dict(title="Same"), dict(title="Same")]),
        release_body(preorder_enabled=True, preorder_date=FUT(40)),
    ]
    for b in bad:
        r = c.post("/api/releases", headers=a, json=b)
        assert r.status_code == 422, (bad.index(b), r.text[:200])
        assert r.json()["detail"]["errors"]


def test_04_create_release_own_codes_and_profiles(c):
    a = H(S["a"])
    upc = upc_with_check("19000000001")
    S["upc"] = upc
    body = release_body(title="Own Codes Song", upc_mode="own", upc=upc,
                        tracks=[dict(title="Own Codes Song", isrc_mode="own", isrc="IN-A1U-26-00001",
                                     writers=[{"name": "Riya", "share": 50}, {"name": "Amit", "share": 50}])],
                        artist_profiles={"spotify": {"mode": "existing", "url": "https://open.spotify.com/artist/4Z8W4fKeB5YxbusRsdQVPb"},
                                         "apple_music": {"mode": "new"}})
    r = c.post("/api/releases", headers=a, json=body)
    assert r.status_code == 201, r.text
    rel = r.json()
    assert rel["upc"] == upc and rel["tracks"][0]["isrc"] == "INA1U2600001"
    assert rel["artist_profiles"]["spotify"]["id"] == "4Z8W4fKeB5YxbusRsdQVPb"
    assert rel["artist_profiles"]["apple_music"]["mode"] == "new"
    S["r_own"] = rel["id"]
    # duplicate UPC on another release is refused
    r = c.post("/api/releases", headers=a, json=release_body(title="Dup", upc_mode="own", upc=upc))
    assert r.status_code == 422 and "already used" in r.text
    # bad pasted profile link
    r = c.post("/api/releases", headers=a, json=release_body(artist_profiles={"spotify": {"mode": "existing", "url": "https://example.com/x"}}))
    assert r.status_code == 422


def test_05_profile_search(c, monkeypatch):
    from app import profiles
    calls = []

    def fake(url, data=None, headers=None):
        calls.append(url)
        if "search" in url:
            return {"results": [{"artistId": 111, "artistName": "Riya Sen", "artistLinkUrl": "https://music.apple.com/us/artist/riya-sen/111?uo=4", "primaryGenreName": "Pop"},
                                {"artistId": 222, "artistName": "Riya Sen", "artistLinkUrl": "https://music.apple.com/us/artist/riya-sen/222?uo=4", "primaryGenreName": "Folk"},
                                {"artistId": 333, "artistName": "Riya Sen, Arko & Mitali", "artistLinkUrl": "https://music.apple.com/us/artist/x/333", "primaryGenreName": "Pop"},
                                {"artistId": 111, "artistName": "Riya Sen", "artistLinkUrl": "https://music.apple.com/us/artist/riya-sen/111", "primaryGenreName": "Pop"}]}
        return {"results": [{"wrapperType": "artist"}, {"wrapperType": "collection", "collectionName": "Monsoon", "artworkUrl100": "https://is1.example/a.jpg"}]}

    def fake_head(url, max_bytes=0, headers=None):  # artist page: 111 has its own photo, 222 only an album cover
        img = ("https://is1-ssl.mzstatic.com/image/thumb/AMCArtistImages221/v4/aa/p.png/1200x630cw.png" if url.endswith("/111")
               else "https://is1-ssl.mzstatic.com/image/thumb/Music211/v4/ec/cover.jpg/1200x630cw.png")
        return f'<meta property="og:image" content="{img}">'
    monkeypatch.setattr(profiles, "_http_json", fake)
    monkeypatch.setattr(profiles, "_read_head", fake_head)
    profiles._cache.clear()
    profiles._photo_cache.clear()
    r = c.get("/api/artists/search-profiles?platform=apple_music&q=Riya%20Sen", headers=H(S["a"]))
    j = r.json()
    assert r.status_code == 200 and j["search_available"] and len(j["results"]) == 2
    assert j["results"][0]["url"] == "https://music.apple.com/us/artist/riya-sen/111"  # tracking part removed
    assert j["results"][1]["genre"] == "Folk"
    # artist photo only (never an album/song cover), served through our own server; no photo -> None (initials)
    assert j["results"][0]["image"].startswith("/api/media/store-photo?u=") and "AMCArtistImages" in j["results"][0]["image"]
    assert "300x300cc.jpg" in j["results"][0]["image"] and j["results"][1]["image"] is None
    assert all("," not in x["name"] for x in j["results"])  # credit strings like "A, B & C" are not artist profiles
    assert all("Riya" in u for u in calls if "search" in u)  # only the typed name is sent
    # Spotify stays switched off until server keys exist: no error, just paste-link
    j = c.get("/api/artists/search-profiles?platform=spotify&q=Riya", headers=H(S["a"])).json()
    assert j["search_available"] is False and j["results"] == []
    assert c.get("/api/artists/search-capabilities", headers=H(S["a"])).json()["apple_music"] is True
    assert c.get("/api/artists/search-profiles?platform=myspace&q=x", headers=H(S["a"])).status_code == 422
    # store outage -> empty list, never a crash
    monkeypatch.setattr(profiles, "_http_json", lambda *a, **k: (_ for _ in ()).throw(OSError("down")))
    profiles._cache.clear()
    j = c.get("/api/artists/search-profiles?platform=apple_music&q=Nobody", headers=H(S["a"])).json()
    assert j["results"] == [] and j["busy"] is True


def test_06_auto_release_and_files(c, files):
    a = H(S["a"])
    r = c.post("/api/releases", headers=a, json=release_body(title="Auto Codes Song", stores=["spotify", "tiktok"]))
    assert r.status_code == 201
    rid = S["r_auto"] = r.json()["id"]
    assert r.json()["upc"] == "" and r.json()["stores"] == ["spotify", "tiktok"]
    # submit without files fails with clear messages
    r = c.post(f"/api/releases/{rid}/submit", headers=a)
    assert r.status_code == 422 and any("artwork" in e.lower() for e in r.json()["detail"]["errors"])
    for k, msg in (("small", "3000"), ("rect", "square"), ("cmyk", "RGB")):
        with open(files[k], "rb") as f:
            r = c.post(f"/api/releases/{rid}/artwork", headers=a, files={"file": (os.path.basename(files[k]), f)})
        assert r.status_code == 422 and msg in r.text, (k, r.text)
    for rr in (rid, S["r_own"]):
        with open(files["good"], "rb") as f:
            r = c.post(f"/api/releases/{rr}/artwork", headers=a, files={"file": ("cover.jpg", f, "image/jpeg")})
        assert r.status_code == 200 and r.json()["width"] == 3000
        r = c.post(f"/api/releases/{rr}/tracks/1/audio", headers=a, files={"file": ("song.ogg", io.BytesIO(b"OggS" + b"0" * 50))})
        assert r.status_code == 422
        r = c.post(f"/api/releases/{rr}/tracks/1/audio", headers=a, files={"file": ("song.wav", io.BytesIO(files["wav"]))})
        assert r.status_code == 200 and r.json()["format"] == "wav"
    assert c.post(f"/api/releases/{rid}/validate", headers=a).json()["ok"] is True


def test_07_submit_and_lifecycle(c):
    a, adm = H(S["a"]), H(S["admin"])
    for rid in (S["r_auto"], S["r_own"]):
        r = c.post(f"/api/releases/{rid}/submit", headers=a)
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "in_review" and "partner_release_id" not in r.json()   # partner id is admin-only
        assert c.get(f"/api/releases/{rid}", headers=adm).json()["partner_release_id"].startswith("MOCK-")
    rid = S["r_auto"]
    assert c.post(f"/api/releases/{rid}/status", headers=a, json={"status": "live"}).status_code == 403
    assert c.post(f"/api/releases/{rid}/status", headers=adm, json={"status": "live"}).status_code == 409
    assert c.put(f"/api/releases/{rid}", headers=a, json=release_body(title="Changed")).status_code == 409
    for rr in (S["r_auto"], S["r_own"]):
        for st in ("review_accepted", "exported", "live"):
            r = c.post(f"/api/releases/{rr}/status", headers=adm, json={"status": st})
            assert r.status_code == 200, r.text
    rel = c.get(f"/api/releases/{rid}", headers=a).json()
    assert rel["status"] == "live" and len(rel["upc"]) == 12 and V.gtin_check_ok(rel["upc"]) and rel["codes_source"] == "mock"
    assert V.ISRC_RE.match(rel["tracks"][0]["isrc"])


def test_08_new_profiles_saved_after_live_and_reused(c):
    a = H(S["a"])
    arts = c.get("/api/artists", headers=a).json()
    riya = next(x for x in arts if x["name"] == "Riya Sen")
    assert riya["spotify_url"].endswith("4Z8W4fKeB5YxbusRsdQVPb")          # picked existing profile kept
    assert riya["apple_music_url"].startswith("https://music.apple.com/")    # 'new' profile fetched after live
    rel = c.get(f"/api/releases/{S['r_own']}", headers=a).json()
    assert rel["artist_profiles"]["apple_music"].get("auto_fetched") is True
    # next release with no answers is prefilled from the saved profile
    r = c.post("/api/releases", headers=a, json=release_body(title="Second Song"))
    prof = r.json()["artist_profiles"]
    assert prof["spotify"]["mode"] == "existing" and prof["spotify"]["from_saved_profile"]
    S["r_second"] = r.json()["id"]
    # artist edits own link; invalid link refused; other user cannot edit
    assert c.patch(f"/api/artists/{riya['id']}", headers=a, json={"youtube_url": "https://www.youtube.com/@riyasen"}).status_code == 200
    assert c.patch(f"/api/artists/{riya['id']}", headers=a, json={"youtube_url": "https://vimeo.com/x"}).status_code == 422
    assert c.patch(f"/api/artists/{riya['id']}", headers=H(S["b"]), json={"youtube_url": ""}).status_code == 404


# ------------------------------------------------------------------ money
def test_09_ingest_ledger_math_idempotent(c):
    adm = H(S["admin"])
    # Arjun gets a live release too
    b = H(S["b"])
    r = c.post("/api/releases", headers=b, json=release_body(title="Arjun Track", primary_artists=["Arjun Das"]))
    S["r_b"] = r.json()["id"]
    from app import db
    db.ex("UPDATE releases SET status='live', release_date=? WHERE id=?", ((date.today() - timedelta(days=60)).isoformat(), S["r_b"]))
    db.ex("UPDATE releases SET release_date=? WHERE id IN (?,?)", ((date.today() - timedelta(days=45)).isoformat(), S["r_auto"], S["r_own"]))
    r1 = c.post("/api/admin/ingest", headers=adm, json={"days": 90}).json()
    assert r1["rows_new"] > 0 and r1["source"] == "mock"
    r2 = c.post("/api/admin/ingest", headers=adm, json={"days": 90}).json()
    assert r2["rows_new"] == 0, "re-ingest must not double count"
    s = c.get("/api/accounting/summary", headers=adm).json()
    rows = {u["user_id"]: u for u in s["users"]}
    for uid, pct in ((S["ua"], 20), (S["ub"], 35)):
        u = rows[uid]
        assert u["gross_cents"] > 0
        assert u["admin_cents"] + u["user_cents"] == u["gross_cents"]
        assert abs(u["admin_cents"] - u["gross_cents"] * pct / 100) <= len(db.q("SELECT id FROM streams WHERE owner_id=?", (uid,))) * 0.5 + 1
    for row in db.q("SELECT * FROM streams"):
        assert row["admin_cents"] == int((row["gross_cents"] * row["admin_cut_pct"] + 50) // 100)
        assert row["admin_cents"] + row["user_cents"] == row["gross_cents"]
    t = s["totals"]
    assert t["gross_cents"] == sum(u["gross_cents"] for u in s["users"])
    S["owed_a"] = rows[S["ua"]]["balance_cents"]


def test_10_cut_change_does_not_rewrite_history(c):
    adm = H(S["admin"])
    before = c.get("/api/accounting/summary", headers=adm).json()["totals"]["admin_cents"]
    c.patch(f"/api/users/{S['ua']}", headers=adm, json={"admin_cut_pct": 50})
    after = c.get("/api/accounting/summary", headers=adm).json()["totals"]["admin_cents"]
    assert before == after
    c.patch(f"/api/users/{S['ua']}", headers=adm, json={"admin_cut_pct": 20})


def test_11_payouts(c):
    adm = H(S["admin"])
    owed = S["owed_a"]
    assert c.post("/api/payouts", headers=adm, json={"user_id": S["ua"], "amount": owed / 100 + 1}).status_code == 422
    assert c.post("/api/payouts", headers=H(S["a"]), json={"user_id": S["ua"], "amount": 1}).status_code == 403
    half = round(owed / 200, 2)
    r = c.post("/api/payouts", headers=adm, json={"user_id": S["ua"], "amount": half, "method": "UPI", "reference": "TXN1"})
    assert r.status_code == 201
    me = c.get("/api/accounting/summary", headers=H(S["a"])).json()["totals"]
    assert me["paid_cents"] == int(round(half * 100)) and me["balance_cents"] == owed - int(round(half * 100))
    assert "your_share_pct" not in me and "admin_cut_pct" not in str(me)   # artist never sees the split
    assert len(c.get("/api/payouts", headers=H(S["a"])).json()) == 1
    assert len(c.get("/api/payouts", headers=H(S["b"])).json()) == 0


def test_12_isolation(c):
    a, b = H(S["a"]), H(S["b"])
    assert c.get(f"/api/releases/{S['r_own']}", headers=b).status_code == 404
    assert all(r["owner_id"] == S["ub"] for r in c.get("/api/releases", headers=b).json())
    assert c.get("/api/releases?owner_id=" + str(S["ua"]), headers=b).json()[0]["owner_id"] == S["ub"]
    an = c.get("/api/analytics", headers=b).json()
    led = c.get("/api/accounting/summary", headers=b).json()
    assert an["totals"]["revenue_cents"] == led["totals"]["user_cents"]
    assert "gross_cents" not in led["totals"] and "admin_cents" not in led["totals"]
    st = c.get("/api/accounting/statement", headers=b).json()
    assert st and "gross_cents" not in st[0]
    assert c.get("/api/accounting/statement?user_id=" + str(S["ua"]), headers=b).json() == st  # ignores other id
    assert c.get("/api/catalog/tracks", headers=b).json()[0]["owner_id"] == S["ub"]
    d = c.get("/api/dashboard", headers=a).json()
    assert d["scope"] == "user" and "owed_cents" not in d


def test_13_csv_export(c):
    r = c.get("/api/accounting/export.csv", headers=H(S["admin"]))
    assert r.status_code == 200 and r.text.splitlines()[0].startswith("user_id,name")
    r = c.get("/api/accounting/export.csv", headers=H(S["a"]))
    assert "user_usd" in r.text.splitlines()[0] and "gross" not in r.text.splitlines()[0]


# ------------------------------------------------------------------ services
def test_14_service_tickets_all_types(c):
    a = H(S["a"])
    live = S["r_auto"]
    ok = {
        "claim_release": {"video_urls": "https://www.youtube.com/watch?v=abc123\nhttps://youtu.be/xyz789", "reason": "Own video"},
        "oac_claim": {"youtube_channel_url": "https://www.youtube.com/@riyasen", "topic_channel_url": "https://www.youtube.com/channel/UC1234567890123456789012"},
        "release_mapping": {"platform": "Spotify", "correct_profile_url": "https://open.spotify.com/artist/4Z8W4fKeB5YxbusRsdQVPb"},
        "re_release": {"new_release_date": FUT(20), "changes": "New artwork and stores"},
        "greenlist": {"youtube_channel_url": "https://www.youtube.com/@fanchannel", "channel_name": "Fan Channel"},
    }
    for t, fields in ok.items():
        r = c.post("/api/tickets", headers=a, json={"type": t, "release_id": live, "fields": fields})
        assert r.status_code == 201, (t, r.text)
        assert "body" not in r.json() and "delivery" not in r.json()          # partner email is admin-side only
        j = next(x for x in c.get("/api/tickets", headers=H(S["admin"])).json() if x["id"] == r.json()["id"])
        assert j["delivery"] == "dry_run" and "UPC" in j["body"] and "Riya Sen" in j["body"]
    # reschedule needs an upcoming (not live) release
    assert c.post("/api/tickets", headers=a, json={"type": "reschedule", "release_id": live,
                                                   "fields": {"new_release_date": FUT(10)}}).status_code == 422
    r = c.post("/api/tickets", headers=a, json={"type": "reschedule", "release_id": S["r_second"], "fields": {"new_release_date": FUT(10)}})
    assert r.status_code == 201
    # validation
    assert c.post("/api/tickets", headers=a, json={"type": "claim_release", "release_id": live,
                                                   "fields": {"video_urls": "https://vimeo.com/1"}}).status_code == 422
    assert c.post("/api/tickets", headers=a, json={"type": "oac_claim", "release_id": S["r_second"],
                                                   "fields": ok["oac_claim"]}).status_code == 422  # not live yet
    assert c.post("/api/tickets", headers=a, json={"type": "re_release", "release_id": live,
                                                   "fields": {"new_release_date": "2020-01-01", "changes": "x"}}).status_code == 422
    assert c.post("/api/tickets", headers=H(S["b"]), json={"type": "greenlist", "release_id": live,
                                                           "fields": ok["greenlist"]}).status_code == 404
    adm = H(S["admin"])
    q = c.get("/api/tickets", headers=adm).json()
    assert len(q) == 6 and len(c.get("/api/tickets", headers=H(S["b"])).json()) == 0
    assert len(c.get("/api/outbox", headers=adm).json()) == 6
    assert all(o["to_addr"] == "partner support (server setting)" and o["status"] == "dry_run" for o in c.get("/api/outbox", headers=adm).json())
    r = c.patch(f"/api/tickets/{q[0]['id']}", headers=adm, json={"status": "in_progress", "admin_note": "chat opened"})
    assert r.json()["status"] == "in_progress"
    assert c.patch(f"/api/tickets/{q[0]['id']}", headers=a, json={"status": "resolved"}).status_code == 403


# ------------------------------------------------------------------ playlist pitching
def pitch(rid, **kw):
    b = dict(release_id=rid, primary_genre="Pop", moods=["Chill"], instruments=["Piano"], culture_language="Bengali",
             description="A warm Bengali pop song about first monsoon rain and new beginnings.", target_platforms=["Spotify", "JioSaavn"])
    b.update(kw)
    return b


def test_15_playlist_pitching(c):
    a, adm = H(S["a"]), H(S["admin"])
    r = c.post("/api/pitches", headers=a, json=pitch(S["r_second"]))
    assert r.status_code == 201, r.text
    p = r.json()
    assert "delivery" not in p and not any("7 days" in w for w in p["warnings"]) and p["spotify_guide"]
    assert c.post("/api/pitches", headers=a, json=pitch(S["r_second"])).status_code == 422          # duplicate
    assert c.post("/api/pitches", headers=a, json=pitch(S["r_auto"])).status_code == 422            # already live
    assert c.post("/api/pitches", headers=a, json=pitch(S["r_second"], target_platforms=["Myspace"])).status_code == 422
    assert c.post("/api/pitches", headers=a, json=pitch(S["r_second"], description="short")).status_code == 422
    assert c.post("/api/pitches", headers=a, json=pitch(S["r_second"], description="x" * 501)).status_code == 422
    assert c.post("/api/pitches", headers=a, json=pitch(S["r_second"], moods=["Chill", "Sad", "Happy", "Dark"])).status_code == 422
    # release in 3 days -> accepted with the 7-day warning
    r = c.post("/api/releases", headers=a, json=release_body(title="Soon Song", release_date=FUT(3)))
    p2 = c.post("/api/pitches", headers=a, json=pitch(r.json()["id"])).json()
    assert any("7 days" in w for w in p2["warnings"])
    t = [x for x in c.get("/api/tickets", headers=adm).json() if x["type"] == "playlist_pitch"]
    assert len(t) == 2 and "Song story" in t[0]["body"]
    assert c.patch(f"/api/pitches/{p['id']}", headers=a, json={"status": "playlisted"}).status_code == 403
    assert c.patch(f"/api/pitches/{p['id']}", headers=adm, json={"status": "pitched"}).json()["status"] == "pitched"
    assert c.patch(f"/api/pitches/{p2['id']}", headers=a, json={"status": "withdrawn"}).json()["status"] == "withdrawn"
    assert len(c.get("/api/pitches", headers=H(S["b"])).json()) == 0
    # after withdrawal the song can be pitched again
    assert c.post("/api/pitches", headers=a, json=pitch(p2["release_id"])).status_code == 201


# ------------------------------------------------------------------ API keys & integrations
def test_16_api_keys(c):
    adm = H(S["admin"])
    assert c.post("/api/api-keys", headers=H(S["a"]), json={"name": "x"}).status_code == 403
    k = c.post("/api/api-keys", headers=adm, json={"name": "Automation"}).json()
    assert k["key"].startswith("dsk_")
    r = c.get("/api/users", headers={"X-API-Key": k["key"]})
    assert r.status_code == 200 and len(r.json()) == 2
    assert c.get("/api/releases", headers={"Authorization": "Bearer " + k["key"]}).status_code == 200
    c.delete(f"/api/api-keys/{k['id']}", headers=adm)
    assert c.get("/api/users", headers={"X-API-Key": k["key"]}).status_code == 401
    keys = c.get("/api/api-keys", headers=adm).json()
    assert "key_hash" not in keys[0] and keys[0]["revoked"] == 1


def test_17_partner_oauth_and_openapi(c):
    adm = H(S["admin"])
    st = c.get("/api/partner/status", headers=adm).json()
    assert st["mode"] == "mock" and st["credentials_configured"] is False
    url = c.get("/api/partner/connect", headers=adm).json()["authorize_url"]
    assert url.startswith("https://auth.example-partner.test/oauth/authorize?") and "code_challenge_method=S256" in url and "state=" in url
    assert c.get("/openapi.json").status_code == 401 and c.get("/docs").status_code == 401   # API docs: admin only
    spec = c.get("/openapi.json", headers=adm).json()
    assert len(spec["paths"]) >= 35 and spec["info"]["title"] == "Example Distribution API"
    assert c.get("/docs", headers=adm).status_code == 200


def test_18_disable_user(c):
    adm = H(S["admin"])
    c.patch(f"/api/users/{S['ub']}", headers=adm, json={"status": "disabled"})
    assert c.get("/api/me", headers=H(S["b"])).status_code == 401  # sessions revoked
    assert c.post("/api/auth/login", json={"email": "arjun@t.com", "password": "Arjun-Pass-12345"}).status_code == 403
    c.patch(f"/api/users/{S['ub']}", headers=adm, json={"status": "active"})


def test_19_takedown_and_edit_live(c):
    a = H(S["a"])
    rel = c.get(f"/api/releases/{S['r_own']}", headers=a).json()
    body = release_body(title="Own Codes Song", version="Remastered", upc_mode="own", upc=S["upc"],
                        tracks=[dict(title="Own Codes Song", isrc_mode="own", isrc="INA1U2600001",
                                     writers=[{"name": "Riya", "share": 100}])])
    r = c.put(f"/api/releases/{rel['id']}", headers=a, json=body)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "edited" and r.json()["tracks"][0]["audio_file"]  # audio kept
    assert c.post(f"/api/releases/{S['r_auto']}/takedown", headers=a).json()["status"] == "takedown_pending"


# ------------------------------------------------------------------ stores, Content ID, territories
def test_20_store_catalog_contentid_territories(c):
    a = H(S["a"])
    assert c.get("/api/reference").status_code == 401
    ref = c.get("/api/reference", headers=H(S["a"])).json()
    assert "partner_mode" not in ref and "partner_mode" in c.get("/api/reference", headers=H(S["admin"])).json()
    cat = ref["store_catalog"]
    assert len(cat) >= 40 and all(x["name"] and x["color"].startswith("#") for x in cat)
    with_logo = [x for x in cat if x["logo"]]
    assert len(with_logo) >= 20
    for x in with_logo[:5]:
        r = c.get(x["logo"])
        assert r.status_code == 200 and r.text.startswith("<svg")
    all_ids = [x["id"] for x in cat]
    body = release_body(title="All Stores Song", stores=all_ids, youtube_content_id=True, facebook_content_id=False,
                        excluded_territories=["pk", "CN"])
    r = c.post("/api/releases", headers=a, json=body)
    assert r.status_code == 201, r.text
    rel = r.json()
    assert rel["stores"] == all_ids and rel["youtube_content_id"] == 1 and rel["facebook_content_id"] == 0
    assert rel["excluded_territories"] == ["CN", "PK"]
    assert "PK" not in rel["territories"] and "IN" in rel["territories"] and len(rel["territories"]) == len(ref["territories"]) - 2
    from app import distributor
    payload = {"platforms": rel["stores"], "youtube": bool(rel["youtube_content_id"])}
    assert payload["youtube"] is True
    # one-by-one selection and validation
    r = c.post("/api/releases", headers=a, json=release_body(title="Two Stores", stores=["spotify", "spotify", "jiosaavn"]))
    assert r.json()["stores"] == ["spotify", "jiosaavn"] and r.json()["territories"] == ["WORLD"]
    assert c.post("/api/releases", headers=a, json=release_body(excluded_territories=["ZZ"])).status_code == 422
    assert c.post("/api/releases", headers=a, json=release_body(stores=["youtube_content_id"])).status_code == 422
    r = c.post("/api/releases", headers=a, json=release_body(title="No stores", stores=[]))
    assert r.status_code == 422 and "store" in r.text.lower()


# ------------------------------------------------------------------ security
def test_21_password_hashing_and_policy(c):
    from app import db
    h = db.q1("SELECT password_hash FROM users WHERE email='riya@t.com'")["password_hash"]
    assert h.startswith("$argon2id$")
    adm = H(S["admin"])
    r = c.post("/api/users", headers=adm, json=dict(email="weak@t.com", name="W", password="abcdefghij", admin_cut_pct=10))
    assert r.status_code == 422
    r = c.post("/api/auth/password", headers=H(S["a"]), json={"current_password": "wrong-pass-1", "new_password": "Newpass-2026x"})
    assert r.status_code == 422


def test_22_cookie_session_csrf_and_headers(c):
    from fastapi.testclient import TestClient
    with TestClient(app) as b:
        r = b.post("/api/auth/login", json={"email": "riya@t.com", "password": "Riya-Pass-12345"})
        assert r.status_code == 200 and "token" not in r.json()
        sc = r.headers.get_list("set-cookie") if hasattr(r.headers, "get_list") else [r.headers["set-cookie"]]
        joined = " ".join(sc).lower()
        assert "dsp_session=" in joined and "httponly" in joined and "samesite=strict" in joined
        csrf = r.json()["csrf"]
        assert b.get("/api/me").status_code == 200                       # cookie works for reads
        body = release_body(title="Cookie Song")
        assert b.post("/api/releases", json=body).status_code == 403    # write without CSRF header refused
        assert b.post("/api/releases", json=body, headers={"X-CSRF-Token": "forged"}).status_code == 403
        assert b.post("/api/releases", json=body, headers={"X-CSRF-Token": csrf}).status_code == 201
        h = b.get("/").headers
        assert "default-src 'self'" in h["content-security-policy"] and "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"
        assert b.get("/api/me").headers["cache-control"] == "no-store"
        assert b.post("/api/auth/adopt").status_code in (403, 404)       # dev helper is off by default
        b.post("/api/auth/logout", headers={"X-CSRF-Token": csrf})
        assert b.get("/api/me").status_code == 401


def test_23_login_lockout(c):
    for _ in range(5):
        assert c.post("/api/auth/login", json={"email": "arjun@t.com", "password": "bad-guess-1"}).status_code == 401
    r = c.post("/api/auth/login", json={"email": "arjun@t.com", "password": "Arjun-Pass-12345"})
    assert r.status_code == 429
    from app import db
    db.ex("DELETE FROM login_attempts")
    assert c.post("/api/auth/login", json={"email": "nobody@t.com", "password": "x"}).status_code == 401  # same message


def test_24_idor_sweep(c):
    """Sub-user B must not read or change anything owned by A or the admin."""
    S["b"] = login(c, "arjun@t.com", "Arjun-Pass-12345")  # sessions were revoked when B was disabled in test_18
    b, aid = H(S["b"]), S["r_own"]
    for m, url in [("get", f"/api/releases/{aid}"), ("get", f"/api/releases/{aid}/cover"),
                   ("put", f"/api/releases/{aid}"), ("post", f"/api/releases/{aid}/submit"),
                   ("post", f"/api/releases/{aid}/validate"), ("post", f"/api/releases/{aid}/takedown"),
                   ("get", f"/api/services/prefill?release_id={aid}")]:
        kw = {"json": release_body()} if m == "put" else {}
        assert getattr(c, m)(url, headers=b, **kw).status_code == 404, url
    for m, url in [("get", "/api/users"), ("get", "/api/outbox"), ("post", "/api/admin/ingest"), ("get", "/api/api-keys"),
                   ("get", "/api/partner/status"), ("post", f"/api/releases/{aid}/status"), ("patch", f"/api/users/{S['ua']}")]:
        kw = {"json": {}} if m in ("post", "patch") else {}
        assert getattr(c, m)(url, headers=b, **kw).status_code in (403, 422), url
    t = c.get("/api/tickets", headers=H(S["admin"])).json()[0]["id"]
    assert c.patch(f"/api/tickets/{t}", headers=b, json={"status": "resolved"}).status_code == 403
    p = c.get("/api/pitches", headers=H(S["a"])).json()[0]["id"]
    assert c.patch(f"/api/pitches/{p}", headers=b, json={"status": "withdrawn"}).status_code == 404
    assert c.get("/api/releases/" + str(aid) + "/cover").status_code == 401
    d = c.get("/api/dashboard", headers=b).json()
    assert all(s_["release_id"] != aid for s_ in d["songs"])


def test_25_upload_limits(c):
    a = H(S["a"])
    rid = c.post("/api/releases", headers=a, json=release_body(title="Big Files")).json()["id"]
    big = io.BytesIO(b"\xff\xd8\xff" + b"0" * (37 * 1024 * 1024))
    r = c.post(f"/api/releases/{rid}/artwork", headers=a, files={"file": ("big.jpg", big, "image/jpeg")})
    assert r.status_code == 413
    r = c.post(f"/api/releases/{rid}/artwork", headers=a, files={"file": ("evil.jpg", io.BytesIO(b"<script>alert(1)</script>"), "image/jpeg")})
    assert r.status_code == 422
    r = c.post(f"/api/releases/{rid}/tracks/1/audio", headers=a, files={"file": ("x.wav", io.BytesIO(b"MZ\x90\x00" + b"0" * 100))})
    assert r.status_code == 422


def test_26_xss_payload_stored_as_text(c):
    a = H(S["a"])
    r = c.post("/api/releases", headers=a, json=release_body(title="<img src=x onerror=alert(1)>"))
    assert r.status_code == 201 and r.headers["content-type"].startswith("application/json")
    assert r.json()["title"] == "<img src=x onerror=alert(1)>"   # stored verbatim, escaped by the UI on render


def test_27_openapi_brand_only(c):
    import re as _re
    adm = H(S["admin"])
    txt = (c.get("/openapi.json", headers=adm).text + c.get("/docs", headers=adm).text + c.get("/").text +
           open("static/app.js").read() + open("app/ui/admin.js").read())
    assert not _re.search(r"\b(ai|artificial|generated)\b", txt, _re.I)


# ------------------------------------------------------------------ labels
def test_28_labels_crud_and_isolation(c):
    adm, a, b = H(S["admin"]), H(S["a"]), H(S["b"])
    labs = c.get("/api/labels", headers=adm).json()
    house = next(l for l in labs if l["is_house"])
    assert house["name"] == "Example Distribution" and house["owner_name"]
    S["house"] = house["id"]
    # admin can add more of his own labels
    r = c.post("/api/labels", headers=adm, json={"name": "Northside Records"})
    assert r.status_code == 201
    S["lab_admin"] = r.json()["id"]
    r = c.post("/api/labels", headers=a, json={"name": "Riya Sen Music", "owner_id": S["ub"]})  # owner_id ignored for artists
    assert r.status_code == 201
    S["lab_a"] = r.json()["id"]
    assert c.post("/api/labels", headers=a, json={"name": "riya sen music"}).status_code == 409
    assert c.post("/api/labels", headers=a, json={"name": "Example Distribution"}).status_code == 409
    assert c.post("/api/labels", headers=a, json={"name": "<b>x</b>"}).status_code == 422
    assert r.json()["status"] == "pending"  # artist labels wait for admin approval
    r = c.post("/api/labels", headers=b, json={"name": "Ghat Street Records"})
    S["lab_b"] = r.json()["id"]
    for lid in (S["lab_a"], S["lab_b"]):
        assert c.post(f"/api/labels/{lid}/approve", headers=adm).status_code == 200
    # admin may create a label for an artist
    r = c.post("/api/labels", headers=adm, json={"name": "Arjun Live", "owner_id": S["ub"]})
    assert r.status_code == 201
    mine_b = {l["name"] for l in c.get("/api/labels", headers=b).json()}
    assert mine_b == {"Example Distribution", "Ghat Street Records", "Arjun Live"}
    la = c.get("/api/labels", headers=a).json()
    assert {l["name"] for l in la} == {"Example Distribution", "Riya Sen Music"}
    assert all("owner_name" not in l and "owner_id" not in l for l in la)
    all_adm = c.get("/api/labels", headers=adm).json()
    assert {"Riya Sen Music", "Ghat Street Records", "Northside Records"} <= {l["name"] for l in all_adm}
    # B cannot rename / delete / report A's label or the house label
    assert c.patch(f"/api/labels/{S['lab_a']}", headers=b, json={"name": "Hijack"}).status_code == 404
    assert c.delete(f"/api/labels/{S['lab_a']}", headers=b).status_code == 404
    assert c.get(f"/api/labels/{S['lab_a']}/report", headers=b).status_code == 404
    assert c.patch(f"/api/labels/{S['house']}", headers=a, json={"name": "Mine"}).status_code == 404
    assert c.delete(f"/api/labels/{S['house']}", headers=adm).status_code == 409


def test_29_release_under_label_and_delivery_lines(c):
    a, b, adm = H(S["a"]), H(S["b"]), H(S["admin"])
    r = c.post("/api/releases", headers=a, json=release_body(title="Label Song", label_id=S["lab_a"], p_line="", c_line=""))
    assert r.status_code == 201, r.text
    rel = r.json()
    assert rel["label"] == "Riya Sen Music" and rel["label_id"] == S["lab_a"]
    assert rel["p_line"].startswith("℗ ") and rel["p_line"].endswith("Riya Sen Music")
    S["r_lab"] = rel["id"]
    from app import distributor, db
    meta = distributor.to_partner_metadata(db.decode(db.q1("SELECT * FROM releases WHERE id=?", (rel["id"],))))
    assert meta["label"] == "Riya Sen Music" and "Riya Sen Music" in meta["pLine"]
    # cannot use someone else's label
    r = c.post("/api/releases", headers=b, json=release_body(title="Steal", label_id=S["lab_a"]))
    assert r.status_code == 422
    # free-text new label becomes a label request; release waits until it is approved
    r = c.post("/api/releases", headers=b, json=release_body(title="New Lab", label="Arjun Originals"))
    assert r.status_code == 422 and "approval" in r.text
    lab = next(l for l in c.get("/api/labels", headers=b).json() if l["name"] == "Arjun Originals")
    assert lab["status"] == "pending"
    assert c.post(f"/api/labels/{lab['id']}/approve", headers=adm).status_code == 200
    r = c.post("/api/releases", headers=b, json=release_body(title="New Lab", label="Arjun Originals"))
    assert r.status_code == 201 and r.json()["label"] == "Arjun Originals"
    # admin uploads under his own label, no owner needed
    r = c.post("/api/releases", headers=adm, json=release_body(title="Label Single", label_id=S["lab_admin"], primary_artists=["Label Admin"]))
    assert r.status_code == 201, r.text
    assert r.json()["owner_id"] == c.get("/api/me", headers=adm).json()["id"]
    # admin cannot put an artist's release under another artist's label
    r = c.post("/api/releases", headers=adm, json=release_body(title="Mixed", owner_id=S["ub"], label_id=S["lab_a"]))
    assert r.status_code == 422
    # label filter
    lst = c.get(f"/api/releases?label_id={S['lab_a']}", headers=a).json()
    assert lst and all(x["label"] == "Riya Sen Music" for x in lst)
    assert c.get(f"/api/releases?label_id={S['lab_a']}", headers=b).json() == []
    cat = c.get(f"/api/catalog/tracks?label_id={S['lab_a']}", headers=adm).json()
    assert cat and all(t["label_id"] == S["lab_a"] for t in cat)
    # rename follows into undelivered releases; delete blocked while used
    assert c.patch(f"/api/labels/{S['lab_a']}", headers=a, json={"name": "Riya Sen Records"}).status_code == 200
    assert c.get(f"/api/releases/{S['r_lab']}", headers=a).json()["label"] == "Riya Sen Records"
    assert c.delete(f"/api/labels/{S['lab_a']}", headers=a).status_code == 409
    tmp = c.post("/api/labels", headers=a, json={"name": "Temp Label"}).json()["id"]
    assert c.delete(f"/api/labels/{tmp}", headers=a).status_code == 200


def test_30_label_reports_scoped(c):
    a, b, adm = H(S["a"]), H(S["b"]), H(S["admin"])
    from app import db
    # move Riya's earning release under her label so the report has money in it
    db.ex("UPDATE releases SET label_id=? WHERE id=?", (S["lab_a"], S["r_own"]))
    rep = c.get(f"/api/labels/{S['lab_a']}/report", headers=a).json()
    t = rep["totals"]
    assert t["releases"] >= 2 and t["tracks"] >= 2 and t["streams"] > 0
    mine = db.q1("""SELECT SUM(s.user_cents) u, SUM(s.gross_cents) g FROM streams s JOIN releases r ON r.id=s.release_id
                    WHERE r.label_id=?""", (S["lab_a"],))
    assert t["revenue_cents"] == mine["u"] and rep["money_basis"] == "your earnings"
    assert "admin_cents" not in str(rep) and "gross" not in str(rep["by_month"])
    assert rep["by_month"] and rep["by_store"] and rep["by_country"]
    ra = c.get(f"/api/labels/{S['lab_a']}/report", headers=adm).json()
    assert ra["totals"]["revenue_cents"] == mine["g"] and ra["label"]["owner_name"] == "Riya Sen"
    assert ra["totals"]["admin_cents"] + ra["totals"]["user_cents"] == mine["g"]
    # house label: each artist sees only their own releases under it
    hb = c.get(f"/api/labels/{S['house']}/report", headers=b).json()
    assert all(x["id"] != S["r_own"] for x in hb["releases"])
    # overview table carries stats; analytics label filter
    row = next(l for l in c.get("/api/labels", headers=a).json() if l["id"] == S["lab_a"])
    assert row["streams"] == t["streams"] and row["revenue_cents"] == t["revenue_cents"] and row["tracks"] == t["tracks"]
    an = c.get(f"/api/analytics?label_id={S['lab_a']}", headers=a).json()
    assert an["totals"]["streams"] == t["streams"]
    assert c.get(f"/api/analytics?label_id={S['lab_a']}", headers=b).status_code == 404
    assert c.get(f"/api/labels/{S['lab_a']}/report?from=bad", headers=a).status_code == 422


# ------------------------------------------------------------------ artist privacy + payouts
def test_31_artist_never_sees_split_or_subuser_words(c):
    a = H(S["a"])
    for url in ("/api/me", "/api/dashboard", "/api/accounting/summary", "/api/wallet", "/api/analytics"):
        txt = c.get(url, headers=a).text
        assert "admin_cut" not in txt and "share_pct" not in txt and "admin_cents" not in txt, url
        assert "gross" not in txt.replace("money_basis", ""), url
    import re as _re
    ui = open("static/app.js").read() + open("static/index.html").read()
    assert not _re.search(r"sub[- ]?(user|account|dashboard)", ui, _re.I)   # the word never appears in the UI at all


def test_32_payout_details_encrypted_and_masked(c):
    a = H(S["a"])
    assert c.put("/api/wallet/details", headers=a, json={"preferred": "upi", "upi_id": "bad upi"}).status_code == 422
    assert c.put("/api/wallet/details", headers=a, json={"preferred": "bank", "bank_account": "12", "bank_ifsc": "X"}).status_code == 422
    r = c.put("/api/wallet/details", headers=a, json={"preferred": "bank", "upi_id": "riya.sen@okaxis",
              "bank_holder": "Riya Sen", "bank_account": "123456789012", "bank_ifsc": "SBIN0001234",
              "bank_name": "SBI", "paypal_email": "riya@example.com"})
    assert r.status_code == 200, r.text
    txt = c.get("/api/wallet", headers=a).text
    assert "123456789012" not in txt and "riya.sen@okaxis" not in txt and "9012" in txt
    from app import db
    raw = db.q1("SELECT enc_details FROM payout_accounts WHERE user_id=?", (S["ua"],))["enc_details"]
    assert "123456789012" not in raw and "okaxis" not in raw
    assert "123456789012" not in c.get("/api/users", headers=H(S["admin"])).text
    # saving one method keeps the others
    assert c.put("/api/wallet/details", headers=a, json={"preferred": "upi", "upi_id": "riya.sen@okaxis"}).status_code == 200
    d = c.get("/api/wallet", headers=a).json()["details"]
    assert {"upi", "bank", "paypal"} <= set(d) and c.get("/api/wallet", headers=a).json()["preferred"] == "upi"


def test_33_withdrawal_flow(c):
    a, b, adm = H(S["a"]), H(S["b"]), H(S["admin"])
    assert c.put("/api/admin/settings", headers=a, json={"min_withdrawal": 1}).status_code == 403
    assert c.put("/api/admin/settings", headers=adm, json={"min_withdrawal": 5}).status_code == 200
    w = c.get("/api/wallet", headers=a).json()
    avail = w["available_cents"]
    assert w["min_withdrawal_cents"] == 500 and avail > 1000
    assert c.post("/api/wallet/withdraw", headers=a, json={"amount": 4}).status_code == 422           # below minimum
    assert c.post("/api/wallet/withdraw", headers=a, json={"amount": avail / 100 + 1}).status_code == 422  # over balance
    assert c.post("/api/wallet/withdraw", headers=b, json={"amount": 6}).status_code == 422           # no details saved
    amt = round(avail / 300, 2)
    r = c.post("/api/wallet/withdraw", headers=a, json={"amount": amt, "method": "upi"})
    assert r.status_code == 201, r.text
    wid = r.json()["id"]
    w2 = c.get("/api/wallet", headers=a).json()
    assert w2["pending_cents"] == int(round(amt * 100)) and w2["available_cents"] == avail - int(round(amt * 100))
    # artist B cannot see/cancel/act on it; artists cannot use admin queue
    assert c.post(f"/api/wallet/withdraw/{wid}/cancel", headers=b).status_code == 404
    assert c.get("/api/admin/withdrawals", headers=a).status_code == 403
    assert c.patch(f"/api/admin/withdrawals/{wid}", headers=a, json={"status": "paid", "reference": "X"}).status_code == 403
    q = c.get("/api/admin/withdrawals", headers=adm).json()
    item = next(x for x in q if x["id"] == wid)
    assert item["status"] == "requested" and "riya.sen@okaxis" not in item["masked"] and "•" in item["masked"]
    full = c.get(f"/api/admin/withdrawals/{wid}/details", headers=adm).json()
    assert full["details"]["upi_id"] == "riya.sen@okaxis"
    assert c.patch(f"/api/admin/withdrawals/{wid}", headers=adm, json={"status": "approved"}).status_code == 200
    assert c.post(f"/api/wallet/withdraw/{wid}/cancel", headers=a).status_code == 409
    assert c.patch(f"/api/admin/withdrawals/{wid}", headers=adm, json={"status": "paid"}).status_code == 422  # reference needed
    paid_before = c.get("/api/wallet", headers=a).json()["paid_cents"]
    r = c.patch(f"/api/admin/withdrawals/{wid}", headers=adm, json={"status": "paid", "reference": "UTR123456"})
    assert r.status_code == 200 and r.json()["status"] == "paid"
    w3 = c.get("/api/wallet", headers=a).json()
    assert w3["paid_cents"] == paid_before + int(round(amt * 100)) and w3["pending_cents"] == 0
    assert w3["withdrawals"][0]["reference"] == "UTR123456"
    assert any(p["reference"] == "UTR123456" for p in c.get("/api/payouts", headers=a).json())
    assert c.patch(f"/api/admin/withdrawals/{wid}", headers=adm, json={"status": "rejected"}).status_code == 409
    # second request: cancel by artist, third: rejected by admin -> balance restored
    w4 = c.post("/api/wallet/withdraw", headers=a, json={"amount": 6}).json()["id"]
    assert c.post(f"/api/wallet/withdraw/{w4}/cancel", headers=a).status_code == 200
    w5 = c.post("/api/wallet/withdraw", headers=a, json={"amount": 6}).json()["id"]
    assert c.patch(f"/api/admin/withdrawals/{w5}", headers=adm, json={"status": "rejected", "note": "test"}).status_code == 200
    assert c.get("/api/wallet", headers=a).json()["pending_cents"] == 0


# ------------------------------------------------------------------ one-time setup links
def test_34_setup_link_single_use(c):
    adm = H(S["admin"])
    assert c.post(f"/api/users/{S['ub']}/setup-link", headers=H(S["a"])).status_code == 403
    r = c.post(f"/api/users/{S['ub']}/setup-link", headers=adm)
    assert r.status_code == 201
    tok = r.json()["url"].split("token=")[1]
    from app import db
    assert not db.q1("SELECT 1 FROM setup_tokens WHERE token_hash=?", (tok,))      # stored hashed only
    assert c.post("/api/auth/setup/check", json={"token": tok}).json()["email"] == "arjun@t.com"
    assert c.post("/api/auth/setup", json={"token": tok, "password": "short"}).status_code == 422
    from fastapi.testclient import TestClient
    with TestClient(app) as bclient:
        r = bclient.post("/api/auth/setup", json={"token": tok, "password": "Arjun-New-2026x"},
                         headers={"X-Forwarded-Proto": "https"})
        assert r.status_code == 200 and r.json()["user"]["email"] == "arjun@t.com"
        assert "secure" in " ".join(r.headers.get_list("set-cookie")).lower()
    assert c.post("/api/auth/setup", json={"token": tok, "password": "Arjun-New-2026y"}).status_code == 410  # single use
    assert c.post("/api/auth/login", json={"email": "arjun@t.com", "password": "Arjun-Pass-12345"}).status_code == 401
    S["b"] = login(c, "arjun@t.com", "Arjun-New-2026x")
    # expired token refused
    from app.main import mint_setup_token
    t2, _ = mint_setup_token(S["ub"], hours=-1)
    assert c.post("/api/auth/setup/check", json={"token": t2}).status_code == 410
    assert c.post("/api/auth/setup", json={"token": "x" * 40, "password": "Whatever-2026"}).status_code == 410


# ------------------------------------------------------------------ strict admin / artist separation
def _admin_routes():
    from fastapi.routing import APIRoute
    from app.security import admin_user
    out = []
    for r in app.routes:
        if not isinstance(r, APIRoute):
            continue
        deps, stack = set(), list(r.dependant.dependencies)
        while stack:
            d = stack.pop()
            deps.add(d.call)
            stack.extend(d.dependencies)
        if admin_user in deps:
            for m in r.methods:
                out.append((m, r.path_format))
    return out


def test_35_artist_blocked_from_every_admin_endpoint(c):
    import re as _re
    routes = _admin_routes()
    assert len(routes) >= 20, routes
    a = H(S["a"])
    for m, path in routes:
        url = _re.sub(r"\{[^}]+\}", "1", path)
        r = c.request(m, url, headers=a, json={})
        assert r.status_code == 403, (m, path, r.status_code, r.text[:120])
        r = c.request(m, url, json={})
        assert r.status_code == 401, (m, path, r.status_code)


def _keys(o, acc):
    if isinstance(o, dict):
        for k, v in o.items():
            acc.add(k)
            _keys(v, acc)
    elif isinstance(o, list):
        for v in o:
            _keys(v, acc)
    return acc


def test_36_artist_payloads_carry_no_admin_or_other_artist_data(c):
    from fastapi.routing import APIRoute
    from app.main import ARTIST_HIDDEN_KEYS
    a = H(S["a"])
    me = c.get("/api/me", headers=a).json()
    others = [u for u in c.get("/api/users", headers=H(S["admin"])).json() if u["id"] != me["id"]]
    admin_email = "admin@example.com"
    gets = [r.path for r in app.routes if isinstance(r, APIRoute) and "GET" in r.methods and "{" not in r.path]
    rel = c.get("/api/releases", headers=a).json()
    labs = c.get("/api/labels", headers=a).json()
    gets += [f"/api/releases/{x['id']}" for x in rel] + [f"/api/labels/{x['id']}/report" for x in labs]
    checked = 0
    for p in gets:
        r = c.get(p, headers=a)
        if r.status_code != 200 or "json" not in r.headers.get("content-type", ""):
            continue
        checked += 1
        body = r.text
        leaked = _keys(r.json(), set()) & ARTIST_HIDDEN_KEYS
        assert not leaked, (p, leaked)
        assert admin_email not in body and "admin_cut_pct" not in body, p
        for u in others:
            assert u["email"] not in body, (p, u["email"])
            assert f'"{u["name"]}"' not in body, (p, u["name"])
    assert checked >= 15
    d = c.get("/api/dashboard", headers=a).json()
    assert d["scope"] == "user" and "admin_cents" not in d and "top_users" not in d
    assert "admin_cut_pct" not in me


def test_37_admin_code_only_sent_to_admins(c):
    assert c.get("/ui/admin.js").status_code == 401
    assert c.get("/ui/admin.js", headers=H(S["a"])).status_code == 403
    r = c.get("/ui/admin.js", headers=H(S["admin"]))
    assert r.status_code == 200 and "Artist Accounts" in r.text and r.headers["cache-control"] == "no-store"
    pub = c.get("/static/app.js").text
    for s in ("Artist Accounts", "/api/admin", "/api/users", "admin_cut", "You keep", "Your Share", "example-partner",
              "partner", "Payout Requests", "owner_name"):
        assert s not in pub, s
    assert "sub-user" not in pub.lower() and "sub user" not in pub.lower()


def test_38_artist_cannot_touch_other_artist_objects(c):
    a, b, adm = H(S["a"]), H(S["b"]), H(S["admin"])
    b_rel = [x["id"] for x in c.get("/api/releases", headers=b).json()]
    b_lab = [x["id"] for x in c.get("/api/labels", headers=b).json() if not x["is_house"]]
    b_tix = [x["id"] for x in c.get("/api/tickets", headers=b).json()]
    a_rel = {x["id"] for x in c.get("/api/releases", headers=a).json()}
    assert b_rel and not (set(b_rel) & a_rel)
    for rid in b_rel:
        assert c.get(f"/api/releases/{rid}", headers=a).status_code == 404
        assert c.get(f"/api/releases/{rid}/cover", headers=a).status_code == 404
        assert c.put(f"/api/releases/{rid}", headers=a, json={}).status_code in (404, 422)
        assert c.post(f"/api/releases/{rid}/submit", headers=a).status_code == 404
        assert c.get(f"/api/services/prefill?release_id={rid}", headers=a).status_code == 404
    for lid in b_lab:
        assert c.get(f"/api/labels/{lid}/report", headers=a).status_code == 404
        assert c.delete(f"/api/labels/{lid}", headers=a).status_code == 404
    for tid in b_tix:
        assert c.get(f"/api/tickets/{tid}", headers=a).status_code in (403, 404, 405)
    # statements / exports cannot be pointed at another account
    sa = c.get(f"/api/accounting/statement?user_id={S['ub']}", headers=a).text
    sb = c.get("/api/accounting/statement", headers=b).text
    assert sa != sb or sb == "[]"


# ------------------------------------------------------------------ brand-only rule (2026-12-12)
import re as _re  # noqa: E402
_THIRD = _re.compile(r"t[o0]{2}[ _]?l[o0]st|example-partner", _re.I)


def test_39_no_third_party_company_name_anywhere(c):
    adm, art = H(S["admin"]), H(S["a"])
    for path, h in [("/", {}), ("/static/app.js", {}), ("/ui/admin.js", adm), ("/openapi.json", adm)]:
        r = c.get(path, headers=h)
        assert r.status_code == 200 and not _THIRD.search(r.text), path
    gets = ["/api/me", "/api/reference", "/api/releases", "/api/labels", "/api/catalog/tracks", "/api/analytics",
            "/api/accounting/summary", "/api/wallet", "/api/tickets", "/api/pitches", "/api/dashboard", "/api/badges",
            "/api/announcements"]
    for p in gets:
        for h in (adm, art):
            r = c.get(p, headers=h)
            assert r.status_code == 200 and not _THIRD.search(r.text), p
    for p in ["/api/outbox", "/api/partner/status", "/api/admin/partner-settings", "/api/admin/pending", "/api/users"]:
        r = c.get(p, headers=adm)
        assert r.status_code == 200 and not _THIRD.search(r.text), p
    st = c.get("/api/partner/status", headers=adm).json()
    assert "api_base" not in st and "redirect_uri" not in st


def test_40_partner_mailbox_setting(c):
    adm, art = H(S["admin"]), H(S["a"])
    v = c.get("/api/admin/partner-settings", headers=adm).json()
    assert v["server_default_set"] and v["partner_support_email"] == ""          # server default never echoed
    assert c.put("/api/admin/partner-settings", headers=adm, json={"partner_support_email": "bad"}).status_code == 422
    assert c.put("/api/admin/partner-settings", headers=art, json={"partner_support_email": "a@b.co"}).status_code == 403
    assert c.get("/api/admin/partner-settings", headers=art).status_code == 403
    r = c.put("/api/admin/partner-settings", headers=adm, json={"partner_support_email": "desk@mailbox.test"})
    assert r.status_code == 200 and r.json()["partner_support_email"] == "desk@mailbox.test"
    rel = c.get("/api/releases", headers=art).json()
    rel = rel.get("items", rel) if isinstance(rel, dict) else rel
    t = c.post("/api/tickets", headers=art, json={"type": "reschedule", "release_id": rel[0]["id"],
                                                  "fields": {"new_date": FUT(60), "reason": "Promo moved"}})
    if t.status_code == 201:
        assert c.get("/api/outbox", headers=adm).json()[0]["to_addr"] == "desk@mailbox.test"
    c.put("/api/admin/partner-settings", headers=adm, json={"partner_support_email": ""})


def test_41_healthz(c):
    r = c.get("/healthz")
    assert r.status_code == 200 and r.json() == {"ok": True}


def test_42_return_reason_required_and_shown_to_artist(c):
    adm, art = H(S["admin"]), H(S["a"])
    r = c.post("/api/releases", headers=art, json=release_body(title="Reason Test"))
    assert r.status_code in (200, 201), r.text
    rid = r.json()["id"]
    if c.post(f"/api/releases/{rid}/submit", headers=art).status_code != 200:
        assert c.post(f"/api/releases/{rid}/status", headers=adm, json={"status": "in_review"}).status_code == 200
    assert c.get(f"/api/releases/{rid}", headers=adm).json()["status"] == "in_review"
    assert c.post(f"/api/releases/{rid}/status", headers=adm, json={"status": "rejected"}).status_code == 422
    msg = "Cover art contains a website address"
    assert c.post(f"/api/releases/{rid}/status", headers=adm, json={"status": "rejected", "note": msg}).status_code == 200
    rel = c.get(f"/api/releases/{rid}", headers=art).json()
    assert rel["status"] == "rejected" and rel["status_note"] == msg


def test_43_keyboard_and_back_button_friendly_ui(c):
    """Phone/desktop typing must never be blocked, and Back must step back (regression: 2026-12-12)."""
    import re
    src = open("src/app.src.js").read()
    bundles = c.get("/static/app.js").text + open("app/ui/admin.js").read()
    # an on* key handler written as an expression (`e => cond && fn()`) returns false for every other key,
    # which cancels typing and Backspace in that box
    assert not re.search(r"\.onkey(down|press|up)\s*=\s*\(?\w*\)?\s*=>\s*[^{\s]", src)
    for part in ("popstate", "pushHistory", "Escape", "isComposing", "enterkeyhint", "goStep"):
        assert part in bundles, part
    # typing in the country search must not redraw the input under the finger
    assert "n.setSelectionRange(pos, pos)" not in src
    css = c.get("/static/styles.css").text
    assert "font-size:16px" in css.replace(" ", "")  # phones do not zoom into inputs
    assert "Too Lost" not in bundles and "toolost" not in bundles.lower()


# ------------------------------------------------------------------ uploads, match check, store results (2026-12-12)
BGM = os.environ.get("DSP_TEST_AUDIO_DIR", "")  # optional: folder of real songs for the match-check tests
need_bgm = pytest.mark.skipif(not (shutil.which("fpcalc") and os.path.isdir(BGM)), reason="needs fpcalc + sample BGM")


def _ready_release(c, tok, files, title, audio, **kw):
    """Create a release with cover + audio and submit it. Returns the release json after submit."""
    h = H(tok)
    r = c.post("/api/releases", headers=h, json=release_body(title=title, tracks=[dict(title=title, isrc_mode="auto",
               writers=[{"name": "Writer", "share": 100}])], **kw))
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    with open(files["good"], "rb") as f:
        assert c.post(f"/api/releases/{rid}/artwork", headers=h, files={"file": ("c.jpg", f)}).status_code == 200
    with open(audio, "rb") as f:
        r = c.post(f"/api/releases/{rid}/tracks/1/audio", headers=h, files={"file": (os.path.basename(audio), f)})
    assert r.status_code == 200, r.text
    r = c.post(f"/api/releases/{rid}/submit", headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def test_44_upload_replace_preview_delete(c, files):
    import app.config as cfg
    a, b, adm = H(S["a"]), H(S["b"]), H(S["admin"])
    rid = c.post("/api/releases", headers=a, json=release_body(title="Upload Flow")).json()["id"]
    up = lambda name, data, h=a: c.post(f"/api/releases/{rid}/tracks/1/audio", headers=h, files={"file": (name, io.BytesIO(data))})  # noqa: E731
    assert up("a.wav", files["wav"]).json()["format"] == "wav"
    mp3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\xff\xfb\x90\x00" * 300
    assert up("a.mp3", mp3).json()["format"] == "mp3"                      # replace with another format
    d = cfg.UPLOAD_DIR / str(rid)
    assert sorted(p.name for p in d.glob("track1.*")) == ["track1.mp3"]   # old file removed
    # wrong content / wrong extension / script disguised as audio
    for name, data in (("x.wav", b"#!/bin/sh\nrm -rf /\n" + b"0" * 40), ("notes.mp3", b"hello world, not audio" * 3), ("a.ogg", b"OggS" + b"0" * 40)):
        assert up(name, data).status_code == 422, name
    assert sorted(p.name for p in d.glob("track1.*")) == ["track1.mp3"]
    # too large: refused, and the previous good file is kept (cancelled/failed uploads never replace it)
    old = cfg.MAX_AUDIO_MB
    cfg.MAX_AUDIO_MB = 1
    try:
        assert up("big.wav", files["wav"][:44] + b"\x00" * (2 * 1024 * 1024)).status_code == 413
    finally:
        cfg.MAX_AUDIO_MB = old
    assert sorted(p.name for p in d.glob("*") if not p.name.startswith("cover")) == ["track1.mp3"]
    # preview player: owner and admin can stream (with byte ranges), another artist cannot
    r = c.get(f"/api/releases/{rid}/tracks/1/audio", headers=a)
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg")
    r = c.get(f"/api/releases/{rid}/tracks/1/audio", headers={**a, "Range": "bytes=0-99"})
    assert r.status_code == 206 and len(r.content) == 100
    assert c.get(f"/api/releases/{rid}/tracks/1/audio", headers=adm).status_code == 200
    assert c.get(f"/api/releases/{rid}/tracks/1/audio", headers=b).status_code == 404
    assert c.get(f"/api/releases/{rid}/tracks/1/audio").status_code == 401
    # delete draft: other artist cannot, owner can, files are gone
    assert c.delete(f"/api/releases/{rid}", headers=b).status_code == 404
    assert c.delete(f"/api/releases/{rid}", headers=a).status_code == 200
    assert not d.exists() and c.get(f"/api/releases/{rid}", headers=a).status_code == 404
    # submitted releases cannot be deleted
    assert c.delete(f"/api/releases/{S['r_auto']}", headers=a).status_code == 409


@need_bgm
def test_45_match_check_same_trimmed_partial_and_no_false_match(c, files):
    adm = H(S["admin"])
    orig = _ready_release(c, S["a"], files, "Midnight Rain (sample)", f"{BGM}/midnight-rain-piano.wav")
    S["m_orig"] = orig["id"]
    cabin = _ready_release(c, S["a"], files, "Cozy Cabin (sample)", f"{BGM}/cozy-cabin-guitar.wav")
    trimmed = _ready_release(c, S["b"], files, "Night Rain Copy", f"{BGM}/copy-trimmed-reencoded.mp3")
    other = _ready_release(c, S["b"], files, "Morning Coffee (sample)", f"{BGM}/morning-coffee-keys.mp3")
    spliced = _ready_release(c, S["b"], files, "Starlight Spliced", f"{BGM}/spliced-starlight-with-cabin-30-55.mp3")
    rep = c.get(f"/api/releases/{trimmed['id']}/match-report", headers=adm).json()
    m = rep["tracks"][0]["matches"]
    assert m and m[0]["title"] == "Midnight Rain (sample)" and m[0]["coverage_pct"] > 80
    seg = m[0]["segments"][0]
    assert abs(seg["theirs"][0] - 4.0) <= 1.0 and seg["ours"][0] <= 1.0      # trimmed copy starts 4 s into the original
    assert "their 0:04" in rep["suggested_reason"] and "Not a worldwide check" in rep["scope"]
    assert "Midnight Rain" not in rep["suggested_reason"]   # unreleased song of another artist is never named to the artist
    assert c.get(f"/api/releases/{other['id']}/match-report", headers=adm).json()["tracks"][0]["matches"] == []
    sp = [x for x in c.get(f"/api/releases/{spliced['id']}/match-report", headers=adm).json()["tracks"][0]["matches"]
          if x["title"] == "Cozy Cabin (sample)"]
    assert len(sp) == 1 and len(sp[0]["segments"]) == 1
    s = sp[0]["segments"][0]
    assert abs(s["ours"][0] - 20) <= 1 and abs(s["ours"][1] - 45) <= 1, s    # copied section: our 0:20-0:45
    assert abs(s["theirs"][0] - 30) <= 1 and abs(s["theirs"][1] - 55) <= 1, s  # their 0:30-0:55
    assert sp[0]["part"].startswith("Part of the track")
    # artists cannot read the admin match report
    assert c.get(f"/api/releases/{trimmed['id']}/match-report", headers=H(S["b"])).status_code == 403
    # admin returns it with the match summary attached; the artist sees timestamps but no internal fields
    reason = rep["suggested_reason"]
    r = c.post(f"/api/releases/{trimmed['id']}/status", headers=adm, json={"status": "rejected", "note": reason, "include_match": True})
    assert r.status_code == 200
    art = c.get(f"/api/releases/{trimmed['id']}", headers=H(S["b"])).json()
    assert art["status"] == "rejected" and art["status_note"].startswith("Returned: this track matches a song")
    ms = art["match_summary"][0]
    assert ms["segments"] and "owner_id" not in ms and "confidence" not in ms and "release_id" not in ms
    # the original belongs to another artist and is not public yet, so its title is not revealed to this artist
    assert ms["song"] == "a song already in our catalog" and "Midnight Rain" not in str(art)
    n = c.get("/api/notifications", headers=H(S["b"])).json()
    assert n["unread"] >= 1 and any(x["title"].startswith("Returned:") for x in n["items"])
    assert c.post("/api/notifications/read", headers=H(S["b"]), json={}).status_code == 200
    assert c.get("/api/notifications", headers=H(S["b"])).json()["unread"] == 0


@need_bgm
def test_46_auto_return_strong_match(c, files):
    adm = H(S["admin"])
    assert c.put("/api/admin/match-settings", headers=H(S["a"]), json={"auto_reject": True}).status_code == 403
    assert c.put("/api/admin/match-settings", headers=adm, json={"auto_reject": True, "min_pct": 30, "min_sec": 20}).json()["auto_reject"]
    try:
        # make the original public so its name can be shown
        for st in ("review_accepted", "exported", "live"):
            assert c.post(f"/api/releases/{S['m_orig']}/status", headers=adm, json={"status": st}).status_code == 200
        dup = _ready_release(c, S["b"], files, "My New Song", f"{BGM}/midnight-rain-piano.mp3")
        assert dup["status"] == "rejected"
        assert "Midnight Rain (sample) by Riya Sen" in dup["status_note"] and "original music" in dup["status_note"]
        assert dup["match_summary"][0]["coverage_pct"] > 90
        fine = _ready_release(c, S["b"], files, "Tone Study Original", f"{BGM}/tone-study-unique.wav")
        assert fine["status"] == "in_review"
    finally:
        c.put("/api/admin/match-settings", headers=adm, json={"auto_reject": False, "min_pct": 30, "min_sec": 20})


def test_47_store_results_reach_artist(c, files):
    adm, a = H(S["admin"]), H(S["a"])
    ids = []
    for i in range(3):
        r = c.post("/api/releases", headers=a, json=release_body(title=f"Store Result {i}"))
        rid = r.json()["id"]
        with open(files["good"], "rb") as f:
            c.post(f"/api/releases/{rid}/artwork", headers=a, files={"file": ("c.jpg", f)})
        c.post(f"/api/releases/{rid}/tracks/1/audio", headers=a, files={"file": ("s.wav", io.BytesIO(files["wav"]))})
        assert c.post(f"/api/releases/{rid}/submit", headers=a).status_code == 200
        for st in ("review_accepted", "exported"):
            assert c.post(f"/api/releases/{rid}/status", headers=adm, json={"status": st}).status_code == 200
        ids.append(rid)
    sim = lambda rid, **k: c.post(f"/api/admin/releases/{rid}/simulate-store-result", headers=adm, json=k)  # noqa: E731
    assert c.post(f"/api/admin/releases/{ids[0]}/simulate-store-result", headers=a, json={"outcome": "approve"}).status_code == 403
    # 1) stores ask for information (proof of rights)
    assert sim(ids[0], outcome="info", reason_code="RIGHTS_PROOF").json()["result"] == "info_requested"
    rel = c.get(f"/api/releases/{ids[0]}", headers=a).json()
    assert rel["status"] == "needs_documentation" and rel["status_note"].startswith("Example Distribution review team:")
    assert "proof" in rel["review_requests"][0]["message"].lower()
    assert "reason_code" not in str(rel["review_requests"]) and "raw_message" not in str(rel)
    assert c.post(f"/api/releases/{ids[0]}/reply", headers=H(S["b"]), json={"message": "not mine"}).status_code == 404
    assert c.post(f"/api/releases/{ids[0]}/reply", headers=a, json={"message": "I made it myself; project files attached via email."}).status_code == 200
    reqs = c.get("/api/admin/store-requests", headers=adm).json()
    ev = next(e for e in reqs if e["release_id"] == ids[0])
    assert ev["status"] == "artist_replied" and ev["reason_code"] == "RIGHTS_PROOF"
    assert c.get("/api/admin/pending", headers=adm).json()["artist_replies"] >= 1
    assert c.post(f"/api/admin/store-requests/{ev['id']}/answer", headers=adm, json={"message": "Artist confirms original work."}).json()["ok"]
    assert c.get(f"/api/releases/{ids[0]}", headers=a).json()["status"] == "exported"
    # 2) live everywhere except one store
    assert sim(ids[1], outcome="store_reject", reason_code="ARTWORK_TEXT", stores=["apple_music"]).json()["result"] == "live"
    rel = c.get(f"/api/releases/{ids[1]}", headers=a).json()
    assert rel["status"] == "live" and rel["store_status"]["apple_music"]["state"] == "rejected"
    assert rel["store_status"]["spotify"]["state"] == "live" and "cover art" in rel["store_status"]["apple_music"]["message"].lower()
    # 3) full rejection
    assert sim(ids[2], outcome="reject", reason_code="METADATA_FORMAT").json()["result"] == "rejected"
    rel = c.get(f"/api/releases/{ids[2]}", headers=a).json()
    assert rel["status"] == "rejected" and "formatted" in rel["status_note"]
    items = c.get("/api/notifications", headers=a).json()["items"]
    assert any("review team" in x["text"] for x in items) and any("not on Apple Music" in x["title"] for x in items)
    # 4) background check with nothing queued leaves releases alone
    assert c.post("/api/admin/store-results/poll", headers=adm).json()["checked"].get(str(ids[0]), "unchanged") in ("unchanged",)


def test_48_revenue_series_ranges_and_scope(c):
    adm, a, b = H(S["admin"]), H(S["a"]), H(S["b"])
    from app import db
    today = date.today()
    db.ex("INSERT INTO streams(release_id, owner_id, date, store, country, streams, gross_cents, admin_cut_pct, admin_cents, user_cents) VALUES (?,?,?,?,?,?,?,?,?,?)",
          (S["r_own"], S["ua"], today.isoformat(), "zz_test", "US", 1234, 5678, 17.6, 1000, 4678))
    for rng in ("30d", "3m", "6m", "12m", "ytd", "all"):
        j = c.get(f"/api/dashboard/series?range={rng}", headers=adm).json()
        assert j["points"] and j["totals"]["streams"] == sum(p["streams"] for p in j["points"])
        assert j["unit"] == ("day" if rng == "30d" else j["unit"])
    j30 = c.get("/api/dashboard/series?range=30d", headers=adm).json()
    assert j30["unit"] == "day" and len(j30["points"]) == 30 and j30["totals"]["streams"] >= 1234
    j12 = c.get("/api/dashboard/series?range=12m", headers=adm).json()
    assert j12["unit"] == "month" and len(j12["points"]) == 12
    jc = c.get(f"/api/dashboard/series?range=custom&from={today.isoformat()}&to={today.isoformat()}", headers=adm).json()
    assert jc["totals"]["revenue_cents"] >= 5678 and len(jc["points"]) == 1
    # artist only sees own money (user share), other artist sees none of it
    ja = c.get(f"/api/dashboard/series?range=custom&from={today.isoformat()}&to={today.isoformat()}", headers=a).json()
    assert ja["totals"]["revenue_cents"] >= 4678 and ja["totals"]["revenue_cents"] < jc["totals"]["revenue_cents"]
    jb = c.get(f"/api/dashboard/series?range=custom&from={today.isoformat()}&to={today.isoformat()}&owner_id={S['ua']}", headers=b).json()
    assert jb["totals"]["streams"] < jc["totals"]["streams"]  # owner_id ignored for artists
    # validation
    for q in ("range=bogus", "range=custom&from=2026-05-01&to=2026-01-01", "range=custom&from=x&to=y",
              "range=custom&from=2000-01-01&to=2026-01-01", "range=custom"):
        assert c.get("/api/dashboard/series?" + q, headers=adm).status_code == 422, q
    assert c.get("/api/dashboard/series").status_code == 401


def test_49_label_requests_need_admin_ok(c):
    adm, a, b = H(S["admin"]), H(S["a"]), H(S["b"])
    names = [f"Riya Label {i}" for i in range(12)]  # no limit on how many
    ids = []
    for n in names:
        r = c.post("/api/labels", headers=a, json={"name": n})
        assert r.status_code == 201 and r.json()["status"] == "pending"
        ids.append(r.json()["id"])
    assert c.get("/api/admin/pending", headers=adm).json()["label_requests"] >= 12
    req = c.get("/api/admin/label-requests", headers=adm).json()
    assert {x["id"] for x in req} >= set(ids)
    assert c.get("/api/admin/label-requests", headers=a).status_code == 403
    assert c.post(f"/api/labels/{ids[0]}/approve", headers=a).status_code == 403
    # pending label can't be used on a release
    r = c.post("/api/releases", headers=a, json=release_body(title="Pend Lab", label_id=ids[0]))
    assert r.status_code == 422 and "waiting for approval" in r.text
    # admin notified
    assert any("New label request" in n["title"] for n in c.get("/api/notifications", headers=adm).json()["items"]) \
        if isinstance(c.get("/api/notifications", headers=adm).json(), dict) else \
        any("New label request" in n["title"] for n in c.get("/api/notifications", headers=adm).json())
    # accept -> usable
    assert c.post(f"/api/labels/{ids[0]}/approve", headers=adm).status_code == 200
    r = c.post("/api/releases", headers=a, json=release_body(title="Approved Lab", label_id=ids[0]))
    assert r.status_code == 201
    # decline needs a reason; artist sees it
    assert c.post(f"/api/labels/{ids[1]}/decline", headers=adm, json={"reason": ""}).status_code == 422
    assert c.post(f"/api/labels/{ids[1]}/decline", headers=adm, json={"reason": "Name too close to a famous label"}).status_code == 200
    mine = {l["id"]: l for l in c.get("/api/labels", headers=a).json()}
    assert mine[ids[1]]["status"] == "declined" and "famous" in mine[ids[1]]["decline_reason"]
    assert mine[ids[2]]["status"] == "pending"
    # other artist never sees these
    assert not set(ids) & {l["id"] for l in c.get("/api/labels", headers=b).json()}
    # admin's own labels need no approval
    r = c.post("/api/labels", headers=adm, json={"name": "Instant Records"})
    assert r.json()["status"] == "approved"


def test_50_unlimited_artists_and_profile_links(c):
    adm, a, b = H(S["admin"]), H(S["a"]), H(S["b"])
    made = []
    for i in range(15):
        r = c.post("/api/artists", headers=a, json={"name": f"Riya Project {i}"})
        assert r.status_code == 201, r.text
        made.append(r.json()["id"])
    aid = made[0]
    good = {"amazon_music": "https://music.amazon.com/artists/B0ABC", "deezer": "https://www.deezer.com/artist/123",
            "soundcloud": "https://soundcloud.com/riya", "jiosaavn": "https://www.jiosaavn.com/artist/riya/abc",
            "gaana": "https://gaana.com/artist/riya", "instagram": "https://www.instagram.com/riya",
            "facebook": "https://www.facebook.com/riya", "tiktok": "https://www.tiktok.com/@riya",
            "website": "https://riyasen.in", "other": [{"label": "Bandcamp", "url": "https://riya.bandcamp.com"}]}
    r = c.patch(f"/api/artists/{aid}", headers=a, json={"links": good, "apple_music_url": "https://music.apple.com/in/artist/riya/12345"})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["links"]["deezer"] == good["deezer"] and j["links"]["other"][0]["label"] == "Bandcamp"
    assert j["profile_status"]["apple_music"]["state"] == "linked" and j["profile_status"]["spotify"]["state"] == "none"
    for bad in ({"instagram": "https://evil.com/riya"}, {"deezer": "http://www.deezer.com/a"}, {"website": "javascript:alert(1)"},
                {"other": [{"label": "", "url": "https://x.com"}]}, {"myspace": "https://myspace.com/x"}):
        assert c.patch(f"/api/artists/{aid}", headers=a, json={"links": bad}).status_code == 422, bad
    assert c.patch(f"/api/artists/{aid}", headers=a, json={"spotify_url": "https://open.spotify.com/user/x"}).status_code == 422
    # isolation
    assert c.get(f"/api/artists/{aid}", headers=b).status_code == 404
    assert c.patch(f"/api/artists/{aid}", headers=b, json={"links": {}}).status_code == 404
    assert not set(made) & {x["id"] for x in c.get("/api/artists", headers=b).json()}
    # admin can view/edit any, and create for an account
    assert c.get(f"/api/artists/{aid}", headers=adm).json()["links"]["gaana"] == good["gaana"]
    r = c.post("/api/artists", headers=adm, json={"name": "Admin Made Artist", "owner_id": S["ub"]})
    assert r.status_code == 201 and r.json()["owner_id"] == S["ub"]
    assert any(x["name"] == "Admin Made Artist" for x in c.get("/api/artists", headers=b).json())
    # admin creates an account with optional artists, or with none
    r = c.post("/api/users", headers=adm, json=dict(email="neha@t.com", name="Neha Roy", password="Test-Pass-2026x", admin_cut_pct=20,
                                                   artists=["Neha Roy", "Neha & The Rains"]))
    assert r.status_code == 201
    nid = r.json()["id"]
    assert {x["name"] for x in c.get(f"/api/artists?owner_id={nid}", headers=adm).json()} == {"Neha Roy", "Neha & The Rains"}
    r = c.post("/api/users", headers=adm, json=dict(email="solo@t.com", name="Solo", password="Test-Pass-2026x", admin_cut_pct=20))
    assert c.get(f"/api/artists?owner_id={r.json()['id']}", headers=adm).json() == []
    # delete an unused artist
    assert c.delete(f"/api/artists/{made[-1]}", headers=a).status_code == 200


def test_51_new_profile_requested_then_auto_linked_or_waiting(c, monkeypatch):
    from app import main as M
    a, adm = H(S["a"]), H(S["admin"])
    r = c.post("/api/artists", headers=a, json={"name": "Fresh Face"})
    fid = r.json()["id"]
    r = c.post("/api/releases", headers=a, json=release_body(title="Debut", primary_artists=["Fresh Face"],
                                                             artist_profiles={"apple_music": {"mode": "new"}, "spotify": {"mode": "new"}}))
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    st = c.get(f"/api/artists/{fid}", headers=a).json()["profile_status"]
    assert st["apple_music"]["state"] == "new_requested" and st["spotify"]["state"] == "new_requested"
    # store hasn't created the profile yet -> waiting
    monkeypatch.setattr(M, "_find_profile", lambda p, n, rel: None)
    M.link_new_profiles(rid)
    st = c.get(f"/api/artists/{fid}", headers=a).json()["profile_status"]
    assert st["apple_music"]["state"] == "waiting" and st["apple_music"]["stale"] is False
    # after a few days it says so gently
    from app import db
    import json as _j
    row = db.decode(db.q1("SELECT profile_status FROM artists WHERE id=?", (fid,)))["profile_status"]
    row["apple_music"]["since"] = "2026-01-01T00:00:00"
    db.ex("UPDATE artists SET profile_status=? WHERE id=?", (_j.dumps(row), fid))
    assert c.get(f"/api/artists/{fid}", headers=a).json()["profile_status"]["apple_music"]["stale"] is True
    # poller retries and finds Apple's new profile
    monkeypatch.setattr(M, "_find_profile", lambda p, n, rel: {"id": "998877", "url": "https://music.apple.com/us/artist/fresh-face/998877"} if p == "apple_music" else None)
    M.retry_waiting_profiles()
    j = c.get(f"/api/artists/{fid}", headers=a).json()
    assert j["apple_music_url"].endswith("998877") and j["profile_status"]["apple_music"]["state"] == "linked"
    assert j["profile_status"]["spotify"]["state"] == "waiting"
    nots = c.get("/api/notifications", headers=a).json()
    items = nots["items"] if isinstance(nots, dict) else nots
    assert any("Profile link added" in n["title"] for n in items)
    # pasting a link by hand clears the wait
    r = c.patch(f"/api/artists/{fid}", headers=a, json={"spotify_url": "https://open.spotify.com/artist/4Z8W4fKeB5YxbusRsdQVPa"})
    assert r.json()["profile_status"]["spotify"]["state"] == "linked"


def test_52_find_new_profile_matches_release_title(monkeypatch):
    from app import profiles

    def fake(url, data=None, headers=None):
        if "search" in url:
            return {"results": [{"artistId": 1, "artistName": "Fresh Face", "artistLinkUrl": "https://music.apple.com/us/artist/fresh-face/1"},
                                {"artistId": 2, "artistName": "Fresh Face", "artistLinkUrl": "https://music.apple.com/us/artist/fresh-face/2"}]}
        if "id=2" in url:
            return {"results": [{"wrapperType": "collection", "collectionName": "Debut - Single"}]}
        return {"results": [{"wrapperType": "collection", "collectionName": "Something Else"}]}
    monkeypatch.setattr(profiles, "_http_json", fake)
    profiles._cache.clear()
    assert profiles.find_new_profile("apple_music", "Fresh Face", "Debut")["id"] == "2"
    assert profiles.find_new_profile("apple_music", "Fresh Face", "Nope") is None


# ------------------------------------------------------------------ smart links + artist pictures (2026-12-12 v3)
def test_53_smart_link_auto_created_public_page_safe(c):
    a, b, adm = H(S["a"]), H(S["b"]), H(S["admin"])
    live = [x["id"] for x in c.get("/api/releases", headers=a).json() if x["status"] == "live"]
    assert live
    rid = S["r_sl"] = live[0]
    r = c.get(f"/api/releases/{rid}/smart-link", headers=a)
    assert r.status_code == 200, r.text
    o = r.json()
    assert o["mode"] == "live" and o["enabled"] and len(o["slug"]) >= 3 and o["stores"]
    page = c.get("/l/" + o["slug"])
    assert page.status_code == 200 and "Example Distribution" in page.text
    low = page.text.lower()
    for bad in ("riya@t.com", "@t.com", "upc", "isrc", "owner", "partner", "mock-", "too lost", "toolost"):
        assert bad not in low, bad
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    # store buttons only go to that release's own store link (no open redirect)
    st = o["stores"][0]["id"]
    g = c.get(f"/l/{o['slug']}/go/{st}", follow_redirects=False)
    assert g.status_code == 302 and g.headers["location"] == o["stores"][0]["url"]
    assert c.get(f"/l/{o['slug']}/go/evil", follow_redirects=False).status_code == 404
    assert c.get(f"/l/{o['slug']}/go/{st}?to=https://evil.example", follow_redirects=False).headers["location"] == o["stores"][0]["url"]
    assert c.get("/l/does-not-exist").status_code == 404 and c.get("/l/..%2Fapi").status_code == 404
    # visits / clicks are counted once per visitor and shown to the owner + admin
    o2 = c.get(f"/api/releases/{rid}/smart-link", headers=a).json()
    assert o2["views"] >= 1 and o2["clicks_total"] >= 1
    assert any(x["release_id"] == rid for x in c.get("/api/smart-links", headers=adm).json())
    assert all(x["release_id"] != rid for x in c.get("/api/smart-links", headers=b).json())
    # QR code
    q = c.get(f"/api/releases/{rid}/smart-link/qr.svg", headers=a)
    assert q.status_code == 200 and q.headers["content-type"].startswith("image/svg") and b"<svg" in q.content


def test_54_smart_link_edit_rules_and_isolation(c):
    a, b = H(S["a"]), H(S["b"])
    rid = S["r_sl"]
    for bad in ("ab", "Has Space", "x" * 41, "-dash", "api", "admin", "a--b", "<script>"):
        assert c.patch(f"/api/releases/{rid}/smart-link", headers=a, json={"slug": bad}).status_code == 422, bad
    r = c.patch(f"/api/releases/{rid}/smart-link", headers=a, json={"slug": "riya-monsoon"})
    assert r.status_code == 200 and r.json()["slug"] == "riya-monsoon"
    assert c.get("/l/riya-monsoon").status_code == 200
    # same short link on another live release (another account, changed by admin) -> taken
    adm = H(S["admin"])
    other = [x for x in c.get("/api/smart-links", headers=adm).json() if x["release_id"] != rid]
    assert other
    assert c.patch(f"/api/releases/{other[0]['release_id']}/smart-link", headers=adm, json={"slug": "riya-monsoon"}).status_code == 409
    # store links must point at that store
    st = c.get(f"/api/releases/{rid}/smart-link", headers=a).json()["stores"][0]["id"]
    assert c.patch(f"/api/releases/{rid}/smart-link", headers=a, json={"links": {st: "https://evil.example/x"}}).status_code == 422
    # another artist cannot read or change it
    assert c.get(f"/api/releases/{rid}/smart-link", headers=b).status_code == 404
    assert c.patch(f"/api/releases/{rid}/smart-link", headers=b, json={"enabled": False}).status_code == 404
    assert c.get(f"/api/releases/{rid}/smart-link/qr.svg", headers=b).status_code == 404
    # switched off -> public page gone; back on -> back
    assert c.patch(f"/api/releases/{rid}/smart-link", headers=a, json={"enabled": False}).status_code == 200
    assert c.get("/l/riya-monsoon").status_code == 404
    assert c.patch(f"/api/releases/{rid}/smart-link", headers=a, json={"enabled": True}).status_code == 200
    # a draft release has no public link
    d = c.post("/api/releases", headers=a, json=release_body(title="Draft Only")).json()["id"]
    assert c.get(f"/api/releases/{d}/smart-link", headers=a).status_code in (404, 409)


def test_55_profile_link_normalize_and_photo_proxy(c, monkeypatch):
    from app import profiles
    n = profiles.normalize_spotify
    want = "https://open.spotify.com/artist/06HL4z0CvFAxyc27GXpf02"
    for raw in (want, want + "?si=abc", "https://open.spotify.com/intl-de/artist/06HL4z0CvFAxyc27GXpf02",
                "spotify:artist:06HL4z0CvFAxyc27GXpf02", "06HL4z0CvFAxyc27GXpf02"):
        assert n(raw)[0] == want, raw
    for raw in ("https://open.spotify.com/track/06HL4z0CvFAxyc27GXpf02", "https://evil.com/artist/06HL4z0CvFAxyc27GXpf02", "hello"):
        assert n(raw) is None or n(raw)[0] is None, raw
    assert profiles.normalize_apple("https://music.apple.com/in/artist/example-artist/1234567890?uo=4")[1] == "1234567890"
    # only real artist pictures are accepted, never album / song covers or the store logo
    ok = lambda u: bool(profiles._APPLE_PHOTO_OK.match(u))  # noqa: E731
    assert ok("https://is1-ssl.mzstatic.com/image/thumb/AMCArtistImages221/v4/aa/p.png/1200x630cw.png")
    assert ok("https://is2-ssl.mzstatic.com/image/thumb/Features115/v4/aa/pr_source.png/1200x630cw.png")
    for bad in ("https://is1-ssl.mzstatic.com/image/thumb/Music211/v4/ec/cover.jpg/1200x630cw.png",
                "https://is1-ssl.mzstatic.com/image/thumb/Music116/v4/aa/artwork.jpg/1200x630cw.png",
                "https://music.apple.com/assets/meta/apple-music.png", "https://evil.com/AMCArtistImages1/x.png"):
        assert not ok(bad), bad
    # credit strings are not artist profiles
    assert profiles._is_collab("Arijit Singh, Arindom", "Arijit Singh") and profiles._is_collab("Monali Thakur & Arijit Singh", "arijit")
    assert not profiles._is_collab("Arijit Singh", "Arijit Singh") and not profiles._is_collab("Simon & Garfunkel", "Simon & Garfunkel")
    assert profiles._rank("Arijit Singh", "arijit singh") < profiles._rank("Arijit Singh Bora", "arijit singh")
    # preview endpoint: bad link -> friendly error, never a crash; sign-in needed
    j = c.get("/api/artists/profile-preview?platform=spotify&url=hello", headers=H(S["a"])).json()
    assert j["ok"] is False and j["error"]
    assert c.get("/api/artists/profile-preview?platform=spotify&url=x").status_code == 401
    # picture proxy: sign-in needed, store picture hosts only
    assert c.get("/api/media/store-photo?u=https%3A%2F%2Fis1-ssl.mzstatic.com%2Fx.jpg").status_code == 401
    for u in ("https://evil.com/x.jpg", "http://is1-ssl.mzstatic.com/x.jpg", "https://127.0.0.1/x.jpg", "file:///etc/passwd"):
        assert c.get("/api/media/store-photo", params={"u": u}, headers=H(S["a"])).status_code in (400, 404), u


# ------------------------------------------------------------------ white-label branding
def _png(w=200, h=200, fmt="PNG"):
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGB", (w, h), (10, 120, 200)).save(b, fmt)
    return b.getvalue()


def test_60_branding_public_and_admin_only(c):
    adm, a = H(S["admin"]), H(S["a"])
    b = c.get("/api/branding").json()
    assert b["name"] and "logo_url" in b and "color1" in b
    assert c.put("/api/admin/branding", headers=a, json={"name": "Hacked"}).status_code == 403
    assert c.post("/api/admin/branding/logo", headers=a, files={"file": ("l.png", _png(), "image/png")}).status_code == 403
    assert c.put("/api/admin/branding", headers=adm, json={"color1": "red"}).status_code == 422
    assert c.put("/api/admin/branding", headers=adm, json={"support_email": "not-an-email"}).status_code == 422
    assert c.put("/api/admin/branding", headers=adm, json={"name": "<script>"}).status_code == 422


def test_61_branding_rename_flows_everywhere(c):
    adm = H(S["admin"])
    old = c.get("/api/branding").json()["name"]
    r = c.put("/api/admin/branding", headers=adm, json={"name": "Acme Sound Co", "tagline": "Indie distribution",
                                                        "color1": "#112233", "color2": "#445566",
                                                        "support_email": "help@acme.example"})
    assert r.status_code == 200 and r.json()["name"] == "Acme Sound Co"
    page = c.get("/").text
    assert "<title>Acme Sound Co</title>" in page and "#112233" in page and 'name="dsp-brand"' in page
    assert c.get("/api/reference", headers=adm).json()["brand"]["name"] == "Acme Sound Co"
    house = next(l for l in c.get("/api/labels", headers=adm).json() if l["is_house"])
    assert house["name"] == "Acme Sound Co"   # default release label follows the company name
    assert c.get("/l/does-not-exist").text.count("Acme Sound Co") == 1
    c.put("/api/admin/branding", headers=adm, json={"name": old})
    assert next(l for l in c.get("/api/labels", headers=adm).json() if l["is_house"])["name"] == old


def test_62_logo_upload_validation(c):
    adm = H(S["admin"])
    r = c.post("/api/admin/branding/logo", headers=adm, files={"file": ("logo.png", _png(), "image/png")})
    assert r.status_code == 200, r.text
    url = r.json()["logo_url"]
    assert url.startswith("/brand/logo")
    g = c.get(url)
    assert g.status_code == 200 and g.headers["content-type"].startswith("image/")
    assert url.split("?")[0] in c.get("/").text
    # JPG is re-encoded; tiny or fake images, scripts in SVG and oversize files are refused
    assert c.post("/api/admin/branding/logo", headers=adm, files={"file": ("l.jpg", _png(fmt="JPEG"), "image/jpeg")}).status_code == 200
    assert c.post("/api/admin/branding/logo", headers=adm, files={"file": ("x.png", b"not an image", "image/png")}).status_code == 422
    assert c.post("/api/admin/branding/logo", headers=adm, files={"file": ("t.png", _png(8, 8), "image/png")}).status_code == 422
    bad_svg = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    assert c.post("/api/admin/branding/logo", headers=adm, files={"file": ("x.svg", bad_svg, "image/svg+xml")}).status_code == 422
    bad_svg2 = b'<svg xmlns="http://www.w3.org/2000/svg"><rect onload="alert(1)" width="9" height="9"/></svg>'
    assert c.post("/api/admin/branding/logo", headers=adm, files={"file": ("x.svg", bad_svg2, "image/svg+xml")}).status_code == 422
    big = b"<svg xmlns='http://www.w3.org/2000/svg'>" + b" " * (2 * 1024 * 1024 + 10) + b"</svg>"
    assert c.post("/api/admin/branding/logo", headers=adm, files={"file": ("big.svg", big, "image/svg+xml")}).status_code == 422
    good_svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" fill="#f0f"/></svg>'
    r = c.post("/api/admin/branding/logo", headers=adm, files={"file": ("ok.svg", good_svg, "image/svg+xml")})
    assert r.status_code == 200
    g = c.get(r.json()["logo_url"])
    assert g.headers["content-type"].startswith("image/svg") and "default-src 'none'" in g.headers.get("content-security-policy", "")
    assert c.delete("/api/admin/branding/logo", headers=adm).json()["logo_url"] == ""
    assert c.get("/brand/logo").status_code == 404
    assert c.get("/brand/../app.db").status_code == 404


# ------------------------------------------------------------------ forgot password
def test_63_forgot_password_neutral_and_reset(c):
    from app import db
    from app.main import mint_setup_token  # noqa: F401
    n0 = db.q1("SELECT COUNT(*) n FROM outbox WHERE kind='account'")["n"]
    r1 = c.post("/api/auth/forgot", json={"email": "riya@t.com"})
    r2 = c.post("/api/auth/forgot", json={"email": "nobody-here@t.com"})
    assert r1.status_code == r2.status_code == 200 and r1.json() == r2.json()   # no account enumeration
    rows = db.q("SELECT * FROM outbox WHERE kind='account' ORDER BY id DESC")
    assert len(rows) == n0 + 1 and rows[0]["to_addr"] == "riya@t.com" and rows[0]["status"] == "dry_run"
    assert "/#/reset?token=" in rows[0]["body"] and "30 minutes" in rows[0]["body"]
    tok = rows[0]["body"].split("/#/reset?token=")[1].split()[0]
    # only the hash is stored
    assert not db.q1("SELECT 1 FROM setup_tokens WHERE token_hash=?", (tok,))
    chk = c.post("/api/auth/setup/check", json={"token": tok}).json()
    assert chk["purpose"] == "reset" and chk["email"] == "riya@t.com"
    old_session = login(c, "riya@t.com", "Riya-Pass-12345")
    assert c.post("/api/auth/setup", json={"token": tok, "password": "short"}).status_code == 422
    r = c.post("/api/auth/setup", json={"token": tok, "password": "Riya-New-Pass-777"})
    assert r.status_code == 200
    c.cookies.clear()
    assert c.get("/api/me", headers=H(old_session)).status_code == 401           # other sessions signed out
    assert c.post("/api/auth/setup", json={"token": tok, "password": "Riya-New-Pass-888"}).status_code == 410  # single use
    S["a"] = login(c, "riya@t.com", "Riya-New-Pass-777")
    assert db.q("SELECT subject FROM outbox WHERE to_addr='riya@t.com' ORDER BY id DESC LIMIT 1")[0]["subject"].startswith("Your password was changed")


def test_64_forgot_password_expiry_and_old_tokens(c):
    from app import db
    c.post("/api/auth/forgot", json={"email": "arjun@t.com"})
    first = db.q("SELECT body FROM outbox WHERE to_addr='arjun@t.com' AND kind='account' ORDER BY id DESC")[0]["body"]
    t1 = first.split("/#/reset?token=")[1].split()[0]
    c.post("/api/auth/forgot", json={"email": "arjun@t.com"})
    second = db.q("SELECT body FROM outbox WHERE to_addr='arjun@t.com' AND kind='account' ORDER BY id DESC")[0]["body"]
    t2 = second.split("/#/reset?token=")[1].split()[0]
    assert c.post("/api/auth/setup/check", json={"token": t1}).status_code == 410   # a new request cancels older links
    db.ex("UPDATE setup_tokens SET expires_at='2000-01-01T00:00:00' WHERE purpose='reset' AND used_at IS NULL")
    assert c.post("/api/auth/setup/check", json={"token": t2}).status_code == 410   # expired


def test_65_forgot_password_rate_limited(c):
    for _ in range(3):
        c.post("/api/auth/forgot", json={"email": "ratelimit@t.com"})
    assert c.post("/api/auth/forgot", json={"email": "ratelimit@t.com"}).status_code == 429


# ------------------------------------------------------------------ email notifications
def test_66_email_prefs_honoured_and_isolated(c):
    from app import db
    a, b, adm = H(S["a"]), H(S["b"]), H(S["admin"])
    pa = c.get("/api/me/email-prefs", headers=a).json()["items"]
    kinds = {i["kind"] for i in pa}
    assert "releases" in kinds and "account" in kinds and not any(k.startswith("admin_") for k in kinds)
    assert next(i for i in pa if i["kind"] == "account")["locked"]
    pad = {i["kind"] for i in c.get("/api/me/email-prefs", headers=adm).json()["items"]}
    assert "admin_releases" in pad and "admin_payouts" in pad
    # artists cannot switch on admin alerts or switch off security email
    assert c.put("/api/me/email-prefs", headers=a, json={"admin_releases": True}).status_code == 422
    r = c.put("/api/me/email-prefs", headers=a, json={"account": False, "announcements": False})
    items = {i["kind"]: i["enabled"] for i in r.json()["items"]}
    assert items["account"] is True and items["announcements"] is False
    # B's preferences are untouched by A's change
    assert {i["kind"]: i["enabled"] for i in c.get("/api/me/email-prefs", headers=b).json()["items"]}["announcements"] is True
    n_a = db.q1("SELECT COUNT(*) n FROM outbox WHERE to_addr='riya@t.com' AND kind='announcements'")["n"]
    n_b = db.q1("SELECT COUNT(*) n FROM outbox WHERE to_addr='arjun@t.com' AND kind='announcements'")["n"]
    assert c.post("/api/announcements", headers=adm, json={"title": "Holiday schedule", "body": "Office closed"}).status_code == 201
    assert db.q1("SELECT COUNT(*) n FROM outbox WHERE to_addr='riya@t.com' AND kind='announcements'")["n"] == n_a
    assert db.q1("SELECT COUNT(*) n FROM outbox WHERE to_addr='arjun@t.com' AND kind='announcements'")["n"] == n_b + 1
    c.put("/api/me/email-prefs", headers=a, json={"announcements": True})


def _mail_release(c, a, files, title):
    rid = c.post("/api/releases", headers=a, json=release_body(title=title)).json()["id"]
    with open(files["good"], "rb") as f:
        assert c.post(f"/api/releases/{rid}/artwork", headers=a, files={"file": ("cover.jpg", f, "image/jpeg")}).status_code == 200
    assert c.post(f"/api/releases/{rid}/tracks/1/audio", headers=a,
                  files={"file": ("song.wav", io.BytesIO(files["wav"]))}).status_code == 200
    return rid


def test_67_release_and_admin_alert_emails(c, files):
    from app import db
    a, adm = H(S["a"]), H(S["admin"])
    mark = db.q1("SELECT COALESCE(MAX(id),0) m FROM outbox")["m"]
    rid = _mail_release(c, a, files, "Mail Test Song")
    sr = c.post(f"/api/releases/{rid}/submit", headers=a)
    assert sr.status_code == 200, sr.text
    rows = db.q("SELECT to_addr, kind, subject, body FROM outbox WHERE id>?", (mark,))
    assert any(r["to_addr"] == "riya@t.com" and r["kind"] == "releases" and "Mail Test Song" in r["subject"] for r in rows)
    assert any(r["to_addr"] == "admin@example.com" and r["kind"] == "admin_releases" for r in rows)
    assert not any(r["to_addr"] == "arjun@t.com" for r in rows)          # nobody else hears about it
    # admin switches off release alerts -> no more admin email, artist mail still arrives
    c.put("/api/me/email-prefs", headers=adm, json={"admin_releases": False})
    mark = db.q1("SELECT MAX(id) m FROM outbox")["m"]
    rid2 = _mail_release(c, a, files, "Mail Test Two")
    assert c.post(f"/api/releases/{rid2}/submit", headers=a).status_code == 200
    rows = db.q("SELECT to_addr, kind FROM outbox WHERE id>?", (mark,))
    assert not any(r["kind"] == "admin_releases" for r in rows) and any(r["to_addr"] == "riya@t.com" for r in rows)
    c.put("/api/me/email-prefs", headers=adm, json={"admin_releases": True})
    r = c.post(f"/api/releases/{rid2}/status", headers=adm, json={"status": "rejected", "note": "Artwork has a website address"})
    assert r.status_code == 200, r.text
    last = db.q("SELECT subject, body FROM outbox WHERE to_addr='riya@t.com' ORDER BY id DESC LIMIT 1")[0]
    assert "Returned" in last["subject"] and "website address" in last["body"]


def test_68_email_log_and_test_button_admin_only(c):
    a, adm = H(S["a"]), H(S["admin"])
    assert c.get("/api/admin/email-log", headers=a).status_code == 403
    assert c.post("/api/admin/email-test", headers=a).status_code == 403
    r = c.post("/api/admin/email-test", headers=adm).json()
    assert r["status"] == "dry_run" and r["mail"]["mode"] == "dry_run"
    log = c.get("/api/admin/email-log", headers=adm).json()
    assert log["items"][0]["subject"].startswith("Test email") and log["mail"]["enabled"] is False
    assert not any("example-partner.test" in (i["to_addr"] or "") for i in log["items"])


def test_69_welcome_email_on_new_account(c):
    from app import db
    adm = H(S["admin"])
    r = c.post("/api/users", headers=adm, json=dict(email="newbie@t.com", name="New Bie", password="Newbie-Pass-123",
                                                    admin_cut_pct=10))
    assert r.status_code == 201
    w = db.q("SELECT subject, body FROM outbox WHERE to_addr='newbie@t.com'")
    assert w and w[0]["subject"].startswith("Welcome to") and "/#/setup?token=" in w[0]["body"]


# ------------------------------------------------------------------ languages + reference lists
def test_70_languages_and_translations(c):
    a = H(S["a"])
    langs = c.get("/api/i18n/languages").json()
    codes = {l["code"] for l in langs["items"]}
    assert len(codes) >= 180 and {"en", "bn", "hi", "es", "pt", "fr", "ar", "id"} <= codes
    tr = {l["code"] for l in langs["items"] if l["translated"]}
    assert {"en", "bn", "hi", "es", "pt", "fr", "ar", "id"} <= tr
    ar = c.get("/api/i18n/ar").json()
    assert ar["rtl"] is True and ar["messages"].get("Sign in")
    assert c.get("/api/i18n/bn").json()["messages"].get("Releases")
    zu = c.get("/api/i18n/zu").json()          # no file yet -> English
    assert zu["messages"] == {} and zu["rtl"] is False
    assert c.get("/api/i18n/xx").json()["code"] == "en"
    assert c.put("/api/me/language", headers=a, json={"language": "bn"}).status_code == 200
    assert c.get("/api/me", headers=a).json()["language"] == "bn"
    assert c.put("/api/me/language", headers=a, json={"language": "klingon"}).status_code == 422
    assert c.put("/api/admin/language", headers=a, json={"language": "fr"}).status_code == 403
    assert c.put("/api/admin/language", headers=H(S["admin"]), json={"language": "fr"}).status_code == 200
    assert c.get("/api/branding").json()["default_language"] == "fr"
    c.put("/api/admin/language", headers=H(S["admin"]), json={"language": "en"})


def test_71_locale_files_valid():
    import json as _j
    import pathlib
    import re as _re
    en = _j.loads(pathlib.Path("static/locales/en.json").read_text())
    for f in pathlib.Path("static/locales").glob("*.json"):
        d = _j.loads(f.read_text())
        for k, v in d.items():
            if k.startswith("@"):
                continue
            assert k in en, f"{f.name}: unknown key {k!r}"
            assert sorted(_re.findall(r"\{\d\}", k)) == sorted(_re.findall(r"\{\d\}", v)), f"{f.name}: placeholders {k!r}"
            assert "<" not in v or "<" in k


def test_72_countries_genres_languages_reference(c):
    ref = c.get("/api/reference", headers=H(S["a"])).json()
    assert len(ref["countries"]) == 249 and len(ref["territories"]) == 249
    assert any(x["code"] == "IN" and x["flag"] for x in ref["countries"])
    assert len(ref["genres"]) >= 40 and sum(len(v) for v in ref["subgenres"].values()) >= 500
    assert "Instrumental" in ref["languages"] and len(ref["languages"]) >= 180
    a = H(S["a"])
    bad = c.post("/api/releases", headers=a, json=release_body(title="Bad Genre", genre="Not A Genre"))
    assert bad.status_code == 422 or "Genre" in str(c.post(f"/api/releases/{bad.json()['id']}/validate", headers=a).json())
    sub = ref["subgenres"]["Pop"][0]
    ok = c.post("/api/releases", headers=a, json=release_body(title="Sub Genre Song", genre="Pop", subgenre=sub, language="Zulu"))
    assert ok.status_code == 201, ok.text


def test_73_country_and_international_bank(c):
    a = H(S["a"])
    assert c.put("/api/me/country", headers=a, json={"country": "BD"}).json()["country"] == "BD"
    assert c.get("/api/me", headers=a).json()["country"] == "BD"
    assert c.put("/api/me/country", headers=a, json={"country": "ZZ"}).status_code == 422
    r = c.put("/api/wallet/details", headers=a, json={"preferred": "bank", "bank_holder": "Riya Sen", "bank_country": "DE",
                                                       "bank_account": "DE89370400440532013000", "bank_swift": "DEUTDEFF"})
    assert r.status_code == 200, r.text
    assert c.put("/api/wallet/details", headers=a, json={"preferred": "bank", "bank_holder": "Riya Sen", "bank_country": "DE",
                                                          "bank_account": "DE89370400440532013000", "bank_swift": "x"}).status_code == 422
    assert c.put("/api/wallet/details", headers=a, json={"preferred": "bank", "bank_holder": "Riya Sen", "bank_country": "IN",
                                                          "bank_account": "12345678", "bank_ifsc": "SBIN0001234"}).status_code == 200


def test_74_separate_admin_and_artist_hosts(c):
    """DSP_APP_HOST / DSP_ADMIN_HOST: each account type only on its own address."""
    from app import config
    old = (config.APP_HOSTS, config.ADMIN_HOSTS, config.HOST_SEPARATION)
    config.APP_HOSTS, config.ADMIN_HOSTS, config.HOST_SEPARATION = \
        ("app.example.test",), ("admin.example.test",), True
    try:
        app_h, adm_h = {"Host": "app.example.test"}, {"Host": "admin.example.test"}
        # sign-in is refused on the other side's address, allowed on its own
        assert c.post("/api/auth/login", headers=app_h,
                      json={"email": "admin@example.com", "password": "Test-Admin-Pass-1"}).status_code == 403
        r = c.post("/api/auth/login", headers=adm_h,
                   json={"email": "admin@example.com", "password": "Test-Admin-Pass-1", "want_token": True})
        assert r.status_code == 200, r.text
        adm_tok = r.json()["token"]
        c.cookies.clear()
        r = c.post("/api/users", headers={**adm_h, **H(adm_tok)},
                   json=dict(email="host-test@t.com", name="Host Test", artist_name="Host Test",
                             password="Host-Test-Pass-1", admin_cut_pct=20))
        assert r.status_code == 201, r.text
        assert c.post("/api/auth/login", headers=adm_h,
                      json={"email": "host-test@t.com", "password": "Host-Test-Pass-1"}).status_code == 403
        r = c.post("/api/auth/login", headers=app_h,
                   json={"email": "host-test@t.com", "password": "Host-Test-Pass-1", "want_token": True})
        assert r.status_code == 200, r.text
        S["host_artist"] = r.json()["token"]
        c.cookies.clear()
        # an existing session/API token is refused on the wrong address too
        assert c.get("/api/me", headers={**app_h, **H(adm_tok)}).status_code == 403
        assert c.get("/api/me", headers={**adm_h, **H(adm_tok)}).status_code == 200
        assert c.get("/api/me", headers={**app_h, **H(S["host_artist"])}).status_code == 200
        assert c.get("/api/me", headers={**adm_h, **H(S["host_artist"])}).status_code == 403
        # bare/other address: dashboards closed, root sends visitors to the artist address
        assert c.get("/api/me", headers={"Host": "example.test", **H(S["host_artist"])}).status_code == 404
        r = c.get("/", headers={"Host": "example.test"}, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "http://app.example.test/"
        assert c.get("/api/health", headers={"Host": "example.test"}).status_code == 200
        # signed-in visitor on the wrong address is redirected to their own
        c.cookies.clear()
        assert c.post("/api/auth/login", headers=adm_h,
                      json={"email": "admin@example.com", "password": "Test-Admin-Pass-1"}).status_code == 200
        r = c.get("/", headers=app_h, follow_redirects=False)
        assert r.status_code == 302 and r.headers["location"] == "http://admin.example.test/"
        assert c.get("/", headers=adm_h, follow_redirects=False).status_code == 200
        c.cookies.clear()
        # emailed/setup links point at the recipient's own address
        assert config.base_url_for("admin") == "https://admin.example.test"
        assert config.base_url_for("user") == "https://app.example.test"
    finally:
        config.APP_HOSTS, config.ADMIN_HOSTS, config.HOST_SEPARATION = old
        c.cookies.clear()
    # separation off again: classic single-domain behaviour
    assert c.get("/api/me", headers=H(S["admin"])).status_code == 200
