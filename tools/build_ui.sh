#!/usr/bin/env bash
# Builds the two role bundles from src/app.src.js.
#   static/app.js  -> public + artist bundle (sign-in page and the artist dashboard; contains no admin code)
#   app/ui/admin.js -> admin bundle, only served to a signed-in admin (/ui/admin.js)
set -euo pipefail
cd "$(dirname "$0")/.."
EB=tools/jsbuild/node_modules/.bin/esbuild
[ -x "$EB" ] || (cd tools/jsbuild && npm i --no-audit --no-fund esbuild@0.24 >/dev/null)
$EB src/app.src.js --bundle --format=iife --minify-syntax --minify-whitespace --define:IS_ADMIN=false --outfile=static/app.js --log-level=warning
$EB src/app.src.js --bundle --format=iife --minify-syntax --minify-whitespace --define:IS_ADMIN=true --outfile=app/ui/admin.js --log-level=warning
echo "built: static/app.js $(wc -c <static/app.js) bytes, app/ui/admin.js $(wc -c <app/ui/admin.js) bytes"
