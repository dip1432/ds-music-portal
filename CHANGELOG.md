# Changelog

All notable changes are listed here, newest first. Every update to the portal is published as one commit
with a matching entry.

## [Unreleased]

### Added
- Demo screenshots in the README: admin dashboard, artist dashboard, artist phone view and a smart link page.
- Optional separate admin / artist addresses (`DSP_ADMIN_HOST` / `DSP_APP_HOST`): run artists on e.g.
  `app.example.com` and the admin panel on `admin.example.com` from one server. Wrong-address sign-ins and
  sessions are refused, signed-in visitors are redirected to their own address, setup/reset emails link to
  the right address, and public smart links keep working everywhere. Off by default (single domain).

## [1.0.0] — 2026-12-13
First public release.

### Added
- Artist dashboard and admin dashboard for running a music distribution service on the Too Lost API
  (mock mode works without keys).
- White-label branding: company name, tagline, colours, support email, logo and favicon upload
  (validated, SVG sanitised) in Settings → Branding, with environment defaults.
- Branded email notifications for account, release, store, match-check, payout, label, ticket and
  announcement events; per-user on/off switches; admin alerts; test email button and email log; dry-run
  until SMTP is configured.
- Forgot password: neutral response, one-time hashed 30-minute links, sign-out of all other sessions,
  rate limits, strength meter.
- Multi-language UI: locale files with English, Bengali, Hindi, Spanish, Portuguese, French, Arabic (RTL)
  and Indonesian; picker with all ISO 639-1 languages; per-user language and admin default.
- Full ISO 3166 country list (flags) for territories, user country and bank country; international bank
  payouts (IBAN / SWIFT) alongside UPI, Indian bank (IFSC) and PayPal.
- Full genre / sub-genre taxonomy and all ISO 639 languages for release and lyrics language.
- One-command setup (`scripts/setup.sh`), Docker / docker compose with Chromaprint, Makefile,
  `tools/create_admin.py`.
