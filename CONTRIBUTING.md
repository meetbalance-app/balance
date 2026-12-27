# Contributing to Balance

Thanks for your interest. Balance is a **self-hosted, single-user** personal-finance dashboard
(FastAPI + SQLite backend, Next.js frontend). This guide says where to start, how a change gets
merged, what a maintainer reviews first, the house style, and how to report a security problem.

By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).

## Contributing and licensing

Contributions are welcome now. Issues, bug reports, and discussion are always open, and code
contributions are accepted under the AGPL-3.0 the project ships under — with one limit on what can
be merged today, described below.

Balance is also offered under a separate commercial licence (enquiries:
**licensing@meetbalance.app**). A Contributor License Agreement that covers both is being prepared
with legal input; it is **not published yet**. Until it lands, merges
follow an explicit policy:

- **Small changes are merged as they arrive**, under AGPL-3.0 — typo and wording fixes, a one-line
  config or doc correction, anything that carries no meaningful copyrightable expression.
- **Larger changes are held**, not rejected — new features, refactors, substantial bug fixes, and
  new files. They get reviewed and iterated on like any other PR, but stay open until the CLA
  process is live and the author has signed. The reason is mechanical: a CLA cannot be applied
  retroactively, so merging substantial external work before one exists would permanently
  compromise the dual-licence model.
- **What you should do about it:** nothing extra today. Open the PR as normal and expect the
  maintainer to say which bucket it falls in. Being held is about the paperwork, not about the
  quality of your work — a held PR is still reviewed on its merits like any other.

### Submitting work you don't fully own

Third-party code, or code your employer owns: don't paste it into a PR. Raise it in the issue
first — employer-owned code needs the employer to agree, and third-party code must be submitted
separately with its source and licence identified.

## Start here

**Set up.** You need Python 3.11 with [`uv`](https://docs.astral.sh/uv/), Node 24+, and the
OCR/PDF system binaries (`tesseract`, `pdftotext`, `pdftoppm` — `make setup-system-deps`).

```bash
make setup-backend     # uv sync with the dev tools + migrate + init
make setup-frontend    # npm install + create .env.local
make hooks             # the pre-commit hook and the pre-push gate

# dev servers
cd backend && uv run uvicorn app.main:app --reload --host 127.0.0.1
cd frontend && npm run dev
```

**The quality gate.** `bash scripts/release_preflight.sh` runs everything — lint, types, both test
suites with their coverage floors, the production build, the browser tests and the repository's
own checks. Run it before you open a pull request; on every pull request CI runs the required
`fast check` (lint, types, a short fixed test set and the tests of the areas the change touches), and
the rest of the same checks
(bar a few local-only ones) weekly and on dispatch; they must be green. The pre-push hook runs the faster push tier,
`bash scripts/release_preflight.sh --quick`, in about forty-five seconds. While you iterate,
`make dev-check` lints the files your branch changed and runs only the tests they can reach
(`scripts/run_changed_tests.py --no-full`): measured 17 October 2026 on five recent changes on a
loaded box, four took 27 s to 4 min and one, a test change that reached 247 test files, 12 min. When a change reaches every test (a conftest import, `install.sh`, an
unmapped file) it names the reason and leaves that suite to `make test`, the push tier and CI. For
everything, use `make gate` or one suite at a time:

```bash
cd backend  && uv run ruff check . && uv run mypy app && uv run pytest -q
cd frontend && npm run lint && npm run type-check && npm run test && npm run i18n:check
```

**A first issue.** Issues labelled
[good first issue](https://github.com/meetbalance-app/balance/labels/good%20first%20issue) or
[help wanted](https://github.com/meetbalance-app/balance/labels/help%20wanted) are the place to
begin. When those lists are empty, pick one from the
[open issues](https://github.com/meetbalance-app/balance/issues) and ask in it whether it suits a
first contribution. Leave the ones marked `status:needs-decision` alone — they wait on a product or
design decision — and say in the issue that you are taking it before you start.

`CLAUDE.md` and `.claude/` hold the maintainer's instructions and guardrails for AI-assisted
sessions. You need neither: nothing in `.claude/` runs in a plain clone.

## The normal path

1. **An issue.** Open one on its template or pick an existing one; for anything bigger than a small
   fix, agree on the approach there before you write code.
2. **A branch** from `main`, short-lived, with a name that says what it is. Merged branches are
   deleted automatically, so start the next piece of work fresh from `main`, and never force-push a
   shared branch.
3. **A test** that fails without your change, for any change in behaviour. The coverage floors of
   both stacks may not go down.
4. **A pull request** for one logical change, on the template: what changed, how you verified it,
   and the `Closes:` line — the issue it closes, or why it closes none; CI refuses a pull request
   without it.
5. **CI green.** `main` takes a change only when every required check passes. Never
   `--no-verify`, never disable a lint, and never add a `# type: ignore` without a stated reason.
6. **Review.** A maintainer reviews it, says which licensing bucket it falls in (above), and
   merges it or says what is missing.

## What a maintainer reviews first

Open an issue before you send a pull request that touches one of these; a maintainer reviews such
a change before it lands.

- **Money** — amounts, aggregation, budgets and currency conversion. Money becomes exact under
  [ADR-0045](docs/decisions.md) (minor units, `Decimal`, one rounding rule), module by module; code
  not yet converted stays `Float` under ADR-0003 (see
  [`docs/rules/deferred-issues.md`](docs/rules/deferred-issues.md)). Do not introduce a new numeric
  type, rounding, or exact `==` on it without a maintainer's approval.
- **Security** — authentication, sessions, 2FA, WebAuthn and encryption, and the installer, the
  updater and the systemd units (`install.sh`, `scripts/apply_update.sh`).
- **The bank connection** — the Enable Banking (PSD2) and SimpleFIN Bridge integrations and the
  sync.
- **Database migrations** (Alembic).

## Ground rules

- **All source is English** — code, comments, docstrings, commit messages, config defaults, and
  runtime/`HTTPException` strings. User-facing text lives only in
  `frontend/src/lib/i18n/messages/` (`en` is the source, in American English for every English
  reader; **`nl` is hand-written native Dutch, never machine-translated**).
- **Never commit secrets or real financial data.** Report file + location, never values. Logs
  pass a redaction filter (`backend/app/core/redaction.py`) — don't defeat it.
- **Make the smallest change that satisfies the task.** No unrelated refactors or drive-by
  docstring/type-hint churn on code you didn't touch.
- **Docs live with the change** (canonical statement — other files link here). If a change
  alters commands, architecture, conventions, or a security property,
  update the matching doc (`CLAUDE.md`, `docs/rules/*`, `docs/ARCHITECTURE.md`,
  `docs/decisions.md` — plus `docs/enable-banking-api.md` for Enable Banking changes) in the
  **same** commit.
- **Commit messages.** [Conventional Commits](https://www.conventionalcommits.org) (`feat:`,
  `fix:`, `docs:`, `test:`, `ci:`, `build:`, `chore:`, …): keep the subject imperative and under
  about 72 characters, and explain the *why* in the body. The release notes group by the type and
  flag a change an operator must act on when it is marked breaking — `fix!:`, or a
  `BREAKING CHANGE:` footer, which counts only under a typed subject. Sign your commits
  (`git config commit.gpgsign true` with an SSH or GPG key), and do not add AI/co-author trailers.

## Reporting security issues

**Do not open a public issue for a vulnerability.** Follow the private process in
[SECURITY.md](SECURITY.md).

## Where to read more

[`docs/README.md`](docs/README.md) maps the documentation: `docs/ARCHITECTURE.md` has the design
and the security model, and `docs/rules/` one file per area — read the one for the area you touch
before you change it.
