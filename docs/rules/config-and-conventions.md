# Quality gates, commands, tests, config & conventions

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

## 4. Quality gates (required before every commit)

Run the full preflight script — this is the authoritative gate:

```bash
cd /opt/balance && bash scripts/release_preflight.sh          # full: every stage, unconditional
cd /opt/balance && bash scripts/release_preflight.sh --quick  # the push gate, ~45s (14 Sep 2026); it prints N of M itself
cd /opt/balance && bash scripts/release_preflight.sh --fast   # local loop ONLY (see below)
```

The stages run as parallel lanes (network-bound checks start first; backend, frontend and
repo-wide checks fan out concurrently) and every failure is reported at the end — the gate
waits for all stages rather than aborting on the first red one.

**Fast mode is local-loop only and never gates a push.** `--fast` (or `PREFLIGHT_FAST=1`)
skips the backend/frontend toolchain legs and the dependency audit when their input closures
are byte-identical to the last green run (content hashes under `preflight-stamps/` in the checkout's git directory, `.git/` in a full clone
and the worktree's own in a `git worktree`, #2603;
any dirty/untracked file, missing stamp or hash mismatch fails closed and the leg runs).
The pre-push hook invokes `release_preflight.sh --quick` and clears `PREFLIGHT_FAST` besides,
so no local fast-path state can leak into the gate. The quick tier and not the full one, on
purpose: the stages it leaves out are named in its own NOT RUN block, and CI enforces its own
mirror of every one of them on the same push. **This sentence is the one place in the prose that
names the tier** — everywhere else points at the hook, because a value retyped in five places goes
stale in four of them. It runs
once per commit, not once per invocation: a second push of the same HEAD within 15 minutes reuses
the stamp and exits without re-running (see the pre-push note below, #467). Its whole output goes
to `pre-push.log` in that git directory, overwritten by the next push, and a red run names that file; when root
pushes from a checkout another user owns, the log and the backend sync belong to that user, so the
service's venv gains no root-owned file (#1853). A red run also prints the load average and the
I/O wait at the start and at the end of its vitest stage, its one test suite, half a second's
reading each (`with_box_load` in `scripts/lib/stage_runner.sh`, #2137): a time-out at a
load past the core count, or with much of the CPU time waiting on I/O, is the box's before it is
the test's. And
CI runs every step the preflight runs — each script with its arguments, each `npm run` target — except the local-only ones named with the reason in `scripts/check_ci_parity.py`, which fails a new stage no workflow runs (#1367; it was 54 of 86). It reads the commands on both sides and never a comment: two comments once stood in for two scripts no job ran, and a stage on a continuation line or behind `npm run` was not read at all (#1592). It prints its own count, and names the stages that call a tool directly (ruff, mypy, pytest, alembic and the like), which it cannot see. Stages with no

**One check per change: `fast check` (the owner, 6 November 2026, "BALANCE TURBO MODE"; this
overrides what the paragraphs below say a pull request, the merge queue and a push to `main` run).**
`.github/workflows/fast.yml` is the one workflow on a pull request (`edited` included) and in the
merge queue: one job, `fast check`, in at most five minutes on the self-hosted runner (in the merge
queue on GitHub's), with `ci.yml`'s own commands and over the whole tree where that fits, and beside it `secret scan` on
GitHub's runner; those two are the ruleset's required checks, and `scripts/check_ci_health.py`
expects exactly them. `secret scan` runs the secret pattern scan, gitleaks over the change's commits
and its ruleset self-check; `fast check` ruff, mypy,
a compile of every backend module, an import of the app and a short fixed backend set (with
`test_env_example_sync.py`); the tests of billing and payments, auth and 2FA, and export, backup and
restore, each only when the change touches that area; when `frontend/` changed,
`test_amount_sign_gate.py`, Prettier and the type-check over the whole tree, ESLint
over the changed files (the whole tree alone took 237 s on a slot) and the production build, beside
the backend steps; and on a pull request the body's checks. A base it cannot read runs every
optional part. It does not run again on the push to `main`: the queue tested that commit. The push
runs `main.yml` alone, the secret scans of the pushed commits, which is the run a deploy that follows
the app's `main` waits for. `ci.yml`, `install-test.yml`, `build-ceiling.yml`, `codeql.yml`,
`dependency-audit.yml`, `docs.yml`, `zap-baseline.yml`, `api-fuzz.yml`, `fuzz.yml` and the mutation
runs run weekly and on `workflow_dispatch` only; what they run still counts for
`check_ci_parity.py`, by its list of the weekly full runs. The pull request body's checks (what it
closes, and that it credits no tool) are steps of `fast check`, which hears `edited` for them;
`pr-body.yml`, which only repeated them, is gone since 8 November 2026. `help-wiki.yml`
(it publishes the wiki on a push to `main`) keeps its triggers; `landing-page.yml` publishes
meetbalance.app on GitHub Pages on a push to `main` that changes the landing; `release.yml` is unchanged. What follows is the selection those weekly runs still use.

**What an event runs (#1854, the Actions bill of September 2026: 73,273 minutes against 50,000
included, a third of them pushes to `main` that re-ran a tree the pull request had just passed).**
`ci.yml` starts with a `scope` job (`python3 -I scripts/ci_scope.py`; every workflow runs it
isolated, so a stdlib-named file a change adds under `scripts/` cannot run inside the decision, #2503) that answers `light` / `tests` /
`heavy`. A push to `main` whose tree a pull-request run passed runs nothing: that run's scope job
left an artefact `tested-tree-ci-<tree>` (seven days), and the push counts it only when that run
concluded `success`, which is every job. When `main` moved between the pull request's run and the
merge, the trees differ and the push runs in full. A run from a fork counts for nothing (it runs
its own head's workflow file, so it could leave any marker). A Dependabot run gets no secret
and passes R2 (the internal-name wordlist) unchecked, so the push runs R2 alone (`r2-on-main`)
unless the job that checks R2 left `r2-checked-ci-<tree>` beside the tree (#1996). A change made of
Markdown files only (outside `docs/help/`, the app's help source; a rename counts as a deletion and
an addition, so code renamed to `.md` is not Markdown) runs the text checks and the suites — about
forty tests read a document — but no build, E2E, landing, migration round trip, restore drill,
Semgrep, licence gate, install test or build ceiling. The jobs read the answer fail-closed:
skipped only when `scope` succeeded and said so. `install-test.yml`, `build-ceiling.yml`,
`codeql.yml` and `dependency-audit.yml` run on every pull request (the install test and the build
ceiling skip their work there and do it in the merge queue, since 15 October 2026, by their own
condition, with no scope job on a pull request; the dependency
audit skips whole on a draft and on a ready pull request that changes no manifest, lockfile or audit
file, and runs in the merge queue, since 16 October 2026: that skip decision runs on a self-hosted
slot, and the queue's audits on GitHub's runner are the backstop) and on `main`
every night, not on a push (for the build ceiling a scope job on each run measured about as many minutes as it saved);
`docs.yml` runs on every pull request and merge group and on its Monday run, not on a push either
(17 October 2026: a push re-ran both its jobs on two self-hosted slots, 22.7 job-minutes over
fifteen merges). The install test has a scope job of its own since #2297 (about 21 minutes a
push): `ci_scope.py` answers `install`, false on every pull request and on a queue entry whose
every changed path is on its list of what cannot reach the installer (the backend's tests, the frontend's unit tests and its
E2E suite but `e2e/helpers/`, `.claude/`, `.github/` but `install-test.yml`, the root Markdown (not a
README below it: `backend/README.md` is the package's readme), `docs/` but `docs/releases/` and `docs/help/`). A list of what cannot reach it, not
of what can: #1154's `config.py` was on no list of installer files. Its two jobs keep their names
and skip as a success, so the required check reports on every pull request. `backend/tests/test_ci_scope.py` holds the rules and the fail-closed conditions,
each read whole: `!cancelled() && (scope failed || the answer)`, for a job that gathers others too.
A gathering job runs after a needed job failed, was skipped or timed out, and fails itself; only a
cancelled run stops it, as `cancelled`, which the ruleset counts as failing (`always()` kept it
waiting for a runner on a dead commit, #2443's run 39407721608).

**The merge queue reads its combined diff more finely (CI step 1, the owner's decisions of
16 October 2026).** A merge group repeats what each entry's pull request already ran on its own
diff; what it adds is the combination. So in the queue, and only there, six answers follow what
their jobs read rather than the protected list (the queue-reach table in `scripts/ci_scope.py`). A workflow
file reaches only the answers whose jobs it holds; the issue forms, the pull-request template,
Copilot's instructions, Dependabot's config and `allowed_signers` reach none; every other file
under `.github/` reaches all. `frontend`, `landing` and `app` (the E2E suite) keep their lists of
what cannot reach them, without the protected escalation. `install` also skips the backend's
services, routes and schemas unless the path is install-relevant (`_INSTALL_WORDS`, any hook
rule but a money rule, or a module the install runs: the scripts `install.sh`, `apply_update.sh`
and `balance.service` name, and what they import) or the group adds an import there from outside
the app and the standard library (the backend's tests and the E2E install the dev extras; only the
install test runs the app on its runtime packages); every protected path outside those, `.github/`
among them, still runs it, and `test_ci_scope_queue.py` holds every service, route and schema the
install test's own probes reach to the install-relevant list. `ceiling` runs only on the build's configuration: every path but the
frontend's `src/`, `e2e/`, `e2e-tls/`, `public/` and `harness/`, the backend, the docs, the
landing, `scripts/`, `.claude/` and the root Markdown. `zap` runs on what the headers, cookies,
proxy or network answer come from and on any path outside the trees it can place. Both run whole
every night. `ci_scope.py`, `backend_test_select.py` and the hook's list reach every answer: a
change to the judge is never judged by itself. `migrations`, `drill`, `codeql`, the backend
selection and its protected escalation are unchanged, and every doubt (an unknown, empty or
unreadable diff, an unknown base, a failed scope job) still runs everything.
`backend/tests/test_ci_scope_queue.py` holds each answer's run and skip cases.

**The backend suite by event (#2305, the owner's decision of 12 October 2026).** A pull request runs
only the backend test files its change can reach, WITHOUT coverage (`backend-pick`, answer `pick`):
`scripts/backend_test_select.py` walks each test file's reach — its imports, the conftest imports
every test runs under, the whole app when it asks for the `client` fixture, the scripts and files
it names in its code, what those run — and selects a file a changed path is in reach of, whose stem
it spells, or that lists a directory (a recursive listing on every change). A recursive listing is
one that walks: `rglob`, `os.walk`, `find`, `copytree`, `grep -r` and `ls -R` (the flag anywhere),
`cp -r`, `tar c`, `zip -r` (a flag group may run on: `tar -czf`, `cp -RP`), `rg`, `du`, `rsync`,
git's `ls-files`, `ls-tree`, `grep` and `archive` (through a `git(*args)` wrapper too), a glob whose
pattern puts `**` against a `/`, is a quoted `**` alone or is not a literal (Python and JS), a `**`
handed on as an argument, a path part or after a variable (`f"{src}/**"`, `root / "**"`), bash's
`globstar`, a lister that calls itself or calls itself through a helper that lists, a loop that
grows the queue it walks while listing, a JS `readdir` that tests what it lists for a directory,
and ESLint, tsc, Vite, Vitest, Prettier, Playwright, knip, `next build` or `npm run` started from a
shell script, a Python process or a JS one (by name or by path, after a launcher's options too); a
JSDoc `/**`, `**kwargs`, an exponent, Markdown bold and a tool's name as data walk nothing (#2410).
`test_backend_test_select.py` fails on a known walker the rule stops seeing and on a file its own
crude sweep flags that is neither a walk nor on its list of non-walkers with a reason. Both sweeps
know the same kinds of tool as the rule, so a kind none of them names (pytest, ruff, vulture,
`docker build`, `diff -r`) is not seen until it is added. Three families — the
migration, installer and CI-selection tests that list directories, named with their reasons in
`scripts/backend_test_families.json` — skip that listing rule when every changed path is on their
family's `unreached` list (docs, the frontend's and landing's source, messages and e2e, any `*.md`
as `*` crosses `/`, and for migration and installer `.claude/`) and every listing node a member
reaches is one its own entry names; by the 14 October profile a `docs/` change then selects 211
files instead of 291, about half the CPU time. The other rules still select them, the scope log
says per family why it runs or skips, and a file that does not load narrows nothing. It fails closed to the
whole suite: an unreadable or empty diff, `backend/app/core/`, migrations, any `conftest.py`, the
test fixtures, the dependency manifests, `.github/`, the shard split and the selection itself, a
path under `backend/` that is not Python in `app/`, `tests/` or `scripts/`, a module conftest
reaches, a file that does not parse, an autouse fixture on the app, and any error. Money code (the
mutation run's `only_mutate`) runs every test that reaches a money module. The shards follow the
selection (one per ~320 files, four at most), and the scope passes the files as JSON. A merge group
runs the selection of its combined diff without coverage, the whole suite on a protected path or an
unknown diff; that diff, for the selection and the areas, starts at the tree the entry's
pull-request run passed when that run's `proven-pull-ci-<number>-<base>-<tree>` artefact names this pull request
and a commit of main that `git merge-tree` rebuilds the tree from (`ci_scope.py` rule 4a, the
proven head; never for a pull request that changes a protected path, whose base ever changed, whose head or run another pull request shares, whose branch another pull request ever had (closed ones too), or whose run was on another branch;
an empty diff there runs no backend test and no area), and at main on any doubt. Either leaves the CI-tooling tests out (`skip`; the 27 files of
`scripts/ci_tooling_tests.json`, the tests of the workflows and the CI scripts, ~610 items that
read no app code, so not the selector's own tests, test_mutmut_scope.py nor
test_run_changed_tests.py, which read the whole tree or every frontend test; the list is a
protected path, and test_ci_scope.py refuses a name on it outside CI tooling — money, auth, tenant
isolation, a migration, the data's integrity — or a test that imports the app or asks for its
fixtures) when no changed path is under `.github/`, `.claude/`, `scripts/` or
`backend/scripts/`, is conftest, the shard weights, the backend's manifests or the Vitest config, or
is one of those tests; an unknown or empty diff, a failed selection or a list that does not load
leaves nothing out, and the full run under coverage knows no `skip`. The nightly schedule (22:37 UTC), a push to `main` whose
tree no pull request or merge group passed, and any doubt run the whole suite under coverage
(`backend-test`, answer `cover`) and hold the floor; a push of a tree already passed runs none of
it (it cost about 66 job-minutes per merged pull request), so the nightly run holds the floor for
the merged pull requests; ci-health reads main's newest run and the
night's liveness, and a red `main` is fixed first. The required `backend` job judges the three
backend jobs against the answer: a job the event needs must pass, one it does not may skip, and a
scope that failed needs them all. A DRAFT runs the light checks only (no suites, no heavy job, no
install test, no build ceiling, no CodeQL), and of those only the ones that hold nothing but the
read-only token on GitHub's runner: a job with a secret, a write permission or a self-hosted runner
carries the draft guard `github.event.pull_request.draft != true` as one `&&` term of its `if`
(#2383); `ready_for_review` runs it in full, and its run leaves no tested-tree marker. Every ci.yml
job but nine runs on the organisation's self-hosted runner (six slots on one VM, balance-devtools
`runner/`) through one `runs-on` expression: Dependabot and a fork's pull request go to
`ubuntu-24.04`, and so does a merge group (13 November 2026, as in the organisation's other
repositories; `test_only_own_branches_reach_the_runner` holds every event but a push to main or a
tag, the schedule, a run by hand and a pull request of this repository's own branches to GitHub's
runner), and every
job unless the repository variable `CI_SELF_HOSTED` is `on` (in any case; opt-in, fail-closed: unset, `off` or any other value keeps the job hosted). A
self-hosted job references no secret and holds no write permission, and its pytest (mutmut's and the
import readers' fuzz too) keeps its temp dirs under `$RUNNER_TEMP`
(`backend/tests/test_self_hosted_jobs_hold_no_secret.py`, which also evaluates the expression per
event, and holds every workflow with such a job to `ready_for_review` in its trigger). A tool such a
job fetches itself goes under `$RUNNER_TEMP`, never in with `sudo`, and the restore drill's apt
fallback runs on GitHub's runner only. ci.yml's `scope` (it runs on a draft), the preflight repo
checks and R2 on main (both read the wordlist secret) stay on GitHub's runner, and the `e2e` and `frontend` joins (a result compare, so they never wait for a slot) run there too (the frontend suite, `frontend-tests`, runs on
a slot in sixteen shards in one job since 15 October 2026, so each fits the slot's 3493 MiB cgroup, ci.yml
above the job; on GitHub's runner it is four `frontend-test-shard` jobs since 2 November 2026), and so does every required security check (the owner and the security review,
14 October 2026: the slots run as one user and keep their home and tools between jobs, so a job in another slot could turn a verdict
green): the secret pattern scan, gitleaks, Semgrep and the dependency audit. CodeQL's scan
(`CodeQL scan (…)`) runs on the self-hosted runner since 15 October 2026 (the owner), with the
read-only token and `ram: 2500`; in the merge queue it runs on GitHub's (no shared slot analyses
what lands, and a merge group cannot tell a fork's entry). It hands its SARIF as an artifact to the required `Analyze (…)`
on GitHub's runner: the one job that holds `security-events: write`, it runs nothing but the
download, the upload and a check of the scan's result, and fails when either fails. Beside ci.yml
the docs checks, the API fuzz, the pull request body check, the import readers' fuzz, the nightly property and year-ahead runs and the
monthly budget-envelope mutation shards and the weekly money-module mutation run (both capped at the
slot's worker count) are on the self-hosted runner too: every job of the two mutation workflows
takes the one expression, so with `CI_SELF_HOSTED` unset or `off` it falls back to GitHub's runner
(#2377, the owner's decision of 13 October 2026: on the runner their minutes cost nothing;
`test_every_mutation_job_takes_the_runner_through_the_one_expression`). The install test and the build ceiling (both
change the machine) and the ZAP baseline (fixed ports and Docker on the host network) run in the
merge queue when its combined diff can reach them, every night, and by hand, never on a pull
request (the owner, 15 October 2026), whose run reports their required names as skipped. They run
on GitHub's runner unless the second variable, `CI_DOCKER_LOCAL`, is `on`, which sends them
(Dependabot and forks aside) to a `balance-docker` runner; it is `on` since 15 October 2026. Their scope jobs
(`Install scope`, `Build ceiling scope`, `ZAP scope`: some 18 seconds of `ci_scope.py` with the
read-only token, no secret) run on `ubuntu-24.04` whatever the variables say, since 30 October 2026:
on a shared slot they waited a median 394 to 522 seconds (p90 up to 1235) for one before the job they
gate could start, on GitHub's runner 2 (merge groups of 24 to 30 October 2026). The help wiki (its artifact
feeds a job with a write token) stays on GitHub's runner.
A fourth variable, `CI_FAST_POOL`, sends the short self-hosted jobs (`FAST_JOBS` in
`backend/tests/test_self_hosted_jobs_hold_no_secret.py`: the docs checks, the
CodeQL and audit scopes, the Alembic round trip, the restore drill, the licence check, the backend
join and the wiki's generate job, each under three minutes at its slowest, timeout six) to runners
labelled `balance-fast` when it is `on`, so they no longer queue behind a long suite; off or unset
they ask for `balance` as before (the owner, 30 October 2026).
Every workflow with a required check also runs on `merge_group`
and reports its names there (`backend/tests/test_required_checks_report_in_the_queue.py`); the PR
body checks pass by design in the queue (no body there; checked at open and every edit). CodeQL
scans a pull request on GitHub's runner unless a third variable, `CI_CODEQL_LOCAL`, is `on`
(the owner, 21 October 2026), and analyses every queue entry and uploads it (the owner, 16 October 2026), and as on a pull request
succeeds whatever it finds: it fails only on a failed scan, a missing SARIF or a refused
upload. In the queue the Markdown-only rule reads the
entry's own change (`HEAD^1..HEAD`: the queue's commit for an entry sits on the one before it); the
install list reads everything not yet on main (from the merge base with a fresh fetch of
`merge_group.base_ref`, not `base_sha`, which can be the entry before it; a failed fetch runs the
install test), because the queue merges a group on its head entry's run (HEADGREEN); the build
ceiling and the ZAP scan follow their own answers there (above). A merge group's run leaves a tested-tree marker
like a pull request's, counted only once that whole run concluded: when the queue merges before a
job that is not required (Semgrep, an E2E shard) finished, the push to main runs in full — minutes,
never a gap. ci-health judges main by its newest PUSH run (`main_event`), and the night by the
cron's own run. Tests: `backend/tests/test_backend_test_select.py`, fail-closed cases first.
CI backstop (system deps, `gen_env_example --check`, the live-DB alembic drift check, the
doc/workflow-filter checks, `check_ci_health`) run unconditionally in both modes (`check_ci_health` additionally has a server-side daily cron backstop, `ci-health.yml`, whose run itself goes red on a red gate or a stale cron, which is how GitHub's own failed-run notification reaches the owner).

**The heavy set — eight classes that used to run only in GitHub Actions.** So that a week of
offline work is still fully checked, the gate now also runs, in FULL mode only:

| Heavy stage | Mirrors |
|---|---|
| Playwright E2E, **run alone after every other stage has joined** — it serves the build the frontend stage produced, and it is the only stage the gate does not run in parallel | `ci.yml` → *Playwright E2E (auth/2FA, consent, export)* |
| landing build + `PRERENDER_STRICT=1` SEO prerender, then `check_landing_links.mjs`, `check_landing_untranslated.mjs` and `check_landing_currency.mjs` over the dist it wrote | `ci.yml` → *landing* |
| alembic downgrade → re-upgrade roundtrip | `ci.yml` → *Alembic upgrade/downgrade roundtrip* |
| SQLite backup/restore drill | `ci.yml` → *SQLite backup/restore drill* |
| gitleaks over full history | `ci.yml` → *Secret scan (gitleaks, full history)* |
| osv-scanner over all three lockfiles | `dependency-audit.yml` → *osv-scanner* |
| lychee relative-link check (`--offline`) | `docs.yml` → *Link check* |
| landing production-dep audit (high-blocking) | `dependency-audit.yml` → *pip-audit + npm audit* |

**The full-history scan above measures the objects; `check_secret_shapes.sh` measures the
ruleset.** It runs in every tier, including the push gate, and in CI's gitleaks job, the one job
that installs gitleaks (#1617) — without the binary it exits 66, NOT RUN in the preflight's ledger
and red in any workflow, where it used to print SKIP and pass (#1592) — because it is the only
check that says whether the commit-time
hook can still see a secret at all. It stages a throwaway value of each shape this project
handles — Anthropic, OpenAI (legacy, project and service-account, #1734), GitHub, AWS, a session
token, a PEM key — one at a time against a
throwaway index, and asserts both directions: every shape is reported, a PEM and an Anthropic key
staged under `backend/tests/` are reported too (that directory was exempt by path until #1617; its
fixtures are allowlisted by value now), and an ordinary file, the committed `sk-ant` fixture and
prose naming the prefix are not. The negative
rows are the point. A ruleset that reports everything passes a positives-only test and is worse
than none, and that is how a rule ends up switched off (#512).

`--fast` skips the set and **prints every check it did not measure** in a `NOT RUN` block on both
the green and the red path — a skipped gate must never read as a green one. Since #1028 that block
also names the three toolchain lanes `--fast` skips on an unchanged closure (backend, frontend, the
dependency audit) — they used to leave only three echoes at the top and a tally that read "N of N"
— and the designer-package stage, which on a box without her package is a `NOT RUN` rather than a
stage that printed SKIPPED and passed. Two stages need a
binary this repo does not vendor; an absent binary lands in that same `NOT RUN` block rather than
being downloaded, because fetching a scanner from GitHub releases would put the outage this set
exists to survive back on the critical path.

Install them ONCE to close those two. Both ship a self-contained prebuilt binary, so neither needs
a Go or Rust toolchain (osv-scanner is a static Go build; take lychee's **musl** asset, which is
static too and so does not care which glibc the host has). Neither is packaged in Debian. The
osv-scanner version and checksum below are the ones `dependency-audit.yml` pins, so the local
binary is byte-identical to CI's:

```bash
cd "$(mktemp -d)" && \
curl -fsSL --retry 3 -O https://github.com/google/osv-scanner/releases/download/v2.4.0/osv-scanner_linux_amd64 && \
echo "15314940c10d26af9c6649f150b8a47c1262e8fc7e17b1d1029b0e479e8ed8a0  osv-scanner_linux_amd64" | sha256sum -c - && \
curl -fsSL --retry 3 -O https://github.com/lycheeverse/lychee/releases/download/lychee-v0.24.2/lychee-x86_64-unknown-linux-musl.tar.gz && \
echo "73657a111819a30c47c08352896796f23d64e4eb2b3ed39b6d32149241566fc5  lychee-x86_64-unknown-linux-musl.tar.gz" | sha256sum -c - && \
tar -xzf lychee-x86_64-unknown-linux-musl.tar.gz --strip-components=1 lychee-x86_64-unknown-linux-musl/lychee && \
sudo install -m 0755 osv-scanner_linux_amd64 /usr/local/bin/osv-scanner && \
sudo install -m 0755 lychee /usr/local/bin/lychee
```

**Two paths CI walks that this box did not (#2189).** The box's awk is mawk and a runner's is gawk,
and a program gawk refuses (a variable named `load`) passed here and stopped CI:
`scripts/check_awk_programs.py` parses every awk program in a tracked shell file under gawk without
running it, and on a box without gawk parses nothing and lands in that same `NOT RUN` block
(`apt install gawk` closes it). And every stage runs as root where a runner does not, so the
restore and update tests' branch for an ordinary user ran only in CI: the full gate runs
`tests/test_restore_*.py` and `tests/test_update_*.py` again as uid 65534 in a user namespace
(`scripts/unprivileged_restore_update_tests.sh`), and says so where the box allows none.

**Why it is the one serial stage.** `run_stage` backgrounds every stage at once, so the browser journey used to share the box with `vitest --coverage` and `pytest -n 8`. Measured on 11 September 2026 over three full runs of one tree — green, red on four specs, green — while the same suite alone came back **0 failed, 35 passed in 1.4 minutes** against 4.2 minutes inside the gate. Every failure was at a wait for something to appear, never at an assertion, and the failing set differed between runs. **What it costs is inside the gate's own noise:** measured twice, the suite alone takes 74s and 118s against 250s contended, and the gate totals 248s and 289s against 290s before — the parallel phase is bounded by `vitest --coverage` either way. The point is the green, not the clock.

E2E never runs against the live app. `playwright.config.ts` defaults to `localhost:3000` with
`reuseExistingServer: true`, and `global-setup.ts` provisions an operator account with mandatory
TOTP on whatever backend it reaches — so on this box a bare `npx playwright test` would write to
the real installation. `scripts/e2e_local.sh` therefore starts its own stack on two ephemeral
ports against a throwaway DB, overrides `DATABASE_URL` via the environment (which pydantic-settings
ranks above `backend/.env`, so live config is read but never written), puts `BALANCE_DATA_DIR` and
every path setting in its temp dir as well (the log, the receipts and the bank session file, which
the sandbox backend wrote in the live tree until #1380; `scripts/check_e2e_isolation.py` derives
the list from `config.py`), and **refuses to run** if the
backend it reached reports `setup_complete` — that would mean the override missed and it is looking
at a real database. It makes that database the way an installation does, with `scripts.init_db` —
the migrations, then the places list and the curated merchant list — before any backend starts, and
CI's E2E job runs it under `npm ci` and the build and starts the backend once it has passed (#2138).
With a bare migration the backend loaded both lists itself, 30 and 45 s after its start, while the
suite ran: measured on 6 October 2026 it took three and a half minutes, `/auth/me` answered in 10 to
20 s, and every one of the nine attempts that started in that window failed.

**And the isolated stack may not act on the machine it runs on** (14 September 2026). That backend
runs the real handlers with the default settings: Restart backend is `sudo -n /bin/systemctl
restart balance.service` — the live unit, by its fixed name — and Apply update is `systemd-run …
apply_update.sh`; a spec pressing either in Settings would restart the live service, and nobody
writing that spec would know (a pytest test did exactly this one layer down, the same day).
`scripts/e2e_host_shim.sh install` puts refusing executables named `sudo`, `doas`, `systemd-run`,
`shutdown`, `reboot`, `pkill`, `killall` and `systemctl` (a reader's verb such as `show` passes
through to the real binary; the rest is refused) FIRST in the PATH of the backend the harness
starts. Every refusal is a line in a log, and `scripts/e2e_host_shim.sh check` after the suite turns
those lines into a **red run with the command in a banner** — loud there because the handlers
themselves swallow a refused restart into a log line. The harness proves the shim is in front on
every run before a spec starts: a proof instance of the backend on its own port, the PATH of each
of its processes read from `/proc` (`e2e_host_shim.sh in-front`: `uv run` and the python under it,
which `uv run` gives its venv in front; no directory ahead of the shim may hold a name the shim
holds — #2165: reading only the lowest pid read the wrapper and passed whatever the python had
ahead of the shim), then `POST /system/restart` and `POST /system/update/apply` called on it and both
refusals demanded from the log (a handler that stopped resolving `sudo` through PATH would walk
past the shim in silence, and this is what would catch it); its own instance because both routes
are rate-limited and a spec pressing the same button seconds later met a 429 instead of the shim.
The inline `bash apply_update.sh` branch of `_run_update`, taken when `systemd-run` is absent, is
unreachable from a backend the harness started — the shim is always found. CI's E2E job carries
the same shim — in front of the backend process only, not on the job's PATH, whose own poppler
install is `sudo apt-get` — the `/proc` half of the proof, and the same check after each shard. What it does not cover: a backend the harness did not start, and `os.kill`, which needs no
executable (the app signals only the demo child it started itself; the harness runs with
`DEMO_INSTANCE=false`). The pytest side has its own two layers, in `docs/rules/security.md`.

**The isolated stack's bank is a mock on loopback** (#1949). `scripts/e2e_mock_bank.py` answers
the Enable Banking endpoints the app calls — the bank list, `POST /auth`, the sessions, an account's
details, balances and two pages of bookings — and serves the bank's consent page, whose button
sends the browser back to the callback with a one-time code and the state. `e2e_local.sh` makes a
throwaway signing key in its temp tree, starts the mock on a free port on the backend's interpreter
and points `ENABLE_BANKING_BASE_URL` at it and `ENABLE_BANKING_REDIRECT_URL` at its own callback;
the CI E2E job does the same on :8099 (plus ten per slot on the self-hosted runner). Only the base URL moves: the client is the real one, and the
mock refuses a call whose RS256 signature does not hold under the key, as the real API does. It
redirects to this machine only. `frontend/e2e/enable-banking-roundtrip.spec.ts` walks the whole way
— the bank chosen, the consent, the callback, the stored session, the account in the panel, the
first sync with its bookings and balance — and goes red when the callback does not store the
session. A synced account is a linked one, which every screen that counts linked accounts reads, so
the spec runs in the `reconfirm` project, after every other spec. Each session the mock makes holds
an account of its own: a synced account is only hidden when deleted, and a sync never brings a
hidden one back. The export lines keep both settings blank, because `scripts/api_fuzz.sh` evaluates
them without a mock.

**The isolated stack runs with `DEBUG` OFF, and that is a measurement rather than a preference**
(#1003). `DEBUG=true` puts the root logger at DEBUG *and* sets `echo=` on the engine, and the suite
then writes ~1,150 log lines a second — ~260,000 lines, 60 MB per run — on the event loop, each one
passing the redaction filter's regexes. On a 20-core box that pinned ONE core while nineteen sat
idle, and every request queued behind it: `/api/v1/system/version`, an `lru_cache`d string, took
12.3 s. Six runs on `9c8f1fb6` differing in that one word: **red 3/3 in ~3.0 minutes with it on,
green 3/3 in ~20 seconds with it off**, and the median request went from 3.0–4.5 s to 0.2 s. Set
`E2E_DEBUG=1` to put it back for the one run where a failure genuinely needs the SQL. This does not
retire the serial-stage decision above — that was measured with the logging on, and has not been
re-measured without it. The stack's logs go with its temp tree; `E2E_KEEP_LOGS=<dir>` copies them
there first (#2138), so a failed attempt's trace can be read beside what the backend was doing at
that second. The harness runs with two retries and keeps only the first retry's trace; for a trace
of every failed attempt, pass `--trace=retain-on-failure` through to Playwright.

**The report chain and its measurement step** (`frontend/e2e/report-chain.spec.ts`, #148). The
first test walks a report through its five acts in one signed-in run; the second measures what the
readers of 13 September could only mark "not measured" — in the browser (the app's left line, the
canvas scrolling under a held drag, `Saved · hh:mm` after an edit, the smallest text on a sheet,
the amount column's reserve, a renamed and a re-filed category) and out of the PDF bytes (the
column heads' x on every page, read with `pdftotext -bbox-layout`, so the e2e job installs
`poppler-utils` like the frontend build job does). Each measurement is recorded whether it holds or not,
the table is written to the path in the measurement-out environment variable (default `test-results/METING-ongemeten-13sep.md`), and
only then does the test go red on the rows that did not hold. Two rows are not in it and cannot be:
the statement's comparison column and the sparkline draw cashflow figures, and the cashflow scope
reads bank accounts only (#642) — a ledger of hand-kept accounts, which is all the isolated stack
can seed, says "account not connected" on both. Those are measured on the review instance. Every
account, row, category, rule and saved report the spec writes is deleted in `afterAll`, and each
list is read back empty. Every name it writes carries a tag of its own run (#2138): with fixed names
two runs side by side under `--repeat-each` shared one account (the same IBAN) and one deleted it
under the other, and a category an earlier run had archived came back archived.

**The day-one board** (`frontend/e2e/day-one-board.spec.ts`, #1687). The six lines #1538 could
only read off the code, measured on the full board (the rest preference off on the server, where it
outranks the browser's) in Dutch at 1440 in both themes and in the phone shell at 390: one current
account, #1538's six bookings over three days ending today, the categoriser run over them. The
dashboard's cashflow figures count linked accounts only and the API cannot make one, so the account is
booked through the API as a hand-kept one and then made a linked one with one `UPDATE` on the
throwaway database — refused for any database path but the one `scripts/e2e_local.sh` made — and
made hand-kept again before `afterAll` deletes it, since deleting a linked account only hides it. It
needs a database holding its ledger alone, so it is skipped unless asked for and runs on its own:
the day-one switch set to 1 in front of
`NEXT_DIST_DIR=.next bash scripts/e2e_local.sh e2e/day-one-board.spec.ts` (the spec's header names
its two variables). The table and the screenshots are written whether the lines hold or not, and
only then does the last test go red on each of lines 1 and 3 to 6 still on the screen. Line 2, the
Money flow reading and the drawer's sentence of nought posts, is recorded for the designer and held
nowhere: with the categoriser run this ledger cannot put the dominant reading on the uncategorised
heap on any date, so a check on it could not fail, and the nought-posts sentence is hers to keep
(the spec's header gives the arithmetic). The table's "held absent" column says which is which.

**The seeded surface specs** (#1381). Six specs in `frontend/e2e/` each drive in a browser a
surface that had only component tests: `questions-answer`, `transaction-map`, `sessions`,
`left-out`, `debt-account` and `model-proposals`. The ones that need rows seed them through the API
with `frontend/e2e/helpers/ledger.ts`: one hand-kept account per spec, rows booked on today's date
in Amsterdam (the runner's own date is UTC in CI), the account deleted with `force=true` in
`afterAll` and the list read back empty. What this stack cannot give a spec is written in that
spec's header rather than worked around in silence. It holds no places, so the map's drawing half
answers the coordinates request itself. It seeds hand-kept accounts only, which the dashboard's
income and spending do not read, so a left-out booking is measured in the spend scope of a report
preview. It holds no provider key, so the proposals switch runs on a preview that says one is
configured, and nothing is sent. And net worth is one figure for the whole suite, so the loan is
asserted as a bound on its direction. The sessions spec reads this device's own row and signs
nothing in: a second sign-in spends a TOTP step and login-brake attempts the other workers need
(measured in the full gate: a flaky passkey spec and a 429 in proxy-trust), so signing a device
out stays with the backend's session tests and the list's component test. What
stays behind is named too: answering a question teaches the categoriser a memory row for that
run's party, and no endpoint removes it.

**The screens of #1595, and a phone.** Three more seeded specs each hold a figure or a choice on a
screen that had none. `insights-figures`: a payment on a hand-kept account is no Insights figure,
because the cashflow scope reads bank accounts only (#642), so the masthead puts a dash under each
label; its drawing half answers `GET /insights/month` itself, with a synthetic month put into the
server's own answer, and reads each figure under its own label. `duplicates`: a merged pair counts
once, in the list and in the balance the two rows moved, and Put back under Hidden undoes it; the
spec first clears the server's ten-minute pair scan with an empty tag write, because a row typed by
hand does not clear it. `import-suspect`: an ING statement the spec writes for today, whose line
for a booking the account already holds starts unticked; ticked, Import asks first with the count,
and imported anyway the line is written, hidden behind that booking and counted on the done panel.
Playwright has a second project, `phone` (a Pixel 7, which is Chromium, so CI installs nothing
more): it runs `e2e/phone-*.spec.ts` and nothing else, and `chromium` skips those files.
`phone-start` opens the four start screens and asserts the phone shell: its header, its three tabs
and each screen's own title. The CI shards and `scripts/e2e_local.sh` run both projects. What they
leave behind: `import-suspect` an import run for `e2e-statement.csv` (its account is gone with the
spec's own account delete) and activity-log lines for the import, among them the import it fails on
purpose, which the activity list keeps for a day and the avatar's name then carries ("e2e-user,
1 task failed"), so a spec finds the avatar through the helper in `e2e/helpers/session.ts` that
allows the count (#2138); `duplicates` activity-log lines
for the merge and the put-back. `duplicates` reads "not offered again" by polling, because the
server drops its suspects cache before the merge commits.

**Every main page against bad answers** (`frontend/e2e/bad-api-answers.spec.ts`, #1699). Six
desktop pages and the phone shell's five screens at 390 px (a viewport inside the `chromium`
project, since the file is no `phone-*` spec) are opened under nine answers to every request below
`/api/v1/` but `/auth/status` and `/auth/me`: 500, 503, 401, a dropped connection, reads that do
not answer, empty lists and objects, every number turned null, the wrong shape, and a 10,000-row
transaction list. Each case holds the page to five rules: no `pageerror`; after a failed read the
page's own sentence or `error.tsx`'s, never `global-error.tsx`; a 401 shows the sign-in screen; no
`NaN`, `undefined`, `null`, `[object Object]`, raw JSON or stack trace on screen; with 10,000 rows
usable within the budget the spec states. That budget is a machine's, so the 10,000-row scenario
runs in the box's own gate and is skipped on a GitHub runner (`GITHUB_ACTIONS`, not `CI`, which
`e2e_local.sh` sets as well), where two cores measured the runner (the phone list 13 to 34 s
against 8). What fails today carries `test.fail()` with the title of
the narrow issue proposed for it, in one table at the head of the spec: green while the page stays broken, red the day
it is repaired, so a repair deletes its line in the same change. Service workers are blocked in
this file, because `page.route` does not see a request the worker makes. Its tests run in parallel
mode, so each worker seeds its own hand-kept account (a random IBAN) and deletes it in `afterAll`. Every
wait but the 10,000-row budget starts at the page's first read, not at navigation: the two auth reads
pass through to the backend the four workers share, which took up to 14 s beside them (#2138).
It costs the gate about three minutes of the four workers (99 cases, measured 29 September 2026).

The full gate runs all of the following:

**System dependencies** (OCR / PDF import runtime):

- `tesseract`, `pdftotext`, `pdftoppm` must be present — install with `make setup-system-deps`

**Backend** (`cd backend`):

- `uv sync --frozen --extra dev` once, then every backend tool runs `uv run --no-sync`
  (one lockfile verification per gate instead of nine; `--extra dev` is load-bearing)
- `uv run ruff check .` — linting, commented-out code included (`ERA001`, #1560, tests included)
- `uv run mypy app` — strict type checking
- `python3 scripts/check_dead_code.py` (from the repo root) — code in `backend/app` nothing calls:
  vulture, pinned and run through `uvx`, fails an unused function, method, class or property and
  anything it is 80 % sure of, unless `scripts/dead_code_allowlist.txt` says who calls it (#1560)
- `uv run pytest -q --cov=app --cov-report=term-missing` — full test suite on one
  pytest-xdist worker per core (`-n auto` in pyproject's `addopts`, since 28 September 2026: the
  suite took 127 s at 20 workers without coverage and 238 s with it; a run that names one or two
  files stays in-process, `pytest_xdist_auto_num_workers` in `tests/conftest.py`); the coverage floor (`fail_under` in `backend/pyproject.toml
  [tool.coverage.report]`, ADR-0008 ratchet) is enforced on the combined per-worker data,
  measured with `concurrency = ["greenlet", "thread"]` in `[tool.coverage.run]`: the async
  database session runs on greenlet, and without it the tracer lost its place at an `await` and
  reported lines that ran as missed (#1593). Coverage costs about ×1.85 on the suite (#2316), and
  coverage.py's `sysmon` core is no way out under this config: coverage.py (7.15) will not use
  `sys.monitoring` with `concurrency = ["greenlet", …]` on any Python, nor with `branch = true`
  before 3.14. It warns `no-sysmon` and falls back to the C tracer, so setting it changes nothing
  until coverage.py supports greenlet there
- `uv run python scripts/export_openapi_snapshot.py --check` — OpenAPI snapshot must match
- `uv run python ../scripts/check_read_model_constraints.py` — no response model constrains a
  value the DB can already hold (`max_length` shorter than the column, a required field over a
  nullable column, a numeric bound with no matching DB constraint). Such a bound is validated
  against stored rows, so one violating row 500s the whole list endpoint. `Literal` fields over
  a free-text column are printed as warnings, not failures. **The gate cannot pass by measuring
  nothing** (#1027): the schema→ORM link is a name heuristic, so a `from_attributes` model it
  cannot place fails the run unless the script names it in its explicit-ORM map (with its table)
  or its not-a-table list (with the reason), and the checked-floor constant — the count of models
  actually checked — ratchets upward like the coverage floors: raise it when a read model is
  added, never lower it
- `python3 scripts/check_published_fields_named.py` — **no new published field the client never
  names** (#713): every property of a response schema reachable from a 2xx response (one level
  of nested `$ref`, `_`-prefixed and FastAPI's own excluded) is looked for among the property
  names of `frontend/src/lib/types.ts`; the count of names not there sits on an EXACT floor
  (71 on 19 September 2026) that only goes down — above it is a new field nothing typed can
  read (`accounts_balance_savings`, #262, stood unread for eight months), below it is good news
  and still red until the floor follows. `--list` names them by schema. It is a name check, not
  a shape check: a name carried by another type counts as named, the snapshot and read-model
  gates own shapes, and the gate below owns kind and null
- `python3 scripts/check_published_field_shapes.py` — **types.ts types each field as the schema
  does** (#1702): every object schema in `backend/openapi.snapshot.json` with a type of the same
  name in `frontend/src/lib/types.ts` (or the one its `MAPPING` list names, for a type named
  differently) is laid beside it field by field — the KIND (number, string, boolean, array,
  object) and whether it may be NULL; a `?` is not a null. Every difference counts, in both
  directions, on an EXACT floor (95 since #1790, 29 September 2026) that only goes down, the name gate's
  shape. Every schema outside the check is printed by name on each run, and a `MAPPING` line whose
  schema or type is gone is red. `--list` names every difference. Not covered: fields only one
  side carries, array items and nested fields, enum values, and a null the server writes under a
  field both sides call non-null
- `uv run python scripts/check_api_docs.py` — API surface complete + documented + English +
  examples: every operation has summary+description, every schema has a description + a
  model-level example, every property has a description, and no non-English text in the
  OpenAPI docs. Per-file while editing: `--models app.schemas.<mod>` (validates the Pydantic
  models in one module). Refresh the snapshot first (it reads `openapi.snapshot.json`).
- `uv run python scripts/check_api_docs.py --source app` — backend source is English-only:
  no non-English text in comments, docstrings or runtime strings (e.g. `HTTPException`
  messages). Uses a curated Dutch-token denylist (`DUTCH_TOKENS` in the script). The same
  run over `../frontend/src` covers the frontend. Everywhere else — `tests`, `alembic`,
  `scripts`, `../scripts`, `../frontend/scripts`, `../frontend/harness`, `../frontend/e2e`,
  `../landing`, `../.claude/hooks` — it runs with `--comments-only` (#1560): comments and
  docstrings are English, the code is not read, because Dutch there is data (a fixture, a bank
  field, the designer's copy a harness compares, the landing's locale text). Test files under
  `--source` are read the same way. A designer quotation may stay Dutch in quotation marks,
  inside an English sentence that says whose it is and when; `allow-dutch` on a line exempts
  load-bearing Dutch data.
- `uv run alembic current` — DB must be at latest migration (the output's `(head)` marker
  replaces the old separate `alembic heads` comparison; one app-import instead of two). Its
  advice upgrades a copy in a temporary directory, never `backend/data` (#1596): on a branch that
  adds a migration the live database is meant to stay on main's schema, and it moves only
  through the service's own start (`scripts.init_db`) or a deploy. A run that fails, or names no
  revision, fails the stage (#1973): it passed as `DB at <empty> (head ✓)`.
- Migrations apply cleanly on a **fresh** DB (`alembic upgrade head` on a throwaway
  sqlite file) — catches a broken/out-of-order migration the live-DB drift check can't see
- **The schema the suite runs on is the schema a real machine gets**
  (`backend/tests/test_schema_matches_migrations.py`, ~5 s). `conftest.py` builds the test
  database with `Base.metadata.create_all` and never runs a migration, so a model column with no
  migration behind it was invisible to every test — all of them passing against a schema that
  exists nowhere, until deploy. Nothing else asks this: the expand-only check reads migrations
  that *were written*, and the three alembic stages above compare migrations to migrations. The
  test builds both sides into temp files and diffs tables, columns and nullability.
  Ten disagreements were found and ruled on (#666); **eight are gone** — six indexes moved into
  their models, where a model is the description of the schema, and two column types took the
  migration's. Two survive with a stated reason and are held in the test's two lists **with a
  count**: it fails if one is repaired, moves, or a new one appears — proven in both directions.
  **Alembic runs here on the target file alone:** `get_settings()` is `lru_cache`d and resolves to
  the real `data/balance.db` outside pytest, while inside pytest it resolves to `:memory:`, which
  would leave an empty file and make two empty schemas compare equal. `_build_from_migrations`
  (also the erasure and category-kind tests' build) points the cached settings' `DATABASE_URL` at
  the temp file for the run and puts it back after, and runs the upgrade in a thread of its own,
  as the app's start does: its `uv run alembic` child died of a segfault after its last migration
  once, under four xdist workers at load 20+ (#2135). The other migration tests still shell out
  with `DATABASE_URL` in the child environment, as `test_fts5_triggers.py` does.
- **A database a test builds of its own gets its schema replayed, not created** (#2309):
  `backend/tests/schema_template.py` runs `Base.metadata.create_all` once per process and per set
  of tables, keeps the statements it left in `sqlite_master`, and replays them into the test's
  empty database (`create_schema(engine)`, or `await conn.run_sync(create_schema)`) — the same
  tables, indexes and money-twin triggers in a few milliseconds instead of 0.4 s; the property
  tests paid that per example. `tests/test_schema_template.py` holds the replay to `create_all`'s
  own result, statement for statement, and to no row. The suite's shared database in
  `conftest.py` and the tests of `create_all` itself (`test_schema_matches_migrations.py`,
  `test_money_minor_triggers.py`) still call `create_all`, as does the child script
  `test_the_start_loads_what_it_uses.py` runs.
- **Argon2 and the writer's pause at their cheapest in tests** (#2309, `tests/conftest.py`): every
  test hashes with Argon2id at t=1, 8 KiB, p=1 — the same code paths as the app's parameters, a
  tenth of a millisecond instead of ~75 ms; the suite made 3,304 hashes and 796 verifications.
  A batched job's 0.15 s pause between batches (`app/core/write_turn.py`) is 0 where no second
  writer runs. A test that measures either carries `real_argon2` or `real_give_way` and gets the
  app's own value (`tests/test_the_suite_hashes_with_the_cheapest_argon2.py` holds the swap).
- **A database guarantee is proved on PostgreSQL too** (#2625, `backend/tests/postgres_database.py`):
  a test of a lock, a key or a race under the setup claim carries `postgres` and takes its database
  from `postgres_database.a_database(request, tables)` on the server `BALANCE_TEST_POSTGRES_URL`
  names. Without it (or without asyncpg) the test skips, so the suite runs anywhere. ci.yml's
  `backend-postgres` runs `-m postgres` only, on a PostgreSQL service pinned by digest, on GitHub's
  runner (the slots have no Docker) with `BALANCE_TEST_POSTGRES_REQUIRED=1`: there a skip, an
  expected failure that is not a strict `xfail(raises=...)`, a skipped module of them or a run in
  which none passed fails; an xfail or a pass counts only for a test that reached its database
  (`a_database` records it), so a dead server never turns green. `scripts/ci_postgres_scope.py`
  decides which pull requests need it (a change in reach of the claim, the database, the JSON
  readers of #2966, its tests or the job), and the required `backend` fails where a needed run did not pass;
  `tests/test_ci_postgres_scope.py` walks every `postgres` test's imports and fails on a file the
  scope leaves out, and in every run tests/conftest.py stops the collection when a test carries the
  marker (through a fixture, say) while its file names neither `postgres` nor the helper.
- **A fresh database at a revision is copied, not migrated again** (`backend/tests/alembic_template.py`,
  #2309). About 500 of the full suite's 2,900 seconds of test time were Alembic children taking an
  EMPTY database from base to the same revision, one temp file per test or per worker.
  `database_at(target, revision)` copies a template that the very same command built once in this
  run (`<command> upgrade <revision>` in `backend/`, the caller's environment and extra variables,
  `DATABASE_URL` on the template's own file; an in-process build such as `_build_from_migrations`
  is passed as `builder=`). The key names the command, revision, URL form and environment, so a
  test that upgrades with other variables gets a template of its own. Templates are shared by the
  workers of ONE run (xdist's test-run id), built under an fcntl lock to a temporary name and
  renamed into place, read-only, checked free of a write-ahead log, kept in the system temp
  directory under the uid and the run id, never reused by another run (a migration imports app
  code, so no hash says a template is still current), and removed by the controller's
  `pytest_sessionfinish`. **Only a precondition may come from a template.** A test whose point is
  the upgrade itself keeps running it: every upgrade from a database that holds rows, every
  downgrade, every refusal, the start that migrates (`test_a_start_at_the_head_loads_no_alembic.py`),
  and every test that proves what a NEW database gets from its own upgrade
  (`test_a_new_database_never_has_*`, `test_fts5_triggers_present_at_head`,
  `test_the_shipped_rules_are_what_a_fresh_database_holds`, `test_shipped_tree_matches_the_migrations.py`,
  `test_the_migrations_ship_a_tree_whose_kind_matches_it`, the schema-drift build of
  `test_schema_matches_migrations.py`, and `test_the_run_that_applies_a_contraction_records_it`).
  `test_alembic_template.py` holds the copy to a fresh upgrade (schema, version, rows), a second
  request to one build, and two processes asking at once to one build. On the 27 converted
  files under `-n 8` at the same load (12 October 2026): 494 s of test time before, 357 to 391 s
  after; the drop-scenario file 57 to 40 s, the erasure tests 17 to 3 s.

> **OpenAPI is the single source of truth — and responses are validated against it.** The schema
> at `/api/openapi.json` (browsable via the Scalar UI at `/api/scalar`) is generated from the
> FastAPI route declarations, never hand-written; the snapshot check guards drift and
> `check_api_docs.py` guards completeness, examples and English-only text. This holds at **runtime**
> too: every JSON-returning route declares a `response_model=<Pydantic>`, and FastAPI validates and
> serialises each response through that model — so a handler that returns a shape which doesn't
> match the documented schema fails rather than silently drifting from the contract. The handful of
> routes without a `response_model` return binary / file / redirect / streaming responses, which
> have no JSON body to validate by design.

**Frontend** (`cd frontend`):

- `npm run lint` — ONE ESLint pass (with `--max-warnings=0` and a warm-run cache) that owns
  all three lint policies via `eslint.config.mjs`: the Next.js core config, the
  native-element policy (no `<select>`, `<dialog>`, `type="date"` inputs) and the
  hardcoded-JSX-text policy (component text must come through i18n keys; scoped to
  `src/components/**` — the error-boundary pages legitimately hardcode text).
  `npm run lint:native-elements` / `npm run lint:i18n-literals` remain as aliases of it.
  **`eslint:recommended` is NOT part of that pass** — `next/core-web-vitals` and
  `next/typescript` do not extend it, so `no-unreachable`, `no-dupe-keys`, `no-dupe-else-if`,
  `no-unsafe-negation` and the rest of the base set have never run here. Surveyed 2026-07-26:
  3 findings across 256 files. Before acting on that number again, read the measurement trap in
  [design-system.md](design-system.md) ("Measurement discipline") — counting ESLint's JSON output
  by `ruleId` alone overstates it 5×.
- `npm run format:check` — Prettier formatting must already be applied (cached on warm runs)
- `npm run type-check` — `next typegen && tsc --noEmit`, so the generated route types are
  fresh; the build itself no longer duplicates this pass (`typescript.ignoreBuildErrors`
  with the check owned here — see next.config.js)
- `npm run test:coverage` — vitest unit tests against the coverage floor in `vitest.config.mts`.
  **On CI the suite runs as four `frontend-test-shard` jobs, merged by `frontend-tests`**
  (`vitest run --coverage --shard=n/4` into blobs, then the floor in `vitest.config.mts` held over
  the merge; 11.4 min in one job, about 4.6 min on four runners, and sixteen shards in one job on a
  self-hosted slot, whose blobs do not merge across workspaces); every static
  check and the build run in one `frontend-static` job beside it, and `frontend` (the required
  name) is a seconds-long join that needs both and fails itself when either did not pass (a
  skipped job counts as a green required check on GitHub, so it may never be skipped — except by
  the `scope` job, on a tree a pull request already passed, #1854). Until 28 October 2026 the
  suite itself was `frontend` and waited for the static job, so the two ran end to end (median
  537 s + 748 s). Measured 14 September
  2026: the one-job shape took 573–734 s for the suite alone under the forks pool, so from then to
  12 October 2026 the frontend ran as eleven jobs (four static checks, four test shards, the build,
  the blob merge) at 24 billed minutes per push; on vmThreads the four shards' test steps summed to
  about 520 s, and #2297 folded them back into two jobs for the Actions minutes. **The backend
  runs the sharded shape** (the night, a push to main of a tree no pull request passed, and any
  doubt; a pull request runs its selection without coverage, #2305): four pytest
  shards (eight from 5 to 11 October 2026, after two of four ran into the then 15-minute job
  limit with every test passed; back to four with a 30-minute limit for the Actions minutes,
  #2255, because every shard repeats ~37 s of setup and ~150 s of pytest start-up) split by
  MEASURED duration (`backend/scripts/shard_tests.py` reads
  `backend/tests/shard-weights.json`; a split by file count gave 100/144/124 s and then
  176/174/219 s, because one file carries 33 s of test time and most carry under one), handed
  to pytest as a list (`--files-from <list> tests`, `backend/tests/conftest.py`) rather than as
  some 320 file arguments, because pytest 9 walks `tests` again for every file argument: shard
  1/4 collected in 98 to 171 s that way and in 7 to 8 s from the list (17 October 2026), in every
  xdist worker, and that start-up is what ran the night of 16 October into the job limit; the
  xdist controller, which runs no test, imports the app only under coverage and only once its
  workers are started (`tests/conftest.py`, #2259), because its coverage alone counts the app's
  module-level lines and that traced import, before the workers, held them back (shard 1/4 on a
  dev box: the workers set up at 8.8 s with coverage and 1.2 s now); one
  worker per core of the runner (pyproject's `-n auto`),
  `--cov-fail-under=0` because a quarter of the suite sits well under the floor, each uploading
  its own coverage data file; the required `backend` job runs `coverage combine` +
  `coverage report`, where pyproject's `fail_under` holds over the whole (73% combined at the
  time). The data files name sources relative to `backend/` (pyproject's `relative_files`): each
  shard runs in its own self-hosted slot under its own checkout path, and with absolute names the
  combine kept a copy of every file per slot (main red on 14 October 2026). The frontend
  shards did the same from #1368 to #2297 (thresholds zeroed on the shard, held
  by `--merge-reports --coverage`): on the shard they had kept the floor at 25 % against a merged
  65 %. After the merge (the frontend's whole run) each of the two jobs hands its own figure to
  `check_coverage_floor.py`
  (the backend's `coverage report --format=total`, the frontend's vitest `json-summary` report),
  uploads it as the `coverage-backend` / `coverage-frontend` artifact, and fails a floor more than
  2 points under it (#1593): raise a floor from that artifact, in the same change as its pin. The
  check used to compare with numbers written into the script, and stayed green while CI measured
  6 to 9 points over every floor. What each meter counts is pinned in the same script (#1995): an
  `omit` or a widened `coverage.exclude` is red until its pin moves with it. The static backend checks run beside the shards. Refresh the weights when a shard
  drifts, from CI and not from a dev box (#2259): every backend shard uploads its JUnit XML
  (`backend-durations-cover-N` / `backend-durations-pick-N`), and the two lines in the script's
  docstring download one run's shards of one kind and rewrite the weights from them. **The E2E run is two Playwright shards**
  (`--shard=N/2`, each with its own backend, frontend build and global setup) whose Chromium and
  poppler downloads run in the background while the frontend builds; the required
  `Playwright E2E` name is an aggregating job that fails when a shard did. The split covers the
  `chromium` and `phone` projects; the re-confirming specs and the bank link (`reconfirm`, which
  depends on both) run in shard 1 after its half with `--no-deps` and upload a result file of their own, because
  Playwright keeps a dependency chain in one shard: from #1767 to #2092 shard 1 ran every test and
  shard 2 none. A shard that lists no test is red before it runs. Measured before: 208 s,
  of which 71 s were tests and 130 s set-up. Every run that was not cancelled uploads what its
  failed and retried attempts left (`test-results/`: the page as it stood at each failed attempt in
  `error-context.md`, and a trace of the first retry only, because the config records
  `on-first-retry`) beside the two servers' logs, as `e2e-attempts-N` (#2138):
  until then the step looked for an HTML report the dot reporter never writes, and a flake that
  passed on its retry kept nothing. **Every merge counts its shards by name before it
  merges** (`SHARDS: N` on the counting step; the E2E shards upload Playwright's own
  `.last-run.json` for the same count), and `scripts/check_ci_shards.py` — in the QUICK tier,
  because the hole is a `ci.yml` edit and an edit is what a push carries — holds the matrix, the
  `/N` in the shard command and that `SHARDS` to one number. Measured 14 September 2026: the five
  literals were unbound and the merges took what was there, so a matrix pruned to three ran
  three quarters of a suite with every required check green; its `--self-test` prunes a copy
  every way the check refuses and runs each merge step's real text with a shard missing.
- `npm run i18n:check` — all 22 language files complete: no missing/extra keys, no foreign-script
  glyphs, and **the same `{placeholder}` set per key as `en.json`** (#1029) — a translation that
  dropped `{amount}` was complete and printed a sentence with no amount in it; the one allowed
  difference is a singular (a key with a `_plural` sibling) saying "one account" without
  `{count}`. And no translation names the euro where the English does not
  (`frontend/scripts/check-i18n-base-currency.mjs`, #1928). It does not measure whether a
  translation still says what today's English says — `scripts/check_locale_source_drift.py` and
  `check_en_source_moved.py` do
- `python3 scripts/check_i18n_terms.py` — one concept, one word: no retired NL/DE word from the
  designer's list (`frontend/src/lib/i18n/terms.json`) in the app messages or the landing copy
- `npm run knip` — no unused exports or dead code (cached on warm runs)
- `npm run knip:production` — the same question with the tests left out (#1560): an export or a
  file in `frontend/src` that only a test keeps alive fails it. A deliberate test seam says so at
  its export: `@internal` in its JSDoc, with the reason on the same line. Knip skips that tag in
  this run only, so the run above still reports a seam no test uses any more. What cannot carry
  the tag (test infrastructure, a guarded path, one file kept on purpose) is listed with its reason
  in `frontend/knip.production.jsonc`; `backend/tests/test_knip_production.py` holds those rules
- `npm run knip:landing` — the same dead-code question over `landing/`, which has no knip of its
  own: the frontend's reads it with `landing/knip.jsonc` (#1560). It loads the landing's vite
  config, so it needs the landing's packages installed: without them the preflight names it NOT
  RUN, and CI runs it in the landing job, which installs both. `backend/tests/test_knip_landing.py`
  holds its entries and the reason beside every dependency it overlooks
- `npm run build` — production build (catches bad imports, RSC issues, etc.). The preflight
  builds into an isolated `.next-preflight/` dist dir with pinned build ids, so the gate
  never clobbers the `.next` a live service is serving and the webpack cache stays warm;
  deploys (`install.sh` / `apply_update.sh`) build the default `.next` with fresh ids.

**Repository-wide** (in this order):

- `diff -q install.sh landing/public/install.sh` — the served installer
  (`meetbalance.app/install.sh`) must stay in lockstep with the canonical `install.sh`, or a
  fresh-box install silently ships a stale installer. Fix: `ln -sf ../../install.sh
  landing/public/install.sh`
- `python3 scripts/check_install_oneliner.py` — the install one-liner is ONE command: the form
  the landing shows (the install constant in `landing/src/App.tsx`) is the source, and every doc
  line that pipes the public installer into a shell must write it verbatim (the site said `wget`
  while five docs still said `curl`, 2026-09-04)
- `python3 scripts/scan_secret_patterns.py` — no leaked keys, tokens, or risky log statements
- `python3 scripts/check_no_hardcoded_hosts.py` — no infrastructure nobody owns: an invented
  `*.meetbalance.app` subdomain, or a hardcoded private address in any tracked file (lockfiles
  and binary files are exempt; SVGs and files that are not UTF-8 are read). Private since #1995
  means RFC 1918, shared address space (a Tailscale node), link-local, IPv6 unique-local and a
  tailnet name; the addresses every cloud or network shares (the metadata address, a range
  written as itself) are listed in the script as naming no box. Annotate a genuinely-intended
  reference with `balance:allow-host`
- `python3 scripts/check_public_tree.py` — the tree stays safe to publish: no path into the
  gitignored `private/` tree (with or without a directory in front, #1995) or into the audit reports and records under `docs/` (a `SPEC/`
  citation of the designer's package is deliberate and stays), no audit finding number
  (`audit #N`, `audit-N`) where a public issue belongs — one merged migration keeps its number as
  history (#1375) — no internal box or mirror name, no Claude-memory pointer in a `.md`,
  no unresolved decision marker under `docs/`, no placeholder/wrong-slug GitHub URL under
  `.github/`, no IBAN whose check digits hold unless it is a published example from the list in
  the script (#1318: a test that needs another account takes another bank's or country's example,
  or a number with check digits 00 whose bank code or account number is invented too, since the
  check digits follow from those and zeroing them does not hide a copied account, which the check
  cannot see; every finding masks the account part), and
  the AGPL-3.0 `LICENSE` is present. Annotate with `balance:allow-public`; internal
  names have no escape hatch. The internal-name wordlist is NOT in the tree (#1571): it lives in
  the gitignored private tree, and CI writes it from a repository secret to a file outside the
  checkout; every run says how many names it read, or that R2 was not checked. The commit-message
  hook reads the same list the same way. CI additionally runs it with `--commit-range` over a PR's
  commits — message, author and committer — and ci-health runs that mode over the last day of
  `main`, for the co-author line a squash merge adds after the PR's checks. The release workflow
  runs it with `--release-files` over the release text and every file the release attaches, the
  bundle's files inside its tarball too, before the publishing job may start (#1990)
- `python3 scripts/check_dependency_licenses.py` — every INSTALLED dependency (backend
  `.venv` dist-info, `frontend`/`landing` `node_modules`) must carry a licence that may be
  redistributed inside an AGPL-3.0 work. An allowlist of SPDX identifiers plus a `MANUAL`
  exception list for packages that state their licence as prose; a licence that cannot be
  determined FAILS rather than passing quietly, and so does a part with nothing installed to
  count (#1365: CI ran it without a venv or `node_modules` and printed "0 … OK" on every run; it
  now has its own CI job that installs all three first). It also checks that
  `THIRD-PARTY-NOTICES.md` still names the components whose notices we are obliged to pass
  on (Apache-2.0 §4(d)). `check_public_tree.py` R6 covers OUR licence; this covers everyone
  else's — the gap through which `react-leaflet` (Hippocratic-2.1) and `gsap` (proprietary)
  reached main. On a box where the landing's packages are not installed (a fresh clone) `release_preflight.sh`
  runs it with `--skip-landing` and lists the landing's licences as NOT RUN, as it does the
  landing's knip and render checks, but only while the landing's `package.json` and lockfile are
  `origin/main`'s; a change to them runs the whole form, which fails until the landing is
  installed. The gate installs nothing itself: `(cd landing && npm ci)` makes the stage whole, and
  the full gate's landing build needs it too, failing with that command until it is there (#2661)
- `python3 scripts/check_systemd_hardening.py` — the shipped systemd units stay hardened
  (non-root `balance` user, loopback backend, sandbox directives)
- `python3 scripts/check_migration_expand_only.py` — migrations are expand-only, so a code-only
  rollback stays safe. A deliberate contraction needs a `# balance:allow-contract` marker, which
  counts only in a revision whose `upgrade_floor` is one of its ancestors (#1933)
- `python3 scripts/check_mypy_overrides.py` — the mypy per-module `disable_error_code` quarantine
  list may only shrink, never widen: every module:code pair is pinned, and a global
  `disable_error_code`, `ignore_errors` or `exclude` is refused, as is an inline `# mypy:` comment (#1594)
- `python3 scripts/check_comment_share.py` — the share of comment lines in `backend/app` and
  `frontend/src` (test files left out) may only fall, the coverage ratchet the other way round
  (#1560): above its ceiling in `scripts/comment_share_ceiling.json` is red, and so is more than
  0.5 points under it. When it falls, lower the ceiling to the value the run prints and append that
  to the file's history. What stays is a comment that says why the code is so: not one that says
  what the code says, a fix's history (the commit's) or a dated measurement (the issue's)
- `python3 scripts/check_money_float.py` and `python3 scripts/check_base_currency_read.py` — the
  two counts of the exact-money build (#1845, ADR-0045), in report mode: the float left on the
  money paths, and the places that assume the euro instead of reading the base currency, per file
  in `scripts/money_float_baseline.json` and `scripts/base_currency_baseline.json`. A rise is red;
  a fall passes and prints the `--lower` that writes it down, and the files only come down: a
  baseline line higher than where the branch left `origin/main` is red unless a commit on the
  branch says why, `Baseline-raised: <file> <kind>: <reason>` (`*` for every file of a kind,
  #1995). The float count includes every `to_float_for_unconverted` anywhere in `backend/app`, and
  a place where the euro stays on purpose is a function, a class or a constant, never a whole file
- `npx --yes markdownlint-cli2@0.24.0` — Markdown lint, pinned to the version the CI docs
  workflow bundles. Lychee link-checking is no longer CI-only: the heavy set runs it `--offline`
  (relative links, deterministic, works with the network down). The full external sweep stays a
  weekly CI concern — external link rot must not fail a local push
- `bash scripts/audit_dependencies.sh` — known-vulnerability audit (self-hosted, no
  GitHub/Dependabot): backend `pip-audit` must be clean; frontend and landing production deps must
  have no HIGH or CRITICAL (`npm audit --omit=dev`; CRITICAL only until #1379, while known high
  advisories sat in the Next.js tree). An npm audit that produced no counts — no JSON, npm's own
  `{"error": …}` answer to a registry failure, or a `vulnerabilities` block without numbers — fails;
  a backend scan that could not run warns locally and fails in CI.
- Dependabot proposes a release only once it is **seven days old** (`cooldown` in
  `.github/dependabot.yml`, every ecosystem, #1039): a person puts each one in the merge queue (no
  workflow merges a Dependabot change since 15 October 2026), and a week is the window in which
  an ecosystem pulls a poisoned release. A security fix that cannot wait is bumped by hand.
- **A Dependabot PR that will not merge within a day is closed or ignored the same day** (#2296).
  A PR left open is rebased on every `uv.lock` or lockfile change, and each rebase is a full CI
  run: the held pair #1940/#1941 rebased about twenty times and used 2,833 of the 4,721 Actions
  minutes Dependabot took in the week of 5–12 October 2026. A held upgrade gets an `ignore` in
  `.github/dependabot.yml` with its reason beside it (scoped as narrowly as the hold: a major, or
  one version), an issue saying why, and an entry in `docs/rules/deferred-issues.md`; the entry
  and the `ignore` go together when the upgrade is done on purpose.
- `python3 scripts/check_ci_health.py` — no workflow is silently red or stopped running on the
  default branch. Read-only `gh`; warns instead of blocking when `gh` is missing/unauthenticated/
  offline or inside Actions. One-off escape hatch when you are pushing the fix: `CI_HEALTH_SKIP=1`,
  with the reason in `CI_HEALTH_SKIP_REASON`. **Every use is written down** — one line (when, who,
  branch, commit, reason) appended to `.git/ci-health-skips.log`, listed by
  `python3 scripts/check_ci_health.py --skips` — because an escape hatch that leaves no trace is,
  a month later, indistinguishable from a gate that never fired (2026-09-04: one use, found only
  in a chat transcript). `CI_HEALTH_SKIP_LOG` moves the ledger (tests, a worktree).
  It reads its OWN last run like any other workflow's, with one exemption it prints: a red run of
  `ci-health.yml` that failed on its report alone is not counted, because this run judges every
  finding of that report again. Without that, one red day reproduced itself for fifteen (#681) and
  the daily alert taught its reader that red there means nothing; and while the report named a
  sibling too, it kept the sweep red a day past the last red it named (7 November 2026). Everything
  else about it still fails — a crash, a step beside the report that failed, and staleness —
  `scripts/test_ci_health_self_reference.py` pins the exemption.
  It also holds the two repository settings no workflow run can show (#1379): Dependabot alerts and
  secret-scanning push protection, on since 24 September 2026. Reading them takes admin rights, so
  a token without them — the daily cron's among them — reports them NOT RUN rather than a pass, and
  the pre-push run on the maintainer's token is the one that measures them.

**Semgrep with the project's own rules runs in CI, not in this gate (#1755).** `.semgrep/balance.yml`
holds conventions these docs state, and each finding names where its rule is stated:

- `balance-date-today-outside-timezone` — in `backend/app`, the day is `today_local()`, never the
  host's (`date.today()`, `datetime.now().date()`); `core/timezone.py` itself is left out;
- `balance-sql-text-interpolates-a-value` — no value is written into the SQL of a `text()`
  statement (`security.md`);
- `balance-fetch-outside-api-client` — in `frontend/src`, a request goes through the verbs in
  `lib/api.ts` (`frontend.md`); left out are `lib/api.ts` itself and the PDF renderer's server-side
  read of its render payload.

The `Semgrep (project rules)` job in `ci.yml` installs Semgrep from
`.github/requirements/semgrep.txt`, pinned by hash with every package it pulls in, and fails on any
finding; nothing is uploaded. Semgrep is not a dependency of the app. The same run on the box takes
about six seconds: `uvx semgrep==1.179.0 scan --config .semgrep/ --metrics off --error`. Each rule is
held to the cases its test files mark (`.semgrep/balance.py` and `.semgrep/balance.ts`, a line under a
rule-id annotation must be found, one under an ok annotation must not), in the same job and on the
box with `cd .semgrep && uvx semgrep==1.179.0 --test --metrics off .` (#1995): the SQL rule had missed
SQL built into a name first and handed to `text()` after, with every scan green. Semgrep is a
required check only once the ruleset names it, which is the maintainer's to set. An
exception is a path under the rule's `paths.exclude` with its reason on the line, never an edit to
code the rule is not about. There is no exact-`==` rule on money: the tree's exact comparisons are
the ones ADR-0003 allows in code not yet converted to ADR-0045 (a change check, a sign or zero
test, a SQL match on same-origin values),
and a pattern cannot tell them from a comparison that needs the tolerance. There is no `shell=True`
rule either: ruff's `S602`/`S604` already refuse it in `backend/` (tests aside) and `scripts/`.

No `--no-verify`, no disabled lints, no `# type: ignore` without reason — and none outside
`backend/app`: mypy checks that directory only, so anywhere else it suppresses nothing (#1594). The
suppressions that still carry no reason are pinned one by one (`scripts/check_suppression_reasons.py`).
If only touching backend: the backend subset is sufficient. If only touching frontend: the frontend subset is sufficient. When in doubt, run the full script.

---

## 5. Common commands

| Goal                                    | Command                                                                       |
|-----------------------------------------|-------------------------------------------------------------------------------|
| Backend dev server                      | `cd backend && uv run uvicorn app.main:app --reload --host 127.0.0.1`         |
| Single pytest file                      | `cd backend && uv run pytest tests/test_engine.py -q`                         |
| Backend suite on another day (not a gate) | `cd backend && uv run pytest -q --travel-to 2026-01-01` (§9)               |
| Alembic upgrade                         | `cd backend && uv run alembic upgrade head`                                   |
| Alembic new migration                   | `cd backend && uv run alembic revision -m "short description"`                |
| Frontend dev server                     | `cd frontend && npm run dev`                                                  |
| Single vitest                           | `cd frontend && npm run test -- path/to/file.test.tsx`                        |
| Recovery drill (DB restore test run)    | `cd backend && uv run python -m scripts.restore_drill`                        |
| IBAN normalisation on existing data     | `cd backend && uv run python -m scripts.normalize_ibans`                      |
| Manual balance recovery (dry-run)       | `cd backend && python3 -m scripts.reset_manual_balances --input <json>`       |
| Secret pattern scan (tracked files)     | `cd /opt/balance && python3 scripts/scan_secret_patterns.py`                  |
| Dependency vulnerability audit          | `cd /opt/balance && bash scripts/audit_dependencies.sh`                       |
| Post-deploy smoke test (loopback)       | `cd /opt/balance && bash scripts/smoke_check.sh`                              |
| Post-deploy smoke test (public origin)  | `cd /opt/balance && bash scripts/smoke_public.sh` (or `make smoke-public`)    |
| Verify latest backup is restorable      | `cd /opt/balance && bash scripts/verify_latest_backup.sh`                     |
| Tag a deployed `main` (anchor for a contraction migration, #1320) | `cd /opt/balance && python3 scripts/tag_deployed_main.py [--push]` — lightweight `deploy-<UTC timestamp>-<shortsha>`, idempotent per commit; `apply_update.sh` calls it after every healthy update, without `--push` |
| API docs gate (snapshot)                | `cd backend && uv run python scripts/check_api_docs.py`                       |
| API docs gate (single module)           | `cd backend && uv run python scripts/check_api_docs.py --models app.schemas.account` |
| Backend English-only source scan        | `cd backend && uv run python scripts/check_api_docs.py --source app`          |
| English-only comments, rest of the tree | `cd backend && python3 scripts/check_api_docs.py --comments-only --source tests alembic scripts ../scripts ../frontend/scripts ../frontend/harness ../frontend/e2e ../landing ../.claude/hooks` |
| Release preflight (all policy checks)   | `cd /opt/balance && bash scripts/release_preflight.sh`                        |
| Preflight fast path (local loop ONLY)   | `cd /opt/balance && bash scripts/release_preflight.sh --fast`                 |
| Host system dependencies (OCR runtime)  | `cd /opt/balance && make setup-system-deps`                                   |
| Restart production services             | `sudo systemctl restart balance.service balance-frontend.service`             |
| **Browser auth for agent inspection**   | `cd backend && uv run python -m scripts.issue_dev_session` → prints `Cookie value: <token>` and `CSRF token: <csrf>`. Inject with Playwright: `page.evaluate(() => document.cookie = 'balance_session=TOKEN; path=/; SameSite=Strict')` then navigate to `http://localhost:3000`. Cookie name: `balance_session`. |

---

## 9. Tests

- Backend pytest + frontend vitest, all green (see `pytest -q` / `npm run test`).
  Mock EB fixture in `tests/fixtures/mock_enable_banking.json`.
- **Every backend test session writes outside the install, and a net says so when one does not**
  (14 September 2026). `conftest.py` creates one sandbox per process before `app` is imported and
  points the four paths settings resolve at it — `BALANCE_ENV_FILE` (an empty `.env`, whose
  backup ring follows it), `REPORT_ARCHIVE_DIR`, `REPORT_SHARE_MOCK_DIR`, and the cert/session
  files it already set — so isolation no longer depends on a fixture remembering. Since #1155 the
  backend also has `BALANCE_DATA_DIR` (`config.data_dir()`), the one variable behind every
  path that used to spell `backend/data` itself, which is the shape a sandbox or a second
  backend on the same checkout wants: one variable, not a list of constants to patch. Measured
  before: a root-owned fixture copy in the real `data/env-backups/` (`test_system_endpoints.py`
  moved the env-file constant, not the ring) and twenty root-owned PDFs in the real `data/report_archives/`,
  written by the Stop hook running the suite as the session's user. What the sandbox cannot
  reach — a module constant (the attachments and certificate directories, the backup job's
  `data/backups`) or
  a test that sets a real path on purpose — the session fixture `_no_test_writes_the_install`
  catches at the end of every worker, by two rules since 15 September 2026 (#1098's applyscript
  left a `.imported-<stamp>` file under `tests/fixtures/`, outside the two paths it used to watch):
  **A** — the tree as git sees it is the same after the session as before (`git status --porcelain
  --untracked-files=all`, snapshot at import and at the end; every line that appears or vanishes is
  named); **B** — under `backend/`, every file this user created or modified since the session began
  is named, the tool caches (`__pycache__`, `.pytest_cache`, `.hypothesis`, `.mypy_cache`,
  `.ruff_cache`, `.coverage*`, `.venv`) and the service's own (`data/logs/`, the databases) left
  out, and under `data/` directories too. `test_no_test_writes_the_tree.py` holds both, red-first
  on that remnant. One thing it asks of the developer: do not edit `backend/` while a suite runs —
  an edit in that window is named as a write.
  Beside it in both preflight tiers, `scripts/check_data_dir_owner.py` holds the same rule on the
  box itself, for every writer: every entry under `backend/data/` has the owner of `backend/.env`,
  which is how a review backend started as root from this tree was found to have taken the
  service's own log file. Since #1953 it holds the files git tracks (with the directories that
  hold them) and what git writes in `.git/` to the same owner, because the update runs as the
  service user. In `.git/` that is what was measured to stop the service user's `git pull` or
  `git reset --hard` when another user owns it: the directories under `objects/`, `refs/` and
  `logs/`, the reflogs git appends to, and the file a fetch writes. What git replaces by renaming over it
  (`index`, `HEAD`, `config`, the refs) and what is not git's (the gate's `preflight.lock` and
  stamps, a harness's marker files) are left out: they stop nothing, and a gate run as root writes
  them on every run. It does not make root trust a tree another user owns; where git refuses to
  list it, the tracked files are named as not measured. The one thing neither sees is a test that
  writes the real tree AS the service user; on the development box tests run as root, so that is
  not the shape of the risk.
- Frontend vitest runs via `npm run test:coverage` against the ratchet coverage floor in
  `frontend/vitest.config.mts` (`thresholds`) — raise as coverage climbs, never lower (ADR-0008).
- **vitest is capped at three tenths of the cores (six on the 20-core box), recycles a worker at
  512 MiB of heap (`vmMemoryLimit`, #2665: unset it was the box's memory divided by the workers,
  and a coverage run peaked at 14.2-14.65 GB; with the limit 3.35 GB, in less time), and writes its transform
  cache to `frontend/.vitest-tmp`** (`vitest.config.mts`), both measured on 14 September 2026, the
  day the dev box thrashed, and the cap again on 28 September (6 workers 42 s / 11 GB, 20 workers
  46 s / 15 GB). Alone under coverage the suite scales further (77 s at 12 workers against 157 s
  at 4), but in the full gate it shares the box with pytest on half the cores, and twelve beside a
  twenty-worker pytest timed six keystroke tests out, so the gate keeps this default; ESLint runs
  with `--concurrency=auto` in both lint passes (17 s cold against 127 s in the gate before);
  `ESLINT_CONCURRENCY` overrides it, and CI sets `off` on a self-hosted runner slot, where auto
  started five workers (up to 5984 MiB) in a 3493 MiB cgroup (15 October 2026). The
  cause was memory, not CPU: `/tmp` is a tmpfs on this box, and every vitest run that is killed
  before `close()` — a Stop-hook timeout, a `timeout` wrapper, a gate the owner had to kill —
  leaves its ~50 MB transform cache behind. Seven hundred of them had pinned 19 GB of a 32 GB
  machine; the remaining 13 GB were not enough for a 20-worker vitest (13.4 GB) beside tsc and
  eslint, and everything went to swap and D-state. Whole suite on a quiet box: 4 workers 29 s /
  7.1 GB, 6 workers 23 s / 7.7 GB, 20 workers 27 s / 13.4 GB — the extra workers buy nothing. The
  quick gate went from 4 minutes (and 22 in the freeze) to 43 s once the RAM came back. The
  cache dir is swept of entries older than a day at every start; the Stop hook kills the whole
  process group on a timeout, because `subprocess.run(timeout=…)` killed only `npm` and left the
  suite running as an orphan beside the next one — and it runs `vitest run --changed`, the test
  files that import something changed since HEAD, which is the set the hook fires on; the push
  gate still runs everything. The parked-lint pass (`check-eslint-deferrals.mjs`) carries its own
  ESLint cache: 23–43 s cold, 2 s warm. **Never kill a vitest with `timeout`/`pkill`
  in a way that skips `close()`, and never let `/tmp` be the cache** — if the leak comes back,
  `ls -d /tmp/*/client | wc -l` is the count and `df /tmp` the bill.
- **No vitest test reaches a network (#1907).** jsdom's page lives at `http://localhost:3000`, so
  a fetch nobody mocked asked the box's own origin, which on a box where Balance runs is the live
  app: during the full gate of 1 October 2026 DEV's service log filled with 401s on `/region`,
  `financial-health` and `activity/recent`, and in CI, where nothing listens, the same fetch
  failed at once. The setup (`src/test/setup.ts`) installs a brake (`src/test/network-brake.ts`):
  a fetch without a mock is refused at once and the test that made it fails after it, by name and
  URL; a `data:` or `blob:` URL goes through. A test mocks what it fetches (`vi.stubGlobal`,
  `vi.spyOn(globalThis, "fetch")`, the hook or the `api` call), or names the paths its screen
  reads with `answerFetches` in a `beforeEach`, each with a JSON answer or the brake's no-answer
  marker. Every file that leaned on the network when the brake went in (sixty-one) answers with
  that marker, which fails the fetch as CI's empty port did, so each behaves as it did there.
  `network-brake.test.ts` proves the brake.
- **A heavy screen's tests are split, not waited for longer (#1842).** `transaction-table.test.tsx`
  held 31 tests: 9.7 s alone, 80 to 90 s in a full run, a different wait timing out each time.
  Measured beside 16 busy processes on the two cores the run was held to, the one file took 83 to
  103 s and its first test ran out of its 20 s. It is five files now (the rows, the search box,
  the query, the filters, the URL) over one harness in `src/test/transaction-table-harness.tsx`,
  imported first so its `vi.mock` calls stand before the table loads: the hooks and API mocked,
  the sample ledger, every wait at five seconds (`configure({ asyncUtilTimeout })`), the table's
  first render paid in `beforeAll` rather than inside the first test, and a text whose keystrokes
  are not the point pasted rather than typed. Under the same load each file took 4 to 24 s over
  ten runs without a time-out (up to 38 s while the box itself carried a load of 30).
  **And a screen whose size is not the point is made small (#2137).** The setup form's two
  selects carry every country and every IANA time zone, some 650 options each `fireEvent` renders
  again; under that load its two password-test files took 90 to 166 s and eight tests timed out.
  They give it two of each now (`@/lib/countries` mocked, `Intl.supportedValuesOf` spied) and
  check the four options after the render: 4 to 10 s under the same load, none timing out. The spy
  is made in a `beforeEach`, because `src/test/setup.ts` restores every spy after each test, so
  one made at module scope holds for the first test only.
  **And a wait the full gate's load stretched is read at the box's speed (#2703).** Three refusal
  suites (`duplicate-suspects-dialog`, `transaction-detail-drawer`, `merchants-section`) went past
  their one-second `findBy…` at a load of 15 to 18 and passed alone. `waitAtBoxPaceInEachTest()`
  (`src/test/box-pace.ts`) times a fixed piece of work in each of their tests and lengthens the
  wait by as much as that work took longer than on the quiet dev box, never shortening it. The
  backend's seed bound in `test_a_second_writer_gets_a_turn.py` reads the seed's time beside its
  fixed row cost the same way, and the commit guard's fifty-commands test, where the hook's own
  clock budget can end first under load, proves the bound in-process in CPU time instead.
- Key test helpers in `tests/test_engine.py`: `_account(id_, iban)` and
  `_txn(id_, account_id, amount, booking_date, counterparty_iban=, ..., is_manual_override=, is_internal_transfer=)`.
- Naming: `test_<area>_<scenario>.py`. No test classes; flat functions.
- **A helper's test is not the caller's test.** Where several endpoints share a scope helper,
  testing the helper proves the definition and nothing about the endpoints that consume it —
  measured on #410, where `_eb_account_ids` and `_external_cashflow_filter` were card-tested while
  no card had ever been in the database during any of the seven endpoints built on them. Drive the
  endpoint. `test_card_through_the_endpoints.py` is the shape: one fixture, each route over HTTP,
  and a CONTROL that flips one fact so every figure that can move on the fixture moves, while the
  ones that cannot are read before and after (#1381) — otherwise the test asserts today's numbers
  back at itself.
- **The suite on another calendar day (nightly a year ahead, never a push gate):**
  `cd backend && uv run pytest -q --travel-to 2026-01-01` runs the whole session with the
  clock moved to noon Europe/Amsterdam on that day, ticking from there (`--travel-to` in
  `backend/tests/conftest.py`, on `time-machine`, already a dependency; off by default). A fixture
  that names a calendar day is only ever measured on the day the suite happens to run: six tests
  were green for months and red on 1 January and 1 March, one of them for a summer-time offset it
  had hard-coded (#770). Worth a run on 1 January, 1 March (day one after a short February) and a
  mid-month control after touching anything that reads `today_local()`; measured on the day the
  option landed, the whole suite was green travelled to 2026-01-01. It is a documented command and
  not a preflight stage because three full runs take minutes and a gate that depends on the
  calendar is exactly the kind that comes and goes. A nightly job
  (`.github/workflows/mutmut.yml`, job `a-year-ahead`) runs it every night travelled to the same
  day next year, so each calendar day is tried a year before it arrives (#1745). What the move does
  NOT reach: SQLite's own current-timestamp default, so a `server_default=func.now()` stamp stays
  real. A test that reads such a stamp sets it itself (the copilot ledger's accounts), and a stamp
  the app measures against `now_utc()` is written by `now_utc()` too (`decided_at`: the decision
  prune compares it with a cutoff, and under the travel it pruned every decision a re-sort had just
  written — four of the five tests red on 1 January 2027, none of them for the date). And the clock
  ticks on purpose: under a *frozen* one a test that measures elapsed time or orders rows by a
  stamp fails for a reason of the instrument, not the app — #770 lists three such findings.
  **`wall_clock`: a test whose subject is a clock the move does not reach (#1929).** The stamp
  SQLite writes (`updated_at` against the rematch's window, a close posting's `posted_at`), a
  file's mtime, a child pytest on the real clock, a date a person keeps current on the real
  calendar (`security.txt`'s `Expires`, which RFC 9116 keeps within a year): such a test carries
  `@pytest.mark.wall_clock("<the clock it reads>")` (registered in `backend/pyproject.toml`) and is
  skipped under `--travel-to` with that reason; the nightly job passes `-rs`, so its log lists
  every one. A mark without a reason stops the session (`tests/test_travel_to_option.py` holds the
  three rules). Use it only where the clock IS what the test measures. A test that merely leaves a
  stamp to the default, an account's `created_at` read as the day it was added, sets it with
  `now_utc()` instead and stays measured a year ahead. Of the fifteen tests that kept the night red
  from 30 September 2026, eight were the first kind and seven the second (the savings pace, the
  savings-goal card, the health score's history, the net worth of an account linked later), and
  none was a date the code or a fixture will reach. A red the night reports that neither explains
  is such a date. What the night does NOT catch: a test that reads how long the months behind
  today are. The same day next year has the same months behind it (but for a 29 February), so such
  a test is red on the night and on the gate on the same days. `test_recurring_expenses_parity.py`
  pinned a monthly bill's next day as 0 days off: true after a 30-day month, red from 31 October
  2026 (#1929). A fixture that steps by days and a rule that steps by calendar months work out the
  expected day on the calendar, and a run travelled to the first days after a 31-day month and
  after February (`--travel-to 2026-10-31`, `2027-03-01`) is the check.
- **A consent a test hands to `sync_all_accounts` never ends on a day a run of the suite can
  reach (#1632).** The sync skips a session whose `valid_until` lies before today (#1043), so a
  fixture that said 2026-12-14 would have turned `backend/tests/test_sync_post_phases.py` red from
  15 December 2026 and left the tests beside it passing on the skip. Date it from `today_local()`,
  or past any run, as `backend/tests/sync_harness.py` does (2099-11-15, #1600).
  `test_sync_post_phases.py` also runs its sync a year ahead, and asks of every run that it
  reached the account. The sync also skips a session whose `GET /sessions/{id}` answers a status
  other than `AUTHORIZED` (#1972); a double that answers without a status is not skipped.
- **Every Enable Banking failure through the whole sync, one table (#1698).**
  `backend/tests/test_every_bank_failure_through_the_sync.py` runs the sync through the button's
  task with the REAL `EnableBankingClient` behind an `httpx.MockTransport` (every `httpx.AsyncClient`
  the test opens gets it; the client's waits are recorded, not waited): 401, 403, 404, 410, an
  expired session, 429 to the end and 429 then 200, 500/502/503, both time-outs, an empty or HTML
  200, amounts as numbers or null, no `transactions` list, a failure on page 2 of 3, and a row that
  comes back booked or changed, on the session, details, balances and transactions call where each
  applies. A new failure shape is a row in `CASES`. A case red on the code as it stands is
  `xfail(strict=True)` with the title of the issue it proposes, so the fix shows up as a strict
  xfail to remove. The ledger it compares (`ledger`, `assert_same_ledger` in `tests/sync_harness.py`)
  is what a reader sees: accounts with their balances and the rows not hidden, money within
  `MONEY_EPSILON`.
- **A run stopped between two commits, and the run after it (#1697).**
  `backend/tests/test_a_run_stopped_between_two_commits.py`: `commits_counted(stop_after=N)` counts
  every `AsyncSession.commit` in the process and raises `ProcessGone` straight after the N-th, a
  `BaseException`, so no handler rolls back or records a failure. Each case counts its boundaries
  with a run that is not stopped first, so a commit added later is covered without a list, and
  prints the count (`-rP` shows it under xdist): the sync and the statement import, stopped after
  every commit, then run again. One case kills a sync in its own process with SIGKILL on a WAL file
  and keeps a reader connected meanwhile, as the app's requests are: without one, the last
  connection to close checkpoints the log away and the kill leaves no log behind.
- **Build ceiling (CI):** `.github/workflows/build-ceiling.yml` runs a **cold** `next build` under a
  real **3 GB** cgroup on 2 CPUs with swap forbidden — the box Balance must be installable on — and
  requires **three** consecutive passes. Three, because the finding that justifies the check is the
  spread rather than the peak: cold builds vary by hundreds of megabytes run to run, so a
  single-run gate reports a coin toss as a verdict, and an install that fails intermittently is
  worse to receive than one that fails every time. The check asserts a pass, never a peak number:
  under a ceiling the kernel reclaims page cache instead of killing, so an unconstrained peak
  overstates what is required. In the merge queue it runs on a change to the build's
  configuration only (`ceiling`, above), and whole every night: a source change that pushes a cold
  build past the ceiling (a heavy import, a large generated file) merges green and is caught by the
  next night's run, a risk the owner accepted on 16 October 2026.
  **The floor was 2 GB until 17 September 2026.** On a real 2 GB Debian VPS a cold build passed 7
  of 10, and 70 % is not a requirement. Two build-time switches (no build filesystem cache, no
  server source maps) took the same box from 0/3 to 7/10 and every remaining Turbopack option
  measured inside the noise, so 2 GB was abandoned rather than engineered around.

- **Money-scoped mutation gate (weekly in CI, and by hand):** `.github/workflows/mutmut.yml` runs
  it once a week on main (every night from 28 September to 4 October 2026; weekly again on the
  owner's decision, #1946) over `money_agg`, `fx`, `transfer_matcher`, since #1789 `forecast`, and
  since #1846 the money core `app/core/money.py` (305 mutants, every one killed by
  `test_money_core.py` and `test_money_serializers.py` in about 20 s at eight children, 30 September
  2026, and 336 with #1848's readers' side, every one killed the same day, and 368 with the checks
  of what a reader enters (#1886, #1870), every one killed on 1 October 2026; the three lines whose
  mutants change nothing carry `# pragma: no mutate` and say why),
  one mutmut child per core, and puts its counts in the run summary: mutants, killed, survived, no
  tests and the rest, through `scripts/mutmut_summary.py` (#1369). Its job has 180 minutes (#1929):
  2,204 mutants took 38 minutes on 30 September 2026, and the 3,669 of the exact money's twins and
  the money core ran past the 90 it had on 1, 2 and 3 October; by mutmut's own stats the whole run
  is some 130 minutes on the runner, one job rather than a matrix of parts, because every part
  repeats the setup and the stats run. Since #2377 every job of the workflow runs on a self-hosted
  slot when `CI_SELF_HOSTED` is `on` (one mutmut child per worker the slot allows), and on GitHub's
  runner otherwise. **Two crons, one workflow (#1946):** the mutation job runs on
  the weekly one, Sunday morning after the envelopes' run below could have ended, and the two
  nightly jobs (the Hypothesis profile below and the year ahead above) on the nightly one, each by
  its `if:`; a dispatch runs all three. The weekly run's concurrency group is its own, so a night
  GitHub delayed by hours cannot cancel it, and so is a run by hand's (#1363): a dispatch has no
  schedule, the group read it as a night's, and the next night cancelled it. The workflow's
  newest scheduled run says nothing about the job it skipped, so `scripts/check_ci_health.py` judges the two jobs apart (the `jobs` of its
  policy entry), each on the newest scheduled run it ran in: the mutation job is stale after eight
  days, a week and GitHub's delay, the year-ahead job after two, and a red week is not hidden by
  the green nights after it. A job cut off at its limit is red even when a newer run started
  beside it: GitHub created the night of 4 October 2026 at 08:29 for its 02:17 cron, and on a
  Sunday such a night shares no group with the week. A scheduled run cut off at its limit ends `cancelled`, and
  `scripts/check_ci_health.py` counts that as red, not as a warning. A scheduled run that a newer
  scheduled run of its workflow replaced (one created while it ran) stays a warning. A push or a
  dispatch beside it replaces nothing: every workflow that runs on a schedule and cancels a run in
  progress keys its concurrency group by `github.event_name` too (#2157,
  `backend/tests/test_scheduled_runs_do_not_cancel_each_other.py`); until then a push to main
  cancelled docs.yml's Monday sweep, and a dispatch the night of any of nine workflows. A
  run that killed every mutant it checked is red, not green. That is the score the tree-write net in `backend/tests/conftest.py`
  produced when it named mutmut's own verdict files and failed every mutant at teardown. A run that
  killed none is red as well, so is one that left a mutant `not checked`, a run that stopped part
  way and would propose a ceiling from the part it ran (#1363), one with a mutant `suspicious` (an
  exit code mutmut does not know) or with more timeouts and other statuses than kills (#2986), and so is one that leaves more
  mutants alive (survived plus no tests) than `scripts/mutmut_survivor_ceiling.json` allows. That
  ceiling only comes down: set it to what a counted run left alive and append the same value to its history, which
  `backend/tests/test_mutmut_summary.py` refuses to see go up or rewritten in place; under it, the
  run summary names the figure it can come down to, and the log lists every mutant not killed, so a
  run by hand can be set beside CI's (#1745). Any PR
  touching `money_agg.py`, `fx.py`, `transfer_matcher.py`, `forecast.py` or `core/money.py` re-runs
  `cd backend && uv run mutmut run` (12 minutes at eight children on the box for 2,204 mutants,
  56 of them left alive, 29 September 2026; config in `backend/pyproject.toml [tool.mutmut]`;
  after a change to the tests or the harness, start from an empty mutants directory, because
  mutmut keeps the verdict of every function whose source did not change). **Nothing may write in the checkout while it
  runs:** each mutant's test session reads the tree through the tree-write net in
  `backend/tests/conftest.py`, a file written or removed during the session fails it, and mutmut
  counts a failed session as a kill. Beside ongoing edits the run counted 74 survivors; the same
  tree in a clone nobody touched counted 89, CI's count to the mutant (#1745). Nor may a mutant's
  forked child query the demo databases the stats run built: their worker threads do not survive
  fork, so the child hung until the timeout and the mutant counted as a timeout whatever it did;
  `backend/tests/conftest.py` forgets them in the child, which builds its own (#2475). Run it in a fresh
  clone, as the weekly job does, and triage NEW
  survivors before merge — kill-test it, document a reasoned skip (`do_not_mutate_patterns`), or
  file an issue; an issue does not raise the ceiling, so the weekly run stays red while the count
  is above it. A test file that imports a module the run mutates (`only_mutate`) is in the
  selection or on the list of reasons in `backend/tests/test_mutmut_selection.py`, which fails
  otherwise. The PR template carries a matching checkbox. Nor may a selected test reach above
  `backend/` by a fixed climb from its own file (`Path(__file__).parents[2] / "docs"`): mutmut
  runs the tests from its copy of `tests/` under `mutants/`, one directory deeper, where that climb
  lands in `backend/` and the run goes red on a path (#2258).
  `backend/tests/test_mutation_run_tests_stay_inside_backend.py` refuses it in every file the
  money run and the scoped runs select; find the root by a marker instead
  (`next(p for p in Path(__file__).resolve().parents if (p / "docs" / "rules").is_dir())`).
  The run loads the `mutmut` profile
  (`pytest_add_cli_args` in the same table; registered in `backend/tests/conftest.py`), which is
  Hypothesis's own `ci` profile without the shrink phase. From `ci`: the property tests draw the
  same examples on every run and keep no example database from one mutant to the next, so a mutant
  that only a lucky example kills is not dead one week and alive the next (#1645); a run by hand
  draws the same examples as GitHub's, and the normal suite is left as it was. Without the shrink
  (#1789): the first failing example has already killed the mutant, and shrinking it on a database
  took 90 to 300 s, past mutmut's timeout, so the kill was counted as a timeout. That is what let
  `test_property_money_walks.py` into the selection: over the 35 mutants its walks reach, `ci`
  timed out on 3 of the 30 kills and took 1,801 s of child time, `mutmut` 73 s; the whole run took
  703 s at eight children with the walks and 724 s without, the box's noise. The same workflow's
  second job runs every test file that imports Hypothesis on the `nightly` profile
  (`backend/tests/conftest.py`): ten times the default examples, drawn afresh each night; the
  database-backed properties of `test_property_money.py` and
  `test_property_money_walks.py` (#1701: `account_balances`, `cashflow`, `card_balance`, `buffer`)
  take two fifths of whatever the profile allows, 40 in the gate and 400 there. By hand:
  `cd backend && uv run pytest -q --hypothesis-profile=nightly tests/test_property_money.py
  tests/test_property_money_walks.py`.
- **A mutant's time limit (#2370):** mutmut 3.8 adds up the stats run's durations of every test
  that reaches the mutated function (est) and counts a mutant as a timeout once its tests have run
  `(est + timeout_constant) x timeout_multiplier` seconds of wall time (the fork mode's parent
  timer; the CPU limit beside it is twice that, `__main__.py:1046`, `workers/isolation.py:875`).
  The two keys in `[tool.mutmut]` are its only knobs, global to every mutation run; there is no
  flag and no per-function limit. The defaults, 15 and 1 s, stopped a loop mutant (`while stack`
  in `board_subtrees`) only after seven to eight minutes, and those mutants run last, the long tail
  of every envelopes shard. 4 and 10 s still allow four times est and 40 s more, while a mutant
  that is not a loop runs its tests at most once (killed ones stop at the first failure). A change
  of either key makes mutmut redo only its timeout verdicts; the proof that no other verdict moved
  is a per-mutant comparison of a whole run against one under the old limits.
- **The envelopes' own mutation run (monthly in CI, and by hand, #1789, #2377):** `budget_envelopes` holds
  3,371 mutants and about 52,500 s of child time, which does not fit beside the money run, so
  `.github/workflows/mutmut-envelopes.yml` runs it on the first of each month and by hand, on the
  money run's harness. `scripts/mutmut_scope.py` rewrites the `[tool.mutmut]` of that checkout:
  `only_mutate` becomes the one module, and the selection every test file that imports it,
  computed, so a new test of the module is in the next run without a list to keep; every other
  setting stays the money run's. It is read the same way, against a ceiling of its own,
  `scripts/mutmut_survivor_ceiling_envelopes.json`, set by the first counted run (39872394327, 23
  October 2026) to the 502 it left alive, and only lowered after that. The module now holds 3,744 mutants and needed some six hours,
  past the one job's 350 minutes (#2370), so the run is four matrix shards: mutmut 3.8 has no shard
  option, but `mutmut run` takes a list of mutant names, and `scripts/mutmut_shard.py` deals the
  module's mutants to the shards one by one, by expected time: the time of the tests that reach
  the mutant's function as the stats run measured it, plus a second (`mutmut_shard.py deal`, into
  `mutants/mutmut-deal.json`). A function's mutants weigh the same and go round the shards in
  turn, so its survivors and the loop mutants that run into the time limit (`board_subtrees`,
  `shift_month_key`) are spread over all four. Whole functions to a shard did not even them out:
  by count, 936 each, shards 1 to 3 were cut off at 150 minutes while shard 4 took 58 (13 October);
  by expected time, two shards took 140 minutes and two 97 (19 October, 39237165322).
  The mutants and mutmut's stats run are made once, by a `stats` job before the shards
  (`mutmut_shard.py stats`), and handed to them as an artifact: a `mutmut run` that finds
  `mutants/mutmut-stats.json` loads it; only the clean tests still run in every shard.
  A second job downloads the four listings, `mutmut_shard.py merge` refuses a missing shard or a
  listing that does not name every mutant of the module exactly once, and `mutmut_summary.py` reads the one listing against the one
  ceiling: the survivor count is the sum. By hand, in a throwaway clone (the script rewrites `pyproject.toml`):
  `python3 scripts/mutmut_scope.py backend/pyproject.toml app/services/budget_envelopes.py`, then
  `cd backend && uv run mutmut run`, or one helper's mutants alone with
  `uv run mutmut run "app.services.budget_envelopes.x_<function>__mutmut_*"` (about two minutes at
  eight children for the 43 mutants of three helpers, the stats run included).
- **The weekly mutation run on net worth history and the rollover (#1989):** `net_worth_history`
  and `budget_rollover` count money and were mutated by no run; the owner's decision of 4 October
  2026 is a run of their own, weekly, with a ceiling of its own, as the envelopes have.
  `.github/workflows/mutmut-history-rollover.yml` runs it on Saturdays at 06:29 UTC (after an
  envelopes run of a first of the month could have ended, before the money run's Sunday) and by
  hand, on the envelopes' harness: `scripts/mutmut_scope.py` takes both modules (`only_mutate` is
  the two, the selection every test file that imports either), and `scripts/mutmut_shard.py` takes
  them as one comma-separated argument and deals the mutants of both, named with their module,
  over three shards (2,542 mutants on 23 October 2026, 1,523 and 1,019, against the envelopes'
  3,744 over four shards of 44 to 63 minutes, with a selection of 43 test files against their 76).
  `mutmut_summary.py` reads the merged listing against
  `scripts/mutmut_survivor_ceiling_history_rollover.json`, over both modules together, and gives
  each module's own counts beside it, so a counted run names both. The ceiling was null until the
  first counted run (31 October 2026, 391 alive of 2,542) set it to what that run left alive; from
  there it only comes down. By hand,
  in a throwaway clone: `python3 scripts/mutmut_scope.py backend/pyproject.toml
  app/services/net_worth_history.py app/services/budget_rollover.py`, then
  `cd backend && uv run mutmut run`.
- **Coverage-guided fuzzing of the import readers (nightly in CI, and by hand, #1754):**
  `.github/workflows/fuzz.yml` runs `backend/tests/fuzz/fuzz_readers.py` (Atheris, a dev
  dependency on Linux x86-64 and Python 3.11 only: its newer releases ship no 3.11 wheel) for every
  reader, a minute each, four at a time. The contract is #1696's: rows, or the reader's own
  `ValueError`, never another exception and never an amount that is not a finite number. A find
  turns the run red and keeps the input as the `fuzz-crashes` artifact; it becomes an issue of its
  own. pytest does not collect the harness. By hand: `cd backend && TARGET=camt053 uv run python
  tests/fuzz/fuzz_readers.py -max_total_time=60` (the targets are listed in the file).
- **Schemathesis over the whole API (on pull requests that touch the backend, weekly, and by hand,
  #1752):** `scripts/api_fuzz.sh` starts a throwaway backend from `scripts/e2e_local.sh`'s own
  export lines (temp database, `.env` copy, outbound settings blanked), with
  `OPERATOR_ACTIONS=false`, the host shim first in its PATH and the demo data seeded, sets up the
  account with 2FA as the E2E global setup does, and runs Schemathesis (a dev dependency) against
  `/api/openapi.json` for every operation. `.github/workflows/api-fuzz.yml` runs it on a pull
  request as a gate: the `not_a_server_error` check, five examples per operation, a fixed seed,
  about two minutes of fuzzing; red on a 5xx not in `backend/tests/api_fuzz/baseline.json`, naming
  the operation. Weekly (Sunday) and by dispatch it runs `--meter --checks all --max-examples 20`:
  every phase and check, the report and the backend log as the `api-fuzz-weekly` artifact, red only
  on a new 5xx. `backend/tests/api_fuzz/schemathesis.toml` leaves out of the run the eight operations
  that end the run's own session or replace the database; the harness fuzzes them after it, one at a
  time, each after a login of its own with a recovery code, the database replacement and the `.env`
  writer last (#1995: until then nothing fuzzed them). It lets the nine that need a service outside the
  box (bank, renderer, ECB, payment provider, Apprise, web push) answer their one 502 or 503; each
  entry and each baseline entry says why, and `backend/tests/test_api_fuzz_config.py` holds them to
  the OpenAPI snapshot. A new find becomes an issue of its own; until it is repaired it is a baseline
  entry with that reason. By hand: `bash scripts/api_fuzz.sh` (four workers; set
  `API_FUZZ_REPORT_DIR` to keep the report and the backend log; Schemathesis flags go through, e.g.
  `--include-path-regex '^/api/v1/budgets'`). Locally the whole run happens inside a network
  namespace of its own (`unshare`, loopback only), so a renderer, a notification test or a sync
  reaches nothing; without `unshare` and `ip` it refuses to run.
- **OWASP ZAP's baseline scan of the dashboard (in the merge queue on a change to the headers'
  sources, every night, and by dispatch, #1753; not on a pull request since 15 October 2026):** `.github/workflows/zap-baseline.yml` starts the
  E2E job's stack with the demo data, the dashboard over HTTPS as the LAN is served (#1995), and
  lets ZAP spider it and scan passively (no attacks); red on
  a FAIL line of `.zap/rules.tsv` only, the report as the `zap-baseline-report` artifact. What it
  measures and what the levels mean: `docs/rules/security.md`, "The ZAP baseline scan of the
  dashboard". It needs Docker, so it runs in CI only.
- **The import readers are fuzzed (#1696):** `backend/tests/test_import_readers_fuzz.py`, in the
  normal run, starts from a valid file per reader (CAMT.053, MT940, OFX 1.x, OFX 2.x and QFX, ING
  CSV, another bank's CSV, the ABN AMRO and ICS text readers, the receipt reader; the amount and
  date helpers from text) and mangles it: a line dropped or doubled, a field cut short or
  replaced, an amount replaced, a BOM, mixed line breaks, NUL bytes, a DTD, another encoding, and
  loose random bytes besides. A reader hands back rows with a finite amount, or refuses with its
  own `ValueError`: a library's subclass that slips through (defusedxml's is one) fails. The
  dialog's check, the preview and the pension import answer 2xx or 4xx, never 5xx; a statement
  generated here and written as CAMT.053, MT940, ING CSV, OFX 1.x and OFX 2.x reads back as the
  same rows, each amount within `MONEY_EPSILON`. The gate draws the
  same examples on every run (`derandomize`); the nightly job draws afresh and ten times as many,
  because every count is a share of the profile's. Each example has a deadline, and the file takes
  about 4 s in one process. A bug it finds is proposed as its own issue, pinned by a fixed example
  under `xfail(strict=True)`, and stepped around by an `assume` that names that issue.
- **`install.sh` must fit the STOP guard's script-reading bound (#2325).** The Bash guard reads a
  script a command runs within `_MAX_SCRIPT_READINGS` (1200, `.claude/hooks/guard_protected_paths_bash.py`);
  past it, `bash install.sh` is "a script this guard cannot read" and refused on every checkout.
  `install.sh` took 1176 of them on 12 October 2026 and 1185 on 13 October, so a small helper
  function was enough to fail the hook test. Since #2349 a script frame judged once (the same text,
  tree, depth, values and definitions, the same arguments it read, before the command wrote or
  stashed anything) is not read or counted again: `install.sh` takes 1017 and `apply_update.sh` 188.
  Since #3047 a frame is kept by what its reading looked at, as its arguments already were: the
  variables it looked up by name (`_Vars`; the whole set where it took them all, or where an `eval`,
  a `source`, a nameref or an indirect expansion may read any), what the command wrote or stashed
  only when it looked at that (a write it made is made again where it is met again), and its depth only as far as the reading went below it; a word's
  identical readings count once. `install.sh` takes about 710 and `apply_update.sh` about 160, at
  4 to 6 CPU s of the guard's seven at a quiet box's speed (1387 readings and about 15 s before,
  with the bounds lifted). `python3 scripts/check_guard_script_readings.py` (preflight and CI) prints the
  readings of `install.sh` and `apply_update.sh` against the bound, and fails past it; read its
  margin before adding to either script. Raising the bound is the owner's decision (the guard is a
  protected hook); the alternative is slimming the script.
- **Deploy-layer coverage (beyond unit tests):** `install.sh` runs fresh in a systemd container in
  CI (`.github/workflows/install-test.yml`) — asserts a real (non-placeholder) `SECRET_KEY`, the
  6-page SEO prerender, both hardened services healthy, and that a re-run preserves a hand-edited
  `.env` and no-ops the key heal; since #1362 it also puts the install on a named branch carrying
  a new migration and asserts that the restart is refused by `scripts.check_live_branch` with the
  ledger's revision unchanged, and that `main` starts again after it. **On every PR since 15 September 2026, no path filter;
  in the merge queue instead of on the PR since 15 October 2026**
  (since #2255 its minimal systemd image is cached a week under a key of its Dockerfile's text,
  `test_install_test_image_cache.py`), and
  on `main` every night rather than after every merge (#1854):
  the job's subject is "does a fresh install come up", and the files that decide that are the
  transitive closure of what `install.sh` runs — functionally the whole repo. A path list can only
  approximate that and aged on the next line of `install.sh`: #1154 broke every fresh install for
  a day (`.env.example` carried `SCHEDULE_OFFSET_MINUTES=None`, #1171) with no red run anywhere,
  because none of its files were on the list. Unfiltered is also what makes the check requirable —
  a path-filtered required check stays "Expected" on every PR that does not wake it. The same
  finding, one level down: **no path-filtered job was a required check**, so its red would not
  have blocked a merge either — green because it did not run was bad; not consulted at all is
  worse. `docs.yml` lost its filter the same day (a link breaks when its target moves, which
  changes no `.md`); `help-wiki.yml` too — its list was a hand copy of what `gen-help.mjs` reads,
  and its publish step already commits only when the generated wiki differs. The `landing` CI job builds the SEO prerender **strict**
  (`PRERENDER_STRICT=1`), so a client-render-only landing can't ship unnoticed, and then runs
  `scripts/check_landing_links.mjs` over that build: the landing holds the reader's language in
  the URL path only, so every navigation target in a built page's body (`href`, `form action`,
  `formaction`, meta refresh — resolved as a browser would, so absolute, relative and
  `index.html` forms count) must stay in the page's locale; the one exception is the language
  switcher, which stays in its own page family and declares its target with `hreflang`. A page
  with no non-switcher internal link, a built page the check does not know, and a missing dist
  are all red. The source half of the same check (`--src-only`: no literal path in
  `href`/`action`/`location.*`, no fixed-locale key on the URL maps in `landing/src`) runs in
  every preflight tier (#818). Behind the same build, `scripts/check_landing_untranslated.mjs`
  compares every built NL/DE page with the English one: a text node identical to the English
  page fails unless that locale's own copy in `landing/src/copy.ts` contains it, it is a figure,
  a date name the locale spells the same way, or a listed proper noun (merchants, compared
  tools) — every word a mockup card shows therefore lives in `copy.ts` (`cards`), never in
  `App.tsx`. Before the build, the same job runs `scripts/check_landing_render.mjs`, which loads
  the landing's TSX through vite and renders it in Node (#1822): the five stories (`storyList` in
  `App.tsx`, Internal transfers first, since the calmer page of 11 October 2026) take their side
  from their place in the row, which it proves by taking each story above the last away in turn, and the English pages and their heads carry
  no *euro*, no *categorisation*, no *Every dollar has a job*, no decimal comma and no *tick* (a box
  gets a *checkmark*, #1888 — the English copy is read as well as the render); it holds the
  designer's answer of 1 October 2026 (#1882) in all three languages — no key for the retired
  comparison heading in `copy.ts` or `en.json`, no label above the three questions (since 11 October
  2026 they stand under the board with no heading and open on their first question), the *Bank sync* story naming Enable Banking, SimpleFIN and the import in that
  order with OFX right after MT940, the import tile *CAMT.053, MT940, OFX, PDF & CSV import*, and no
  sentence saying budgets are set aside (the copy is read too, since a tile's description renders
  only while its name is chosen); it also holds
  the Cloud's prices per currency to `landing/src/prices.ts`, where the monthly figure and the
  saving are derived from the two prices (28% in € and $, 30% in £, #1797), and each page to its
  language's currency (#1857): rendered as the prerender renders it, English carries dollars and
  Dutch and German euros; in each currency of the English switch only the Cloud price column
  follows and every other amount stays in dollars (#1877), under one English board whatever the
  currency; the English story cards name no Dutch shop and carry no IBAN but the designer's American
  shops and account labels, while the Dutch and German cards keep their European ones; the heads'
  offers match, and an amount a head writes is in the page's currency; until Balance Cloud opens
  (#2073, the owner's decision of 5 October 2026), no head offers it, the Cloud price column says in
  a line of its own, across from the install caption, that it is not open and has no date, the two
  sentences about it speak in the future, and none calls it a pre-order; and the board stand-in in `landing/src/prices.ts` lends the euro board to the English
  page only while there is no `board-en-usd.webp`. The payment line
  follows the reader's route, not the currency (#1888, the owner's decision in #1802): through
  `paymentRoute` in `landing/src/prices.ts`, a country in the EU pays through Stripe (the owner's
  decision of 25 October 2026 put it in place of Mollie) and any other by card, in any currency;
  with no country known — and the page knows none — the page's language decides, as it decides the
  currency. The legal text (`landing/src/legal.ts`, English on every
  locale and unpublished) keeps the same English words, and every amount in it is one of the price
  column's own figures (#1859); the terms' bank connection names SimpleFIN Bridge beside Enable
  Banking, each with its region, and no sentence in it names scenarios (#487,
  `backend/tests/test_legal_names_both_bank_routes.py`, read from the source because the pages are
  built only while their switches are on). The privacy statement covers the public site and the
  waitlist alone until Cloud (the owner's decision of 6 October 2026): no Balance Cloud processing,
  no founding payment, no Mollie, no KvK number, and the build refuses the page while its text
  holds a placeholder (`backend/tests/test_privacy_statement_scope.py`). The worldwide version (#1898), in all three languages: no sentence
  ties the bank sync to Europe without naming SimpleFIN (the figures under the Bank sync story left
  the page with it on 11 October 2026), the bank sync tile and the bank line under the
  prices name both routes, the import tile names OFX, QFX and every PDF reader of
  `bank_importers.py`, the net worth tile says the chart is in the base currency, and while
  `receipt_parser.py` reads a date day first only the receipt tile promises no date (it reads the
  installation's order since #1904, and the tile promises the date again). The story
  about the year carries the app's own name for Insights in each language (`header.insights`) and no
  label says Reports, Rapporten or Berichte any more (#1897). The landing says what the app does
  (#2076), in all three languages: the envelope card's targets are the board's own words
  (`budgets.target.*`) with its dash where there is none and its bars are the board's, spent of
  what was in the envelope; the subscriptions card lists the most expensive first with the app's
  `subscriptions.dateNext`; and the Safe to spend, question, bulk and upcoming tiles promise no
  buffer, no reason, tags, and this month only. The subscriptions card's next charges are a day and a month as Intl writes them in the page's
  language, German "9. Okt." where a hand-made day and month read "9 Okt" (#2118). The founding page, its static head
  included, names no amount and asks for no pledge, and every link on it answers (it takes no
  payment since its checkout went, #2604), names SimpleFIN wherever it names Enable Banking, and calls
  Balance neither an app for Europe nor a beta (#1899). Behind the build,
  `scripts/check_landing_currency.mjs` drives Chromium over the built pages: `/` opens in dollars for
  every browser language and whatever an earlier visit stored; the switch € / $ / £ at the prices is
  a radiogroup that moves the prices and nothing else (#1877), stores nothing, and a reload or a language
  chosen again opens in dollars; the English payment line says *Payment by card.* in every
  currency; Dutch and German are in euros for an en-US browser; no request
  leaves the origin; and the price column and the hero amount do not move when the currency
  changes. Post-deploy smoke:
  loopback `scripts/smoke_check.sh` (gates `apply_update.sh`'s rollback) + public-origin
  `scripts/smoke_public.sh`. The public smoke also reads the commit each served landing page was
  built from — `<meta name="balance-build">`, stamped at build time by
  `landing/scripts/build-id.mjs` from the commit `install.sh` (the commit of root's anchor, or root's HEAD on a first install) and
  `apply_update.sh` (its HEAD) hand in `BALANCE_LANDING_COMMIT` (a full commit id only; else git, #2284) — and is red when `landing/` differs between that commit and HEAD
  (#1282): an origin serving an older landing, which every other check passes while the old build
  keeps its copy. A merge that leaves `landing/` alone never turns it red. It needs that commit in
  the checkout's history, so `.github/workflows/public-smoke.yml` checks out with
  `fetch-depth: 0`; the `landing` CI job holds every built page to the stamp.

---

## 11. Configuration / env vars

See `app/core/config.py` (Pydantic Settings, ~75 settings). **This table is a curated subset** —
the authoritative, complete reference is `backend/.env.example`, generated from `config.py` by
`backend/scripts/gen_env_example.py` (a pre-commit check + pytest sync test keep it byte-exact).

**A field whose default is an expression needs a `VALUE_OVERRIDES` entry in the generator.** It
renders defaults with `ast.literal_eval`, which cannot evaluate `BASE_DIR / "data" / "x"`; the
fallback used to emit the source text, `install.sh` copied `.env.example` to `.env`, and the
install then created a directory named `BASE_DIR` plus a trailing space. The generator now
refuses instead, and `config.py` refuses such a value at runtime, so an install that already
carries one heals on its next restart rather than needing a hand-edited `.env`.

**A `.env` is written once, on install day, and no update rewrites it** — it holds the secrets.
A value it can carry is therefore a value that install is stuck with: that is what froze
`APP_VERSION` at the base its box was born with, and why it is a constant in
`app/core/version.py` today. Prefer a code constant over a setting whenever an operator has
nothing useful to say about it.

**A stored setting that fails validation is left out on its own (#2026).** What the dashboard saves
is a row in `app_settings`, laid over `.env` by `get_settings()`. A row that fails validation
(written by an older version, or by hand) is dropped with a warning naming its key, never its
value; that key falls back to `.env` and every other stored row still applies. One bad row used to
drop the whole layer. An error no row explains still falls back to `.env` alone
(`test_one_bad_setting_keeps_the_others.py`).

Key vars:

| Var                              | Purpose                                                       |
|----------------------------------|---------------------------------------------------------------|
| `DATABASE_URL`                   | `sqlite+aiosqlite:///path/to/balance.db`                      |
| `ENVIRONMENT`                    | `development` \| `production`                                 |
| `CORS_ORIGINS`                   | JSON list, e.g. `["https://app.example.com"]` (pydantic-settings parses JSON — a comma-separated value fails startup); no localhost in prod |
| `API_TOKEN`                      | Required in production (≥32 chars); machine escape + `/metrics` |
| `LOG_FORMAT`                     | `text` (dev) \| `json` (prod)                                 |
| `SLOW_REQUEST_MS`                | Requests slower than this (ms) are logged at WARNING; `0` = off, default `3000` |
| `DISK_ALERT_THRESHOLD_PCT`       | Low-disk alert at this disk-usage %; critical ≥95%; `0` = off, default `90` |
| `ENABLE_BANKING_BASE_URL`        | `https://api.enablebanking.com`                               |
| `ENABLE_BANKING_APP_ID`          | UUID from Control Panel → JWT `kid`                           |
| `ENABLE_BANKING_CERT_PATH`       | Path to PEM containing the private RSA key (0600)             |
| `ENABLE_BANKING_REDIRECT_URL`    | Whitelisted callback URL (Enable Banking rejects unlisted)    |
| `ENABLE_BANKING_SESSION_FILE`    | Legacy fallback path, only for bootstrap migration            |
| `DEMO_INSTANCE`                  | `true` → separate seeded demo instance: two households, balance_demo.db on port 8100 and balance_demo_us.db on 8101, one frontend on 3001 (#1822); default `false` |
| `EXPOSE_HOST`                    | Frontend (dashboard) bind address; default `0.0.0.0` (LAN), `127.0.0.1` = loopback-only / behind your own proxy. Not a `config.py` setting — `install.sh` appends it to `backend/.env` and the frontend systemd unit reads it, so it never appears in the generated `.env.example` |
| `LOW_BALANCE_THRESHOLD`          | Balance threshold, in the installation's base currency, for "low balance" alerts; `0` = off (default) |
| `ASSISTANT_PROVIDER`/`_MODEL` | Copilot LLM: `anthropic`/`openai` (cloud) or `ollama` (on-box); empty = local-only |
| `ASSISTANT_API_KEY_ANTHROPIC`/`_OPENAI` | Per-provider cloud key (legacy single `ASSISTANT_API_KEY` still honoured, for the provider in `ASSISTANT_PROVIDER` only, #1960); Ollama needs none |
| `ASSISTANT_OLLAMA_URL` | On-box Ollama server address (used only when `ASSISTANT_PROVIDER=ollama`); default `http://localhost:11434` |
| `ASSISTANT_SHARE_TRANSACTIONS`   | `false` (default) = aggregates only; `true` → copilot may send transaction rows (DB-managed, Settings → Assistant) |
| `ASSISTANT_INSIGHTS`             | Insights with AI: `true` + an enabled provider → "Why?" under each finding on Insights; default `false` (DB-managed, Settings → Assistant) |
| `ASSISTANT_RATE_LIMIT_PER_MINUTE`| Per-network limit (an IPv4 address, an IPv6 /48) on /ask+/chat+/chat/stream; default `60`, `0` = off |
| `ASSISTANT_DAILY_CALL_CAP`       | Cloud assistant calls/day (enforced only when a provider is set); default `200`, `0` = off |
| `ASSISTANT_DIGEST_DAILY_CALL_CAP` | Copilot-digest cloud calls/day, separate from the interactive cap; default `24`, `0` = off |
| `ASSISTANT_AGENT_BUDGET_SECONDS` | Wall-clock budget for one agent loop; default `30`, `0` = off |
| `REPORT_PDF_RENDER_URL`           | Base URL of the frontend PDF render routes; empty = loopback `:3000`. Never derived from request headers (SSRF) |

---

## 12. Implementation conventions (brief)

- **No over-engineering**: only change what was asked for or is strictly necessary.
  No drive-by docstrings/type hints/comments on code you didn't touch.
- **No helpers for one-shot operations**: write inline unless ≥2 call sites.
- **A library only a rare path uses is imported in the function that uses it** (#2291). Every
  hosted tenant runs its own backend, so what `import app.main` loads is paid once per awake
  tenant. The workbook writer (openpyxl), the passkey library (webauthn and its bindings), the
  OCR stack (PIL, pytesseract, pdf2image) and numpy load where an export, a passkey ceremony, a
  scan or a model runs; together with the Argon2 hash no longer made at import and Alembic no
  longer run in-process on a database at the head (§8 of `backend-architecture.md`), the idle
  backend went from 166 to 135 MiB (12 October 2026). A test that patches such a library patches
  the library's own module (`webauthn`, `pytesseract`, `pdf2image`), which the function reads at
  call time; `test_the_start_loads_what_it_uses.py` fails when one comes back at module top.
- **After any deploy, put the backend dev tools back.** The update script runs `uv sync` without
  `--extra dev`, which PRUNES ruff, mypy and pytest out of `backend/.venv`. The gate then fails
  with `Failed to spawn: ruff`, which reads like a broken toolchain rather than a pruned one, and
  costs a diagnosis every time. `cd backend && uv sync --extra dev --frozen` restores them and does
  not touch the running service. Found twice on 12 August before anyone wrote it down — which is
  what a convention is for. Same reason a bare `uv sync --frozen` is never right in `backend/`.
- **Before removing an i18n key: prove the namespace has no dynamic key building.** A sweep for
  literal `"ns.key"` strings cannot see a key that is composed at runtime — `useCategoryName`
  builds `categoryNames.{id}`, and a `_plural` key is NEVER written at a call site because the
  resolver appends the suffix itself when `count != 1`. Both are invisible to a text search, so a
  low hit count proves nothing: an instrument that cannot see a thing cannot fail on it. Grep the
  namespace for template keys and suffix building FIRST; only then is "no call site" a finding
  rather than a number. (Measured: a whole-file sweep reports 922 unused keys, and it is wrong.)
  Then judge each survivor — a key with no call site may be **waiting** rather than dead: a first-
  day empty state, a notice period, a contract renewal. When the choice is between dead and
  waiting, keep it and say so. A key too many costs nothing; a sentence that vanishes on the day
  someone needs it does.
- **Under `set -o pipefail`, never pipe a writer into a reader that stops early** (`grep -q`,
  `head`, `awk '{…; exit}'`) where the pipeline's status decides something. The reader leaves at
  its match, the writer still writing dies of SIGPIPE, and the pipeline is false although the line
  was found: `install.sh` called every update a new installation that way on a box with many
  systemd units (20 runs in 20 on the development box, two updates on production, 1 October 2026),
  and a `grep` that matches nothing fails such a pipeline the same way. Read the output whole
  first (`grep -q … <<<"$(cmd || true)"`), ask the command for the one thing (`systemctl
  list-unit-files <unit>`), or let `sed '/re/{s///p;q}'` stop at the first line itself.
- **A heredoc that expands nothing is quoted (`<<'EOF'`); in one that must expand, a comment holds
  no backtick and no dollar sign.** The shell runs a backticked word and expands a `$` in the body
  of an unquoted heredoc, comments included: the E2E job's `.env` ran "`echo=`" and "`localhost`"
  as commands and lost both words from the file it wrote (#2157).
  `backend/tests/test_workflow_heredocs_run_no_words.py` reads every workflow for it.
- **Validate errors at system boundaries** (request schemas, external calls).
  No defensive `if x is None` pyramids inside pure functions.
- **Constraints belong on write schemas; read models report what is stored.** A `ge`/`le`,
  `max_length`, `Literal` or finite-number bound on a response model is enforced against rows
  already in the DB, so one row that violates it makes FastAPI's response validation fail and
  500s the *entire list endpoint* — for every request, until someone edits the database. Put
  the bound on the `…Create`/`…Update` schema and re-declare the field unconstrained on the
  `…Read` model, so a DB that already took the damage heals on update instead of needing a
  hand-edit. Enforce it wherever the row is **written**, not just on the request: SQLite does
  not enforce `VARCHAR(n)`, so an over-wide bank payload or imported statement is stored
  without complaint (truncate in sync + every import path), and a service writing a computed
  value like `price × quantity` bypasses request validation entirely.
  `scripts/check_read_model_constraints.py` fails the gate when a read model breaks this.
  Money on a write schema is finite (#1624): typed `FiniteFloat` (pydantic's float with
  `allow_inf_nan` off), or `allow_inf_nan=False` on the `Field` where a schema already said so.
  JSON `1e999` parses to infinity and passes every `ge=0` and `gt=0`; a stored one blanked net
  worth, the board and Ready to assign until the row was edited. A `…Read` model that inherits the
  field from a base it shares with the writer re-declares it as a plain `float`.
- **Do not commit from agent without reason** — only when a logical unit is complete
  and tested. Use descriptive multi-line commits.
- **Pre-commit**: install the hook once with `make hooks` (or `uvx pre-commit install`) so the fast
  guards in `.pre-commit-config.yaml` (gitleaks secret scan, ruff + ruff-format, whitespace,
  `.env.example`/OpenAPI-snapshot sync) run on every commit. Do not bypass (`--no-verify`). The
  same target installs `scripts/hooks/pre-push`, which runs `release_preflight.sh` at the push
  tier — the hook itself names which, so this line does not.
  It runs **once per push, not once per push URL**: `origin` had two (GitHub and a mirror,
  given up on 5 October 2026, #1318), so git invoked the hook twice, and a second full run in the same tree collides with the
  first over the frontend build and the E2E stack — measured failing on three consecutive pushes,
  leaving GitHub ahead and the mirror behind with an error that read as a total failure (#467). A
  marker keyed on the exact commit, valid for 15 minutes, makes the second invocation a no-op; a
  new commit always gets its own gate. The hook also prints, per host, whether that host has the
  branch — because "one of the two has it" is the state the old message could not express.
- **Adding dependencies**: backend via `uv add <pkg>` (NOT `pip install`);
  frontend via `npm install <pkg>`.
- **Language**: all documentation, code comments, commit messages, and configuration
  defaults must be in **English**. The i18n system handles UI language; Dutch (and other
  languages) belong only in the message dictionaries under `frontend/src/lib/i18n/messages/`.
- **System / settings endpoints** (`/api/v1/system/*`): `GET /config`, `PUT /config`
  (writes `.env` with 0600), `POST /cert` (multipart, max 64 KB, PEM validation),
  `GET /version`, `POST /restart` (scoped-sudoers `systemctl restart` on the two units; the
  services themselves run as the non-root `balance` user — ADR-0006; rate-limited 1/30s),
  `POST /backup` (consistent snapshot via SQLite `VACUUM INTO`, compatibility path),
  `POST /backup/online` (consistent snapshot via SQLite online backup API,
  safe while WAL writes continue); both ask the restore's step-up first (#1959, `docs/rules/security.md`).
  Frontend exposes all of this at `/settings`.
  `POST /restore` (multipart, logged in + CSRF) restores an uploaded `.db`, or a copy from
  `data/backups/`, which it opens with the server's key first (#2081): validates
  magic header, `PRAGMA integrity_check`, required tables, and match of Alembic `version_num`
  with the live DB; makes a pre-restore backup in `data/backups/`, encrypted, after asking for its
  room (twice the DB and 64 MiB, else 507 and nothing changed, #2324; under `BALANCE_DEPLOYMENT=cloud`
  the older pre-restore copies go once the swap is done; before the upload is streamed it asks
  for twice the upload's declared size, or of `MAX_RESTORE_BYTES`, and a `.bkp`'s member size
  before it unpacks, else 507, #2326), writes the live sign-in
  tables into the upload (#1959), replaces the DB atomically (`os.replace`), cleans up WAL/SHM,
  and restarts the backend (under `BALANCE_DEPLOYMENT=cloud` by ending its own process half a
  second after the answer, SIGTERM with a 30 s hard exit behind it, so the container's supervisor
  starts it on the restored database, #2231).
  Sudo scope, encryption at rest, and first-login setup are documented in the operational notes in this repo and the main README.
- **Merchant logos: REMOVED (do not re-add).** The whole logo subsystem is gone (commit `e9f8f5fd`):
  the `_cache_all_logos` task, `/merchants/cache-logos`, the custom-logo upload + `GET /merchants/{id}/logo`,
  the Google-Favicon fetch, the scheduler logo jobs, and the `logo_url`/`custom_logo_url`/`logo_cached`/
  `logo_fetch_failed` columns (dropped via migration `07e9ac1f0624`). `MerchantLogo` (frontend) is now a
  pure monochrome initial-circle avatar (no images). The merchant DB + categorisation still use the
  `merchants`/`merchant_aliases` tables; the Wikidata seeder went on 21 September 2026 with the
  `requests` dependency that existed for it (`wikidata_id` column kept). The OSM seeder is gone
  (21 September 2026): the breadth behind the curated list is the places fixture —
  `backend/data/merchant_fixture.jsonl.gz`, chain merchants from Overture Maps + Foursquare for the
  31 supported countries, `source='places'`, all of them loaded at the first start by
  `app/services/merchant_fixture.py`. Measured for #1378, the matcher's lookup stays at 0.6 ms
  against 200k rows as against 9k; the file is parsed in a worker thread, so the server keeps
  answering while it loads. ONE RECORD PER LINE since 22 September 2026: the single
  array cost ~265 MB to parse and
  the whole seed peaked at 381 MB, against 190 MB streamed — the loader reads the file a record at
  a time and holds one batch of 10,000 entries, and it still reads an old array when that is all an
  install has. Its notices ship beside it
  (`NOTICE-places.md`). The fixture's version folds in the normaliser's own version number (`merchant_lookup.py`), so a
  changed `normalize_name` re-seeds the places rows an install holds. The
  fixture carries each chain's website — the host its places agree on, no scheme — so the
  manual Wikidata enrichment (`POST /system/merchants/enrich`, the "Wikidata websites" button)
  went the same day, and nothing in the app calls Wikidata any more.

---

## 14. Branch / commit style

- Main development branch: `main`, protected by required status checks and signed commits
  (#2126; the `default` ruleset, whose list of checks `scripts/check_ci_health.py` keeps) — work lands via a
  short-lived branch and a PR (branches auto-delete on merge; see "The normal path" in
  CONTRIBUTING). Pushing a branch still runs the pre-push hook, which runs the push tier of
  `release_preflight.sh` — never the fast path — once for each commit it has not already passed.
  **It gates what is being pushed, read from the ref lines git hands it on stdin (#1168, 15
  September 2026)** — it used to gate whatever was checked out, and stamped that: a push of one
  branch from a tree standing on another measured the wrong tree and let the pushed one through.
  The gate can only measure the checkout, so a ref whose commit is not `HEAD` is refused with
  both named (`git switch` to what you push, then push); a delete carries no code and skips the
  gate; a tag is resolved to its commit. What stdin does not say, the hook does not claim: a
  forced push hands it the same line as a plain one. `backend/tests/test_pre_push_hook.py` runs
  the real hook against a sandbox with a stub gate that measures the checkout, red-first on the
  case above. Run the full gate yourself once per block of work, at the end.
- Commits: imperative, short subject + blank line + bullets for non-trivial changes.
  Example: `fix(eb): align with spec, remove non-conforming deviations`.
- Prefixes: `feat`, `fix`, `refactor`, `docs`, `test`, `chore`, `perf`.
- **A commit that repairs an issue writes `Fixes #N` in its body.** `(#N)` in the subject is a
  reference and closes nothing — GitHub acts on the keyword only, and only from the pull request
  body when it merges. The pull-request check reads every issue a PR names (body, commits, added
  lines) and refuses an OPEN one the PR neither closes nor explains with its own
  `Refs (open): #N — <reason>` line; the daily `ci-health.yml` sweep comments on any issue a merge
  named and left open without such a line, and reports the count without going red
  (`scripts/check_merged_unclosed.py`). Measured before the rule: #754 repaired by #758 and #730
  by #797, both open until a hand audit found them.
- **Do not** force-push to shared branches. **Do not** `git reset --hard` without confirmation.
- **Verifying whether work is merged — never trust `git branch --contains` or `git cherry`.** Both
  give false negatives across a rebase- or squash-merge, because the merge re-writes the SHAs:
  `--contains` missed a rebase-merge (PR #23 → new SHAs on `main`); `cherry`'s patch-id missed a
  squash-merge (PR #22 — a squash combines commits, so no individual patch-id matches). Verify two
  ways instead: **tree content** — `git diff <main-ref> <branch> -- <files>` empty ⇒ the change is on
  main — **and PR association** — `gh api repos/<repo>/commits/<sha>/pulls` (shows the merged PR even
  when the SHA changed).
- **Signed commits on `main` are required (#2126).** The ruleset carried
  `required_signatures` from 4 to 5 October 2026 (#1950) and the first stop PR under it could not
  merge: GitHub wants every commit IN a pull request verified, not only the squash commit it makes
  and signs itself, and the commits a paste block made in the door clone were unsigned. Since those
  are signed the rule is back (11 October 2026), and `scripts/check_ci_health.py` fails when it is
  gone. Older history is not all signed: 121 of the maintainer's own commits on
  `main`, the last of 22 September 2026, carry none. A squash commit is signed by GitHub; verify it
  against GitHub's key, not against `.github/allowed_signers`:

  ```bash
  curl -fsSL https://github.com/web-flow.gpg | gpg --import
  git verify-commit <sha>   # Good signature from "GitHub <noreply@github.com>"
  ```

- **Sign your own commits and tags (SSH signing).** Repo-local config: `gpg.format=ssh`,
  `user.signingkey` → an SSH key, `commit.gpgsign` and `tag.gpgsign` = true, and
  `gpg.ssh.allowedSignersFile` → [`.github/allowed_signers`](../../.github/allowed_signers)
  (committed, so `git log --show-signature` on a branch commit and `git tag -v` on a tag work for
  anyone). With `tag.gpgsign`, `git tag` asks for a message and makes an annotated tag signed with
  that key; a tag made without it is lightweight and carries only its commit's signature, as
  `v0.3.0` does. One-time local setup:

  ```bash
  ssh-keygen -t ed25519 -f ~/.ssh/balance_signing -C "<your-git-email>"
  git config --local gpg.format ssh
  git config --local user.signingkey ~/.ssh/balance_signing.pub
  git config --local commit.gpgsign true
  git config --local tag.gpgsign true
  git config --local gpg.ssh.allowedSignersFile "$(git rev-parse --show-toplevel)/.github/allowed_signers"
  ```

  Add your public key to `.github/allowed_signers` (`<email> namespaces="git" <pubkey>`) and register
  it as a **signing key** on GitHub so remote commits show **"Verified"**.

---

## 15. When to update this document

Update CLAUDE.md whenever one of these is true:

- New service / new module / new external dependency.
- Change in build or test command.
- New architectural convention or pitfall discovered.
- Change in Enable Banking integration (also sync `docs/enable-banking-api.md`).
- Something in the backend-architecture or enable-banking rules becomes outdated.

Remove/revise outdated claims rather than appending new lines — this document must stay short.
