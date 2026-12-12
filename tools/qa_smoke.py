"""Live smoke test against a running portal (demo data). usage: python qa_smoke.py http://127.0.0.1:8091"""
import os, re, sys, json, httpx
B = sys.argv[1].rstrip("/")
BAD = re.compile(r"t[o0]{2}[ _]?l[o0]st|\bsub-?users?\b|(?<![\"])\bAI\b(?![\"])", re.I)  # "AI" in quotes = Anguilla code
res = []
def ok(name, cond, info=""):
    res.append((name, bool(cond), info)); print(("ok   " if cond else "FAIL ") + name + (("  -> " + str(info)[:300]) if not cond else ""))
def login(e, p):
    r = httpx.post(B + "/api/auth/login", json={"email": e, "password": p, "want_token": True})
    return r.json().get("token") if r.status_code == 200 else None
ae, ap = os.environ["DSP_ADMIN_EMAIL"], os.environ["DSP_ADMIN_PASSWORD"]
ue, up = os.environ["DSP_DEMO_USER_EMAIL"], os.environ["DSP_DEMO_USER_PASSWORD"]
A = login(ae, ap); U = login(ue, up)
ok("admin login", A); ok("artist login", U)
ok("wrong password rejected", httpx.post(B + "/api/auth/login", json={"email": ae, "password": "nope-wrong-1"}).status_code in (400, 401))
HA = {"Authorization": f"Bearer {A}"}; HU = {"Authorization": f"Bearer {U}"}
g = lambda p, h: httpx.get(B + p, headers=h, timeout=30)

# page shells / bundles
for p in ["/", "/static/app.js", "/static/styles.css"]:
    r = g(p, {}); ok(f"public {p} 200", r.status_code == 200, r.status_code); ok(f"public {p} clean", not BAD.search(r.text), BAD.findall(r.text)[:5])
r = g("/ui/admin.js", HA); ok("admin bundle clean", r.status_code == 200 and not BAD.search(r.text), BAD.findall(r.text)[:5])
ok("artist cannot load admin bundle", g("/ui/admin.js", HU).status_code in (401, 403, 404))
r = g("/openapi.json", HA); ok("openapi clean", r.status_code in (200, 401, 403, 404) and not BAD.search(r.text), BAD.findall(r.text)[:5])

rels_a = g("/api/releases", HA).json(); rels_u = g("/api/releases", HU).json()
rels_a = rels_a.get("items", rels_a) if isinstance(rels_a, dict) else rels_a
rels_u = rels_u.get("items", rels_u) if isinstance(rels_u, dict) else rels_u
ok("admin sees releases", len(rels_a) > 0, len(rels_a)); ok("artist sees own releases", len(rels_u) > 0, len(rels_u))
ok("artist sees fewer releases than admin", len(rels_u) < len(rels_a), (len(rels_u), len(rels_a)))
labels_u = g("/api/labels", HU).json(); labels_a = g("/api/labels", HA).json()
common = ["/api/me", "/api/reference", "/api/artists", "/api/labels", "/api/releases", "/api/catalog/tracks", "/api/analytics",
          "/api/accounting/summary", "/api/payouts", "/api/wallet", "/api/tickets", "/api/pitches",
          "/api/pitches/options", "/api/badges", "/api/announcements", "/api/dashboard", "/api/health"]
admin_only = ["/api/users", "/api/admin/withdrawals", "/api/admin/settings", "/api/admin/partner-settings", "/api/outbox",
              "/api/admin/pending", "/api/partner/status", "/api/api-keys"]
for p in common + [f"/api/releases/{r['id']}" for r in rels_a[:6]] + [f"/api/labels/{l['id']}/report" for l in labels_a[:4]]:
    r = g(p, HA); ok(f"admin GET {p}", r.status_code == 200, r.status_code); ok(f"admin {p} clean", not BAD.search(r.text), BAD.findall(r.text)[:5])
ok("admin statement for one artist", g(f"/api/accounting/statement?user_id={g('/api/me', HU).json()['id']}", HA).status_code == 200)
ok("artist own statement", g("/api/accounting/statement", HU).status_code == 200)
for p in admin_only:
    r = g(p, HA); ok(f"admin GET {p}", r.status_code == 200, r.status_code); ok(f"admin {p} clean", not BAD.search(r.text), BAD.findall(r.text)[:5])
    ok(f"artist blocked {p}", g(p, HU).status_code in (401, 403, 404))
LEAK = re.compile(r"admin_cut|cut_pct|owed_cents|owner_name|partner_release_id|partner_mode|\"gross_cents\"|Payout Requests|Artist Accounts", re.I)
for p in common + [f"/api/releases/{r['id']}" for r in rels_u[:6]] + [f"/api/labels/{l['id']}/report" for l in labels_u[:4]]:
    r = g(p, HU); ok(f"artist GET {p}", r.status_code == 200, r.status_code)
    ok(f"artist {p} clean", not BAD.search(r.text), BAD.findall(r.text)[:5]); ok(f"artist {p} no admin data", not LEAK.search(r.text), LEAK.findall(r.text)[:5])
uid_u = g("/api/me", HU).json()["id"]
own = {r["id"] for r in rels_u}
foreign = [r for r in rels_a if r["id"] not in own]
if foreign:
    ok("artist cannot open another artist's release", g(f"/api/releases/{foreign[0]['id']}", HU).status_code in (403, 404))
    ok("artist cannot ticket another artist's release", httpx.post(B + "/api/tickets", headers=HU, json={"type": "claim_release", "release_id": foreign[0]["id"], "fields": {}}).status_code in (403, 404, 422))
others = [l for l in labels_a if l["id"] not in {x["id"] for x in labels_u}]
if others:
    ok("artist cannot read another label report", g(f"/api/labels/{others[0]['id']}/report", HU).status_code in (403, 404))

# catalog search
r = g("/api/catalog/tracks?q=" + (rels_u[0]["title"][:4] if rels_u else "a"), HU); ok("catalog search", r.status_code == 200, r.status_code)
r = g("/api/releases?q=zzzzqqq", HU); ok("release search no match handled", r.status_code == 200)
# profile search
r = g("/api/artists/search-profiles?platform=spotify&q=Riya", HU); ok("artist profile search", r.status_code == 200 and r.json().get("results") is not None, r.text[:200])

# withdrawal -> admin paid
httpx.put(B + "/api/wallet/details", headers=HU, json={"preferred": "upi", "upi_id": "qa-test@upi"})
w = g("/api/wallet", HU).json(); ok("wallet has balance fields", "available_cents" in w, w)
if w.get("available_cents", 0) >= w.get("min_withdrawal_cents", 0) and w.get("available_cents", 0) > 0:
    amt = max(w["min_withdrawal_cents"], 100) / 100
    r = httpx.post(B + "/api/wallet/withdraw", headers=HU, json={"amount": amt}); ok("artist withdraw request", r.status_code in (200, 201), r.text[:200])
    if r.status_code in (200, 201):
        wid = r.json().get("id") or r.json().get("withdrawal", {}).get("id")
        lst = g("/api/admin/withdrawals", HA).json(); lst = lst.get("items", lst) if isinstance(lst, dict) else lst
        wid = wid or max(x["id"] for x in lst)
        ok("admin sees request", any(x["id"] == wid for x in lst))
        r2 = httpx.patch(B + f"/api/admin/withdrawals/{wid}", headers=HA, json={"status": "paid", "reference": "QA-TEST-1"}); ok("admin mark paid", r2.status_code == 200, r2.text[:200])
        w2 = g("/api/wallet", HU).json(); ok("artist balance reduced after paid", w2.get("balance_cents", w2.get("available_cents")) < w.get("balance_cents", w.get("available_cents")) or w2.get("paid_cents", 0) > w.get("paid_cents", 0), (w, w2))
# ticket
if rels_u:
    pre = g(f"/api/services/prefill?release_id={rels_u[0]['id']}&type=claim_release", HU); ok("service prefill", pre.status_code == 200, pre.text[:200])
    ok("prefill hides partner id from artist", "partner_release_id" not in pre.text)
    ref = g("/api/reference", HU).json(); st = ref.get("service_types", [])
    ok("6 services listed", {s["id"] for s in st} >= {"claim_release", "oac_claim", "release_mapping", "reschedule", "re_release", "greenlist"} if st and "id" in st[0] else len(st) >= 6, [s.get("id") for s in st])
# settings validation
ok("partner settings rejects bad email", httpx.put(B + "/api/admin/partner-settings", headers=HA, json={"partner_support_email": "nonsense"}).status_code == 422)
ok("artist cannot change partner settings", httpx.put(B + "/api/admin/partner-settings", headers=HU, json={"partner_support_email": "x@y.zz"}).status_code in (401, 403))
# logout
r = httpx.post(B + "/api/auth/logout", headers=HU); ok("logout", r.status_code in (200, 204), r.status_code)
fails = [x for x in res if not x[1]]
print(f"\n{len(res) - len(fails)}/{len(res)} checks passed")
json.dump([{"check": a, "ok": b, "info": str(c)[:300]} for a, b, c in res], open("/tmp/dsp-qa/smoke.json", "w"), indent=1)
