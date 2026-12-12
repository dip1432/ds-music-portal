"""Demo data so the dashboard can be shown before distribution partner credentials exist. Only runs with DSP_DEMO=1."""
import json
from datetime import date, timedelta

from . import config, db
from .security import hash_password

USERS = [
    ("riya@example.com", "Riya Sen", "Riya Sen", 20, "UPI", "riya@upi"),
    ("arjun@example.com", "Arjun Das", "Arjun Das", 30, "Bank transfer", "HDFC ••4421"),
    ("nila@example.com", "Nila Records", "Nila Beats", 15, "PayPal", "nila@paypal"),
    ("tanmoy@example.com", "Tanmoy Roy", "Tanmoy", 25, "UPI", "tanmoy@upi"),
]
PALETTES = [((255, 94, 135), (110, 60, 255)), ((0, 200, 255), (60, 40, 200)), ((255, 170, 60), (220, 40, 120)),
            ((40, 230, 170), (20, 90, 200)), ((180, 90, 255), (30, 20, 80)), ((255, 220, 90), (255, 90, 60)),
            ((90, 255, 200), (40, 60, 160)), ((255, 120, 200), (80, 20, 140))]
# labels per owner index (-1 = admin; the company's house label is created at startup; None = house label)
LABELS = {-1: ["Northside Records"], 0: ["Riya Sen Music", "Monsoon Sound"], 1: ["Ghat Street Records"],
          2: ["Nila Beats Records"], 3: []}
RELEASES = [
    # owner idx (-1 = admin), title, genre, lang, status, days ago release, n tracks, label
    (0, "Monsoon Letters", "Indian Pop", "Bengali", "live", 345, 2, "Riya Sen Music"),
    (0, "Neon Kolkata", "Electronic", "English", "live", 210, 1, "Monsoon Sound"),
    (1, "Dust & Gold", "Hip-Hop/Rap", "Hindi", "live", 290, 3, "Ghat Street Records"),
    (1, "Midnight Ghats", "Lo-Fi", "Instrumental", "in_review", -10, 1, "Ghat Street Records"),
    (2, "Sunset Tapes Vol. 1", "Ambient", "Instrumental", "live", 160, 3, "Nila Beats Records"),
    (2, "Shiuli", "Folk", "Bengali", "draft", -30, 1, "Nila Beats Records"),
    (3, "Paper Boats", "Indie", "Bengali", "live", 95, 1, None),
    (3, "Firefly Road", "Pop", "English", "needs_documentation", -5, 2, None),
    (-1, "Ganga Nights", "Indian Classical", "Instrumental", "live", 250, 2, "Northside Records"),
    (-1, "Kolkata Diaries", "Indian Pop", "Bengali", "live", 120, 1, None),
]


def _cover(path, colors, title):
    from PIL import Image, ImageDraw, ImageFont
    (r1, g1, b1), (r2, g2, b2) = colors
    im = Image.new("RGB", (600, 600))
    px = im.load()
    for y in range(600):
        for x in range(0, 600, 2):
            t = (x + y) / 1200
            c = (int(r1 + (r2 - r1) * t), int(g1 + (g2 - g1) * t), int(b1 + (b2 - b1) * t))
            px[x, y] = c
            px[x + 1, y] = c
    d = ImageDraw.Draw(im)
    for i, rad in enumerate((230, 170, 110)):
        d.ellipse((300 - rad, 300 - rad, 300 + rad, 300 + rad), outline=(255, 255, 255), width=2 + i)
    try:
        f = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 44)
    except OSError:
        f = ImageFont.load_default()
    d.text((40, 500), title, fill=(255, 255, 255), font=f)
    im.save(path, "JPEG", quality=88)


def _pw(email):
    import os, secrets
    if email == os.environ.get("DSP_DEMO_USER_EMAIL", "riya@example.com") and os.environ.get("DSP_DEMO_USER_PASSWORD"):
        return os.environ["DSP_DEMO_USER_PASSWORD"]
    return secrets.token_urlsafe(18)  # other demo users: no usable login


def seed_demo():
    from . import main as M
    admin = db.q1("SELECT * FROM users WHERE role='admin'")
    uids = []
    for email, name, artist, cut, pm, pd in USERS:
        uid = db.ex("""INSERT INTO users(email,name,artist_name,password_hash,role,admin_cut_pct,payout_method,payout_details)
                       VALUES (?,?,?,?, 'user', ?,?,?)""", (email, name, artist, hash_password(_pw(email)), cut, pm, pd))
        uids.append(uid)
        db.ex("INSERT OR IGNORE INTO artists(owner_id, name) VALUES (?,?)", (uid, artist))
    db.ex("INSERT OR IGNORE INTO artists(owner_id, name) VALUES (?,?)", (admin["id"], admin["name"]))
    house = M.ensure_house_label()
    lab_ids = {(admin["id"], house["name"]): house["id"]}
    for oi, names in LABELS.items():
        owner = admin["id"] if oi < 0 else uids[oi]
        for n in names:
            lab_ids[(owner, n)] = M.create_label_row(owner, n)
    # artist 0 already has Spotify + YouTube profiles
    db.ex("""UPDATE artists SET spotify_url='https://open.spotify.com/artist/4Z8W4fKeB5YxbusRsdQVPb', spotify_id='4Z8W4fKeB5YxbusRsdQVPb',
             youtube_url='https://www.youtube.com/@riyasenmusic', youtube_id='@riyasenmusic' WHERE owner_id=?""", (uids[0],))
    today = date.today()
    for i, (oi, title, genre, lang, status, ago, ntr, label) in enumerate(RELEASES):
        uid = admin["id"] if oi < 0 else uids[oi]
        artist = admin["name"] if oi < 0 else USERS[oi][2]
        label = label or house["name"]
        lid = lab_ids.get((uid, label)) or house["id"]
        a = db.q1("SELECT * FROM artists WHERE owner_id=?", (uid,))
        profiles = {}
        for p, col in M.PLAT_COLS.items():
            if a.get(f"{col}_url"):
                profiles[p] = {"mode": "existing", "url": a[f"{col}_url"], "id": a[f"{col}_id"], "name": artist}
            else:
                profiles[p] = {"mode": "new"}
        rd = (today - timedelta(days=ago)).isoformat()
        rid = db.ex("""INSERT INTO releases(owner_id,title,release_type,primary_artists,label,genre,language,release_date,
                       release_time,timezone,p_line,c_line,upc_mode,stores,territories,status,artist_id,artist_profiles,cover_file,
                       cover_width,cover_height,partner_release_id,label_id)
                       VALUES (?,?,?,?,?,?,?,?,'00:00','Asia/Kolkata',?,?,'auto',?,?, 'draft', ?,?,?,3000,3000,?,?)""",
                    (uid, title, "single" if ntr == 1 else "ep", json.dumps([artist]), label, genre, lang, rd,
                     f"℗ {rd[:4]} {label}", f"© {rd[:4]} {label}",
                     json.dumps(["spotify", "apple_music", "youtube_music", "amazon_music", "tiktok", "instagram_facebook",
                                 "deezer", "jiosaavn"]), json.dumps(["WORLD"]), a["id"], json.dumps(profiles),
                     f"uploads/{i + 1}/cover.jpg", "" if status == "draft" else f"MOCK-{i + 1:06d}", lid))
        d = config.UPLOAD_DIR / str(rid)
        d.mkdir(parents=True, exist_ok=True)
        _cover(d / "cover_thumb.jpg", PALETTES[i % len(PALETTES)], title)
        names = [title, "Afterglow", "Slow Rain"]
        for t in range(ntr):
            db.ex("""INSERT INTO tracks(release_id, position, title, isrc_mode, artists, writers, audio_file, audio_format, language)
                     VALUES (?,?,?,'auto',?,?,?, 'wav', ?)""",
                  (rid, t + 1, names[t], json.dumps([artist]), json.dumps([{"name": artist, "role": "composer", "share": 100}]),
                   "demo/track.wav", lang))
        db.ex("INSERT INTO status_history(release_id, status, note) VALUES (?, 'draft', 'created')", (rid,))
        path = {"live": ["in_review", "review_accepted", "exported", "live"], "in_review": ["in_review"],
                "needs_documentation": ["in_review", "needs_documentation"], "draft": []}[status]
        for st in path:
            M.set_status(rid, st, "demo", admin["id"])
            if st == "live":
                M.on_live(rid)
    M.ingest(days=365, admin=admin)
    led = {r["user_id"]: r for r in M.ledger_rows()}
    for uid, frac in ((uids[0], 0.6), (uids[1], 0.4)):
        amt = round(led[uid]["user_cents"] * frac / 100, 2)
        if amt > 0:
            M.add_payout(M.PayoutIn(user_id=uid, amount=amt, method=USERS[uids.index(uid)][4], reference="DEMO-TXN",
                                    note="Demo payout"), admin=admin)
    rel = db.q1("SELECT * FROM releases WHERE title='Dust & Gold'")
    u = db.q1("SELECT * FROM users WHERE id=?", (rel["owner_id"],))
    M.create_ticket(M.TicketIn(type="claim_release", release_id=rel["id"],
                               fields={"video_urls": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                       "reason": "Artist's own lyric video"}), user=u)
    rel = db.q1("SELECT * FROM releases WHERE title='Monsoon Letters'")
    u = db.q1("SELECT * FROM users WHERE id=?", (rel["owner_id"],))
    M.create_ticket(M.TicketIn(type="oac_claim", release_id=rel["id"],
                               fields={"youtube_channel_url": "https://www.youtube.com/@riyasenmusic",
                                       "topic_channel_url": "https://www.youtube.com/channel/UCxxxxxxxxxxxxxxxxxxxxxx"}), user=u)
    rel = db.q1("SELECT * FROM releases WHERE title='Midnight Ghats'")
    u = db.q1("SELECT * FROM users WHERE id=?", (rel["owner_id"],))
    M.create_pitch(M.PitchIn(release_id=rel["id"], primary_genre="Lo-Fi", secondary_genre="Ambient",
                             moods=["Chill", "Dreamy"], instruments=["Piano", "Synth", "Tabla"],
                             culture_language="Indian / Instrumental",
                             description="A late-night lo-fi walk along the Varanasi ghats: soft piano, distant temple bells "
                                         "and a slow tabla groove made for study and sleep playlists.",
                             marketing_plans="Reels teaser 7 days before release, YouTube visualizer, Instagram countdown.",
                             target_platforms=["Spotify", "Apple Music", "JioSaavn", "YouTube Music"]), user=u)

    # payout details + withdrawal queue samples (sample values only)
    db.ex("INSERT OR REPLACE INTO settings(key, value) VALUES ('min_withdrawal_cents', '1000')")
    M.save_details(M.PayoutDetailsIn(preferred="upi", upi_id="riyasen@okaxis"), user=db.q1("SELECT * FROM users WHERE id=?", (uids[0],)))
    nila = db.q1("SELECT * FROM users WHERE id=?", (uids[2],))
    M.save_details(M.PayoutDetailsIn(preferred="paypal", paypal_email="nila.beats@example.com"), user=nila)
    w = M._wallet(uids[2])
    if w["available_cents"] >= 2500:
        M.request_withdrawal(M.WithdrawIn(amount=round(w["available_cents"] / 200, 2)), user=nila)
    tan = db.q1("SELECT * FROM users WHERE id=?", (uids[3],))
    M.save_details(M.PayoutDetailsIn(preferred="bank", bank_holder="Tanmoy Roy", bank_account="501002345678",
                                     bank_ifsc="HDFC0001234", bank_name="HDFC Bank"), user=tan)
    w = M._wallet(uids[3])
    if w["available_cents"] >= 2500:
        M.request_withdrawal(M.WithdrawIn(amount=round(w["available_cents"] / 300, 2)), user=tan)
