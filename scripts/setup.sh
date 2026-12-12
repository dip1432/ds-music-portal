#!/usr/bin/env bash
# One-command local setup:  ./scripts/setup.sh
# Creates .venv, installs dependencies, writes .env with fresh encryption keys, runs the tests.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ required"'
[ -d .venv ] || "$PY" -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt
if [ ! -f .env ]; then
  cp .env.example .env
  k1=$(.venv/bin/python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())")
  k2=$(.venv/bin/python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())")
  sed -i.bak -e "s|^DSP_DATA_KEY=.*|DSP_DATA_KEY=$k1|" -e "s|^DSP_TOKEN_KEY=.*|DSP_TOKEN_KEY=$k2|" .env && rm -f .env.bak
  chmod 600 .env
  echo "Created .env (edit BRAND_NAME, admin email and SMTP there)."
fi
mkdir -p data
command -v fpcalc >/dev/null || echo "Note: fpcalc (Chromaprint) not found - the audio match check stays off until you install it."
.venv/bin/python -m pytest -q
echo
echo "Ready. Start with:  ./scripts/run.sh   then open http://127.0.0.1:8090"
echo "Create the first admin with:  .venv/bin/python tools/create_admin.py you@example.com \"Your Name\""
