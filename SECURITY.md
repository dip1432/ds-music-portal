# Security policy

## Reporting a vulnerability
Please **do not open a public issue**. Use GitHub's private vulnerability reporting
("Security" tab → "Report a vulnerability") on this repository. We aim to reply within 7 days.

## Deployment checklist
- Serve only over HTTPS and set `DSP_SECURE_COOKIES=1`.
- Create the admin with `tools/create_admin.py` or `DSP_ADMIN_PASSWORD`; there is no default password.
- Generate your own `DSP_DATA_KEY` and `DSP_TOKEN_KEY`; keep `.env` at `chmod 600`; never commit it.
- Keep `DSP_DEV_TOKEN_LINKS=0` and `DSP_DEMO=0` in production.
- Only set `DSP_TRUST_PROXY=1` when a reverse proxy on the same machine sets `X-Forwarded-For`.
- Back up `DSP_DATA_DIR` (database, uploads, brand images) and the keys — encrypted payout details cannot
  be recovered without `DSP_DATA_KEY`.
- Configure SPF, DKIM and DMARC for the domain you send email from.

## Built-in protections
Argon2id password hashing · HttpOnly + SameSite session cookies with CSRF tokens · strict CSP · login and
password-reset rate limits · one-time, hashed, 30-minute reset links that sign out every other session · no
account enumeration · admin code served only to admins · per-account data isolation (tested) · validated
uploads (artwork, audio, brand images incl. SVG sanitising) · encryption of payout details and partner tokens.
