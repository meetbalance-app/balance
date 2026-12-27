# Balance — non-Docker bootstrap & quality gates
# Requires: uv (https://docs.astral.sh/uv/) and Node.js 24+ with npm.

.DEFAULT_GOAL := help
.PHONY: help install setup setup-all setup-system-deps setup-backend setup-frontend dev-backend dev-frontend \
	rebuild restart smoke-public backend-gate frontend-gate gate dev-check preflight test lint clean env-example resetcat release hooks

BACKEND := backend
FRONTEND := frontend

# No telemetry (#2121): `next build` reports usage to Vercel unless this is set, and `rebuild` and
# `frontend-gate` build. Exported, so every recipe's shell has it.
export NEXT_TELEMETRY_DISABLED := 1

# Use sudo only when NOT already root. Production / website hosts run as root and may
# not have a `sudo` binary installed at all (then `sudo systemctl …` fails with
# "sudo: No such file or directory"). As root we call systemctl directly.
SUDO := $(shell [ "$$(id -u)" = "0" ] || echo sudo)

help: ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| sort \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-18s\033[0m %s\n", $$1, $$2}'

install: ## Debian/Ubuntu: full non-Docker install + systemd services
	bash install.sh

setup: setup-backend setup-frontend ## Full bootstrap (install + migrate + init)
	@echo "✓ Setup complete. Start with: make dev-backend (and in a 2nd terminal) make dev-frontend"

setup-all: setup-system-deps setup ## Host deps + full bootstrap

setup-system-deps: ## Host: OCR (tesseract/poppler) + PDF-renderer (Playwright Chromium) deps (Debian/Ubuntu)
	bash $(BACKEND)/scripts/install_system_requirements.sh $(BACKEND)/system-requirements.txt
	bash scripts/install_pdf_renderer_deps.sh

setup-backend: ## Backend: install deps (with the dev tools), create .env, migrate + init
	cd $(BACKEND) && uv sync --frozen --extra dev
	@test -f $(BACKEND)/.env || (cp $(BACKEND)/.env.example $(BACKEND)/.env && \
		echo "→ created $(BACKEND)/.env from .env.example; fill in your Enable Banking settings")
	cd $(BACKEND) && uv run alembic upgrade head
	cd $(BACKEND) && uv run python -m scripts.init_db

setup-frontend: ## Frontend: install deps and create .env.local
	cd $(FRONTEND) && npm install
	@test -f $(FRONTEND)/.env.local || (cp $(FRONTEND)/.env.local.example $(FRONTEND)/.env.local && \
		echo "→ created $(FRONTEND)/.env.local from .env.local.example")

hooks: ## Install the git hooks (pre-commit guards + the pre-push preflight gate)
	uvx pre-commit install
	@echo "✓ pre-commit hook installed — runs gitleaks + ruff + whitespace/env/OpenAPI checks on each commit"
	install -m 0755 scripts/hooks/pre-push "$$(git rev-parse --git-path hooks/pre-push)"
	@echo "✓ pre-push hook installed — runs the QUICK release_preflight.sh, once per push (#467)"
	install -m 0755 scripts/hooks/post-commit "$$(git rev-parse --git-path hooks/post-commit)"
	@echo "✓ post-commit hook installed — says so when a commit on main has not left this machine (#592)"

dev-backend: ## Start the backend dev server (uvicorn, reload)
	cd $(BACKEND) && uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

dev-frontend: ## Start the frontend dev server (Next.js)
	cd $(FRONTEND) && npm run dev

rebuild: ## Build the frontend + restart both services (after FRONTEND changes)
	cd $(FRONTEND) && NODE_OPTIONS=--max-old-space-size=1536 npm run build
	$(SUDO) systemctl restart balance.service balance-frontend.service
	@echo "✓ Frontend built and both services restarted."

restart: ## Restart both services WITHOUT a build (enough after backend-only changes)
	$(SUDO) systemctl restart balance.service balance-frontend.service
	@echo "✓ Both services restarted (no build)."

smoke-public: ## Post-deploy smoke test against the public origin (override: make smoke-public BASE=https://…)
	BALANCE_PUBLIC_SMOKE_URL="$(or $(BASE),https://meetbalance.app)" bash scripts/smoke_public.sh

env-example: ## Regenerate backend/.env.example from app/core/config.py
	cd $(BACKEND) && uv run python -m scripts.gen_env_example

backend-gate: ## Backend quality checks (ruff + mypy + pytest + openapi) — NO coverage floor (only preflight/CI enforce it)
	cd $(BACKEND) && uv run ruff check . && uv run mypy app && uv run pytest -q && \
		ENABLE_BANKING_APP_ID=ci-openapi-dummy SECRET_KEY=ci-openapi-secret-key-0123456789abcdef ENVIRONMENT=development \
		uv run python scripts/export_openapi_snapshot.py --check

frontend-gate: ## Frontend quality checks (lint + type-check + vitest + i18n + build) — NO coverage floor (only preflight/CI enforce it)
	cd $(FRONTEND) && npm run lint && npm run type-check && npm run test && npm run i18n:check && npm run design:check && \
		NEXT_DIST_DIR=.next-preflight NEXT_BUILD_ID=preflight-gate BALANCE_BUILD_ID=preflight-gate npm run build

test: ## Run the backend + frontend test suites
	cd $(BACKEND) && uv run pytest -q
	cd $(FRONTEND) && npm run test

lint: ## Run the backend + frontend linters
	cd $(BACKEND) && uv run ruff check .
	cd $(FRONTEND) && npm run lint

gate: backend-gate frontend-gate ## Fast quality gate (backend + frontend); coverage floors enforced only by `make preflight` + CI

# The changed files: what the branch holds against where it left origin/main (HEAD without one),
# committed or not, and what is untracked; deleted files dropped. The same span the selector reads.
DEV_CHANGED = { git diff --name-only --diff-filter=d $$(git merge-base origin/main HEAD 2>/dev/null || echo HEAD); \
	git ls-files --others --exclude-standard; } | sort -u

dev-check: ## Fast local check of a change not yet on main: lint on the changed files, then only the tests it can reach (`scripts/run_changed_tests.py`); `make gate` for everything
	@py=$$($(DEV_CHANGED) | grep -E '^backend/.*\.py$$' | sed 's|^backend/||'); \
	if [ -n "$$py" ]; then echo "ruff: $$(echo $$py | wc -w) backend file(s)"; (cd $(BACKEND) && uv run ruff check --force-exclude $$py) || exit 1; fi; \
	py=$$($(DEV_CHANGED) | grep -E '^(scripts|\.claude/hooks)/.*\.py$$'); \
	if [ -n "$$py" ]; then echo "ruff: $$(echo $$py | wc -w) script/hook file(s)"; $(BACKEND)/.venv/bin/ruff check --force-exclude $$py || exit 1; fi; \
	ts=$$($(DEV_CHANGED) | grep -E '^frontend/(src|scripts)/.*\.(ts|tsx|js|mjs)$$' | sed 's|^frontend/||'); \
	if [ -n "$$ts" ]; then echo "eslint + prettier: $$(echo $$ts | wc -w) frontend file(s)"; \
		(cd $(FRONTEND) && npx eslint --max-warnings=0 $$ts && npx prettier --check $$ts) || exit 1; fi
	python3 scripts/run_changed_tests.py --no-full

preflight: ## Full release preflight (policy + quality checks)
	bash scripts/release_preflight.sh

# The tag is the shipped base, `APP_VERSION` in backend/app/core/version.py, which the release commit
# bumps (#1791). It used to be read from `get_settings()`, where it has not lived since 5 September
# 2026, so every run without `V=` stopped at "Could not determine version". The module is stdlib only.
release: ## Create a new release from APP_VERSION in backend/app/core/version.py (or: make release V=0.3.0)
	$(eval V := $(if $(V),$(V),$(shell cd backend && python3 -c "from app.core.version import APP_VERSION; print(APP_VERSION)" 2>/dev/null)))
	@test -n "$(V)" || (echo "Could not determine version; use: make release V=0.3.0" && exit 1)
# The release workflow refuses a tag without its hand-written notes (#2161); refuse it here first,
# so no tag is left behind that the workflow will not publish.
	@python3 scripts/cap_release_notes.py --check docs/releases/v$(V).md
	@echo "Creating tag v$(V) and pushing to every configured pushurl on origin…"
	git tag v$(V)
# One push reaches ALL of origin's pushurls (git fans a push out over every `remote.origin.pushurl`),
# so a mirror needs no second line here. The old `git push github v$(V)` named a remote that does not
# exist in this clone — `make release` failed at that line once the dual-remote setup was collapsed
# into a single `origin`.
	git push origin v$(V)
	@echo "✓ Tag v$(V) pushed. GitHub Actions will now build the release."

resetcat: ## Reset categorisation to the curated-merchant setup (backup first; clears categories + ALL rules + learned memory/aliases + Wikidata/builtin dumps)
	cd $(BACKEND) && uv run python -m scripts.reset_categorisation

clean: ## Remove build/cache artifacts (leaves data and .env untouched)
	rm -rf $(FRONTEND)/.next $(FRONTEND)/out $(FRONTEND)/coverage
	find $(BACKEND) -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -rf $(BACKEND)/.pytest_cache $(BACKEND)/.mypy_cache $(BACKEND)/.ruff_cache
