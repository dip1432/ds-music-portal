# Contributing

Thanks for helping! Bug reports, translations and pull requests are welcome.

## Set up
```bash
./scripts/setup.sh        # creates .venv, installs, writes .env, runs the tests
DSP_DEMO=1 DSP_DATA_DIR=/tmp/demo ./scripts/run.sh
```

## Rules
- Keep it dependency-light: Python standard library + the packages in `requirements.txt`; no frontend framework,
  no CDN (the strict Content-Security-Policy blocks external scripts).
- Edit the dashboard in `src/app.src.js`, then run `make ui` and commit the rebuilt `static/app.js` and
  `app/ui/admin.js`.
- UI text is plain English in the code. After adding text run `make i18n`; translators update
  `static/locales/<code>.json`.
- The shipped UI must only show the configured brand (`branding.name()` on the server, `BN()` in the
  dashboard) — never a hard-coded company or partner name.
- Every change needs tests: `make test` must pass. Add a test for each new endpoint, permission rule and
  validation.
- Never commit secrets, `.env`, databases, uploads or real personal data. Demo data must be clearly sample data, never real artists or releases.
- One topic per pull request, with a clear description and a `CHANGELOG.md` entry.

## Translations
Copy `static/locales/en.json` to `<code>.json` (ISO 639-1 code), translate the values, keep every `{0}`
placeholder, and run `.venv/bin/python -m pytest -q -k locale`.
