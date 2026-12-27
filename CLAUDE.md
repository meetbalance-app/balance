# CLAUDE.md — Balance

Self-hosted, **single-user** personal-finance dashboard: syncs banks via Enable Banking
(PSD2 **AIS only**, no PIS; Europe and the UK) or SimpleFIN Bridge (the US and Canada), each with
the user's own key, classifies transactions with a rule engine, detects internal
transfers ("Kruispost"), shows net worth / cashflow / budgets. FastAPI + SQLite backend,
Next.js 16 frontend, two **non-root, sandboxed** systemd services, each with a user of its own
(`balance` for the backend; `balance-frontend` for the frontend, which cannot read `backend/.env`
or `backend/data` and gets only the allowlisted lines in `backend/.env.frontend`): the frontend
serves the LAN over **HTTPS** (`EXPOSE_HOST:3000`, default `0.0.0.0`, a certificate from the
installation's own local CA; plain HTTP from the LAN is redirected, loopback keeps plain HTTP) and
proxies `/api/*` to the **loopback-only backend** (`127.0.0.1:8000`) — no separate reverse proxy.
Not multi-tenant; not publicly hosted.

## ⚡ Hard rules (read first)

- **Never commit or log secrets or users' financial data.** Report file+location,
  never values. Logs pass a redaction filter (`backend/app/core/redaction.py`) — don't defeat it.
- **Money math is correctness-critical.** Amounts become exact under **ADR-0045**
  (approved 30 September 2026: minor units in the DB, `Money` with `Decimal` in Python, one
  rounding rule applied once per figure), module by module in the #1811 build. Until its contract
  step (#1852) the code not yet converted stays `Float` under **ADR-0003** (rationale in
  `docs/rules/deferred-issues.md`). Follow the rule of the module you are in: convert nothing
  outside the build issue that converts it, and in unconverted code do not introduce a new numeric
  type, rounding, or exact `==` on money paths.
- **All source is English** — code, comments, docstrings, commit messages, config
  defaults, runtime/`HTTPException` strings. UI language lives only in
  `frontend/src/lib/i18n/messages/` (`en` is the source; **`nl` is hand-written native Dutch —
  never machine-translate it**).
- Make the smallest change that satisfies the task. No unrelated refactors; no drive-by
  docstrings/type-hints/comments on code you didn't touch; prefer inline over a helper used once.
- **Docs live with the change:** update the matching doc in the SAME commit — canonical
  trigger/target lists in CONTRIBUTING.md ("Ground rules").
- **Prefer plan mode** for anything touching auth, money math, encryption, or DB migrations.
- **Visual work against a delivered design goes through the design harness**
  (`frontend/harness/design/README.md`: `npm run design:render`, then `npm run design:measure`) — it renders the design
  AND the running app and measures the difference, so never ask the owner whether it looks right.
  Manual only, deliberately not in preflight/CI (a visual gate that cries wolf gets ignored).
- Always run verification and show its output before claiming success. Never `--no-verify`,
  never disable a lint, never `# type: ignore` without a stated reason.

## Ask a human before
schema / Alembic migration changes · new dependencies (`uv add` / `npm install`) · anything
touching money math, auth, or crypto · destructive git ops (force-push, `reset --hard`, history
rewrite) · infra/systemd config.

**The destructive-git half of that line is mechanical since #722, and it asks about the OUTCOME.**
A command that reaches files it does not name — `checkout`/`restore` over a directory or `.`,
`reset --hard`, any `clean` but a dry run (`-n`), a forced switch, `stash drop`/`clear`, `apply -R`
— is refused while the tree holds work, and allowed only when it is a no-op; a git alias counts as
what it expands to, and the line is read as bash runs it (#1943). A clean tree is not enough when
the command NAMES A REF (#1370): `git checkout <ref> -- .`, `git restore --source=<ref> .` and
`git reset --hard <ref>` rewrite the tree to that ref, and reset moves the branch too, so they are
refused unless the ref is the commit HEAD already holds. `clean -x`, `clean -X` and a clean with
`-e '!…'` also reach the IGNORED files — `.env`, the database, `private/` — so for them an ignored
file counts as work too (#1704). To READ a file as it exists on another ref: `git show <ref>:<path>`.

## Do not modify without explicit approval
auth / session / 2FA / WebAuthn code and the password policy with the guessable passwords it
refuses (`core/password_policy`, `backend/app/data/common_passwords.txt.gz`, #1943) · Enable
Banking client + cert handling · the SimpleFIN
client and sync (`services/simplefin`, `services/simplefin_sync`, `endpoints/simplefin`) · DB
migrations · `install.sh` / `apply_update.sh` and the scripts root runs with them
(`scripts/database_path.sh`, `scripts/restore_pre_update_snapshot.sh`,
`scripts/migrate_to_hardened_service.sh`) / systemd units · sudoers · the local TLS
(`scripts/local_tls.sh`, `frontend/lib/tls-listener.mjs`) · what the frontend may read and what
leaves or enters the backend: `core/frontend_env`, `api/body_gate`, `services/outbound_destination` ·
money/aggregation/FX logic
(`fx`, `fx_disclosure`, `money_agg`, `transfer_matcher`, `net_worth`, `cashflow`, `buffer`,
`card_balance`, `account_balances` — the one walk both the dashboard's account split and the
net-worth trace reconcile to (#262) — and
`api/v1/endpoints/transactions.py`, which holds the balance-mutating merge/unmerge helpers) ·
keys, sessions, balances, backup and erase (#1370): `core/key_rotation`, `core/pending_totp`,
`services/session_device`, `services/report_render_session`, `services/crypto_service`,
`services/database_backup`, `endpoints/accounts`, `endpoints/system` and the one-line rule its .env
writer follows, `core/env_lines` (#2106), `backend/scripts/erase_instance.py`,
`scripts/backup_offsite.sh` · the one same-booking check `services/same_booking` (#1455) and the live-branch brake
`backend/scripts/check_live_branch.py` (#1362) · for the duration of the exact-money build of #1811
(#1845, ADR-0045), the money paths that were not on this list: `services/safe_to_spend`,
`services/forecast`, `services/budget_envelopes`, `services/budget_rollover`,
`services/net_worth_history`, `services/recurring_expenses`, `services/report_planner`,
`services/money_nan`, the dashboard endpoints (`endpoints/dashboard`, `endpoints/dashboard_reports`,
`endpoints/dashboard_trends`, `endpoints/_dashboard_helpers`), `core/constants`, the build's own
modules (`services/exact_figures`, `services/export_amounts`, `services/base_currency`,
`schemas/money`, `models/money_minor_triggers`, `core/currency_sign`), the money modules
`services/budget_planned`, `services/observed_months`, `services/insights_years` and
`services/price_index`, and the money core on both sides, `core/money` and the frontend's
`lib/money.ts`.
These prose lists name the areas; the guard-hook regexes (`.claude/hooks/guard_protected_paths*.py`)
are the enforceable form and deliberately cover a few more concrete files than the prose spells out
(e.g. `api/deps.py`, `core/redaction.py`, the sync/EB modules). The hook is the source of truth for
what is mechanically blocked — change the two together, and treat a hook-blocked path as STOP even
if the prose does not name it.

## Session autonomy rules
- **Work autonomously on:** config files, lint/type rules, CI/workflow files, dependency
  manifests, docs, and test files.
- **STOP and ask before touching:** `install.sh`, `apply_update.sh`, systemd units, sudoers,
  auth/session/2FA/crypto, money/aggregation/FX logic, DB migrations, or Enable Banking flows.
- **STOP and ask** when a task is materially larger than its estimate or needs a new runtime
  dependency.
- **After each task:** run the relevant checks and fix failures before moving on.
- **Normal changes go through on their own (the owner, 16 October 2026):** commit, push, test,
  review and merge through the merge queue without asking for the work itself (the push gate still
  prompts once at `gh pr merge`); branch protection, signed commits and the required checks stay. What
  the STOP list above names still needs the owner's explicit OK, and so does a risky push
  (`ask_before_push.py`). End multi-task work with
  `release_preflight.sh` + a summary of all changes.
- **Fix first:** a defect found while working is fixed in the same PR; no issue is opened for it
  automatically.
- **Don't merge a PR while commits are still landing on its branch.** GitHub merges the branch's
  head *at click time*, so a later push is stranded (not in `main`, needs a new PR). Freeze the
  branch first; if commits arrived after a merge, open a follow-up PR for the tail.
- **IMPORTANT: subagents write NOTHING — and "read-only" in the prompt is not enough.** The
  Bash guard fires in every process, but the file-tool guard has not been seen to fire in any —
  subagent or main session (probes of 2026-08-27, 2026-09-10 and 2026-09-19; #973) — so `Edit`
  and `Write` have no mechanical brake. Treat the file-tool guard as absent until a deliberately
  appliable probe on a disposable file shows it firing.
  Every subagent prompt that touches this repo must name the forbidden commands
  outright, because several of them read like inspection: `git checkout <ref> -- <path>` (a
  `-- .` overwrites the whole working tree), `git restore`, `git stash`, `git rm`, `git add`,
  `git reset`, `git clean`, `git apply`, plus `npm install`/`npm ci`/`uv add`/`uv sync` and any
  build that writes the shared tree. **To read a file as it exists on another branch, use
  `git show <ref>:<path>` — never a checkout.** Anything that must genuinely run goes back to the
  main session. (2026-08-02: an agent whose prompt said "You are READ-ONLY" ran
  `git checkout main -- .` and overwrote 169 working-tree files.)
  **The one exception, the owner's of 28 September 2026: a subagent may BUILD inside a clone of
  its own** — a throwaway clone outside the live checkout, made for it by the main session and
  named by absolute path in its prompt. There it may edit, test and commit; everything above
  still holds for every other tree, a STOP path still comes back as a patch for an apply script,
  and the main session checks after each agent that the live checkout's `git status` is unchanged.
- **Build runs: use the cores, test narrowly, gate per bundle (the owner, 28 September 2026).**
  - **Per issue, only the tests it touches:** its own new test file and the files that import what
    it changed (`grep -l` over `backend/tests`; `npx vitest related <file>`). A pytest run that
    names one or two files stays in-process; anything wider gets a worker per core.
  - **The whole backend suite and the full gate once per bundle** of about ten issues, not per
    issue. A red bundle is bisected (`git bisect run` with the failing test) to the commit that
    broke it, rather than guessed at.
  - **The tools size themselves from the core count, so every session gets it without asking:**
    pytest `-n auto` (pyproject `addopts`; half the cores inside the full gate, which runs the
    frontend suite beside it), vitest three tenths of the cores, ESLint `--concurrency=auto`, the
    gate's cheap stages `nproc/4` at a time, mutmut one child per core. Playwright stays at four: the stack under test is one process,
    and eight workers measured slower (101 s against 90 s). Every number is in the file it sets.
  - **Issues that touch different files are built in parallel by subagents,** each in its own
    clone (the exception above); the main session merges their branches onto the one integration
    branch and resolves conflicts there.
  - **Apply scripts are rehearsed in parallel,** each in its own throwaway clone of the integration
    branch — dry run, `--apply`, a second `--apply` — before the paste block chains them.
- **A session is paid for by its context (the owner, 10 October 2026: "hoe houden we de sessies
  korter").** Measured on a session that did four deliverables in one go: 1.74M tokens at full rate
  and 68.6M cache reads on top — the equivalent of 6.9M more. Four fifths of that bill was the
  conversation re-reading itself, because the price of a turn is the size of the context and the
  context is read again every turn. The same work in three sessions costs about a third of the
  re-reading. So:
  - **One deliverable per session.** End it with the handover written, and start the next piece
    fresh. The `session_cost.py` Stop hook says when: a line past 120k of context, and at 200k it
    blocks once and asks for the handover before the session ends.
  - **Delegate READING, keep deciding.** A subagent's context does not come back into this one: an
    issue list, a journal, a log or a tree read by a cheap agent returns twenty lines instead of
    twenty thousand tokens that are then re-read on every later turn.
  - **Tool output goes to a file, and is read narrowly** — `--json` with a `-q` projection,
    `grep -c`, `tail -5`, a log read once. Never the same body twice.
- **Review by risk, not by habit (the owner, 3 November 2026).** The classes are fixed by path in the
  merge tooling's rules, and a reviewer can raise one:
  - **Pure docs and text** (`*.md`, unless a rule or a program reads it): build, the gate, done — no
    reviewer.
  - **Everything else, by default**: one reviewer, one round. A non-blocking remark causes no new round
    and no push; a blocking one is repaired and only the repair is read again.
  - **Money, auth/keys, tenant data, backups, migrations**: two reviewers.
  - **No second review round over the whole integration branch;** only the guarded half of an apply
    script gets one targeted review.
  - **An open-ended issue gets a fixed list** of cases in its text; what a reviewer finds beyond that
    list is fixed in the same PR when it is a defect (fix first, 16 October 2026), never opened as an
    issue automatically and never another round over the whole run.
  - **Hook and guard work never shares a stop with product work.**
  - **What a run writes down beyond its issues is triaged after every run** (the owner, 5 October
    2026): each beyond-scope note is checked against the tree, duplicates are merged, and the rest is
    bundled by theme into issues with a fixed list; serious points (wrong money, a security exposure,
    data lost or leaked, a gate that lets through what it guards) sit in bundles of their own with
    priority high, each point its own checkbox.
- **One gate run per stop, fewer tokens, same quality (the owner, 5 October 2026).**
  - **A stop is gated once:** its apply script dry, `--apply`, a second `--apply`; the full gate on that
    rehearsed tree; the reach checks (closes, attribution, help-figure review, public tree). No quick
    gate before it, and no full paste-block rehearsal when the stop sits on main or on the tested tip
    before it: the bundle's transport is checked instead. Big stops, and one paste script that runs
    them in order and waits for each merge.
  - **Small issues that touch the same files go to one builder as a cluster:** it reads the code once;
    guard state, commits and reviews stay per issue. An issue that changes a guarded file is never in
    a cluster.
  - **A second triage reader only where the risk asks for it** (medium or high, or a doubtful group).
    First readers and mechanical agents run at a lower effort; builders and high-risk reviewers keep
    the session's model and effort, because that is where the quality is (medium-risk reviewers: Sonnet,
    see the model rule below).
  - **The model follows the task (the owner, 9 October 2026).** Haiku for mechanical work that writes
    nothing anyone reads (counting, summarising logs and journals, extracting lists, status). Sonnet
    for low-risk builds (docs, help, README, copy, the demo, CI settings, tests only) and for triage's
    first readers, which judge code. Opus, the session's model, for every medium and high build, every
    repair, the reviewers of high-risk work (reviewers of medium-risk work run on Sonnet; the owner,
    13 October 2026), the triage merge and bundle, and migrations, money, security, the
    installer and the hooks. A low-risk build the review sends back is repaired by Opus; the gate and
    the review are the same whichever model built.
  - **The lane does not wait for its reviewer:** an issue that changed no guarded file is reviewed on a
    snapshot of its end while the builder builds the next unguarded issue; the repair follows, alone
    in the clone. A guarded issue keeps build, review, repair, next.
  - **The builder reads its own change through the reviewers' lenses before it reports;** the
    reviewers still come.
  - **Lanes start on the newest tested tip, one lane per file area,** so integration meets few
    conflicts; a large issue is split by part over parallel lanes; known flakes and time bombs are
    repaired first, because every red they cause is a rerun of a whole gate.

## Settled facts & self-enforcing standards
- **Money becomes exact — ADR-0045 supersedes ADR-0003 module by module** (see Hard rules above):
  the target is minor units in the DB, `Money` with `Decimal` in Python, commercial rounding once
  per figure and a base currency per installation. Until #1852 the code not yet converted stays
  `Float` under ADR-0003: never "fix" it to cents/Decimal/integers outside the build issue that
  converts it, never add rounding or exact `==` to it, and compare with tolerance. FX-convert per
  currency, never raw-add. Two counts may only fall: `scripts/check_money_float.py` and
  `scripts/check_base_currency_read.py`.
- **Crypto / auth / sessions / 2FA / WebAuthn / Enable Banking / DB migrations are STOP areas**
  (policy in "Do not modify" above; crypto rationale in ADR-0007) — get approval even in
  autonomous sessions.
- **Coverage floors ratchet, never loosen** (ADR-0008): backend `--cov-fail-under`
  (`backend/pyproject.toml [tool.coverage.report]`) and frontend vitest `thresholds`
  (`frontend/vitest.config.mts`) sit just below measured actuals. Raise a floor as coverage climbs;
  never lower one to make a run pass.
- **Local Claude Code hooks enforce these** (`.claude/settings.json` + `.claude/hooks/` —
  version-controlled; the prompt library, `settings.local.json` and `projects/` stay
  gitignored/local): `PreToolUse` blocks edits to the STOP-list paths (file tools AND shell
  write-commands/redirects aimed at them — `guard_protected_paths{,_bash}.py`; the shell guards are
  registered on `Bash|Monitor`, because the Monitor tool runs a shell command too, #1370 — except
  `no_piped_gate.py`, since a monitor's filter IS its event stream; since #1370 the shell guard
  judges what a command REACHES: a directory above a STOP path (`rm -rf`, `cp -r`, `mv`, `tar -C`,
  `unzip -d`; `ln` as `cp`, its source too, and a backup `-b`/`-S` as a write of DEST plus any or that
  suffix, #2560), the migration `alembic revision` writes, a command inside `eval`, `bash -c`, `$(…)`, a
  here-string a shell reads (#2547), a trap or `env -S` or after a lone `&`, and after a `cd` it cannot resolve the working directory counts as unknown, so a
  relative path is judged as if in this checkout; a data heredoc's lines are no commands, but a
  heredoc a shell reads is, whatever words stand before its `<<`, #2547, and its reader counts when
  spelled with quotes, a backslash, a variable or a glob, also past a wrapper, #2545), refuses a
  git command that discards work it does not name (#722, above — a glob or magic pathspec, a
  subcommand or an argument it cannot read (#1943), `checkout-index -a -f`, `read-tree -u --reset`,
  a script the command runs or cannot read (#2176; one it cannot read counts the ignored files too; one named on the command is read with the words after it as its `$1`…, #2366), a command `xargs`, `find -exec`, `watch` or `coproc`
  runs (#2177) or `unshare`, `bwrap`, `firejail`, `systemd-run`, `run0`, `chroot`, `nsenter`, `prlimit`, `setpriv`, `fakeroot`, `su -c`, `script -c` or `capsh --` runs (and `ash`, `hush`, `mksh` count as shells, #3053), in the directory it starts it in (a new root, a unit's property beyond a limit, another machine, a systemd-run variable whose name it cannot read, and any bwrap or firejail count as unknown, whatever directory follows, and there a git subcommand not git's own is unread; a shell, script, here-string, recipe or git alias it starts runs there; a `$NAME` systemd-run expands is unread) and with a wrapper's long option by its prefix (#2560), a script run by its path, a make recipe or npm script, a word IFS splits, a `mapfile -C`
  callback, an `eval` of text it cannot read (#2228) and a long option git takes by a prefix, even one of one letter (`--rev`, `--h`), included,
  judged in the tree the session's shell stands in (#2228); where the order of the segments does not show
  where the shell stands — a loop's `cd`, an `eval`, a function, a trap or a `mapfile -C` callback that may
  move it (an alias's value, a function an `eval` defines), a `.` or `source`, `builtin cd`, a `cd` alone,
  a `popd`, a `CDPATH`, an alias map or `expand_aliases`, a `cd` in a pipeline or behind `&` (also a list a lone `&` ends; which moves nothing),
  a command word it cannot read, also spelled across a backslash-newline — the tree is unknown, `env`
  and `sudo` take any word with a `=` for a variable (a `BASH_FUNC_<name>%%` body is judged), a subshell's `cd`
  ends at its `)` for a path, and a heredoc ends where bash ends it (the reader's `body_end`, which the
  push gate and the commit guard share; a body line `EOF)` or ``EOF` `` refuses, #3032); an
  error in either judge refuses; a STOP path inline Python only reads, `open(p).read()`, is no write, #2177), **refuses to RUN anything in the
  maintainer's private plans directory** — on the path by any spelling, never on a name, and on the
  file itself: a copy or a link of a script there, `awk -f`, a git hooks path, and `BALANCE_ROOT`
  aimed at this checkout (#1370) — fail-closed: apply
  scripts, box measurements and paste commands exist so that the maintainer runs them; the session reads them (`cat`,
  `sed -n`, `grep`, the Read tool) and hands over the command; it also runs gitleaks
  before any `git commit`, over what the commit will hold (its own `git add` or `-a` included,
  #1382; in every repo the commit may land in, under this checkout's rules, #1943), stops for
  approval before a risky `git push` or merge (`ask_before_push.py`, fail-closed; since 16 October
  2026 two forms pass when each is the whole command line: `git push [-u] origin
  <b>:refs/heads/<b>` (or `HEAD:refs/heads/<b>`) of a feature branch, and `gh pr create` or `gh pr
  ready` of one, and since 4 November 2026 a script file with no heredoc may hold one form of `gh pr create`,
  a whole line with `-R` and a `--head` that cannot be empty (`"${b:?}"`), which gh never pushes for;
  `gh pr merge`, an implicit destination, a force, a protected ref, a tag, a delete
  and every form below still ask — merges are guarded by GitHub's rules, reviews and CI; a push
  behind `bash -c`, `eval`, a subshell, a `$(…)`, a trap, `env -S`, a here-string or an `echo` fed to
  a shell, a variable, an array, a function or a git or gh alias
  included (a gh alias definition that pushes asks wherever it stands, #2670, and inside a script
  one it cannot read and `gh alias import` ask too, #2690), and
  a command handed `BASH_ENV` or a `BASH_FUNC_<name>%%` for the shell it starts, or on the command line a
  name that steers git or gh (`GIT_*`, `GH_*`, `PATH`, `HOME`) for any command that may run one (#2690), and `gh pr merge` or a merge through `gh api`, a heredoc read as commands unless its reader takes it as text (a
  message on stdin, a `cat` or `tee` into a file that stands nowhere a tool runs files from, beside
  only commands that run no file), and an error in its own reading, or a git subcommand it cannot
  read (#1943), asks too — and since #856 it RESOLVES a `make` target (and an `npm run` script, where `-C`/`-f`/`--prefix` point, #2228; one it cannot read asks) by reading the Makefile, never
  running it, because `make release` is eleven characters that push a release tag and the gate was
  handed a string with no `git` in it; since #1512 it READS a script the command runs (behind `bash -c`, `eval`
  or `$(…)` too, #2176; behind `find -exec` or `xargs`, #2228), and the scripts that one runs, and asks only when one of them really pushes — a script it cannot read draws no
  question (past a bound of its reading it asks), but on the command line a shell fed by a pipe, `<(…)`, a here-string or a heredoc it cannot read and an `eval` or `bash -c`
  of text it cannot read ask, and so does code handed to python, node, perl or ruby that names a push or a merge, the owner's
  Besluiten A and D, #2228), and refuses a GATE piped into a filter (`no_piped_gate.py`, fail-open) because the
  pipeline then reports the filter's exit code — `release_preflight.sh … | tail -60` came back
  exit 0 over a log ending `[preflight] FAILED`. `set -o pipefail` or
  `${PIPESTATUS[0]}` passes, since both keep the gate's own status reachable — outside a comment
  (#1943). Since #1370 a `|&` and a pipeline inside `bash -c` or `eval` count too, and a gate behind
  `make` (its options too, #2176) or `sh` (#1943), after a newline or a lone `&` or mid-pipe (#2176), and a gate's name that is only an argument to a reader or to git (`ls
  alembic/versions | tail`) does not, nor `git stash list`/`show` or a stage asking for
  `--help`/`-h` (#2111).
  `SessionStart` runs `session_scope.py`, which names the two repositories — this one and the
  private hosting repository — and tells the session to ask the owner which one when the request
  does not say (quiet on a resume, fail-open).
  `PostToolUse` lint/type-checks just the touched file (ruff + bounded mypy, or
  `eslint`) in <10s, and `gate_log_summary.py` flags a script that `tail`s its own gate log (a `$LOG` too, #2176); `Stop` runs the fast test gate (pytest + vitest, no build) when code changed
  (fail-closed when it cannot run: a `git status` that fails or times out, or a suite run that raises,
  blocks the Stop once and says why, #2502),
  and `session_cost.py`, which prints what the session has cost and at its ceiling blocks once to
  ask for the handover (fail-open, never twice) —
  and the test gate stands down while `release_preflight.sh` is running, which it reads from the lock that gate
  holds (`preflight.lock` in the clone's common git directory, one gate per clone however many worktrees, #2610; pid + `/proc/<pid>/cmdline`, so a killed gate cannot silence it).
  A second preflight refuses to start beside a first for the same reason: two suites on twenty
  cores is how `frontend vitest timed out (120s)` became a red with nothing broken.
  A safety net, **not** a replacement for `release_preflight.sh`. Accepted boundary: the Bash
  guard is token-based — it cannot see a patch file's *content*, so `git apply` of an unvetted
  patch onto a STOP path remains a harness-level trust decision. Accepted boundary B (#2228): a
  script a guard reads is judged leniently — a part it cannot read (a discard after a `cd` it
  cannot resolve, a script it cannot find, a scalar an `eval` refills) refuses or asks nothing
  there, because strict reading refused the preflight and the updater. A script it writes and then
  runs refuses there too (#2373, #2399), the file found by the path it will have or matched by the
  shape of a target held in a variable (past an expansion in a directory, which may hold a `..`, anywhere, #2560); a copy run by its path is a write only when it is a link or
  copies a stream or a file the script wrote, and a removed file counts only for a name bash looks up
  in PATH (#2400). A link, or an `mv -T` of a source, whose end it cannot read (a folder it cannot
  list, a name in a variable, `mount`, `cpio -p`, `rsync --link-dest`, a call such as `os.link(` in
  code handed to an interpreter inline, in a heredoc or on a pipe) counts as a write to every place: a script run after it refuses
  there (#2555); so does a link maker named by a variable on the line, and a script run under
  `unshare -R` or a bwrap mount, while a folder copied, moved or unpacked whole (`cp -r`, `rsync`,
  `tar -x`, `unzip`) counts as a write to all under where it lands (#2560). In a tree the line itself makes, such a script and a script past a bound are
  judged against the checkout the line started in, since they may `cd` back into it (#2434). The
  commit guard reads a message in every shape git accepts since #857 (`-m`, `-am`, `-m"x"`,
  `--message=`, `-F <file>`, a heredoc,
  `cat f | git commit -F -`, and a long option by its prefix, `--mess`, `--fil`, #2177; a heredoc bash ends
  elsewhere, at a joined `EO\` `F`, at `EOF)` or ``EOF` ``, or inside a here-string, refuses, and one behind
  `bash 0<<`, `"bash" <<`, `$SHELL <<`, `. /dev/stdin <<` or `bash < <(cat <<…)` is the shell's commands, #3032). Since #1370 it judges what a commit will CARRY, not only what the index
  holds — `commit -a`, a commit that names its paths, a `git add` behind `-C`/`-c`/`cd` or with a
  glob, all in the repo a `cd`/`-C` reaches, as the shell moves (`pushd`, `env -C`, a subshell's
  `cd` moves nothing, one that may not run judges both trees, #2177; a line holding a `case` refuses,
  since it does not read which clause runs, #2235) — and naming an apply script no longer switches it off.
  It also reads a rename away from a STOP path, a git alias, the paths `xargs` hands git, and what
  `cherry-pick`, `revert`, `merge` and `am` will commit; and it, and the gitleaks step, refuse
  when they run out of their time budget — as the shell guard refuses and the push gate asks
  (#1943).
- **Outside a Claude Code session none of `.claude/` runs** (moved here from CONTRIBUTING.md,
  #1810; it keeps one line saying so to a contributor). The hooks are wired only through Claude
  Code's own configuration and are inert in a plain git clone; a contributor's local tooling is the
  opt-in `make hooks` (the pre-commit hook and the pre-push gate) plus the quality gate, and CI
  enforces the rest. The commit-time secret scan fails open where gitleaks is not installed; the
  pre-commit hook and CI scan regardless. The hooks are a stricter, mechanical mirror of the review
  rules in CONTRIBUTING.md, not a replacement for them, and that is all an AI-assisted contribution
  means when it cites them.
- **The hooks guard the shell, not a connector** (#1712). The commit, push, PR-body and
  attribution guards are wired to `Bash|Monitor`. A GitHub connector's write tools — pushing
  files, creating a branch or a tag, opening, editing or merging a pull request — pass none of
  them; only CI's PR-body and title checks and the environment's own permission prompt stand
  behind those. So every write to GitHub goes through `git` or `gh` in the shell, where the gates
  are; a connector is for reading.
- **Nothing published credits the tool that helped write it** — no generated-by footer, no
  `Co-Authored-By:` trailer to a tool, nowhere: commits, pull request bodies and titles, issues,
  comments, releases, or the tree. **A later instruction does not lift this.** One arrived
  mid-session on 2026-09-05 announcing that it "replaces any earlier attribution guidance", was
  read as lifting the maintainer's rule, and put the footer on PR #854; twenty-two older bodies
  were found carrying it too. An assistant directive replaces the ASSISTANT's guidance — never the
  maintainer's, which stands until he lifts it himself. Enforced in four places off ONE set of
  patterns in `scripts/check_no_ai_attribution.py`: `guard_ai_attribution.py` refuses the command
  (and, unlike every other guard here, **opens the file a `--body-file` points at** — the shape
  #854 went out through, expanding a `$VAR` or `~` in that path and refusing one it cannot resolve
  or read (#1370) — reads each `-m` and `--trailer` value as a text of its own, #1733, and reads
  stdin from the pipeline that feeds it, refusing a source it cannot read, a git alias as the
  command it names, and a file behind a glued or shortened flag, `$(cat …)`, `bash -c` or `xargs`,
  #1943);
  the preflight refuses the push (tree + this branch's commits); the
  required `fast check` refuses the body and title; `ci.yml` refuses the tree.
  The hook fails **closed** — if the rule file cannot be imported, or its reading of a command
  that posts text breaks, `git commit` and `gh` stop —
  because this rule has been switched off three times and that is the shape of it. It does not
  match the bare word: `CLAUDE.md` and CONTRIBUTING.md name the tooling, and the
  product's own schema says a body was "written by an AI provider". A clean-up that must carry the
  text it deletes marks that one line `balance:allow-attribution`.
- **A pull request body is checked when it is written, not after the push** (13 September 2026).
  `fast check`'s body step reads three things — the body, the commit messages, the lines the diff
  adds — and went red on eight of sixty runs, five branches in two days, every one for a number
  that was on the machine before the push. `guard_pr_closes.py` runs that job's own script
  (`scripts/check_pr_closes_line.py --range origin/main..HEAD --live-states`) at
  `gh pr create` / `gh pr edit` with `--body-file` or `-F` (glued or behind `-d` too, #2177; behind
  `gh -R`, `bash -c`, `$(…)` and a `cd` too, #1943, #2547; one that `xargs`, a function or a word
  it cannot read runs, or whose body file is such a word, is refused outright), and refuses the command with the job's own message. Fail-closed like the attribution
  guard. It cannot read a body typed inline, in
  `$EDITOR` or filled from the commits — it says so and lets those through to CI — so write the
  body to a file and pass `--body-file`. A branch stacked on another carries the base's commits in
  its range until the base merges: its body needs the base's `Refs (open)` lines too.

## Pull requests and CI

Open a pull request only when the work is done and the local checks are green, or open it as a
draft — a draft runs no heavy CI. Push to your branch as often as you like: a branch without a
pull request runs nothing, but every push to an open, non-draft pull request starts a full run. To
keep working on an open pull request, turn it back into a draft first (`gh pr ready --undo`), then
mark it ready once (`gh pr ready`). Never weaken a check to make CI faster.

## Verified commands
| Goal | Command |
|---|---|
| **Full gate — run once per BLOCK, at the end, not per commit** | `bash scripts/release_preflight.sh` |
| **The push gate — ~45s on a quiet box** (measured 14 September 2026; much slower usually means `/tmp` filling up, see `config-and-conventions.md` §9), the frontend suite ~36s of it. Everything except the two that need a Next production build, a browser or the backend suite, and the heavy set; the frontend type-check runs here. **It prints its own tally** (`N of M stage(s)`) and names every stage it did not run; read the tally, because stages sit behind conditions and counting the script does not reproduce a run. This is what the pre-push hook invokes | `bash scripts/release_preflight.sh --quick` |
| Fast gate for the local loop ONLY (skips unchanged legs **and the heavy set**, then prints a `NOT RUN` block naming every check it did not measure) | `bash scripts/release_preflight.sh --fast` |
| Quality-only subset (no policy/deploy checks) | `make gate` |
| Backend deps + migrate + init | `make setup-backend` |
| Backend dev server | `cd backend && uv run uvicorn app.main:app --reload --host 127.0.0.1` |
| Backend lint / types / tests | `cd backend && uv run ruff check . && uv run mypy app && uv run pytest -q` |
| Single pytest file | `cd backend && uv run pytest tests/test_engine.py -q` |
| Only the tests a change not yet on main can reach (the Stop hook's run; prints what it chose and why, the whole suite on any doubt; `--dry-run` only prints) | `python3 scripts/run_changed_tests.py [--backend] [--frontend]` |
| Alembic upgrade / heads / new revision | `cd backend && uv run alembic upgrade head` · `alembic heads` · `alembic revision -m "…"` |
| Rotate SECRET_KEY (re-encrypt at-rest secrets), as the service user | `cd backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.rotate_secret --auto` |
| Reset operator 2FA (drop to setup wizard) | `cd backend && uv run python -m scripts.reset_2fa` |
| Mint a one-time reset link's token (hosting side; `revoke` ends them) | `cd backend && uv run python -m scripts.password_reset_token issue --scope password` |
| Re-file payments OUT sitting in an income category (dry run; `--apply` backs up first) | `cd backend && uv run python -m scripts.fix_income_sign_rows` |
| Give a hand-kept pot back the move a pending row still holds after the sync hid it behind its booking before #1566 (dry run lists the rows; `--apply <id> …` backs up first and repairs only the rows named; run before the next one) | `cd backend && uv run python -m scripts.fix_pending_pot_moves` |
| Give a hand-kept pot back the move of a row marked no transfer before #1609 (dry run; `--apply` backs up first) | `cd backend && uv run python -m scripts.fix_no_transfer_pot_moves` |
| Take the transfer mark off rows an earlier run marked on an own account's name beside a stranger's IBAN, before #1625 (dry run; `--apply` backs up first, `--undo` reverses) | `cd backend && uv run python -m scripts.fix_external_iban_transfers` |
| Undo a statement import that ran twice — keeps the copy carrying your work, hides the other, gives the survivor the parsed name; reversibly (dry run; `--apply` backs up first, `--undo` reverses, names included) | `cd backend && uv run python -m scripts.undo_duplicate_import` |
| Key statement rows that predate the re-import key, from the original file (dry run; `--apply` backs up first; never inserts, never overwrites) | `cd backend && uv run python -m scripts.stamp_source_line_hashes <file> --account <id>` |
| Close the past budget months a close left open before #1659, oldest first, never the running month (dry run; `--apply` backs up first and stops at the first refusal) | `cd backend && uv run python -m scripts.close_stuck_months` |
| Restore the backend dev tools after a deploy pruned them | `cd backend && uv sync --extra dev --frozen` |
| Frontend deps | `make setup-frontend` |
| Frontend dev server | `cd frontend && npm run dev` |
| Frontend checks | `cd frontend && npm run lint && npm run format:check && npm run type-check && npm run test && npm run i18n:check` |
| Frontend production build (2 GB RAM floor) | `cd frontend && npm run build` |
| Restart services | `sudo systemctl restart balance.service balance-frontend.service` |
| Post-deploy smoke test (public origin) | `bash scripts/smoke_public.sh` (or `make smoke-public`) |

**Frontend code changes go live via `install.sh` / `apply_update.sh` (they build once), NOT a
bare `systemctl restart`.** Backend-only changes: a bare restart suffices. New backend deps use
`uv add` (never raw `pip`); the runner is `uv`.

## Architecture map
- **Backend** `backend/app`: FastAPI factory `main.py`; `api/v1/endpoints/*` routes inject
  `Depends(get_db)` from `api/deps.py`; `services/*` = business logic (sync, transfer_matcher,
  categorization, `assistant` + `assistant_agent`, reports, forecast, …); `models/*`
  (SQLAlchemy 2.0 async, `Mapped[...]`); `schemas/*` (Pydantic v2); `core/{config,database,
  timezone,redaction,constants}.py`. SQLite (WAL) via `aiosqlite` + Alembic (`alembic/versions/`).
  Routes commit manually (`db.commit()`); date logic uses `today_local()` (Europe/Amsterdam),
  never `date.today()`. Displayed version is git-derived (see backend-architecture).
- **Frontend** `frontend/src`: Next.js 16 App Router (`app/`); `components/` incl. `dashboard/`
  and a phone-only `mobile/` shell; `hooks/use-api.ts` (TanStack Query); `lib/{api,types,utils}.ts`;
  22-locale i18n in `lib/i18n/messages/`. Tailwind, `darkMode:"class"` semantic tokens.
- Services: `balance.service` (:8000, user `balance`; its start writes `backend/.env.frontend`
  from `.env` — `core/frontend_env.py`) + `balance-frontend.service` (:3000, user
  `balance-frontend`; one port answers HTTPS, plain HTTP to loopback and trusted proxies, a 308 to
  everyone else — `frontend/lib/tls-listener.mjs`; the demo on :3001 the same) +
  `balance-tls-renew.timer` (renews the dashboard's certificate; the local CA lives in
  `/etc/balance/tls/`, made by `scripts/local_tls.sh`).
- **The hosting side is NOT here** (10 October 2026). Balance Cloud — the Swarm stacks, the tenant
  image, the operator scripts and the control dashboard — lives in its own repository,
  `meetbalance-app/balance-cloud`, which is private and stays private; this one becomes public.
  This tree holds no file of it, and `scripts/check_no_cloud_files.py` refuses one coming back: a
  path under one of the four hosting locations it lists, and under any name a line that names the
  cluster (the scale-to-zero plugin, a swarm node, the tenant data share, the swarm registry, a
  tenant stack). The app-side half of cloud support — one setting that means "cloud tenant", proxy
  trust, operator-only system routes refusing — is ordinary work in this repository (#2208).

## Where the details live — read the matching file BEFORE touching an area
| Working on… | Read |
|---|---|
| DB/sessions, sync flow, net worth, transfer matcher, categorisation, migrations, demo mode | `docs/rules/backend-architecture.md` |
| Dashboard, budgets/envelopes, alerts, notifications, forecast, investments/assets, subscriptions, reconciliation, PWA | `docs/rules/dashboard-and-features.md` |
| The AI copilot (local + cloud engines), insights, LLM providers, privacy, eval gate | `docs/rules/copilot.md` |
| Frontend conventions, theme, branding, DateInput, mobile shell, i18n workflow | `docs/rules/frontend.md` |
| Design tokens, palette, contrast/CVD numbers, the amount-sign rule, audited design decisions | `docs/rules/design-system.md` |
| Bank-statement import, reports, report builder, headless PDF renderer | `docs/rules/import-and-reports.md` |
| The report builder's accepted deviations — her register is the ONE source (v4.4, A1–A36, numbers never reassigned); the repo cites it by number and holds no copy | her package's `SPEC/afwijkingen.json` (outside the repo — `frontend/harness/design/bronnen.mjs` reads it from the SPEC root of `refHtml` in `local.config.json`); who cites which number: `docs/rules/import-and-reports.md` |
| Auth, sessions, 2FA/WebAuthn, security headers, hardening, the two service users, local HTTPS | `docs/rules/security.md` (HTTPS for operators: `docs/self-hosting/expose.md`) |
| Enable Banking / PSD2 AIS integration | `docs/rules/enable-banking.md` + `docs/enable-banking-api.md` |
| Tests, config/env vars, coding conventions, commit & branch style, verifying merges | `docs/rules/config-and-conventions.md` |
| **How a claim about this repo is made safe** — measuring, assertions that cannot fail, working on the tree, long runs, acceptance sentences | `docs/rules/working-practice.md` |
| Known deferred decisions (incl. money-as-Float, superseded by ADR-0045) | `docs/rules/deferred-issues.md` |
| Checking a build against a delivered design — **run the design harness, never ask whether it looks right** | `frontend/harness/design/README.md` |

`docs/ARCHITECTURE.md` has the high-level architecture + settled decisions.

## When compacting this conversation, preserve
the list of modified files, the verification commands + their last output, and any unresolved
questions.
