# Open Music Distribution Portal

Open-source, **white-label music distribution platform** with an **artist dashboard** and an **admin (label /
distributor) dashboard**, built for the **[Too Lost](https://toolost.com) distribution API**.

Run your own branded distribution service: artists upload releases, pick stores and territories, track
streams and earnings and request payouts; you review releases, deliver them through Too Lost, split revenue
with every artist and handle support requests — all under **your company name and logo**.

> Too Lost is the delivery partner this software is written for. The dashboards themselves never show the
> partner's name — artists only ever see your brand.

- Python 3.11+ · FastAPI · SQLite · vanilla JavaScript (no frontend framework, no CDN)
- Works out of the box in **mock mode** (no API keys) with optional sample data
- MIT licensed

Created and maintained by **Dip Pramanik**.

---

## Screenshots

Demo data shown; the name and logo are whatever you set in **Settings → Branding**.

**Admin dashboard** — revenue, artist splits, review queue and everything that needs your attention:

![Admin dashboard](docs/screenshots/admin-dashboard.svg)

**Artist dashboard ("Artist Studio")** — balance, release tracker, streams and earnings:

![Artist dashboard](docs/screenshots/artist-dashboard.svg)

**Artist dashboard on a phone** and a public **smart link** page for a release:

<p>
  <img src="docs/screenshots/artist-mobile.svg" alt="Artist dashboard on a phone" width="300">
  <img src="docs/screenshots/smart-link.svg" alt="Smart link page" width="300">
</p>

---

## Contents
1. [Screenshots](#screenshots)
2. [Features](#features)
3. [Quick start](#quick-start)
4. [Configuration](#configuration)
5. [Separate admin and artist addresses](#separate-admin-and-artist-addresses-optional)
6. [White-label branding](#white-label-branding)
7. [Connecting Too Lost](#connecting-too-lost)
8. [Email (SMTP) setup](#email-smtp-setup)
9. [Languages](#languages)
10. [Architecture](#architecture)
11. [Limitations of the Too Lost API](#limitations-of-the-too-lost-api)
12. [Development](#development)
13. [Security](#security) · [Contributing](#contributing) · [License](#license)

---

## Features

**Artist dashboard ("Artist Studio")**
- Release wizard: details, artist profiles, tracks, stores & territories, artwork & audio, playlist pitch, review & submit
- Full **genre + sub-genre** taxonomy, **all ISO 639 languages** (plus *Instrumental*) for title / lyrics language,
  **all 249 ISO 3166 countries** with flags for territories, artist and payout country
- Manual store selection (every store with logo, select all or pick), YouTube / Facebook Content ID yes/no,
  territory blocking (worldwide by default)
- ISRC / UPC: use your own codes or leave them empty (see limitations)
- Artist profiles: search Apple Music by name (free iTunes Search API), paste Spotify / YouTube / Audiomack links,
  or request a new profile that is linked automatically after the release goes live
- Release tracker in plain language (Draft → In review → Approved → Delivering → Live) with per-store status,
  return reasons and "Fix & resubmit"
- Earnings, analytics (streams by store / country / track), statements, payment history
- Wallet: saved payout details (UPI, bank with IFSC or international IBAN/SWIFT, PayPal — encrypted at rest),
  withdrawal requests
- Labels: unlimited own labels (each new label needs admin approval), per-label reports
- Services: Claim Release, OAC Claim, Release Mapping, Reschedule, Re-release, Greenlist — each creates a ticket
- Playlist pitching form (with the 7-days-before-release warning) and Spotify for Artists guidance
- Smart links: one public promo page per release listing every store (`/l/<slug>`), with click stats and QR code
- Inbox + **email notifications** with per-type on/off switches
- Language picker (every world language; translated: English, Bengali, Hindi, Spanish, Portuguese, French,
  Arabic (right-to-left), Indonesian)
- Mobile-first: bottom tabs, phone Back button support, keyboard navigation, light/dark theme

**Admin dashboard**
- Artist accounts with a revenue share (%) per account — your cut is deducted automatically
- Review queue: approve, return with a reason, or request information; status changes are mirrored to the artist
- **Match check**: every uploaded track is fingerprinted (Chromaprint) and compared with the whole catalog;
  strong matches can be auto-returned, and the report shows *where* and *how much* matched
- Store results polling: store rejections and information requests reach the artist automatically
- Accounting & splits: import sales reports, see gross / your share / artists' share / owed / paid
- Payout requests: approve, mark paid (with reference), reject
- Label requests, announcements to all artists, tickets queue, API keys
- Settings: **Branding** (name, logo, favicon, colours, support email), **Email delivery** (test email + email log),
  default language, minimum withdrawal, match-check rules, distributor connection
- Interactive API docs at `/docs` (admins only)

**Security**
- Argon2 password hashing, HttpOnly session cookies + CSRF token, strict Content-Security-Policy
- Login rate limiting, forgot-password flow with one-time hashed 30-minute links, no account enumeration
- Admin code is only sent to signed-in admins (separate JS bundle)
- Payout details and partner OAuth tokens encrypted at rest (Fernet)
- Strict per-account isolation (artists never see other artists, the admin's percentage or totals)

---

## Quick start

### Option A — one command (Linux / macOS)
```bash
git clone https://github.com/dip1432/ds-music-portal.git
cd ds-music-portal
./scripts/setup.sh                      # venv + dependencies + .env with fresh keys + tests
.venv/bin/python tools/create_admin.py you@example.com "Your Name"
./scripts/run.sh                        # http://127.0.0.1:8090
```
Want something to click around in? `DSP_DEMO=1 ./scripts/run.sh` fills the database with **sample** artists and
releases (use a fresh `DSP_DATA_DIR`).

### Option B — Docker
```bash
cp .env.example .env        # edit BRAND_NAME, DSP_ADMIN_EMAIL, DSP_ADMIN_PASSWORD ...
docker compose up --build   # http://localhost:8090
```
The image installs Chromaprint (`fpcalc`) so the match check works. Data lives in the `portal-data` volume.

### First admin
There is **no default password**. Either
- run `python tools/create_admin.py <email> "<name>"` (asks for the password), or
- set `DSP_ADMIN_EMAIL` + `DSP_ADMIN_PASSWORD` before the first start, or
- leave the password empty: a random one-time password is printed once in the server log — change it right away.

Artists are created by the admin (Artist Accounts → Create). They receive a **welcome email** with a link to
choose their own password.

---

## Configuration
All settings are environment variables — see [`.env.example`](.env.example) for the full, commented list.
The most important ones:

| Variable | Purpose |
|---|---|
| `BRAND_NAME`, `BRAND_TAGLINE`, `BRAND_COLOR_1/2`, `BRAND_SUPPORT_EMAIL` | Default branding (admin can override in Settings) |
| `DSP_PUBLIC_BASE_URL` | Public URL of the dashboard (email links, OAuth redirect) |
| `DSP_DATA_DIR` | Database, uploads, brand images |
| `DSP_DATA_KEY`, `DSP_TOKEN_KEY` | Fernet keys for encrypting payout details / partner tokens |
| `DIST_MODE` | `mock` (default), `sandbox` or `production` |
| `DIST_CLIENT_ID`, `DIST_CLIENT_SECRET`, `DIST_REDIRECT_URI` | Your Too Lost OAuth app |
| `DSP_MAIL_ENABLED`, `DSP_SMTP_*`, `DSP_SUPPORT_FROM` | Outgoing email |
| `DSP_DEFAULT_LANGUAGE` | Default UI language |
| `DSP_SECURE_COOKIES=1` | Required in production behind HTTPS |
| `DSP_APP_HOST`, `DSP_ADMIN_HOST` | Optional separate artist / admin addresses (see below) |

For production put the app behind a reverse proxy with HTTPS (Caddy, nginx, Traefik), set
`DSP_SECURE_COOKIES=1`, back up `DSP_DATA_DIR` and keep `.env` readable only by the service user.

---

## Separate admin and artist addresses (optional)

By default everyone signs in on the same address. If you prefer, artists and the admin can have
**separate links** on the same server — for example artists on `app.example.com` and the admin panel on
`admin.example.com` (subdomains, or two completely different domains):

```bash
DSP_APP_HOST=app.example.com
DSP_ADMIN_HOST=admin.example.com
DSP_PUBLIC_BASE_URL=https://app.example.com
DSP_SECURE_COOKIES=1
DSP_TRUST_PROXY=1
```

With both set:

- Artist accounts can **only sign in on the artist address**, the admin **only on the admin address** —
  wrong-address sign-ins and sessions are refused, and a signed-in visitor who opens the wrong address
  is redirected to their own.
- Sessions/cookies stay on their own address, so the two sides are fully separate in the browser.
- Public **smart-link pages** (`/l/<slug>`) keep working on every address and always use the artist address.
- Setup / password-reset emails link each person to **their own** address.
- Any other address pointing at the server (e.g. the bare `example.com`) only serves public pages and
  sends dashboard visitors to the artist address.
- Leave both empty for the classic single-domain setup. Comma-separated aliases are allowed
  (`DSP_APP_HOST=app.example.com,www.example.com`).

**DNS:** point both names at your server (two `A`/`AAAA` records, or `CNAME`s to your main host).

**Caddy** (automatic HTTPS) — both names proxy to the same app:

```caddyfile
app.example.com, admin.example.com {
    reverse_proxy 127.0.0.1:8090
}
```

**nginx:**

```nginx
server {
    listen 443 ssl;
    server_name app.example.com admin.example.com;
    # ssl_certificate ...; ssl_certificate_key ...;
    client_max_body_size 700m;   # audio uploads
    location / {
        proxy_pass http://127.0.0.1:8090;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    }
}
```

Keep `DSP_TRUST_PROXY=1` only when the proxy runs on the same machine as the app, so forwarded headers
from the open internet are never trusted. If you use the Too Lost connection, register the OAuth redirect
URI on the **admin** address (`https://admin.example.com/auth/partner/callback`) and set
`DIST_REDIRECT_URI` to match.

---

## White-label branding
Everything the artists see carries **your** brand: sign-in page, sidebar, browser title and icon, emails,
smart-link pages, ticket emails, the default release label (and its ℗/© line) and announcements.

- **Environment defaults:** `BRAND_NAME`, `BRAND_TAGLINE`, `BRAND_COLOR_1`, `BRAND_COLOR_2`,
  `BRAND_SUPPORT_EMAIL`, `BRAND_LOGO_FILE`, `BRAND_FAVICON_FILE`.
- **Admin dashboard → Settings → Branding:** change the company name, tagline, colours and support email,
  upload a **logo** (PNG, JPG, WEBP or SVG, max 2 MB) and an optional **favicon** (max 512 KB).
  Images are validated server-side: raster images are re-encoded, SVGs containing scripts, event handlers or
  external references are rejected, and brand images are served with a locked-down CSP.
- Renaming the company also renames the house label, so releases that are not delivered yet follow the new name.

---

## Connecting Too Lost
1. Create a developer account at **[developer.toolost.com](https://developer.toolost.com)** and create an app:
   name, description, website URL, **redirect URI**, environment (**Sandbox** first), client type
   **Confidential**, and the scopes you need (the portal uses catalog, releases, analytics, earnings, audience,
   profile and publishing scopes).
2. Register the redirect URI exactly as `DIST_REDIRECT_URI`, e.g. `https://dashboard.yourcompany.com/auth/partner/callback`
   (`DIST_CALLBACK_PATH` is the path part). Too Lost does not let you edit redirect URIs later from the portal
   UI — ask their support if you need to change it, so choose a stable domain from the start.
3. Put the credentials in `.env`:
   ```env
   DIST_MODE=sandbox
   DIST_CLIENT_ID=...
   DIST_CLIENT_SECRET=...
   DIST_API_BASE=https://api.toolost.com/v1
   DIST_AUTHORIZE_URL=...   # from the Authentication page of the Too Lost docs
   DIST_TOKEN_URL=...
   DSP_TOKEN_KEY=...        # Fernet key, encrypts the stored tokens
   ```
4. Restart, sign in as admin and open **API & Keys → Connect delivery account**. Test everything in the
   sandbox, then request production credentials (Too Lost reviews apps before production) and switch
   `DIST_MODE=production`.

**Mock mode** (`DIST_MODE=mock`, the default) needs no keys: submissions, reviews, store results and sample
UPC/ISRC codes are simulated so you can try the full flow. Admins can even choose what the "stores" answer.

> Field names marked `VERIFY` in `app/distributor.py` and the genre list in `app/data/genres.json`
> (standard store taxonomy) should be checked against your Too Lost sandbox before going live.

---

## Email (SMTP) setup
Until email is configured every message is written to **Settings → Email delivery → Email log** with status
`dry run` — nothing leaves the server. Emails sent: welcome / account created, password reset and password
changed (always on), release submitted / approved / live / returned (with reason), store rejections and
information requests, match-check returns, payout requested / approved / paid / rejected, label request
accepted / declined, ticket updates, announcements — and for admins: new release to review, new payout
request, new label request, new ticket, artist replies. Every user can switch each type on or off under
**Settings → Email notifications**.

```env
DSP_MAIL_ENABLED=1
DSP_SMTP_HOST=smtp-relay.brevo.com
DSP_SMTP_PORT=587            # 587 = STARTTLS, 465 = SSL
DSP_SMTP_USER=...
DSP_SMTP_PASSWORD=...
DSP_SUPPORT_FROM=no-reply@yourcompany.com
BRAND_SUPPORT_EMAIL=support@yourcompany.com   # used as Reply-To
```
| Provider | Host / port | Notes |
|---|---|---|
| Brevo | `smtp-relay.brevo.com:587` | Free tier; user = your Brevo login, password = SMTP key |
| Zoho Mail | `smtp.zoho.com:465` (or `smtppro.zoho.com`) | Use an app password if 2FA is on |
| Gmail / Google Workspace | `smtp.gmail.com:587` | Requires 2-Step Verification + an **app password**; daily limits apply |
| Amazon SES, Mailgun, Postmark | see provider | Good for higher volume |

Then press **Send test email to me** in Settings. For good delivery set up your domain's DNS:
**SPF** (authorise your provider, e.g. `v=spf1 include:spf.brevo.com ~all`), **DKIM** (add the key your
provider gives you) and **DMARC** (start with `v=DMARC1; p=none; rua=mailto:dmarc@yourcompany.com`).
The From address must be on a domain you verified with the provider.

---

## Languages
UI text is written in English in the code; translations live in `static/locales/<code>.json` as
`{"English text": "translation"}`. `{0}`, `{1}` stand for values that change (numbers, names, dates).
Anything missing falls back to English, and the language picker lists **all ISO 639-1 languages** with their
native names (untranslated ones are marked and show English for now). Arabic and other right-to-left
languages switch the layout to RTL automatically. Each user picks a language in Settings; the admin sets the
default for everyone.

**Add or improve a language**
```bash
make i18n                                   # refresh static/locales/en.json, list missing keys per language
cp static/locales/en.json static/locales/de.json   # then translate the values (keep the keys!)
.venv/bin/python -m pytest -q -k locale     # checks keys and {0} placeholders
```
Send a pull request with the new file — no code changes needed.

---

## Architecture
```
app/
  main.py         FastAPI app: auth, users, releases, labels, accounting, payouts, services, notifications ...
  distributor.py  Too Lost API client (OAuth 2.0, token refresh, release push, status polling) + mock mode
  branding.py     white-label settings and validated logo/favicon storage
  emails.py       branded HTML + text emails, per-user preferences, SMTP delivery, email log (outbox table)
  i18n.py         languages, locale bundles
  matcher.py      Chromaprint fingerprints + catalog match check
  smartlinks.py   public promo pages /l/<slug>
  profiles.py     artist profile search (Apple Music, Spotify)
  security.py     Argon2, sessions, CSRF, API keys, login rate limiting
  vault.py        Fernet encryption for payout details
  db.py           SQLite schema + migrations;  seed.py  sample data (DSP_DEMO=1 only)
  data/           genres.json, languages.json (ISO 639-1), countries.json (ISO 3166-1)
  ui/admin.js     admin bundle (built), served only to admins
src/app.src.js    dashboard source -> tools/build_ui.sh -> static/app.js (public/artist) + app/ui/admin.js
static/           index.html, styles.css, store logos (Simple Icons, CC0), locales/
tests/            end-to-end API tests (pytest, mock mode)
tools/            create_admin.py, setup_link.py, i18n_extract.py, qa_smoke.py, build_ui.sh
```
SQLite in WAL mode handles a single-server deployment comfortably; background threads poll the distributor
and send email. Run one worker process (`--workers 1`).

---

## Limitations of the Too Lost API
Checked against the public developer docs (December 2026) — features the API does **not** offer and how this
software handles them:

| Missing in the API | What the portal does |
|---|---|
| Webhooks | Polls release / store status every `DSP_STORE_POLL_SEC` seconds |
| ISRC / UPC auto-generation | Artists can enter their own codes; otherwise codes come from the distributor after delivery (mock mode shows test codes). Bring your own ISRC prefix / UPC range for instant codes. |
| Claim release, OAC, mapping, Greenlist, Content ID whitelist | "Services" create a ticket emailed to `DIST_SUPPORT_EMAIL` |
| Playlist pitching | Pitch form → ticket + Spotify for Artists guidance |
| Payouts | Recorded manually by the admin (bank / UPI / PayPal reference) |
| Priority delivery | Not available |

Plan limits (free plan at the time of writing): 5,000 API calls / month, 60 requests / minute; sandbox calls are free.

---

## Development
```bash
make test        # pytest (mock mode, temporary database)
make ui          # rebuild the JS bundles after editing src/app.src.js (needs Node.js; esbuild is installed locally)
make i18n        # refresh translation keys
DSP_DEMO=1 DSP_DATA_DIR=/tmp/demo ./scripts/run.sh
```
Optional: set `DSP_TEST_AUDIO_DIR` to a folder with real audio files and install `fpcalc` to run the
match-check tests.

## Security
See [SECURITY.md](SECURITY.md). Please report vulnerabilities privately.

## Contributing
See [CONTRIBUTING.md](CONTRIBUTING.md). Changes are listed in [CHANGELOG.md](CHANGELOG.md).

## License
[MIT](LICENSE) © 2026 Dip Pramanik. Store logos from [Simple Icons](https://simpleicons.org) (CC0); store names
and logos are trademarks of their owners. Not affiliated with or endorsed by Too Lost.
