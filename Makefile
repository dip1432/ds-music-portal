.PHONY: setup run test demo ui i18n admin docker
setup:      ## create .venv, install, write .env, run tests
	./scripts/setup.sh
run:        ## start the server with .env
	./scripts/run.sh
demo:       ## start with sample data (mock distributor)
	DSP_DEMO=1 ./scripts/run.sh
test:
	.venv/bin/python -m pytest -q
ui:         ## rebuild static/app.js and app/ui/admin.js from src/app.src.js (needs Node.js)
	./tools/build_ui.sh
i18n:       ## refresh static/locales/en.json and show missing translations
	.venv/bin/python tools/i18n_extract.py && .venv/bin/python tools/i18n_extract.py --check
admin:      ## create the first admin:  make admin EMAIL=you@example.com NAME="Your Name"
	.venv/bin/python tools/create_admin.py "$(EMAIL)" "$(NAME)"
docker:
	docker compose up --build
