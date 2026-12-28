# Backend architecture, data & migrations

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

## 3. Repository layout

```
/opt/balance/
├── backend/
│   ├── app/
│   │   ├── api/v1/endpoints/         # FastAPI routes (accounts, transactions, sync, …)
│   │   ├── api/deps.py               # get_db dependency — ALWAYS use this in routes
│   │   ├── core/{config,database,constants,timezone}.py
│   │   ├── models/                   # SQLAlchemy 2.0 declarative (Mapped[...])
│   │   ├── schemas/                  # Pydantic v2 (BaseModel)
│   │   ├── services/                 # Business logic (sync, matcher, categorization, EB-client)
│   │   └── main.py                   # FastAPI factory + middleware + scheduler
│   ├── alembic/versions/             # Migrations (001-049 legacy + dated YYYYMMDD_*)
│   ├── tests/                        # pytest, conftest forces in-memory DB
│   ├── scripts/                      # init_db, normalize_ibans, reset_manual_balances, restore_drill
│   └── data/                         # balance.db + eb_session.json (legacy fallback)
├── frontend/
│   ├── src/app/                      # Next.js App Router pages
│   ├── src/components/dashboard/     # KPI hero, charts, transaction table, etc.
│   ├── src/hooks/use-api.ts          # All react-query hooks
│   └── src/lib/{api,types,utils}.ts
├── docs/
│   └── enable-banking-api.md         # Full AIS API reference (see docs/rules/enable-banking.md)
└── CLAUDE.md                         # Agent rule index (this doc: docs/rules/backend-architecture.md)
```

**`backend/data/` has one resolver** (#1155): `config.data_dir()` returns `BALANCE_DATA_DIR` or
`backend/data`, and everything that writes derives from it — the attachments and certificate
roots, the database default, the Enable Banking session file, the report archive and share-mock
defaults, the structured log (`logging.default_log_file()`), the update status file, the
capability probe's write target, the backup drill's fallback root and the landing server's pid
file (#1596). It exists because each of
those spelled `BASE_DIR / "data"` for itself, and a second backend started from the same checkout
with only `DATABASE_URL` overridden (a review stack on :8010, as root) took over the live
service's log file. The legacy roots (`LEGACY_*`) stay `BASE_DIR`-relative: read for relocation,
never written. The env-backup ring follows `.env`, not this. `test_data_dir_resolver.py` sweeps
`app/` for the old spelling in code and allows it in the resolver alone;
`scripts/check_data_dir_owner.py` reads the same variable.

---

### Version (automatic)

- `app/core/version.py::resolve_app_version(base)` derives the displayed version from git with
  **git-describe semantics: a tag is the source of truth.** Three shapes:
  - on an exact tag → `0.3.0`
  - ahead of a tag → `0.3.0+7.gade5093` (drift in build metadata, which semver ignores)
  - no tag at all → `0.2.152+1a92fc7d`, the pre-tag shape, so nothing changed before the
    first tag is cut. `.dirty` goes in the build metadata, never as a fourth dot-part.

  Only `v[0-9]*` tags count, so a codename or marker tag cannot become the version. Cached per
  process; falls back to the static `APP_VERSION` when git is unavailable (release tarball).
  Every caller goes through `current_version()`; nothing spells out the base itself.
  Used in `main.py` (FastAPI `version=` + `/health`) and `GET /system/version`.
- **The build's own identity** (#3037) is separate from that version and never read from git:
  `core/version.build_identity()` returns `BALANCE_BUILD_COMMIT` (a 7-40 hex sha, served as its
  first 12) and `BALANCE_BUILD_DATE` (an ISO 8601 date or date-time), both set by the image build
  (`ENV` from a build `ARG`), each `"unknown"` when absent or of another shape, so nothing else is
  echoed. `GET /api/version` serves exactly that pair, open like `/health` but under `/api` so the
  frontend proxies it, and outside `/api/v1` and its gate: `{"commit": "9a6e4ee8", "built_at":
  "2026-11-21T10:15:00Z"}`.
  To bump MAJOR/MINOR before the first tag, change `APP_VERSION` in `app/core/version.py`;
  after it, cut the tag. **It is not a setting and must not become one again:** it was a
  `Settings` field until 5 September 2026, so it came from `backend/.env` — written on install
  day, never rewritten by an update — and the release that bumped the base reached this repo
  and no running box. A production install measured that day reported `0.1.640+596186cb.dirty`,
  its commit count and hash exactly right and its base two releases stale.

  **Why it is not the commit count any more:** the patch field used to be
  `git rev-list --count HEAD`, so a box 152 commits in reported `0.2.152` while `APP_VERSION`
  said `0.2.0`. `GET /system/update/check` compares the latest GitHub tag against the running
  version, and no tag can outrank a number that grows with every commit — `v0.2.1` is *older*
  than `0.2.152`. The in-app updater was therefore inert by construction: permanently "up to
  date", including when it was not. `backend/tests/test_version_scheme.py` drives real git
  repositories (not mocks of `git`) and its end-to-end case fails against the old derivation.
  The check asks GitHub in a thread (`asyncio.to_thread`, #2021): its blocking `urlopen` ran on
  the event loop and held every other request for as long as GitHub took, up to five seconds.
  It asks the GitHub repository `origin` names (`core/version.origin_slug`, read as
  `apply_update.sh`'s `release_slug` reads it, #2224), because the button's update takes the
  newest release tag of origin: on a fork the card offers the fork's release. A credential in an
  https origin (`https://user:token@github.com/…`) is read past, in both readers (#2237). An origin
  on another host, a local mirror or none at all is asked nothing and offers nothing, and the answer
  says `can_check: false`, which the card shows as "cannot see whether a newer version is out"
  rather than reading as up to date (#2237). So does a 404 or 401 from GitHub, which is how it
  answers a private repository asked without its credential (or a repository with no release yet);
  the card's sentence names neither cause, so it holds for all of them (#2263).

- `_parse_semver` in `api/v1/endpoints/system.py` returns `None` for anything that is not a
  version, instead of coercing unparseable parts to `0`. `(0, 0, 0)` is the LOWEST version, so a
  build id like `build-1785136920077` — the per-build cache-buster Next writes, which is not a
  version and must never be read as one — taken as the running version would have made every
  release look newer. Both sides must parse before an update is
  announced.

### Database / sessions

- **A small pool of connections to the database file** (#2087, the owner's decision of 6 October
  2026). Every new SQLite connection parses the whole schema on its first statement (178,542
  characters with the 67 money triggers, 12.4 ms on a full ledger), and the `NullPool` this replaced
  opened two per authenticated read, three for the envelopes. `core/database.py::build_engine` keeps
  six open (the six a browser sends at once) and opens more for a larger burst, closing those on
  return, so no request ever waits for a connection. Every connection keeps the pragmas the connect
  listener sets; every checkout starts at the 15-second lock budget again, because a best-effort
  commit shortens it for one statement (`_restore_busy_budget`). Measured in-process on the Dutch
  demo household, 47 first-load dashboard reads six at a time: 90 connections opened per page
  before, 0 after. **Whatever replaces the file disposes the pool first**, or a pooled connection
  keeps reading the old one: the restore (`system.py::restore_backup`) closes its own session and
  disposes before the swap and again after it. `:memory:` keeps `NullPool` (each connection its
  own empty database, which the suite relies on), and so does the demo backend, whose file the main
  backend's seed replaces from another process every night. **A connection on which any statement's
  execute raised is replaced when it comes back** (`_note_failed_statement`,
  `_replace_after_failed_statement`) — a held lock, a duplicate, or a parameter the driver cannot bind
  (an integer past 64 bits, which the API fuzz sends on every run): the failed statement stays on its
  sqlite3 cursor in the exception's reference cycle, and the
  garbage collector finalises it on the event loop's thread, which takes the connection's mutex. A
  pooled connection's worker thread holds that mutex while it waits for the write lock, so the whole
  loop stood still for the rest of a 15-second wait, the coroutine holding the lock could not commit,
  and every waiting writer answered 500 "database is locked" (the API fuzz of stop 16). Tests:
  `test_the_pool_keeps_connections_between_reads.py`, `test_a_restore_keeps_signed_out_devices_out.py`,
  `test_a_failed_statement_cannot_stall_the_server.py`.
- **JSON in SQL reads alike on SQLite and PostgreSQL (#2966).** A field inside a JSON column is
  SQLAlchemy's operator, `column["key"].as_string()` or `column[("a", "b")]` (`json_extract` on SQLite,
  `->>`/`#>>` on PostgreSQL); an array's length, its elements and a whole number under a key are
  `core/sql_functions.py`'s `json_array_size`, `json_elements`, `json_text_elements` and `json_integer`,
  which read a value that is no array as empty on both. `func.json_extract`, `json_each`, `json_type` and
  `json_array_length` are SQLite's own and stay out of readers (`tests/test_json_readers_on_every_database.py`
  runs each reader on both). Still SQLite's own, so not yet on PostgreSQL: `strftime` month labels,
  `julianday` and `datetime(...)` day arithmetic, the registered `unicode_lower`, `json_tree` (the
  activity log's detail search, the category move's count of split parts), the forced re-sync's
  `json_type(raw_payload)` delete check in `sync_service`, the `json_valid` CHECK constraints, and the
  `bank_pending` and money-twin triggers (on PostgreSQL `bank_pending` stays false and no `*_minor` twin
  is derived). ADR-0002 rules PostgreSQL out, so these wait for that decision to be revisited.
- **What every request passes, paid once per part of the first screen (#2696)**: the bundle sends each
  of its 22 parts through the whole application, so a cost per request is paid 22 times there. The
  request id, the security headers and the access log are plain ASGI middlewares in `main.py`, in the
  order the `@app.middleware("http")` functions had (Starlette's BaseHTTPMiddleware gave each layer a
  task group and two memory streams per request, about 0.3 ms of the event loop each); only the
  `/metrics` bearer check is one still. `Account.booked_while_open()` and
  `Account.booking_counts_in_totals()` build their clause once (`_BUILT_CLAUSES`, about 0.9 ms a build,
  some twenty a first screen): a clause is immutable, so every statement may hold the same one; one asked
  through an alias of `Account` is built for that alias each time. `tests/test_first_screen_overhead.py`.
- **The first screen's memos keep until a write, not for ten minutes (#2827, F2)**: the recurring
  detection's cache and the questions strip's memo are filed under the database's write stamp
  (`core/write_stamp.py`, installed on every engine `build_engine` makes for a file). The stamp moves
  on every commit of this process that wrote — every statement the engine runs is read for its verb,
  ORM, Core and raw SQL alike — except a write only to a table no memo reads (the session touch's `auth_sessions`);
  and on every commit another connection made, which a connection of its own per file sees in
  `PRAGMA data_version`: each of the process's own writing commits is bracketed (the watch read
  before it under the write lock and after it, the committing connection's own data_version too), so
  only what the bracket accounts for is taken as its own, and a file put in the database's place
  counts too. The process's own brackets run one at a time (`_Watch.bracket`, #2973): two own
  commits at once (two parts of one bundle touching the session) each took the other's for another
  program's, moved `foreign` twice and made every memo stale; measured, 2 of 8 cold 5-year first
  screens worked the questions memo out twice (5.7-5.8 s against 2.8-3.5 s). Traced after both
  fixes, 10 cold starts: no move of `foreign` past the start's first commit, each memo built once.
  An async engine commits on the event loop's thread (aiosqlite inside SQLAlchemy's greenlet), and
  the bracket hands the loop on at each round trip, so there the lock is an `asyncio.Lock` of the
  loop, waited for with `await_only`: a thread lock held across those round trips stopped the loop
  for good when a second commit came in on it. A synchronous engine takes a thread lock; the two
  kinds do not wait for each other and are counted as before, `foreign` at worst. A connection at
  its commit already holds SQLite's write lock, so no wait is for SQLite. `memo_stamp` reads the
  stamp under the same loop lock: read between a commit and its bracket's last read, it took that
  commit for another program's and the bracket counted it again. A session holding a write it has not committed neither reads a memo nor files one
  (its mark comes off inside the bracket, so a commit cancelled while it waits keeps it, #2997), and
  nor does a connection on another file than the watch's (#2997): a restore swaps the file while a
  request holds a connection the pool's dispose cannot close, which still reads the old file, and its
  memo was filed under the stamp the watch had moved for the new one. Each connection notes the file
  it opened (the path's identity before and after the open, unknown when they differ), compared
  under the watch's lock where the stamp is read. A
  database in memory (the suite) is not watched and keeps the ten minutes. Before, every first read
  after ten idle minutes worked both out again: +1.8 s on the first screen of an invented 5-year
  ledger. Test: `test_memos_keep_through_idle.py`. Where the clock still rules, the writes that
  change what the detector reads clear its cache too: a sync, an import, an account's hide, a
  category's edit (an exclusion from cash flow, #1714) and a pin set or taken away, which the
  detector reads (#2826, APP-1; `test_a_category_edit_or_a_pin_reaches_safe_to_spend_at_once.py`).
- **The first screen's memos are worked out once (#2973)**: five of the first screen's parts read
  three memos (`services/first_screen_memos.READERS`): the recurring detection's default entry (alerts,
  insights, the health score), its entry with loan payments (Safe to spend) and the questions strip's
  open questions. A cold process holds none, and the bundle runs a few parts at once, so two parts
  that missed the same entry worked it out side by side. `first_screen_memos.filling()` works the three
  out at once, each on a session of its own, through the memo functions themselves, so each is filed
  under its own key and write stamp; a second caller gets the running fill, not a new one, and a fill
  under the database, stamp and day of the last one that ended without a failure reads only the stamp
  (a warm bundle pays about 4 ms of CPU for the check, within the noise). The bundle starts it when a
  reader is among its parts and holds only those parts until it ends; the other parts run meanwhile.
  AND AT THE START (#2973): the lifespan starts the fill as it ends, and the route warm-up waits for it
  (`main._warm_route_names(after=…)`, at most its 10 s), because a start has idle time before a page
  asks: the check that marks the process ready and a page that waits for it come first. A first screen
  that arrives after the fill reads its memos; one that arrives during it waits for the same fill, as
  before. What it costs: the fill holds the loop for stretches (up to 0.7 s on an invented 5-year
  ledger: under uvicorn a sign-in sent straight after the first `/health` answered 0.2 s later on the
  demo and 0.7 s later on that ledger, which kept the fill out of the start before), so a request that
  lands in one answers later, and a sign-in's write makes the memos it filed stale (a signed-in read
  writes only the session touch, which no memo reads). Measured on a saturated box (load 24-36 on 16
  cores, so every figure is about twice a quiet box's), fresh processes, main and this alternated, 12
  starts each, the first screen's 22 reads as one bundle, median (p95): sent 1 s after
  `/auth/status`, it answered in 1.88 (2.42) to 1.69 (2.05) s on the demo and 4.72 (5.42) to 2.90
  (3.33) s on the 5-year ledger, paired 0.17 and 1.81 s sooner; sent straight after it, 2.42 (3.29)
  to 1.98 (2.71) s and 5.57 (6.05) to 5.48 (6.14) s. `/auth/status` straight after the start 0.06-0.07
  to 0.10-0.24 s; the import and the lifespan unchanged. On a box at load 8-12, before the stamp-read
  fix above, sent 1 s after: 1.26 to 0.99 s and 2.86 to 1.81 s. Every figure of the bundle, first and
  second, equal to main's on both ledgers. Without the bracket fixes above (`write_stamp`), a quarter
  of the 5-year starts with the bundle sent at once took 5.1-5.9 s.
  A reader that stops waiting never cancels a
  fill: one cancelled mid-query has its connection torn down under the pool, so the shutdown waits for
  a running fill (`settled()`) just before it disposes the engine. A database the stamp cannot watch (in
  memory, the suite) is not filled, asked without a connection (`write_stamp.watches`), and a fill that
  fails is logged by its exception's name and leaves each part to work its memo out, as before. Tests:
  `test_a_cold_start_answers_sooner.py` (the start hands its fill to the warm-up, which builds no route
  until it ends, or until 10 s), `test_first_screen_memos_filled_once.py`, which also holds the list of readers to the parts that
  look a memo up.
- **The net-worth walk reads one row a day (#2696)**: `net_worth_history.load_holdings` without
  `walk_to` (the trend, the health score's four months, the reports, the insights page) read every
  booking of every account, oldest first, and the walk then summed them per currency. It now reads
  each day's bookings of a currency summed in SQL, in whole minor units, with a `None` move beside the
  sum when one of them has no twin, because the walk only ever cuts between two days (`walked_on`
  bisects on the day): every figure stays the one the rows gave. The pot's moves made by the transfer
  pass are read without an `ORDER BY` and sorted in Python: ordered by the day, the planner walked
  the whole table by its date index to find a pot's few rows. On an invented 5-year ledger (26,000
  rows) `load_history` went from about 190 ms to 67 ms warm, and the first screen reads it twice.
  Test: `test_the_walk_reads_a_row_a_day.py` compares every holding, on every day, with the same
  holding given its bookings one row each. In the same first screen the unusual-expense insight
  (`insights._large_unusual`) takes its median and MAD from the sorted whole minor units (`_middle`,
  the distances doubled, since the median is a whole number or a half) instead of sorting
  `Fraction`s, and its rows already in the base skip `fx.to_base`'s division by one; the same
  fractions come out (`test_large_unusual_reads_the_same_middle.py`).
- **Test override target**: `app.api.deps.get_db` — **not** `app.core.database.get_db`.
  Routes in `app/api/v1/endpoints/*` inject `Depends(get_db)` from `deps.py`.
  Mocking the wrong one never yields a valid test DB.
- **Tests force** `DATABASE_URL=sqlite+aiosqlite:///:memory:` in
  `backend/tests/conftest.py` and fail hard if settings resolve to something else.
- **Test session store file**: `eb_session.json` in the per-worker pytest sandbox (`_SANDBOX` in
  `backend/tests/conftest.py`), with the other paths the suite writes; nothing under
  `backend/tests/fixtures/` is written at run time.
- **Commits are manual**: routes using `get_db` must call `db.commit()` themselves after
  writes; otherwise FastAPI rolls back the transaction at request end.
  This once caused invisible reconnect bugs.
- **READ THE VALUES YOU NEED BEFORE THE WRITE ATTEMPT, NOT AFTER.** A rollback expires **every**
  instance in the session. `expire_on_commit=False` (set in `core/database.py`) does not protect
  you: it governs the COMMIT path only. So any attribute read *after* a write that might fail is
  a lazy load on an async session — `MissingGreenlet`, a raw 500, on a request whose answer was
  already computable. It is invisible in normal testing because the happy path never rolls back.

  Four cases, same shape:

  | where | the read that broke | fix |
  |---|---|---|
  | `auth_service` session touch (#403) | `user.username` read after the touch commit, in `auth_status` | capture the user's values before the touch (`1c1408e9`) |
  | the same touch, in the sessions routes (#403) | `user.id` in `list_sessions`, `row.id` in `revoke_one_session`, after a revoke already committed | the user's id held before the touch; the path's id instead of the row's |
  | `budgets._board` (#421) | `row.category.id` in the serialize loop, after the board commit | build `items` first, commit last |
  | `categorization.get_categorization_policy` (#421) | the whole response, built off the policy row the commit was persisting | build the response object, then commit |

  This is not only about `commit_best_effort`: it applies to any `db.commit()` that can raise,
  and to every `db.rollback()`. If the answer depends on ORM instances, materialize it first.

- **The rule is enforced, not just written down**: `scripts/check_read_before_write.py` (preflight
  stage *backend: read-before-write*, and a CI step) re-runs the covering tests with every
  best-effort commit forced onto its skip path, so the defect raises by itself. Static detection
  was rejected deliberately — deciding whether a name still refers to a live ORM instance means
  following assignments through helpers, and every approximation either misses the real cases or
  buries them in safe ones. The gate also **fails when a call site has no covering test**, so a
  new best-effort write cannot enter the tree with its skip path unmeasured. Its allowlist
  (`ALLOWLIST` in that script) is for tests that genuinely depend on the write landing; it must
  stay tiny, because a growing one means the code is being worked around.

- **The planner's statistics are read whole** (#1524). Every connection sets
  `analysis_limit = 400` (`core/database.py`), so a `PRAGMA optimize` stays cheap; the weekly
  `_scheduled_db_vacuum` runs its ANALYZE with `analysis_limit = 0`, and the start runs one full
  ANALYZE when `ix_transactions_duplicate_of_id`'s stat is missing or far below rows ÷ distinct
  values (`_duplicate_index_stat_is_sampled` — no marker says a stat was sampled, so it is
  measured). A sampled stat read that index as a few hundred rows per value while the column is
  NULL on nearly every row; SQLite treats `duplicate_of_id IS NULL` as an equality, believed it,
  and walked every month query through that index instead of the date index — the heavy
  dashboard calls were 3–7× slower on production (25 September 2026). A full ANALYZE costs
  0.35–0.65 s on a 140 MB database. **The same full ANALYZE runs when the merchant list has grown
  past its stat** (`_alias_stat_lags_the_rows`: `merchant_aliases` holds more than twice the rows
  its stat was taken on, and at least 1,000 more), at start and again at the end of the places
  job: a new install's first start analyses a handful of aliases and the places fixture loads some
  200,000 aliases seconds later, so until the weekly job the planner walked the whole alias table for every
  name lookup (`search_string IN (...)`, 20–40 ms each, several per dashboard load). Measured on
  the Dutch demo household with the places loaded, the 37 reads of one dashboard load one after
  another: SQL 0.48 to 0.28 s, the reads 1.28 to 1.08 s, the same 659 statements and every body
  equal but its `computed_at`; in a browser on a box at load 9–10, last data on the first load
  after a start 2.31 to 2.13 s (median of 3 starts), later loads 1.75 to 1.67 s
  (`test_planner_stats_are_full.py`).

- **Case folds in SQL as it does in Python: `unicode_lower()`** (#1969). SQLite's own `lower()`
  folds ASCII only, so one counterparty's rows, compared with Python's `str.lower`, missed "MÜLLER
  DROGERIE": its page was a 404 and the copilot said nothing was spent there. Every connection
  registers `unicode_lower` (`core/sql_functions.py`, NFC and Python's `str.casefold`,
  deterministic; no settings, since a CI check imports `demo_data` without them): the app's engine and the scripts
  that reuse its pragma listener, the suite's engine (`tests/conftest.py`) and each demo household's
  (`demo_data`), each asked by `tests/test_unicode_lower_on_every_engine.py`, so the suite cannot
  pass on a function the app lacks. `counterparty_conditions`, the selection summary's count of
  counterparties ("ÉCOLE LYON" and "école lyon" are one, #2149) and the copilot's lookup of the name
  a reader typed fold through it, every category, account and merchant name its answers, tools and
  actions look up included (#2108), and so do the Shops screen's search (`/system/merchants/search`:
  'ölwechsel' finds 'Ölwechsel') and the copilot's memory, which keeps the oldest of a fact stored in
  two cases rather than a second copy (#2149); the built-in `lower()` stays as it is for the queries
  and old migrations that read it. **The Python side folds through the same function**
  (`sql_functions.unicode_fold`, #2173): `str.lower` wrote a Greek final sigma apart ('ΟΔΥΣ' did
  not find 'ΟΔΥΣΣΕΑΣ'), and without NFC a name stored decomposed ('Ö' as O and a combining mark)
  was another text than the one typed, and a second counterparty in the selection's count. Every
  comparison with `unicode_lower` folds its typed side with `unicode_fold`, the transaction search,
  its suggestions, the Shops search, the memory, the copilot's names, the activity and archive
  searches included: a `str.lower` on the typed side misses 'Straße', which the column side folds
  to 'strasse'. A Python function per row costs about 50 ms more than the built-in over
  200,000 rows.

- **Reader preferences** (`reader_preferences`, migration `c4a81e7d5b62`) hold the choices that
  belong to the reader rather than to one browser: the board layout, Zen, locale, theme, recent
  categories, two dismissed notices and the saved transaction filters. Key/value, no `user_id`
  (single-user by design, and `recurring_tab_overrides` — the closest precedent — carries none
  either). The value is **opaque to the server**: its shape belongs to the frontend, and typing
  it here would be a second definition of something only the frontend changes. An **allowlist**
  of keys plus a 64 KiB cap live in `app/models/reader_preference.py`, beside the reasoning for
  where the line runs; the reasoning itself is in `docs/rules/frontend.md`. `GET /preferences`
  returns the whole set in one request because every screen wants all of it at first paint.
  A hard category delete does read two of them (`category_holders.release_category`, #1587): it
  takes the id out of `categorize.recent`, and empties its slot in `insights.row`, whose places the
  Insights page keeps (an unknown slot is filled where it stands).

### Sync flow (`app/services/sync_service.py::sync_all_accounts`)

**`is_active` is the bank's word, `hidden_by_user` the reader's (#579).** The sync sets
`is_active = True` for every account the bank returns, unconditionally — so hiding, which wrote
`is_active = False`, never survived the next run. Hiding writes `hidden_by_user` now, which the sync
never touches; `GET /accounts` filters on both and lists the hidden ones only with
`include_hidden=true`, for the panel's hidden-accounts section. `test_account_hidden_by_user.py`
replays the sync's assignment between two reads.

**Every total reads both, through one predicate (#1621).** `Account.counts_in_totals()` — active
and not hidden — is the set `GET /accounts` lists and the set every figure that filters on accounts
adds up: net worth (`account_balances`; `net_worth_history` for a past day and its entry markers),
the buffer, Ready to assign (`budget_rollover`), the cashflow scope (`_eb_account_ids` and its copy
in `report_scope`), the balance statement, currency exposure, the savings goals, and the
low-balance, card-sign and card-settlement alerts. Before, only the list read `hidden_by_user`, so
the panel said 1,000 where net worth said 6,000. **Its bookings count nowhere either** (the owner's
ruling of 27 September 2026): the readers that take bookings from every account ask
`Account.booking_counts_in_totals()`, the same predicate from the booking's side (so an inactive
account's bookings leave them too, as they had left the cashflow scope) — the envelopes'
`_cashflow_spend_filters` (the board, its alerts, the copilot's category answers), the recurring
detector (the subscriptions and fixed costs, their totals, the bills Safe to spend and the forecast
take off) with the subscription-anomaly alert, the report's `spend` and `activity` scopes (top
merchants, in a report and in the copilot), one counterparty's page and the copilot's answers about
it (`counterparty_conditions`; the page still opens, its figures at zero, when every row is hidden),
the salary day and the salary warning (`salary_cycle`, `get_insights`), recurring income, the
forecast's income categories (`detect_income_categories`), a trip on
Insights, the copilot's `transactions` tool, and the two floors that say where the ledger begins
(`first_month_with_data`, the category ribbon's `_first_observed_month`). A booking on no account
stays; only the transaction list still shows a hidden account's rows, and the list's own
subscription and fixed-cost flags on them are still judged over every account, pins included
(`_refresh_flags` asks the detector with `every_account=True` for those rows alone, while a row in
view is judged on the accounts that count). Kept on purpose:
the transaction list's own reads (its summary, search, export and `/transactions/date-range`), the
queues that act on a row (Questions, duplicate suspects), and transfer pairing — a hidden account
stays the reader's own, so transfers to and from it stay internal (`own_account_ibans`,
`transfer_matcher`, the reconciliation and its loose-leg alert) and the sync keeps its rows and
balance history. A hide or a restore clears the detector's ten-minute cache, as a sync does. A
stored net-worth snapshot is never rewritten, so the days recorded before a hide keep the account.
`test_a_hidden_account_counts_in_no_total.py` holds one ledger against every account reader,
`test_a_hidden_accounts_bookings_count_nowhere.py` one case per booking reader.

**Closed and left out (#1078, F21 and F41; migration `c4e81d2b7a90`).** Two more words of the
reader's, beside hiding, and `GET /accounts` keeps listing both (only a hidden account leaves the
list). `counts_in = false` leaves an account out of every figure on every day, exactly as a hidden
one: `Account.counts_while_open()` (active, not hidden, counted in) is the set some figure counts,
and `counts_in_totals()` is that set less a closed account. `closed_on` is the last day it was open,
never after today (a later day is refused with 422): it counts up to and including that day and in nothing
after it. So today's figures leave it out (`counts_in_totals`), its bookings count up to that day
(`Account.booked_while_open()`, inside `booking_counts_in_totals` and beside the cashflow scope's
list, which holds a closed account: `_eb_account_ids` and `report_scope._payment_account_ids` read
`counts_while_open`, and `_external_cashflow_filter` and the `cashflow` scope add the clause; the
scope's names, which a report cover prints, leave out one closed before the first day the block
reads, `build_scope(period_from=…)`, #2172: its comparison window's start when it compares, never
for age of money, and the cover takes the longest list of its blocks; its rows stay as they were), and
the history holds it on the days up to it (`Holding.closed_on`, `Holding.open_on`: a calculated day,
a late entry and a past month's Ready to assign after it leave it out, and a stored day after it
that counted it is read less its walk, as for a hidden account). A stored day up to it written in
the period out the close opened (the one still open), the close's own day (its snapshot is written
at 23:55) and every day a closing day moved later reaches, gets it back at its walk on that day, as
a late entry (`History.missed_then`, #2164,
`test_a_closing_day_moved_later_puts_the_account_back.py`); a day of an earlier period out, hidden,
left out or closed before a reopen, is read as written. Both changes open a period out
(`AccountHidePeriod`), since both take it out of `counts_in_totals`. No sync reads a closed account:
`sync_all_accounts` asks the bank neither its balance nor its bookings, `_upsert_accounts` writes no
balance on it, SimpleFIN's `_write` takes nothing from its answer, and a reload
(`force_sync_account`) is refused with 409. The one-sided transfer pass marks a bank row after the
day that names a closed hand-kept account as a transfer, and moves its balance by none (#2172). Nor
does a booking dated after the day land on it (#2172): a row typed by hand there, or a re-type that
moves one there, is refused with 409; an import leaves such rows out and names them (the reviewed
import by statement line, `after_closing_day` and its lines, which the done panel counts; the
one-step route among its row errors). A reopen clears the day, and every figure counts it again.
`test_a_closed_or_left_out_account_in_every_figure.py` holds one ledger against every figure path,
`test_a_closed_account_is_not_synced.py` the sync.

1. For each `enable_banking_sessions` row with status `AUTHORIZED`:
   1. `GET /sessions/{id}` → check status, skip if not AUTHORIZED (#1972; the status went unread,
      and a revoked consent's first page was booked as "interrupted mid-pagination" on every
      run): each of its accounts is noted `session_expired: consent for <bank> is <status>, not
      AUTHORIZED; link the bank again`, as a session past its `valid_until` is (#1043). Both kinds
      are noted after the account upsert, in process memory that the rollback after a failing
      account does not reach (#2101), and skip an account a live session brought this run (a
      re-link that kept the old session open for another account, #1177), which synced. The day an
      ended session was first seen so counts towards the header's expiry as a lapsed session's
      date does: the header says expired and "Bank connection disconnected" goes out once for it,
      not once a run. That day is stored (`sync_history.first_seen_ended`, `sync.ended_on` in
      `app_settings`, committed before the accounts are asked, so the rollback after an account
      that fails cannot take it back) while the session is, and so is what each notice went out
      for (#1973): a
      restart announces nothing again. An answer without a status is not taken for an ended one, and a refused refresh is
      logged and the accounts are still asked (#1698).
   2. Per account uid:
      1. `GET /accounts/{uid}/balances` → pick the best-ranked balance type, closing and interim booked before available (#1612) → upsert `Account.balance`.
         An entry stored without an IBAN is resolved through `GET /accounts/{uid}/details`, and
         what that returned is written back onto the session entry (#1176).
      2. `GET /accounts/{uid}/transactions?date_from=...` → loop with `continuation_key` → upsert per `entry_reference`.
         **One backfill, then incremental (#1184):** the first run of an account asks for the
         configured window (`auto` = ten years; the bank delivers what it has); every later run
         asks from the latest local booking minus `TRANSACTION_SYNC_OVERLAP_DAYS` — the latest
         synced row the bank booked, on or before today (`same_booking.latest_booked`): a
         hand-typed or imported row, a scheduled or pending one and a row dated ahead do not count,
         since one standing order dated ahead used to move the window past every booking since the
         last sync, which was then never fetched; an account holding no such row yet is asked
         for the whole window again, which costs pages and misses nothing — or from the
         oldest synced row the bank has not booked yet when that is earlier and at most 89 days
         back (#1606, `same_booking.oldest_unbooked`), so a hold released after newer bookings
         moved the overlap past it is still seen to go. There is no
         "backfill again while local history is younger than the window" — a bank that delivers
         eighteen months could never satisfy that, so every run was a full history. A wider window
         on demand is the force resync with a date. A repeated row keeps its `category_id`; the
         provider sends none, and the merge used to wipe it until the categorisation phase.
         **A repeated row is not counted as new either (#1390).** `_upsert_transactions` returns
         only the rows it did not have before the call; a row the bank sends again is merged,
         changed or not, and not counted. The overlap re-reads the last week on every run, so
         counting every merged row made each sync report that whole week as new, the same number
         run after run. The count is `SyncStatus.transactions_synced` (the progress line and the
         `sync.ran` activity detail `transactions`) and the force resync's `inserted`; a
         statement import already counted only the rows it wrote. A row with no `id`,
         `entry_reference` or `transaction_id` is skipped with a warning that names the account
         and nothing of the row, and counted (#1972; it was the one skip nothing counted): a
         listing with one is not taken as read in full. A row without a readable amount (none at
         all, null, not a number, not finite; `_amount_of`) or without a date it can be filed on
         is skipped and counted (#1776; an absent amount used to read as 0.0 and was written as a
         booking of nothing): a stored row under its id is
         noted as listed, a listing with one is not taken as read in full, and the account's
         note is `transactions_missing: the bank sent N transaction(s) without a readable
         amount or date and M transaction(s) without an id; they were not written.` (each half
         only when its count is not zero), a count and nothing of the rows. A gap or a cap the
         listing left (#1711) leads the same note and the rows follow after "Also," (#1972: the
         gap used to push the count out of it). A gap is stored per account and noted by every
         run and at the start until a listing read in full from its first day fetches it, or a
         statement import covers its days, under the id the row keeps, so a re-link keeps it too;
         a note of the stored gap alone is no `sync:account` alert (#1988; `enable-banking.md`).
         Under the uid of the session that listed the account THIS run — not `Account.id`, which
         is the uid of the session that first created the row (#1103; a re-link issues a new uid).
         `_upsert_accounts` fills that map (`live_uids`); it matches a row by id, then IBAN, then —
         for an account without one, such as PayPal — by `identification_hash` through the stored
         session entries (#1179), so a re-link never makes a second row.
         **The same booking under a second key (#1455).** `_upsert_transactions` notes what the
         pages delivered (`same_booking.SyncArrivals`: every row's date, and the new booked ones),
         and before the checkpoint commit `reconcile_sync_arrivals` settles, on every run, the cases
         the bank's id cannot see. **A row the bank has not booked (#1606)**, `status` `PDNG` or
         `HOLD` in the stored payload, that the bank no longer lists, dated inside the window it was
         asked about, is hidden. A visible synced booking replaces it when one matches, whichever run
         brought it: same currency and direction, within the duplicate band or a fifth of the
         pending amount (a tip, a card payment abroad), within the pending window of
         `same_booking.py`, the same counterparty (`counterparty_similarity`; a name of fewer than
         four letters and digits, such as KFC or H&M, counts too, read whole: the same, or the
         other's leading whole word or words, never the start of a longer word, and a single letter
         only the same, #2825 IMP-6), one to one, the nearest amount first, and a
         booking that replaced a pending row once replaces no other. The pending row is marked
         `duplicate_of_id` → the booking, which takes over the reader's category with its "don't
         remember", note, tags, label, "left out of totals", transfer mark, a split of the same
         amount and the receipts attached to it (#1980; the two marks only onto a booking the
         reader did not file by hand, #1742: they
         overwrote such a filing; a booking that so keeps no transfer mark takes no move either,
         and the pending row gives its move back), and the move the pending row made on a hand-kept account
         (`transfer_matcher.hand_over_move`, #1566: one payment moves a pot once, and restoring the
         pending row puts a row back, not a second move; a booking the pass already moved the pot
         for, listed a run before the pending row went, keeps its own move, and the pending row
         gives its move back). With no booking to replace it (a released hold, a reservation booked
         for far less) it is hidden as its own survivor, and only when the pages were read in full,
         never after a cut at a cap; it gives back what it moved on a hand-kept account (#1566).
         `_balance_sync_context.hidden_by_sync` in the payload (`settled`, `lapsed`)
         says the sync did it: the Hidden tab names such a row *no longer listed by your bank*, a
         row the reader puts back is left alone, and a row the bank lists again stands again, with
         the move it gave back. A
         pending row the bank still lists is a payment of its own, and so is one the reader edited:
         the upsert skips a booked row the reader edited but notes it as listed. A row the reader
         filed while its stored payload is still pending is not frozen (IMP-4): its listing under
         the same id writes the bank's amount, dates and status, and keeps the reader's category,
         override, lock, note and label, and its split as typed (booked for another amount, its
         parts no longer add up to it and the rest shows as a remainder, as on a pending row with
         only a split; `_hand_over` carries a split to a new-id booking only at the same amount);
         frozen, it kept the pending amount and stood as
         unbooked, taken off the booked balance again for 89 days. A `RJCT` or `CNCL` row, a payment the bank did
         not carry out, is never written; a row stored under its id goes unlisted and is hidden the
         same way. And a new booked row that
         is probably an imported or hand-typed row already there is marked as its duplicate (only
         `imp_`/`manual_` rows are candidates, inside the days the pages cover, and one a synced
         booking already points at stays taken). A booking marked so that took a pending row over
         hands what it took on to the row that stays, the reader's work and the receipts (#1980,
         by the same rules), and the move with the transfer mark when the mark went over, but
         never to a row the reader typed (#1388); else it gives the move back, as a merge does
         (#1566). The count is `SyncStatus.marked_duplicate` and the
         `sync.ran` activity detail; the force resync runs the same; the sync still deletes nothing.
      3. Checkpoint per account (plan item 3.5). `Account.last_synced` is written HERE, inside
         the same transaction as the pages (#1093) — never when the bank merely listed the
         account: a failed account keeps the stamp it had, a new one that fails stays NULL, and
         the `/metrics` freshness gauge reads `sync_history.last_success_at`, with this column as its floor (#1296).
      4. Error in one account → log in `_account_errors[uid]`, continue (plan item 3.6).
2. `match_internal_transfers()` (internal transfer detection).
3. `recategorize_all()` over **what the run touched** (#1188): the rows whose `updated_at` is at
   or after the run's start plus the rows without a category — never the whole table, unless a
   rule save ran out of time and owes it a pass (`categorization.rows_to_refile`, #2025; the same
   in the SimpleFIN sync's `_categorise`). The memory bootstrap, the recurring flags and the
   subscription profiles follow the same set; a run that brought nothing and owes no pass skips
   all four and says so. The ML model retrains through
   `categorization_ml.retrain_if_new_feedback` — hand-filed rows with feedback since the model
   file, twenty or more (owner, 21 September 2026; it was fifty) — the gate the weekly job uses; a
   retrain that happened is followed by one full pass. The gate counts the rows the fit reads
   (`_TRAINING_ROWS`), each once (#1780): it counted feedback rows, and twenty of them on fewer
   than twenty trainable rows started a fit at every sync that trained nothing and was still
   recorded as a `ModelTrainingRun`. Hand-filed rows in ONE category are a run that trains
   nothing too, like fewer than twenty: the logistic regression refuses a single class, and
   raised from the fit it stopped *Re-sort* before the transfers and the categories.
   Measured before: nineteen seconds of bank work, then five minutes over rows that already stood.
4. `record_net_worth_snapshot()` with `today_local()` (the installation's timezone, #1799).
5. **"Last" is the last sync that succeeded, from the ledger (#1296) — one function for every
   reader.** `services/sync_history.last_success_at` is the newest `sync.ran` activity row that
   fetched at least one account (one `MAX`, so no number of newer rounds hides it), with the active
   accounts' `MAX(last_synced)` as a floor only on an install that ever held an Enable Banking
   session (a seeded ledger's stamps are not a sync that happened), returned as aware UTC so the
   browser reads it in its own clock. `GET /sync/status` (`last_success_at`), `GET /health`
   (`sync.last_sync_at`), the `balance_bank_sync_last_success_timestamp` gauge and the start-up
   seed of the in-process `_last_sync_at` all read it; `/sync/status` adds
   `last_attempt_failed_at` / `last_attempt_error`, the newest failed round after that success.
   Both sync paths write their round through `sync_history.record_sync_outcome`: a round that
   synced no account while an Enable Banking session exists is `sync.failed` (the owner's rule —
   `sync_all_accounts` returns rather than raises when every account fails) unless the reader closed
   every account a bank brought, which leaves the round none to read (`only_closed_accounts`,
   #2172): that round ran, and moves no "Last". A scheduled round
   that found a manual one holding the slot writes nothing. The activity-log prune keeps the newest
   success past its thirty days, so neither a quiet month nor a disconnect turns "Last" back into
   "never". The in-process `_last_sync_at` advances only on a round that synced at least one
   account. The screen, the header and the system row read `last_success_at`; the dashboard
   refresh keeps watching `last_sync_at`; the scheduler's catch-up (`sync_first_run`) keeps
   `MAX(last_synced)`, because it asks when an account was last fetched, not whether a round
   succeeded. Why one function answers it: ADR-0044.

### SimpleFIN Bridge (`services/simplefin.py`, `services/simplefin_sync.py`, #1795)

The bank connection for the US and Canada, with the reader's own SimpleFIN Bridge subscription:
Balance holds no SimpleFIN account. `simplefin.py` is the protocol and nothing of the ledger
(claim, `GET /accounts?version=2`, the answer as data; security in `security.md`);
`simplefin_sync.py` is the stored access and the round that uses it; `endpoints/simplefin.py`
answers `/simplefin/status`, `/connect`, `/sync`, `/accounts/{id}/link` and `DELETE /simplefin`, all
404 in the demo.

- **Storage without a migration.** One connection per installation, in `app_settings`: the access
  URL encrypted under a key of its own (`simplefin.access_url`, #1998, re-encrypted by the key
  rotation; `connect` checks, claims and writes under one lock, so two at once spend one token),
  and a plain JSON state
  (`simplefin.state`): the connect time, the schedule's hour and minute, how far the history was
  read and how many older windows in a row came back empty (five end it, #2754), the requests of the last 24 hours, the bridge's last errors, and which local account is
  which SimpleFIN account. An account's id is a UUID derived from the SimpleFIN account id
  (`local_account_id`), and it stands in `iban` too, the shape a provider uid has, which every
  screen prints as no account number. A transaction's id is `sfin_` and the SimpleFIN id; its
  payload keeps the row as sent under `simplefin`. Disconnecting deletes both rows and keeps the
  accounts and transactions; while connected, `list-sessions` does not list its accounts as a lost
  consent.
- **A manual account taken over (#1838).** A statement imported into a manual account before the
  connection stays an account of its own, and there is no IBAN to join it on. The reader links the
  two (`POST /simplefin/accounts/{id}/link`, `link_manual_account`): the SimpleFIN account takes
  over the manual account's id, as `_upsert_accounts` keeps the existing row with an equal IBAN, so
  everything that names the manual account stays; the SimpleFIN account's transactions, balance
  history (its day wins a day both hold), adjustments and import runs move to it, its row goes,
  and the survivor is a synced account with the bank's balance and its day (no adjustment row: the
  savings pace would count it as money arriving). Its bookings then go through the sync's door
  (`same_booking.probable_duplicates`, origin sync): a copy of a statement row is marked its
  duplicate, frees the partner the transfer pass gave it and gives back a pot move, as a merge
  does, and the transfer pass and the net-worth snapshot run after. The reader's choice wins
  (#2001): what they put on the copy goes to the statement's row (`same_booking._hand_over`: the
  category with its lock, a note, tags, their name for the party, a row left out of the totals,
  their transfer mark, a split), a pair they named by hand moves to that row rather than being
  freed, and a transfer mark of theirs that goes over takes the copy's pot move with it
  (`hand_over_move`), because the pass moves no pot for a row the reader marked. A copy they said
  is no transfer (a category, or the mark taken off) takes the pass's mark, its pair and its pot
  move off the statement's row as well, as saying it of that row does (#1609), so the row that
  stays is never filed under a category and a transfer at once. The copy stays in
  view when that pair would meet a row already paired, marked or filed by hand, as it does when
  hiding it would take a hand-kept loan into credit (#1574). One transaction, in the one sync slot;
  only a manual account in the same currency (422 otherwise), once (409). The link is a third
  `app_settings` row, `simplefin.links` ({SimpleFIN id: local id}), which `_write` reads for every
  account and which a disconnect keeps, so a reconnect writes to the same account rather than
  colliding on the `sfin_` ids and building a second one.
  `tests/test_simplefin_link_manual_account.py`.
- **The same paths as Enable Banking.** A round reads everything first, then writes: accounts
  through `sync_service._upsert_accounts` (the balance a float, ADR-0003 until ADR-0045 converts it; the currency per account;
  a currency given by URL is skipped), then `balance_as_of` set to the local day of SimpleFIN's
  `balance-date` (an account whose `balance` does not read keeps its figure and its day, noted
  `balance_unavailable: no readable amount in the answer at <UTC minute>` as Enable Banking's,
  #1983), and a kind the shared seeding did not find seeded from an American name
  (`checking`, `debt`, `broker`; source `name`); rows through `_upsert_transactions` (`pending` is
  `PDNG`, a booked row `BOOK`, the day the local day of `posted`, or of `transacted_at` while not
  posted, and a stamp exactly at 00:00 UTC the date it names, which on an American clock is still
  the evening before, #2273), `same_booking.reconcile_sync_arrivals` per account (a bridge error on the account means
  the listing is not taken as full), then the net-worth snapshot, the transfer matcher and the
  categorisation of what the round touched. It holds the one sync slot (`reserve_sync_run`), so it
  never runs beside an Enable Banking sync, and it writes the activity log through
  `record_sync_outcome`.
- **Within SimpleFIN's limits.** A scheduled job, `simplefin_sync`, every six hours from an hour
  and a minute chosen at connect (`CronTrigger`, parked by its prerequisite while nothing is
  connected or SimpleFIN refused the access; never registered in the demo). One request for the
  recent window (the last end minus five days, back to the oldest row the bank has not booked, at
  most 90 days, ending a day ahead), then, until the history is complete, up to eight older 90-day
  windows per round, stopping after five empty windows in a row (`EMPTY_WINDOWS_TO_STOP`, counted
  across rounds in the state's `history_empty`, #2754) or where the history setting ends; an older
  window SimpleFIN refused is the status's last error until the next round, which asks for it
  again (#2001); an older window answered with an `errlist` entry is no empty window either: it is
  not counted, the history stays before it and its days are not taken as asked about, so the next
  round asks for it again (#2270). The last end moves only when every account came back in full: one request
  covers them all, so an account that failed or that the bridge reported incomplete, and every
  account after an `errlist` entry that names no connection and no account, is asked about again
  from the same day; so is a connection whose `errlist` entry comes back without its accounts
  (#2273), whose accounts stay the ones the sync names, with their institution and the error as
  their note, until the bridge lists them again or stops naming the connection. Every request of the last 24 hours is counted, and a round that would pass 20
  does not start (`429` on the button). The header's "Sync now" (`POST /sync/trigger`) runs the
  SimpleFIN round in its reserved slot when no Enable Banking session exists, and after the Enable
  Banking round when both do.
- **Refusals.** A 403 at the claim is `simplefin.token_claimed` (the token may have leaked); a 403
  at `/accounts` stores the refusal in the state, stops the job and the button, and dispatches the
  bank-disconnect notification once. `errlist` entries become account notes (`transactions_missing`
  for `act.missingdata`, `session_expired` for `con.auth`, else `provider_error`) and the status's
  error list. An account in a unit that is no ISO currency code is not synced, and the status's
  error list names it (`simplefin.not_a_currency`, #2001); it holds no window back.
  `tests/test_simplefin_sync.py`, `tests/test_simplefin_client.py`.

### A job whose prerequisite is missing is parked, not removed

Fourteen of the registrations need something configured before they can do anything: a linked bank
(`sync_all_accounts`, `daily_token_expiry_check`), a SimpleFIN access SimpleFIN has not refused
(`simplefin_sync`), an active crypto wallet (the four-hourly rate
refresh and the wallet sync), a foreign currency (`daily_fx_refresh`), a notification channel (the
two digests), a channel or a push subscription (the three daily alert checks, which push as
well since #1628), somewhere to deliver an alert, a report
subscription, a receipt. `_JOB_PREREQUISITE` in `main.py` pairs each job with the name of what it
needs, `job_prerequisites()` answers all of them in one session with seven `LIMIT 1` reads, and
`arm_conditional_jobs()` pauses the ones whose answer is False.

**Paused, not unregistered, and that is the whole design.** A paused APScheduler job has no next
fire time — measured against a real scheduler: a one-second interval parked for three seconds never
fired, and resuming recomputed the next run from *now* rather than owing a backlog. The
registration therefore stays the one definition of each job's trigger, which unregistering would
force to be written twice.

**What it is worth, measured on 16 September 2026, and it is not memory or CPU.** All twenty-eight
registrations together cost 0.22 s of CPU a day, and the hourly re-check costs 0.19 s — so this
change spends slightly more CPU than it saves, and both figures are noise beside the 144 s a day
uvicorn's own 0.1 s tick already costs. What it removes is what the jobs did *around* the wake-up:
36 CoinGecko calls a week on a box with no wallet, 44 sync tracebacks a week on one with an app-id
and no linked bank, and dispatch attempts to notification channels that do not exist.

`_scheduled_job_arming` re-reads the prerequisites every hour, so linking a bank or connecting a
channel arms its jobs without a restart; it logs only when the set changes. `reschedule_sync_job()`
re-parks the sync job after rescheduling it, because computing a new trigger un-pauses a job.
Connecting or disconnecting SimpleFIN re-arms its job at once (`rearm_simplefin_job`), on the slot
the connect chose. `test_scheduler_job_arming.py` holds the four properties: a fresh install parks all fourteen, an
arriving prerequisite arms them, a prerequisite that cannot be read leaves everything armed, and a
second pass changes nothing.

### Scheduler clock offset (`app/core/schedule_offset.py`, #1123)

Every install runs the same APScheduler table in `main.py` — six daily jobs between 08:00 and
08:30, the report send at 08:10 that starts a Chromium, the backup at 02:30, four prunes on Sunday
night. In Balance Cloud N containers on one server share one clock, so **every cron registration
goes through `_cron(hour, minute, …)`**, which adds the instance's offset with hour overflow, and
every `IntervalTrigger` carries the same spread as `jitter`. The offset is `crc32(INSTANCE_ID) % 30`
minutes — stable across restarts, so a customer gets the report at the same minute every day —
or `SCHEDULE_OFFSET_MINUTES` when set; empty `INSTANCE_ID` is offset 0 and a self-hosted box keeps
every time it has today. `daily_net_worth_snapshot` (23:55) takes the offset **backward**: the
snapshot carries the day as its key and may not stamp tomorrow; `cron_at` refuses any other job
that would cross midnight forward rather than let it move a day. **That midnight is the
installation's (#1631, #1799):** the day the snapshot stamps is `today_local()`'s — on the host's
clock a UTC box ran it after midnight in Amsterdam (01:55 in summer, 00:55 in winter), and every row
held the previous day's close. A `CronTrigger` instance keeps the zone it was built with
(`tzlocal`'s when none is passed), so a `timezone` on the scheduler would not have reached it.
`monthly_envelope_close` (00:30 on the 1st) needs the same (#1648): it closes the month before the
one `today_local()` is in, and on a host ahead of Amsterdam 00:30 on the host's 1st was still the
month's last day in Amsterdam. **Since #1799 every trigger `cron_at` builds is on `local_tz()`**,
the installation's timezone: a job whose dates were counted in one zone while its hour came from
the host's ran on two clocks (the 08:10 report of a New York installation on a UTC box went out at
04:10 there). A change of zone in Settings moves the running jobs at once:
`main.reschedule_to_installation_zone()` rebuilds each cron trigger with the same fields on the new
zone, through `modify_job` for a parked job so it stays parked. `test_schedule_offset.py`
holds the trigger arithmetic, the snapshot on a UTC host after 23:30 UTC, the close on hosts in
Istanbul and Tokyo (its trigger evaluated from the lifespan's source, and the month it hands
`close_month` at the moment it fires), and, by the source of `main.py`, that no job is registered
around the helper.

**The bank sync's first run comes from the ledger, not from the clock (#1112).** An
`IntervalTrigger` counts from process start, so a box that restarts more often than every
`SYNC_INTERVAL_HOURS` would never sync by itself. `sync_first_run` in `main.py` derives the first
run from `MAX(Account.last_synced)`: overdue → sixty seconds after boot plus the instance offset;
not yet due → `last_synced + interval`; nothing ever synced → the trigger's own clock, since the
link flow syncs on its callback. The value is passed as `next_run_time` only when there is one —
`next_run_time=None` would pause the job. `test_sync_first_run.py` holds the arithmetic and the
ledger read. The crypto sync still counts from start.

**The interval is the one chosen in Settings, after a restart too (#1630).** `SYNC_INTERVAL_HOURS`
is DB-managed, and `settings` in `main.py` is one object built at import from `.env` and the
defaults, before the lifespan loads the `app_settings` overrides. The job was built from it, so
every restart put the sync back on the `.env` value while the panel, which reads `get_settings()`,
showed the stored one. The lifespan now reads the interval from `get_settings()` after the load,
and reads no DB-managed key off the import-time object from there on; a change while the backend
runs reaches the job through `reschedule_sync_job()`. `test_sync_interval_after_restart.py` finds
what the trigger, the first run and the phase are handed in the lifespan's syntax tree, evaluates
it after a stored 24 is loaded, and holds that rule.

**A calendar job whose time passed while the instance was not running runs once after the start
(`services/job_catch_up.py`).** The scheduler keeps no job store, so a start plans every cron job
forward from now: an instance that is stopped most of the day (a hosted one that sleeps, a box off
at night) skipped the 08:00 alert mail, the Monday digest and the Sunday prunes for good. Each job in
the catch-up list now records when it BEGINS a run, before its own work (an `app_settings` row
`scheduler.last_run.<job id>`, ISO UTC; the settings layer loads only its managed keys, so no
migration). `prepare` wraps the jobs and writes a first record for a job without one before
`scheduler.start()`; `plan`, after the arming and on the records as they are then, moves each job
whose trigger fell due after its record to its slot in the first five minutes
(`modify_job(next_run_time=…)`: the same job, so `max_instances=1` holds and `/api/cloud/background`
reports it as due until it ran). Never twice for one due time: a run serves every due time before its
recorded start; a job whose regular run is due within the catch-up window is left to it; a start without a
record catches nothing up (an update sends no burst); a parked job stays parked and its record moves
to its last due time, so arming it later owes nothing. **The notices** (`NOTICES`: the alert mail,
the bill and budget checks, the weekly digest, the monthly report keep no "already told" state)
skip a run that begins less than twelve hours after their last, so a catch-up at 07:32 and the
regular 08:00 do not both go out; the large-debit check and the report subscriptions keep their own.
The net-worth snapshot catches up as TODAY's observation and never writes the missed day
(`history_health`). Not caught up, each with its reason in the module's not-caught-up list: the daily backup and the
restore drill (a copy right after an update or restore would rotate a good one out), the month close
and the OCR backfill (every start runs them already), the demo reset and the SimpleFIN sync (not a
calendar job). A restore of an older copy brings older records back, so the next start may catch a
job up once more. `test_job_catch_up.py` holds that every cron job of the lifespan is in one of the
two lists, the order of the calls in the lifespan, `missed` and `last_due` on the installation's
clock across a DST change, and the decisions and the run wrapper against a real (paused) scheduler
and the test database.

### The installation's country and timezone (`app/core/region.py`, #1799)

An installation has a **country** (ISO 3166-1 alpha-2) and a **timezone** (IANA): the DB-managed
settings `INSTALLATION_COUNTRY` and `INSTALLATION_TIMEZONE` (managed from the dashboard, `settings_store`),
chosen at the first start (the setup form writes them once the session exists) and in Settings →
Country and time zone, through `GET/PUT /api/v1/region` (`endpoints/region.py`; an unknown country
or zone is a 422; `GET /region/options` lists both). An installation that never chose reads NL and
Europe/Amsterdam — what the code assumed before — and `chosen` stays false until a country is
stated, which keeps the browser's notation exactly as it was (below).

**The timezone** is read, never held: `core/timezone.local_tz()` reads the setting on each call,
and `now_local()`, `today_local()` and `local_date_of()` follow it; the module constant it replaces
froze the zone into every module that imported it. Every scheduled cron job runs on it
(`cron_at`, above) and a change moves the running jobs without a restart. Stamp columns are naive
UTC; the few that were written as naive local wall time next to them (manual-asset `last_valued`
and valuation `created_at`, the copilot's conversations, the crypto wallet's `last_synced_at`) are
naive UTC since, and the host-clock `datetime.now()` of the backup names and the model's
`trained_at` read the installation's clock or UTC. The PDF renderer and the mail's period line get
the zone by name, and the country with it.

**The country** decides, each in one place: the price index Insights corrects with
(`services/price_index.py`: CBS for the Netherlands, BLS CPI-U for the United States, the ONS CPI for
the United Kingdom and Statistics Canada's for Canada (#1833), Eurostat HICP for the other countries
it publishes one for; none elsewhere, and the page says so), the home
country a card payment abroad is measured against (`questions.home_country_codes`, the country's
alpha-3 and alpha-2 as a bank writes them), the currency a new account, asset or investment starts
in when none is given (`region.default_currency`, the country's CLDR currency — never the base
currency, never an existing row), which bank connection is offered (`region.bank_route`: Enable
Banking in the EEA and the UK, SimpleFIN Bridge in the US and Canada, #1795, statement import
elsewhere; served on `/region` and read by every screen that offers a connection — `useBankRoute`,
and `bankLinkHref` for a button that points at one: Enable Banking's settings, SimpleFIN Bridge's,
or `/transactions?import=1`, which opens the statement import, #1832), the country Enable Banking's
bank list opens on (`region.enable_banking_country`), the order a CSV's dates such as 09/10/2026
are read in where the file does not say, and a receipt's always (`region.date_order`, #1831 and for
receipts #1904: month first in the countries
CLDR writes a short date `M/d/yy`, none where it writes the year first, day first elsewhere; a
hand-kept set in `region.py`, as the table below has no date patterns) and which regional
categorisation data is loaded beside the Dutch lists (`region.categorisation_region`, #1798: the
American categories, merchant list and words in the United States and Canada — see
"The American variant" under Categorisation). The table behind them —
alpha-3, currency, first day of the week for 250 countries — ships as `app/data/countries.json`,
built from Unicode CLDR by `backend/scripts/build_country_table.py`, which also writes the browser's list
of codes (`frontend/src/lib/countries.ts`); nothing reaches the network at run time.

**Notation follows the country, the language chooses the words** (the owner, 30 September 2026):
`frontend/src/lib/installation-region.ts` holds the country and zone the backend served (mirrored
for the first paint), and `i18n/runtime.getActiveBcp47()` — the tag every number and date formatter
uses — is the language written in the country (`intlTagFor`: the pair where CLDR knows it, else the
country's own locale). `getActiveLanguageTag()` keeps the reader's language for the words the
platform writes (a country's name, "yesterday", the language of a report or a digest). The first
day of a week comes from `Intl.Locale#getWeekInfo()`, or from the backend's CLDR table where the
browser has none. Until a country is chosen the language's own tag writes as before.
Tests: `test_installation_region.py`, `test_price_index_per_country.py`, `test_country_table.py`,
`test_check_fixed_zone.py`, `installation-region.test.ts`, `onboarding-card-bank-route.test.tsx`,
`bank-route.test.ts`, `transaction-table-import-link.test.tsx`.

### The installation's base currency (`services/base_currency.py`, #1851, ADR-0045)

Every figure that folds amounts together, and every figure stored as one, is in the installation's
**base currency**: the `app_settings` row `BASE_CURRENCY` (#1847), read by `fx.get_base_currency`.
**At the first start it follows the country** (`base_currency.base_for_country`): the country's
currency when the ECB publishes a reference rate for it (the ECB-quoted set in `fx`, the 29 currencies of its
feed on 30 September 2026), otherwise EUR. The setup form writes the country once the session
exists, and `PUT /region` with a new country writes the base with it while the ledger is empty
(`follow_country`); a base named outright (`base_currency` on the same `PUT`) wins over the
country's. **A currency the ECB does not quote is refused** with 422 and the reason (`choose`):
every conversion runs through the ECB's quotes. **It is fixed once the ledger has data**
(`ledger_has_data`: one row of an account, a transaction, a manual asset, an investment or a
crypto wallet, hidden or inactive ones included, or since #1999 a stored figure in the base that
holds money (ADR-0045 decision 6): a net-worth snapshot, an envelope, a manual envelope posting, a
category's monthly budget or target. Rules and settings do not count, nor a category without a
budget, nor the night's snapshot of an empty ledger, which is zero; a fresh install's seeded
budgets are cleared by migration `b3f6d21c8a47`, and the tests of a first start ask for the
`fresh_installation` fixture, since the suite's default categories carry budgets): a
change is then a 409 with the reason, and a new country leaves the base. An existing installation
got the row EUR from #1847's migration and, having data, keeps it. `GET /region` answers
`base_currency` and `base_currency_fixed`; `GET /region/options` lists `base_currencies` and each
country's `base_currency`. Settings → Country and time zone shows it as a third row: a select while
the ledger is empty, one read-only line once it is fixed.
**The browser reads it from `/region`** (`installation-region.getBaseCurrency`): every formatter
given no currency writes the base. `GET /system/fx/rates` serves the rates as units of the base
per unit (each stored rate divided by the base's own; a euro base divides by 1.0); since #1850 the
browser converts nothing with them, it names a currency without one beside a dash. `fx_health.foreign_currencies_held` counts the base's own
rate as needed when the base is not the euro and anything is held, an active crypto wallet included:
its coins are priced in euros and valued in the base at the base's quote (#1849).
**The American demo household is an installation in the United States**: country US, base USD,
its budgets, targets, envelopes, savings goal and net-worth moments stored in dollars; the Dutch one
states EUR. `test_the_american_demo_shows_no_euro.py` walks what the dashboard, the budgets board,
Insights and the report builder read from it and fails on an EUR or a € it does not list; what it
lists (`_LEFT`) belongs to #1849 and #1850. Tests: `test_base_currency_per_installation.py`,
`base-currency.test.ts`, `region.test.tsx`, `setup-form-region.test.tsx`; the browser walk is
`frontend/e2e/us-demo-no-euro.spec.ts`, against a demo frontend (`PLAYWRIGHT_DEMO_URL`).
**The API names the base (#1850, `schemas/base_currency.py`).** An answer with a base amount
carries `base_currency`, filled by its endpoint from `fx.get_base_currency` (never a default):
`DashboardSummary`, `SafeToSpend` (whose own `currency` now says the base too), the envelope board,
`TransactionSummary`, the internal-transfer reconciliation, the annual report, and each item of the
currency-exposure, crypto-wallet, net-worth-history, savings-goal, income-source, category-trend
and insight-feed lists. The nine `_eur` fields are renamed — `balance_base` (exposure, wallets),
`amount_base`, `residual_base`, `total_abs_base`, `net_base`, and `value` on the investment
snapshots, which were in the holding's own currency and never in the base — and the old name is
still sent beside the new one, with the same value, up to and including v1.0.0 (one constant in
that module): `EurNamesKept`, a wrap serializer plus a JSON-schema hook that names the old property deprecated,
with that end, in the OpenAPI snapshot. A request still takes `value_eur` (each renamed field's
`validation_alias`, which is also how `from_attributes` reads the `balance_eur` and `value_eur`
columns). The contract step (#1852) deletes the mixin and the aliases. The money figures stay JSON
numbers (`test_base_currency_in_the_api.py` holds the phone shortcuts' to it).
**And each figure is in the base it names (#1849).** Four float paths still converted with
`fx.to_eur` under a `_base` name or beside the base: the transaction summary, the currency exposure,
the insight feed's large debit and merchant spike, and a past month's Ready to assign (its walk,
then a float face of `Holding`). Each now converts per currency into the base and needs no rate for the
base's own rows: the transaction summary sums the twins per currency and converts each total once
(`fx.sum_to_base`, exact since #1849), and a row without its twin withholds the total it falls in,
named under no currency, as the account card's flows do (#2107); a currency without a rate is named
all the same, its rate asked of the code and not of the withheld total (#2148), and so on the accounts
panel's summary and an account's flows, which named it only beside a figure (#2167,
`test_a_rateless_currency_is_named_when_its_figure_is_withheld.py`); the exposure and the insight feed exactly since, each
currency's minor-unit total converted once (`exact_figures.conversion`; a large debit judged at its
exact value in the base, an average kept as a fraction), the exposure's `rate` the exact euros per
unit (`RateNumber`) and its `rate_is_fallback` true where the conversion withholds. An account in it
whose balance is no figure or whose code is no currency keeps its currency's row, `balance` and
`balance_base` both null (`test_dashboard_trends_in_the_base.py`); every sentence of the insight feed
writes the base's sign (`core/currency_sign.py`). The exposure cards on the desktop and the phone call a row
foreign when its currency is not its own `base_currency`, and so does the Customize dashboard list
that explains the card's absence; the desktop card dates and stale-checks the base's own rate
beside each row's, since a row on a base other than the euro is converted with both; and the
transaction list's foot writes its three figures in the base the summary names. `test_the_summary_exposure_insights_and_pool_are_in_the_base.py`
holds each on a euro and a dollar base.

### What stays fixed on purpose (#1799)

Every place the inventory of #1799 found either reads the setting (above) or is on this list, with
its reason. `scripts/check_fixed_zone.py` (preflight and CI) refuses a new `"Europe/Amsterdam"`
literal or a `ZoneInfo("…")` built from a literal anywhere in code but the setting's default
(`core/config.py`) and its copy for the browser's first paint (`installation-region.ts`).

**On a clock that is not the installation's:**

- **The ECB's publication clock** (`services/fx.py`): reference rates are published around 16:00
  CET on TARGET working days. That is the ECB's clock, not the reader's; how many publications a
  rate has missed is counted in the installation's days.
- **The systemd timers** (`balance-backup-offsite.timer` 05:00, `balance-backup-verify.timer` Monday
  04:30, `balance-tls-renew.timer` daily): systemd runs them on the host's own zone (`timedatectl`),
  and the installer does not set it. On a UTC host serving a New York installation the off-site
  copy runs at 01:00 there. The verification and the renewal count no day of the ledger. The
  off-site copy's prune does (#1908): it puts the host's date beside the installation's days in the
  copies' names, so a host more than five hours ahead of the installation deletes a copy a day
  early, and an installation 19 or more hours ahead of its host (New Zealand on an American host)
  keeps one a day late. `Environment=TZ=` with the installation's zone in the unit makes both count
  the same days (backup-and-recovery.md); a unit file is a STOP path.
- **Interval jobs and the one-shot start jobs** (the bank and crypto syncs, the hourly arming,
  `DateTrigger(datetime.now() + n seconds)`): a distance from a moment, with no hour in it.
- **`Investment.last_valued`** stays naive LOCAL wall time, written with `now_local()` (the
  installation's zone): its date is the valuation's day (`_promote` writes a valuation's own date
  into it at midnight, and `net_worth_history` and the report planner read `.date()`); as naive UTC
  a late-evening valuation, or a date written west of Greenwich, would move to another day.
- **Rows written before #1799** in the copilot's tables and a wallet's `last_synced_at` keep the
  local wall time they were written in; not rewritten (a sort order and a prune boundary off by at
  most two hours, and a wallet's next sync rewrites its stamp).
- **Tests and CI stay pinned to Amsterdam, the default**: `backend/tests/conftest.py`
  (`--travel-to`: noon in the installation's zone, the default), the fixtures that name Amsterdam's
  day, `.github/workflows/mutmut.yml`, `frontend/e2e/helpers/ledger.ts` (the E2E stack is an
  installation that never chose), `frontend/src/test/reader-clock.ts` and the example in
  `frontend/scripts/check-local-dates.mjs`.

**Dutch (or Enable-Banking-shaped) whatever the country:**

- **The statement readers** (`bank_importers.py`: ABN AMRO, ING, ICS and `parse_statement_amount`'s
  decimal comma; `statement_formats.py` ABN AMRO `:86:`; `sepa_remittance.py` Naam/Omschrijving/
  Kenmerk and BEA/GEA; `receipt_ocr.py` and `receipt_parser.py` Dutch months and "totaal"; the
  frontend's `transaction-parsing.ts`, `income-sources.tsx` and `import-file-support.ts`): they read
  what a Dutch bank or shop wrote, whatever the country of the installation. A file from elsewhere
  goes through the generic CSV reader, whose date formats try day-first before month-first
  (`_GENERIC_DATE_FORMATS`) — for a month-first country that is a proposed issue, not this one.
- **Dutch IBANs and bank codes** (`bank_importers._IBAN_RE`, the ICS settlement IBAN,
  `merchant_lookup`'s Adyen acquirer, `frontend/src/lib/iban.ts`'s bank register): facts about
  Dutch banks; any other IBAN is still read by the generic pattern.
- **The words the engine knows** (`categorization.py` DUO and salaris, `insights.py` vakantiegeld
  and the 13th month, `assistant.py`'s synonyms, the month words of `model_proposals.py` and
  `transaction_search.py`, `redaction.py`'s saldo/bedrag, `business_lexicon`, `recurring_expenses.py`'s
  providers, `merchant_lookup.py`'s payment channels and GEA/Geldmaat) and **the shipped merchants
  and categories** (the merchant fixture's default country, `curated_merchants.json`,
  `shipped_categories.py`, `train_places_model.py`): data that only adds. An installation in the
  United States or Canada loads the American variant BESIDE them (#1798, "The American variant"
  under Categorisation); the places model stays European for every country, and the places
  fixture is loaded per side of the ocean (#1871, "The places follow the country" below).
- **Addresses and names**: the Dutch postcode stripped by `geocoding.py` and `sync_extractors.py`,
  the titles and tussenvoegsels of `pseudonymise.py` — patterns in Dutch bank text that match
  nothing elsewhere. The "Land:" a Dutch bank writes on a card payment (`questions._LAND`).
- **`SALARY_DAY = 25`**: the fallback the salary cycle derives past (`SALARY_DAY_AUTO`), set by the
  reader.
- **Enable Banking's own pairs**: `/sync/connect`'s bare-call default (ABN AMRO in NL — a bank and
  its country; every screen sends both), `reconnect-bank.ts`'s NL for a session stored before its
  country was, ABN AMRO's NL in `bank-logo.tsx` and `accounts-panel.tsx` (the bank's own country),
  the OpenAPI examples in `schemas/sync.py`.
- **The base currency** — EUR with the ECB as its only source: the pivot of `fx` and `to_eur`, the
  `_eur` API fields, the TARGET calendar, the thresholds in euro (`LOW_BALANCE_THRESHOLD`,
  `LARGE_DEBIT_THRESHOLD`) and the landing's prices. Decided since:
  ADR-0045 gives each installation a base currency of its own, built in #1851 (above; the frontend
  formatters write it when given no currency); `scripts/check_base_currency_read.py` counts
  every `"EUR"` literal and every use of `fx`'s base-currency constant in `backend/app` and
  `frontend/src`, and every € inside a backend string that is not a docstring (#1875), and the
  count only falls. The places where the euro stays on purpose are that
  gate's list: the country table's last fallback (`core/region.py`), the region endpoint's
  examples, the Dutch demo household, Balance's own price at the payment provider, a receipt's
  € sign, the sign each currency is written with in an English sentence (`core/currency_sign.py`,
  which the Insights feed reads), and the money twins' triggers after a `create_all` (`models/money_minor_triggers.py`),
  which read a missing base-currency setting as the euro, as migration `4f7a2c9e1b85` does. The
  model columns' `default="EUR"` are the last fallback for an internal writer; every create route
  applies the country's currency first. `sync_service`'s `"EUR"` for an Enable Banking
  account that states no currency stays (a STOP path; the bank states it).
- **A report's language default** `"nl"` (`models/report_template.py`, `schemas/report_template.py`):
  a language, not a country, and the builder always sends the reader's.
- **`same_booking.py`'s "a bank holiday adds a day"**: a window, not a calendar (a STOP path).

### Net worth (single source of truth)

- `sync_service.compute_net_worth_eur(session)` is the **one** "net worth right now"
  formula: the balances of the accounts that count (`Account.counts_in_totals`: active and not
  hidden, #1621) + investments + crypto + manual assets − liabilities, each FX-converted. Both `record_net_worth_snapshot()` and the live read in
  `_dashboard_helpers._net_worth_as_of_in_base(today)` read its exact face
  (`net_worth.compute_net_worth_in_base`), so today's figure matches the historical snapshot series.
- **Exact, in the installation's base (#1849, ADR-0045).** `net_worth.compute_net_worth_in_base`
  and `account_balances.account_balances_in_base` read the money twins (`balance_minor`,
  `current_value_minor`, `balance_eur_minor`) and fold each step, and each half of the account
  split, through `fx.sum_to_base`: each currency's total converted and rounded once, into the base
  `fx.get_base_currency` reads, at quotes and coin prices read once. The total is the steps (the
  halves) added, which never rounds, so the trace and the split reconcile exactly; a currency held
  in two steps is rounded once in each, so a total can land a cent from the old float fold, which
  rounded nothing (measured with `money_parity`: on the American demo household the live net worth
  and the eight figures built on it, every step equal to the cent; on the Dutch one every figure
  equal). A wallet's stored value is in the base, as its twin is, and is added unconverted. A rate
  that is the inverse of no ECB quote has no exact figure and withholds its currency (#1848). Of the
  float faces only `compute_net_worth_traced` is left, for the sync's daily snapshot (#1852): the
  exact figure through `to_float_for_unconverted`, `None` where withheld; the walk's and the running
  balance's float views went when nothing called them.
  `test_net_worth_parity.py`, `test_account_balances_parity.py` and `test_card_balance_parity.py`
  hold the exact figures to the float fold, each with EUR and USD as the base (the
  `base_currency` fixture). **A past day folds the same steps (#1999):** `net_worth_history._counted`
  folds the accounts' savings half, the rest, and each other leg on its own, where it folded every
  leg at once and drew a change of a minor unit between a computed day and today; the statement of
  net worth spreads each step's figure over its lines (import-and-reports.md), so its assets less
  its liabilities are this figure (`test_net_worth_is_folded_one_way.py`).
- **A past day is `services/net_worth_history.py`'s answer** (#1559, ADR-0038), for every reader:
  `_net_worth_as_of_in_base`, `/dashboard/networth`, `/dashboard/net-worth-history`, Insights, the report
  builder's `net_worth_history` and the copilot's chart. A component counts from the first day its
  value is known (an account, linked or hand-kept, from the first of its first booking and, when
  the balance is the reader's, its creation or an earlier `balance_as_of`, and with neither from
  its first daily row written on that day itself, before its midnight in the installation's zone
  (#1983), else its creation — a bank's `balance_as_of` is
  only the last sync; an asset, a debt or an investment from its first dated value, a holding
  with none from its own figure's `last_valued`; a wallet never). An account is walked back from
  today's balance over the rows `moved_its_balance` keeps, and a hand-kept account also over the
  bank rows the one-sided transfer pass moved into it, `moved_manual_account_id`, so that money is
  not counted twice before the move. A booking in another currency than its account's ends the
  walk, here as in `backfill_account_balance_snapshots` and `account_balances.running_balances_exact`:
  nothing beyond it gets a figure (#1559). An account whose balance the bank states is corrected
  by the bank's own figures (#1635, ADR-0038): a day up to its newest booking that carries the
  balance the bank left after it (alone on its day, not pending, in its own currency) is walked
  from the first such balance on or after it instead of today's (what moved it after that
  balance, its bookings and the transfer pass's moves into it alike, is in no walk back from it:
  the one-day read sums both apart, dated the day after the anchor, #3036), and when its daily rows written
  on their own day stood still around most days its bookings moved it, it is not walked at all
  but counts its balance on every day it is known. A
  snapshot day is the snapshot plus the late entry — components created after it
  whose value on it was known, and `late_entry` says whether one was added (the summary's
  `net_worth_late_entry`, which the figure's panel reads). An account out of every total, hidden
  or switched off, leaves the stored snapshots recorded while it still counted (#1743, point 2;
  #1974): every period it counts in no total is kept (`account_hide_periods`, migration
  `77dbe0b419fe`), opened and closed by one `before_flush` listener on any change of
  `counts_in_totals`, the sync's included (`app/models/account_hide_period.py`), and while its
  period is open a stored day it counted in, from its creation on and inside no period, is read
  less the account's walk on that day (`History.gone`, `History.held_then`, `Holding.out_since`;
  `less_hidden`, the summary's `net_worth_less_hidden`, says so to the figure's panel); a day's
  snapshot is written at 23:55, so a period holds the day it began and not the day it ended.
  `accounts.hidden_on` (migration `ed9f2d47b0b5`) is still written for a code-only rollback and
  read by nothing. An account out since a day nothing kept has no open period and stays
  inside, as does one its walk does not know on that day or whose value that day cannot be stated
  (it then withholds nothing); otherwise it enters the series nowhere (`entries`). A past month's
  Ready to assign
  reads the same walk (`Holding.walked_on`, also on a day before an account is known); a day
  before the first snapshot is
  calculated in full and marked `computed`; a gap between snapshots stays the last snapshot
  before it, with its date. Nothing is
  written: a calculated day is never stored. `resolve` and `series_days` are pure; `load_history`
  reads the rows for a series, `net_worth_on` only what one day needs (inside the stored series
  just the late entries), with each account's bookings summed in SQL rather than read one by one.
  `net_worth_entries` takes each component's day from `entry_day`: its first known day when that
  comes before the first snapshot, otherwise the first snapshot that holds it.
  **Exact in the base since #1849 (ADR-0045).** Every amount the loaders read is its whole-minor-unit
  twin: an account's balance (`balance_minor`, as `card_balance.is_unverified_minor` lets it
  count), its bookings and the transfer pass's moves (`amount_minor`, summed in SQL per currency for
  one day), a dated value (`value_minor`, `value_eur_minor`, `current_value_minor`), a stored
  snapshot (`total_balance_minor`, a total of the base, never converted), the daily rows the bank's
  balance is judged by (`balance_minor`: "stood still" is equal minor units, no tolerance) and the
  bank's balance after a booking, read as the decimal it sent (one that is no whole amount of the
  account's currency anchors nothing). A missing twin withholds the days walked over it and only
  those, in the series and the one-day read alike, never counted as nothing; only a float that is
  infinite or beyond the twin's bound has none, and the float walk withheld those too
  (`test_net_worth_history_walks_the_twins.py`, `test_net_worth_history_assets_exact.py`). A stored
  snapshot whose float total lay off its currency's grid (a float sum of conversions written before
  #1849) used to blank its day and the gap days after it; its rounded twin now gives them a figure.
  A `History` carries the base, the quotes now, every
  publication's quote (`load_quote_history`) and the coins' prices, and `resolve` answers in `Money`
  (`NetWorthDay.figure`; `value` is it as a float for the readers not converted yet): each
  component's value that day exactly in its own currency (`Holding.exact_on`, an account's walk
  `Holding.walked_on`), each net-worth step's currency totals converted once at the quotes of that
  day, the steps the live figure folds (`_counted`, #1999; `quotes_as_of`, `fx.quotes_on`'s rule
  over the history read once) through `fx.sum_to_base`. A
  publication that is the inverse of no quote leaves the current quote standing, as in
  `fx.quotes_on`. The float walk is gone; Ready to assign for a past month reads the same exact walk
  (`Holding.walked_on` at `quotes_as_of`, each currency's total converted once); the float rate
  history it read before is gone with the float walk.
  `test_net_worth_history_parity.py` holds every day to an oracle in exact fractions with EUR and
  USD as the base, and `quotes_as_of` to `fx.quotes_on`; `money_parity` measured every month of
  both demo households' history equal.
- **A series with a point ends on today's live figure; a period without a point has no series.**
  `/dashboard/networth`, `/dashboard/net-worth-history` and Insights agree on both halves:
  `/dashboard/networth` answered one live point for a period with no stored or calculated day
  until #1578, where the other two drew none.
- **It is withheld, not estimated, for two reasons** — a currency with no rate, and a card
  balance whose sign the wire never established (#410, `services/card_balance.py`). Each has its
  own trace constructor (`withheld_for_fx` / `withheld_for_unverified_card`) because the reader's
  next action differs: one is fixed by the next ECB refresh, the other by entering what the card
  owes. The card check runs FIRST, so the `isfinite` belt cannot report it as a missing rate with
  no currency to name.
- **The daily snapshot refuses on that figure and nothing wider (#1626).**
  `record_net_worth_snapshot` skips the day exactly when `compute_net_worth_eur` is None. It used
  to refuse first on `fx_health.currencies_valued_without_a_rate`, which reads every row of every
  account — closed ones and old bookings included — and "fixed by the next ECB refresh" is false
  for a code the ECB never publishes (AED, VND and the like), so one such row stopped the history
  for good. That set stays the global disclosure and gates no write; since #1849 it names a currency
  whose rate was typed without an ECB quote as well, which converts no exact figure. For an unpublished code on an
  active account the way out is deactivating the account, which takes it out of the figure.
- **A card is a LIABILITY on every surface that splits wealth** (#410): the balance statement
  (`report_planner._net_worth_breakdown_in_base` files it under a `Credit cards` liability line, not under
  "Cash & bank"), the agent's wealth composition (which reads that same statement since #1453),
  and the assistant's balance answer, which is `_payment_buffer` itself (#1453).
  Two different questions get asked of `manual_account_kind` and must not be confused: *held*
  (what the reader has — savings counts, a card does not) and *position* (the net-worth
  composition — every account counts, the card as the debt it is).
- **The broker kind adds a THIRD stance** (#416): excluded from spendable like savings, fully in
  position like any account — and its value moves *without a transaction*, which neither of the
  two questions covers. `Account.balance` on a broker account is the **cash side only** (the
  owner's ruling; holdings stay `Investment` rows — nothing can detect a double-count
  structurally, so the create/retype consequence line states the definition where it can go
  wrong). The statement gives broker cash its **own line** (`Broker cash`), never folded into
  "Investments" — that label means the Investment table, and every statement label reaches the
  reader through `serverLabel` in 22 locales. The sync **never seeds** `broker`; only the reader
  sets it. The kind token is `broker`, deliberately not `investment` — the trace's
  `sum_investments` step and the entries endpoint's `investment` leg both mean the Investment
  TABLE.
- **`card_balance` has two entry points and they are not interchangeable.** Read paths call
  `measured()` and let the `NaN` compose through the sum. Anything that WRITES calls the
  predicate `is_unverified()` and skips the row: `AccountBalanceSnapshot.balance` is
  `nullable=False`, so a `NaN` there fails at COMMIT and takes the whole sync transaction with
  it — and `balance or 0.0` does not absorb it, because `NaN` is truthy. Each has an exact
  spelling on the `balance_minor` twin (#1849): `measured_money` (`None` where `measured` is
  `NaN`) and `is_unverified_minor`, with no tolerance, since a settled card's float residue is a
  twin of 0; `balance_from_wire_money` is the writer's sign rule on a `Money`. The converted walks
  call those; the float ones stay for the callers not converted yet.

### Report scopes (`app/services/report_scope.py`)

- **A figure says which rows it counted.** Three named scopes: `cashflow` (payment accounts only,
  own-IBAN counterparties dropped, internal transfers, duplicates, cashflow-excluded categories and
  rows left out on their own (`Transaction.excluded_from_reports`, #604 — its own clause, so
  `for_own_transfers` never lifts it with the category net) out), `spend` (the same minus the payment-account restriction — a counterparty paid from a hand-kept card
  is still a counterparty — yet never a row on an account the reader hid, #1621), `activity` (transfers and duplicates only, every account that counts, because "how
  many transactions were there" is a question about the ledger). The module's datasource map assigns all fifteen
  datasources explicitly, `None` included; an unknown key raises rather than quietly
  shipping an unscoped figure.
- `build_scope` returns `ScopedConditions` — the WHERE clauses **and** a descriptor. The descriptor
  is what reaches the reader (`ReportWidgetQuestion.scope`), so a wrong assignment is visible on the
  page instead of buried in eleven condition lists. Memoised once per render.
- `categories_per_part` lifts the category net for a sum that leaves those categories out part by
  part instead, as the envelope board does (#1342): the report builder's budget block (#1578).
  Like `for_own_transfers`, it recognises the clause by its text, which only this module may do.
- The planner restated a weaker scope eleven times before this, and #642 measured the cost: a
  hand-typed card repayment counted as € 20.000 of income over eight months. The drilldown
  resolves the same scope from the same map, so a clicked bar lists the rows it counted.
- `_payment_account_ids` is a **second copy** of the dashboard's own payment-account predicate,
  restated because a service must not import an endpoints module. `test_report_scope` asserts the
  two select the same ids on one ledger; converging them means editing dashboard money paths and is
  a separate, approval-gated change.

### The money core (`app/core/money.py`, #1846)

- **What exact amounts run on (plan #1811); the readers, the rates and `money_agg` call it so far.** `Money(amount,
  currency)` is a `Decimal` on its currency's grid (the ISO 4217 minor unit: 2, or 0 for JPY and
  the others in its table, or 3 for KWD and the others); an amount with more decimals is refused,
  never rounded. `to_minor`/`from_minor` convert exactly to the whole minor units #1847 stores.
  `+`/`-` stay within one currency (`CurrencyMismatchError` otherwise). **One rounding rule,
  once per figure:** commercial, a half away from zero (the half-up mode of `decimal`), in `round_money`, and
  reached only through it, `divide` and `Unrounded.round`; `Money * factor` is an exact
  `Unrounded` until its one `round()`. `allocate` splits by the largest remainder, so the parts add
  up to the total exactly (equal remainders go to the earlier part). `from_text` reads a bank's
  "12.34" without a float; `from_float` reads the old float columns and refuses a value more than
  1e-6 of a minor unit off a whole one, the check #1847's migration uses. `app/schemas/money.py`
  holds the two wire forms: `MoneyNumber` (a JSON number with the exact value, for the app; on the
  assets summary's totals and every amount of the budgets since #1850) and `MoneyText` ("12.30", for export
  and accounting). **The readers' side (#1848):**
  `decimal_from_text` reads a number as a statement or a bank writes it ("12.34", "-.5",
  "1.5E+05") into a `Decimal` on no currency's grid yet, refusing NaN, infinity, an underscore and
  the digits of another script; `decimal_from_json` reads a JSON answer's amount (text, a whole
  number, a parsed `Decimal`, or a float as its shortest decimal); `to_float_for_unconverted` is
  the one conversion through which a reader hands unconverted code its float — the float `float()`
  of the same text gave, and a refusal where that was an infinity. `quote_from_rate` recovers the
  ECB quote a stored rate was made from (next section). **Converted so far (#1849):**
  `money_agg`, `cashflow`, `buffer` and `safe_to_spend` ("Money aggregation" below);
  `card_balance`, `account_balances` and `net_worth` ("Net worth" above); `same_booking`,
  `duplicate_pairs` and `duplicate_suspects` (the duplicate rules below); `transfer_matcher` and
  `reconciliation` ("Internal transfer matcher" below); `financial_health` (its money inputs;
  dashboard-and-features.md, "Too little data"); `recurring_income`
  ([dashboard-and-features.md](dashboard-and-features.md), "Recurring income"); `budget_planned`
  (what an envelope still has coming; "The subline's other half" there); `alerts` (their money
  decisions; "Alerts" there); `forecast` (the month-end forecast; dashboard-and-features.md,
  "Forecast"); `budget_envelopes` (the spend, the stored figures through `stored_amount`, the
  month close, Ready to assign, targets, suggestions and auto-assign) and `budget_rollover` (the
  derived series and the comparison with the stored months); `recurring_expenses` (its decisions
  and figures; dashboard-and-features.md, "Recurring") and `net_worth_history` (each day
  converted once at that day's quotes, every component read from its twin); `insights`,
  `insights_page` and `insights_years` (dashboard-and-features.md, "Insights", and copilot.md,
  "Insights engine"); `assistant`, `assistant_agent` and `copilot_digest` (the
  copilot's own sums, differences and averages; copilot.md, "Exact figures"); and
  `report_workbook`, `report_planner` and `age_of_money` (every dataset, the totals, the formula;
  import-and-reports.md); and the endpoints that hand those figures out, among them
  `categories` (the income picker's net, each currency's minor-unit total weighed
  in the base, with no rate needed while the totals agree on a sign, `exact_figures.net_above_zero`;
  the one-budget-per-branch rule keeps the board's own condition, the stored figure above zero,
  until the board moves to the twin), `investments` (which valuation carried a holding's figure:
  equal twins) and `reports` (the drilldown's amounts, each its twin on its own currency's grid, where
  `round(x, 2)` cut a dinar's third decimal), measured in
  `test_endpoints_categories_investments_reports_parity.py`. `frontend/src/lib/money.ts` is its
  frontend half. **What stays for #1852 (the contract step),** under ADR-0003's float, tolerance
  and no-rounding rules: 121 counts by `python3 scripts/check_money_float.py --list` after the
  sweep. The D13 hand-offs (8): `transfer_matcher._money` (the float of an unflushed row, 1),
  `same_booking`'s `Booking.amount` and `of()` (the readers build it, 2),
  `net_worth.compute_net_worth_traced` (the sync writes the daily snapshot from it, and
  `backend/scripts/check_demo_completeness.py` reads it, 1) and the float faces of `card_balance`
  the sync reads (`balance_from_wire`, `is_unverified` and its tolerance, 4). The readers (64:
  `bank_importers` 31, `receipt_parser` 13, `source_line` 8, `receipt_ocr` 4, `simplefin` 4,
  `bank_statement_import` 2, `ofx_statement` 1, `statement_formats` 1); `fx`'s float API (18) and
  `fx_disclosure` (1); `money_nan` (11); the sync (`sync_service` 7, `sync_extractors` 7); the
  half-cent tolerance in `constants` (1); the three float threshold settings the alerts read (3);
  and the one write to a Float column, `budget_envelopes.stored_amount` (1).
- **What a reader enters is checked here too (#1886, #1870).** The ISO 4217 list in `money` is the one list of codes
  a currency may be entered as: ISO 4217 list one as SIX published it on 17 September 2026, less
  the thirteen codes without a minor unit (the metals, the bond-market units, XDR, XSU, XUA, XTS
  and XXX) and the two with four decimals (CLF and UYW, which #1847's triggers do not hold);
  `_MINOR_EXPONENTS` gives each its exponent. `currency_code` takes "eur" as "EUR" (the owner's
  decision of 1 October 2026) and refuses any other code with `UnknownCurrencyError`, which names
  it. `check_on_grid` refuses an amount whose digits, as JSON carried them (`decimal_from_json`),
  run past its currency's decimals: yen with cents, euros with three decimals; nothing is rounded,
  and no float tolerance applies. `app/schemas/currency.py` puts both on the write routes:
  `CurrencyCode` on each write schema's currency (a manual account, an asset, an investment, the
  base currency in Settings → Region, which then asks for an ECB quote as
  before), `on_grid` in a write schema's validator where the amount and its currency come in one
  body, and `refuse_off_grid` (a 422 whose detail is the reason) in a route whose currency is on a
  row: the hand-typed row, its retyped amount and its move to another account, a split part, a
  stated balance, an asset's value and valuations, an investment's value, cost basis and
  snapshots. The statement imports skip a row whose file names a
  code that does not exist, with the code (import-and-reports.md). Read schemas never take these,
  so a row stored before, with such a code, still lists. It still takes an edit too:
  `refuse_off_grid` reads the code a row holds as the twins' triggers do, in capitals and at a
  hundredth where it names no currency ("€", or "202" from a date under a "Valuta" header, which an
  import kept before #1886), so a split or a new amount on such a row meets the grid its twin is
  written at. Not checked yet: the amounts kept in the base currency (budgets and envelopes, a
  savings goal, alert thresholds, a pension payout).
  **Past reach (#1850).** `on_grid`, and so `refuse_off_grid`, also refuses an amount with more
  than fifteen digits in its currency's minor units (`in_reach`: ten trillion euros, a thousand
  trillion yen), the digits a double carries for every amount. `MoneyNumber` refuses a total it
  would send as a neighbour, and a refused total fails its whole answer: an asset of 1e16 took
  the assets summary down and a category budget of 1e200 the budget board, figures the API fuzzer
  draws for an unbounded number more often than not. The base-currency writes behind those two
  answers, which keep their own rounding and no grid check, refuse past reach alone
  (`refuse_out_of_reach`): a category's budget and target, and an envelope's allocation,
  adjustment and move. A total of many amounts at the edge, or of figures a bank or an import
  wrote, can still pass reach, and its answer then fails as before.
  Tests: `test_currency_entry.py`, `test_amount_on_grid.py`, `test_grid_of_a_stored_code.py`,
  `test_amount_within_reach.py`.
- **The wire types the schemas move onto (#1850).** `app/schemas/money.py` holds, beside the two
  forms above: `AmountNumber`, for an amount the app sends (a request body, a query parameter, a
  two-way `*Base` model; `MoneyNumber` takes nothing but `Money`, so it is for answers only), a
  `Decimal` with the digits the JSON number carried, sent back as that number, with the float
  field's JSON schema, its bounds included, so a field that becomes one moves nothing in the
  OpenAPI or in `types.ts`. It is pydantic's own decimal node, which reads every number as
  `decimal_from_json` does. An optional amount's bound still lands on a function node, which
  pydantic writes as `"ge"`/`"le"`/`"gt"`/`"lt"`; the app's OpenAPI (`_BalanceAPI` in `main.py`)
  names every such bound as JSON Schema does, `minimum`/`maximum`/`exclusiveMinimum`/
  `exclusiveMaximum`, so a generated client and the API fuzz see it (#1918), and
  `test_openapi_bounds_by_their_standard_names.py` refuses one left in the snapshot or in the app's
  document. A bound is written as a whole number, and a default as
  the float it was with `validate_default=True`, so the model holds a `Decimal` and the schema
  keeps its number. A route reads a body's own values (`dict(body)`, or those in
  `model_fields_set`), never `model_dump()`: the dump runs the serializer, which hands back the float
  and refuses a `Decimal` a double cannot carry (a 500 on a text amount of nineteen digits); the
  float a `Float` column still holds is made at the column (`to_float_for_unconverted`).
  `MoneyTwins`, for a read model built from an ORM row: `money_twins` maps each
  money field to its whole-minor-unit twin and its currency's attribute (none for a column kept in
  the base, which the model then reads from the validation context, `base_context(base)`, and
  refuses to guess), and the field is the twin as `Money`, or the float read once where a row has
  no twin yet. `RateNumber`, a rate as the exact decimal it is; and the names for numbers on the
  wire that are not money — `Ratio`, `Score`, `Quantity`, `TraceValue`, `Mixed` — the same float
  under a name that says so. Tests: `test_amount_number_and_twins.py`.

### Measuring a money conversion (`backend/scripts/money_parity.py`, #1849)

- **Every module #1849 moves onto `Money` is measured, not argued: dump before, convert, dump
  after, compare.** `dump` copies the database (the source opened read-only, so the file it is
  given is never written), holds the app's clock at noon of one day (`--today`: it replaces the
  `datetime` that `app/core/timezone.py` reads, so every `today_local()` answers that day) and
  writes a fixed, named set of figures through the handlers the screens call: every account's
  balance, net worth now and at every month the history holds, twelve months of cash flow, Safe to
  spend with its buffer and card balances, the budgets board and twelve months of rollover, the
  recurring payments and income, the month forecast, the Insights page, the Insights table "Where
  your money goes" (its year and month lenses, every cell as spent and in prices of now), and the
  report planner run headless on every datasource the standard templates read. Each figure is written as the value
  the code returned and as whole minor units (from the value's shortest decimal, a half away from
  zero); a figure the app withholds is written as withheld, never as zero. The script's docstring
  lists what it covers, what it does not, and why.
- **`compare` is equal to the cent or it fails.** It compares the minor units figure by figure; a
  figure on one side only, a figure withheld on one side only, a section that failed and two dumps
  of different days are each a difference, and any difference exits 1. It prints figure names and
  verdicts only, never an amount (`--show-amounts` shows them), and a name never carries a name
  from the ledger: accounts by id, envelopes by category id, a counterparty's row by position. A
  dump file holds amounts and is written readable by its owner only.
- **On rich data:** `seed --household nl|us --out <new file> --today <day>` builds a demo household
  for that day into a new file, to dump with the same `--today`.
- **On your own database**, as the service user, the same day for both dumps (the copy lands in
  `--workdir` and is as large as the database):

  ```
  cd /opt/balance/backend
  setsid -w runuser -u balance -- .venv/bin/python -m scripts.money_parity dump --db data/balance.db --out /var/tmp/parity-before.json --today 2026-10-01 --workdir /var/tmp
  # the conversion lands
  setsid -w runuser -u balance -- .venv/bin/python -m scripts.money_parity dump --db data/balance.db --out /var/tmp/parity-after.json --today 2026-10-01 --workdir /var/tmp
  setsid -w runuser -u balance -- .venv/bin/python -m scripts.money_parity compare /var/tmp/parity-before.json /var/tmp/parity-after.json
  ```

  The last line's output can be pasted; the two dump files cannot.

### Exact rates and the conversion to the base (`app/services/fx.py`, #1848)

- **The quote is the ECB's figure as published.** `refresh_rates` and the ninety-day fill write
  it as exact text into `quote` (units per euro: `"1.0850"`, trailing zero kept) beside `rate`,
  the float inverse the unconverted code reads (`1.0 / quote`, the same double as before, to the
  bit). Both are written together, so #1847's `_quote_stale` trigger, which empties a quote whose
  rate moved without it, leaves the new one. A figure that is no number above zero, or whose
  inverse a float cannot hold, is no publication (`_published_quote`); a feed without one "held
  no rates".
- **Reading them back:** `load_quotes(db)` and `quotes_on(db, day)` (`rates_on`'s rule: the last
  publication on or before the day, else the current one) give `dict[str, Decimal]`, units per
  euro, the euro 1. A row without a usable quote — NULL in a database `create_all` made or on a
  demo row, or text that is no longer the figure its `rate` was made from — gives the quote its
  rate was made from: `money.quote_from_rate`, the shortest decimal of at most ten significant
  digits with `1.0 / float(q) == rate`, the recovery #1847's migration ran (a test holds the two
  to each other). A rate that is the inverse of no quote gives none, and that currency is
  withheld; so does a rate that is no finite number (#1867), which the refresh before #1848 could
  store from a quote whose inverse overflows, even where the row kept that quote's text. **A coin is a price, not a quote:** a row whose `source` is CoinGecko holds euros per
  coin, is left out of the quotes, and `load_coin_prices(db)` reads it as that price (the
  shortest decimal of the stored float); `source` tells the two apart, as the migration did.
  **One read per transaction (#2696):** `load_quotes`, `load_coin_prices` and `stale_currencies`
  share one read of `exchange_rates`, kept in the session's `info` (`fx._rate_rows`); a flush that
  adds, changes or deletes a rate, a commit and a rollback drop it, so the next call reads again.
  The dashboard's first load asked the table about 150 times.
- **`to_base(amount, base, quotes, coin_prices=None, *, per=1) -> Money | None`**: one conversion through
  the euro — the amount times the base's quote over its own quote (a coin: times its price), the
  cross rate for a base that is not the euro — kept exact and rounded ONCE by the money core's
  rule, a half away from zero (`divide`). 100 dollars are 77.97 pounds; rounding the euros first
  would give 77.98. `per` (#1849) divides in the same rounding: 52,000 dollars a year `per=12` is
  3,466.67 euros at 1.25, where 4,333.33 dollars a month converted after gives 3,466.66. A missing quote, or one of zero or below, gives `None`: withheld, never a zero
  and never one to one. **`sum_to_base(amounts, base, quotes, coin_prices=None)`** groups by
  currency, converts each currency's total once and adds the rounded totals (ADR-0045: "per
  currency total, never per row"): three single yen are 0.02 euros, not 0.03. `None` when any
  currency cannot be converted. `money_agg`, `account_balances`, `net_worth`, `cashflow` and
  `buffer` convert through `to_base`/`sum_to_base` (#1849); `to_eur`/`convert` stay float and
  unchanged for the code #1849 has not converted, and their docstrings point here.
  **`base_ratio(currency, base, quotes, coin_prices=None) -> Fraction | None`** (#1849) is the
  ratio `to_base` multiplies by before its one rounding, as an exact fraction, `None` exactly where
  `to_base` withholds: for a DECISION made on an amount in the base (a threshold, a band) that must
  not turn on where a rounding fell. `recurring_expenses` takes each debit into the base at it.
- **Parity with the float fold, on the demo households' rates** (`test_fx_quotes_and_to_base.py`):
  one currency at a time the two agree on every amount tried, every exact half cent included;
  in baskets of two currencies and the euro they agree within a cent, and each basket a cent apart
  (201 of 840 Dutch, 157 of 600 American) is so because each currency total rounds once where
  the fold rounds its grand total once — never because the fold's float lands across a half cent.
- **`get_base_currency(db)`** reads the `BASE_CURRENCY` row #1847 writes (upper-cased; EUR where
  there is none), which the first start chooses (#1851, above). **The euro stays fixed on purpose
  as the pivot constant in `fx`**: the ECB quotes every rate against it, whatever the
  base, so a float rate (`load_rates`, euros per unit) needs none for the euro, and `to_eur`,
  `convert` and the float walks of `budget_rollover` and `budget_envelopes` name the pivot, not the
  base. `BASE_CURRENCY` is that pivot under its old name, kept only for `net_worth_history`'s float
  reads until #1849 converts them. The TARGET calendar and `stale_currencies` are unchanged.

### Money aggregation (`app/services/money_agg.py`)

- Transaction amounts are stored in native currency, so never raw-`SUM(Transaction.amount)`
  across a currency mix. Aggregations go through `money_agg`: `sum_amount_in_base` /
  `sum_by_currency_in_base` (group by currency, then convert each), and `category_totals_in_base`
  for anything grouped by category. `category_totals_in_base_by_month` is that same computation with
  the booking month as a key too, in the same two statements for any span (#1532): the envelope
  walk reads every month it visits through it.
- **Exact since #1849, the first money path on the money core.** A sum reads the minor-unit twins
  (`amount_minor`, `balance_minor`, #1847) with an integer `SUM()` per currency and folds the
  currencies through `fx.sum_to_base`: each currency's total converted into the installation's
  base (`fx.get_base_currency`) and rounded once, then the rounded totals added. A figure that
  cannot be stated exactly is withheld, never a zero: a currency without a quote, a code that is
  no ISO 4217 code, or a row whose twin is missing (SQL's `SUM` would skip it). A figure in the
  base alone is the exact sum.
- **One face.** The functions (`sum_amount_in_base`, `sum_by_currency_in_base`, `grouped_in_base`,
  `category_totals_in_base`, `category_totals_in_base_by_month`) return `Money` in the base, or
  `None` when withheld, and take the base, `fx.load_quotes` and `fx.load_coin_prices` as
  `fx.to_base` does (`exact_figures.Conversion`, the one type their helpers take). Their five float
  faces, which read float rates back as quotes for the callers ADR-0003 governed, went with the
  last of those callers (#1849).
- **One read of the conversion for the modules that move off the float rates (#1849).**
  `exact_figures.conversion(db)` and `conversion_on(db, day)` return the base, the quotes
  (`fx.load_quotes`, or `fx.quotes_on` for the day) and the coins' prices, a named tuple that
  unpacks in the order `fx.to_base` takes them; never `fx.load_rates`. A coin whose price is the
  inverse of a quote (0.5 euro, a quote of 2) is a coin's price there; a rate that is neither an
  ECB quote nor a coin's price (euros per unit typed in, with no quote and no price source)
  converts nothing, so every exact figure in its currency is withheld — a hand-kept pot's move too
  (`transfer_matcher._in_pot_currency`, `conversion_on` of the booking's day). `exact_figures.read` passes a
  `Money` of its currency through, where it read one as None until wave 0, and refuses another
  currency (`CurrencyMismatchError`) and an `Unrounded`; `exact_figures.json_numbers` turns every
  `Money` in a structure that leaves Python as JSON outside a schema (a stored report run, an
  assistant message, a tool result) into the number `MoneyNumber` sends, and refuses an
  `Unrounded`. A test on both bases passes `base_currency.conversion` (conftest) where the exact
  functions take one. Tests: `test_exact_figures_helpers.py`.
- **Lines and their total (V8).** `exact_figures.spread` splits a total over lines of one sign:
  each line is its exact value rounded down, and the minor units the total holds over go one at a
  time to the line furthest above its part, equal distances to the earlier line, so under the total
  their sum rounds to every line is its own value rounded down or up (#2106: split in proportion by
  `money.allocate`, 0.11 over 0.10 and two quarter cents printed 0.11, 0.00, 0.00, moving the line
  already on the grid). A total out of that reach is still split in proportion. It returns None for
  lines of both signs; `spread_signed` takes both (#1919; the accounts panel beside a loan, the
  assets summary's kinds, and since #2107 every spread: `money_agg._spread_fold`, the holdings
  summary's kinds, a report column): each line rounded down and the units the total lacks or holds
  over handed out the same way, so the lines add up to the total
  (`test_lines_add_up_to_their_total.py`, `test_lines_of_both_signs_add_up_to_their_total.py`).
- **What one rounding per figure changes for an unconverted caller.** Two figures from `money_agg`,
  each rounded once, need not add up to a third one: the category lines of a total in a converted
  currency can differ from it by half a cent per line, where the unrounded floats agreed; and a
  caller that subtracts two of them (cash flow's net, Safe to spend's buffer minus the card
  balances) now subtracts rounded figures. Measured with `money_parity.py` on the demo households
  (30 September 2026, one day for both dumps): the Dutch (all euros) 1,437 figures, all equal; the
  American (dollars, euro base) 1,503 figures, ten a cent apart — four months' net cash flow, the
  same four on the Insights page, and Safe to spend with its per-day figure. The four nets now equal
  the income shown minus the expenses shown, which before the change they did not. Each goes away
  when its module moves onto `Money` and rounds its own figure once.
- **One figure, one fold (#1999).** A figure is folded once: each currency's total over its own
  rows converted once. Where a screen prints lines beside their total, the total is that fold and
  the lines are spread over it (V8: `spread=True` on `category_totals_in_base(_by_month)` and
  `grouped_in_base`, `money_agg._spread_fold`; lines of both signs `exact_figures.spread_signed`,
  each rounded down and the units the total lacks or holds over moved one at a time onto the line
  furthest from its part). So a category's spend in a period is the period's spend spread over its
  categories on every surface that prints it: the category card, Insights, its years table, the
  "above average" pill, the digest and the copilot (`_category_spend_in_base`, the variability
  answer). The annual report folds its year once and spreads it over the months; the
  income sources are the period's income spread over the payers; the heatmap's days
  (`/dashboard/daily-spend`) are the period's Expenses spread over its days and the cash-flow
  chart's months (`/dashboard/cashflow`) its Income and Expenses spread over its months, so they add
  up to the KPIs with a foreign currency too (#2826, APP-2,
  `test_the_heatmap_days_and_cashflow_months_add_up_to_the_kpi.py`); each side of the P&L is its one
  fold spread over its lines, and its Net result the two totals as printed plus a category on no
  line at its own net, in both columns; the cash-flow statement's Net cash flow is that Net result,
  what those categories leave of it spread over the P&L's lines by exact signed value
  (`report_planner._profit_and_loss`, `_shares_of_the_net`; their own folds in a column whose
  result is withheld). **An envelope is its branch, one figure:** the board's Spent and what came
  back, the budget alerts and the copilot's `_board_spend` and `_branch_spend` convert each
  currency's total over the branch once (`category_totals_in_base(branches=…)`); a closed month
  keeps the Spent it stored, and the drawer's lines stay each subcategory's own fold. Not yet on
  the rule: the multi-category trend card still adds each category's own fold. Tests:
  `test_a_category_is_one_figure_on_every_surface.py`, `test_lines_add_up_to_one_fold.py`,
  `test_net_worth_is_folded_one_way.py`, `test_report_statements_exact.py`, `test_money_agg.py`.
- **The dashboard's cash flow, buffer and Safe to spend are exact too (#1849).**
  `cashflow.compute_cashflow_in_base` and `buffer.compute_buffer_in_base` keep `money_agg`'s total
  as the authoritative figure and build their per-currency steps from a second read of the twins,
  each currency's total converted once (`fx.to_base`) — the total's own terms, so the gate between
  them is `!=`, no tolerance (`MONEY_EPSILON` left both modules); a step names the base it was
  converted to. Net cash flow is income minus expenses, which never rounds.
  `buffer.compute_card_balances_due_in_base` converts each card's line once on its own and the
  total as each currency's total once, so a line and the total are each rounded once and need not
  add up to the cent (three one-cent dollar cards: lines 0.01 each, total 0.02 euros) — what the
  float fold printed; `money.allocate` would make the lines add up instead, and that choice is the
  owner's. `safe_to_spend.build_safe_to_spend_in_base` takes `Money` operands: safe to spend is
  the subtraction, so its trace's steps add up exactly and the `rounding_adjustment` step is never
  written; the daily allowance is `money.divide`, once, a half away from zero (1.25 over ten days
  is 0.13, where `round()` on the float gave 0.12); the runway is a ratio and stays a float, the
  exact ratio rounded to a tenth a half away from zero, as its trace recomputes it (3,250 at a burn
  of 1,000 is 3.3 months; `round()` gave 3.2 and the trace said 3.3). The float views of the cash
  flow, the buffer, the card balances due, the account walk and the forecast are gone: the
  dashboard reads the exact faces (Safe to spend's endpoint hands it `Money`: each bill's price
  read once, the burn `forecast._baseline_expenses_in_base`). `test_cashflow_parity.py`, `test_buffer_parity.py` and
  `test_safe_to_spend_parity.py` hold each to the float arithmetic it replaced (the runway to its
  own rule, a tie on each side of zero included), with EUR and USD as the base.
- **The dashboard board's answers are `Money` (#1849, #1850).** The summary, the net-worth points,
  the daily spend, the cash flow, the category breakdown, the recurring lists, the forecast, Safe
  to spend and the transfer reconciliation compute at one read of `exact_figures.conversion` and
  hand their schemas `Money` (`MoneyNumber`); each names `base_currency`. Their traces' values are
  numbers in the base (`TraceValue`), their `currency` and `unit` the base, with no default (a trace
  that names no currency is refused), and a daily allowance or a burn recomputes to the base's
  decimals. A figure withheld for a rate names the code as it is stored and the base ("No rate from
  AED into USD", a legacy "USDT" too), or says that no currency reached it; one withheld for a
  balance nobody measured, a card without a sign or a stored amount with no twin
  (`withheld_for_unreadable_amount`) says that instead, and Safe to spend takes the buffer's reason
  off the buffer's trace (`withheld_count`). `reconciles` and `recomputes` read each number back
  as the decimal it is and compare exactly; only an unrounded score may differ in a float's last
  digits, and a figure shipped beside a step without a result does not reconcile, since that is a
  withheld part counted as zero (#2013;
  `test_a_trace_names_the_base_and_adds_up_exactly.py`). The investments total is each currency's total of the
  holdings' twins converted once (`investments_trace.compute_investments_total_in_base`). A figure
  a currency without a quote reaches is None, never NaN: a withheld category, the breakdown's
  totals, a day's actuals and the forecast's figures are nullable since (D8). The copilot reads
  `_net_worth_as_of_in_base` and `build_month_forecast`'s exact members since its own conversion;
  their float faces are gone (#1849). Measured with `money_parity.py` (both demo households, 20 September 2026 as today, before and after the
  board's conversion): Dutch 2,632 of 2,632 figures equal to the cent; American 3,014 of 3,015,
  the one difference the investments total, which the float board had converted to euros and sent
  as dollars (64,423.96 where the holdings add up to 69,900.00).
- **Splits are money too.** A split transaction's parts must reconcile to the parent (validated
  on write in the transactions PATCH). `category_totals_in_base` is **split-aware**: it attributes a
  split part to that part's category, so a split expense is never double-counted onto the parent
  category. Splits only affect category *attribution*, not income/expense/cashflow/net totals
  (parts sum to the parent), so the plain sums ignore them by design. A part's amount is JSON,
  which has no twin: it is read onto its currency's grid by the triggers' rule (a half away from
  zero), and added in minor units with the rows, one currency total per category.
  `scripts/scan_split_integrity.py` reports any stored split rows that don't reconcile (read-only).
- **A stale rate is counted in ECB publications, not in hours (`fx.stale_currencies`, #1626).**
  `updated_at` moves only when a refresh brings a different value, so Friday's rate, fetched on
  Saturday morning, cannot be replaced before Tuesday's fetch — and a fixed 48 hours flagged every
  foreign figure `stale_fx_rate` each Monday and after every ECB holiday. A rate is now stale once
  two publications newer than the one it holds should have been fetched, counted over TARGET
  working days (Monday to Friday minus 1 January, Good Friday, Easter Monday, 1 May, 25 and 26
  December — `fx._ecb_publishes_on`) from the local day it last changed up to yesterday. Only held
  currencies count (`fx_health.foreign_currencies_held`, the set that arms the refresh), so a rate
  left behind by a deleted account or a removed wallet no longer flags every figure. The coins of
  an active wallet (`fx_health.coins_held`, #1984) are asked apart (`stale_currencies(db,
  coins=True)`): CoinGecko's price ages by the same count, and a wallet the sync valued at a price
  that stopped arriving marks net worth stale, and only net worth, the one figure that folds a
  wallet; income, Safe to spend and the budget board stay unmarked (`test_fx_health.py`). The count
  is the ECB's calendar, so a coin price that stopped on a Friday warns on Tuesday. A held currency
  no exact figure converts (`fx_health.currencies_valued_without_a_rate`: a rate typed without an
  ECB quote) is left out of what marks the dashboard summary, Safe to spend and the envelope board,
  as the report leaves it out (#2117): its figures are withheld and named missing, never also
  stale (#2150, `test_a_missing_rate_is_not_also_stale_on_the_dashboard.py`). `updated_at`
  keeps meaning "last changed", which is the date the currency-exposure card prints; the price is
  that a publication repeating the stored value to the last decimal counts as missed.

### Transaction search — one path, decided once (`services/transaction_search.py`, #1161, #1389)

The list, the summary (`/transactions/summary` — the phone header's `net_base`, `net_eur` until #1850) and the CSV export
answer a `search` through **one decision**: `_search_params` in `endpoints/transactions.py` reads
the words once per request (`transaction_search.search_params`) and `_apply_filters` applies the
one filter (`search_condition`) for every caller alike. Until 15 September 2026 the list ran the
FTS lookup capped at 5,000 ids while the summary and the export ran LIKE: measured on the owner's
ledger, 22 % of single words made the list and the summary disagree (299 of 302 through
prefix-vs-substring, 3 through the cap) and two-word searches in 22 of 28 cases — two figures on
one phone screen describing two selections. What a search means since #1389 (the numbers below
were measured on DEV on 23 September 2026, 12,828 rows, before the change):

- **Every word must be found somewhere in the row**, not necessarily in one place: LIKE on the
  description and `original_description`, the counterparty's name, IBAN and the reader's
  `counterparty_label`, the notes, the tags, the stored name of the category and of the account, a shipped
  category's English name by its id (the English-name map in `app/data/shipped_categories.py`, what `categoryNames.<id>` shows on an
  English screen while the stored one is Dutch, #2825 TXN-1; the other languages' names live only
  in the client and are not searched),
  the account's own IBAN (#1557; only for a piece of one, `_OWN_IBAN_PIECE`: its start, "nl22",
  or eight characters or more, so a bank's name or an amount's four digits do not find every row
  on the account), and the shop name the list shows — the ledger's counterparty names that carry a
  `name` alias of a merchant whose `clean_name` holds the word (words of three characters or more;
  at most 2,000 names reach one query). That lookup goes from the ledger's names out: the aliases
  their phrases carry, by the `search_string` index, then the word against those few merchants'
  names. The other way, an ILIKE over every merchant (some 200,000 with the places), took 55–130
  ms per request on DEV; this one 22–34 ms, the same names. The notes and tags were compared with
  the whole search, so a second word that stood only in a note found nothing. Every text is folded
  by `unicode_lower` (#2115): SQLite's own `lower()` behind an ILIKE folds A to Z only, so `école`
  missed "École"; a tag is matched one by one through `json_each`, because the column's JSON text
  spells "é" as `\u00e9`. The suggestions under the box (`GET /transactions/suggest`) fold the same
  way, so they do not stay silent on `écol` while the list finds École.
- **A piece of a word always counts.** The FTS5 index is one more place a word is found — a prefix
  per word, which is what finds "cafe" in "Café" — and no longer the switch it was: when the probe
  found the term anywhere, the fragment search was dropped, and "ijn" missed all 291 rows with
  "Heijn". Each word's MATCH is still probed first (`SELECT 1 … MATCH ? LIMIT 1`), so a term the
  index cannot read, or a build without FTS5, never reaches the list's own query.
- **A figure is an amount.** A word — or the whole search, for "1 234,56" — that reads as one
  (`parse_amount`: `parseMoney`'s rules, with both readings of the ambiguous `1.250`, read into
  `Decimal`s) also finds every row of that amount in or out, exactly: the `amount_minor` twin at
  its currency's decimals (#1849), so "1,00" finds 1.00 EUR and not 1.004 KWD. "12,50" gave 4 rows
  and none of the 17 at 12.50 when the float was compared.
- **The id is not searched.** "12" found 2,022 rows, 1,449 of them through `id LIKE '%12%'`.
- **A figure is also the start of an amount, as the list prints it** (#1557). `amount_starts`
  reads what is still being typed as ranges on `abs(amount)`, never as text: "45" is 45,xx,
  450–459,xx, 4.500–4.599,xx and on to twelve whole digits, "45," is 45,00–45,99, "45,6" is
  45,60–45,69, and "1.234", typed in groups, is 1.234,xx and 1.234.xxx,xx; so is "1 234", grouped
  with spaces the way twelve of the languages print a figure (`_SPACE_GROUPED`). Each range is
  read on the twin at each currency's decimals, the low end in and the high end out (#1849). A
  figure with both decimals starts nothing and stays the exact amount. The list's `min_amount` and
  `max_amount` read the twin the same way (`amount_within`), and so does `min_size` (`size_at_least`,
  #2825 TXN-4): the size without its sign, the list's High value quick filter (`txn_big`), money in
  and out alike, where the signed minimum it used to set found income only.
- **A short number is not looked for in an IBAN** (#1557). Fewer than four digits
  (`_IBAN_NUMBER_MIN`) search neither the counterparty's IBAN nor the account's own: "45" found
  912 rows through the counterparty's IBAN alone. A search of several words is also read as one
  IBAN, so one typed in its groups still finds its rows although its last group is too short.
- **A date is a date** (#1557). `read_date` takes "25-09-2026", "25-9-2026", "2026-09-25",
  "25 sep 2026" and "25 september 2026" as a day, "25 sep" as that day in any year, "sep 2026"
  and "september 2026" as a month, and a month named in full on its own as that month in any
  year — English, Dutch and German names, a short one only beside a day or a year. Runs of up to
  three words are read longest first, and a run that names a date finds the rows booked then
  (`strftime` on `booking_date`) beside the rows that hold its words.

`sort_by=best_match` is a choice, never the default (her answer of 25 September 2026): a row whose
amount is a figure in the search ranks 2, one whose counterparty — bank name, label or shop —
carries every other word ranks 1, a row that is both 3; newest first within each, and the date's
order without a search. A started amount does not rank: only the exact amount does, so "45"
leaves 45,67 among the other hits by date, and her answer of 26 September 2026 keeps it so in the
list (#1557). `sort_by=amount_first` (`amount_first_order`) is the command palette's order, from
the same answer: when every word of the search reads as a figure, a row whose amount it is or
starts — one word read as `_finds` reads it, several read whole as `search_condition` reads them
(`_as_one_figure`) — ranks above the rest, newest first within each; any other search, or none, is
the date's order. The palette shows five of the twenty rows it asks for, and by date "45" put newer
rows with "45" in their text above 45,67. Not re-measured at 100,000 rows: per word it is LIKE on
eight columns and three small
subqueries — the account's IBAN is the third since #1557 — beside the index subquery, where the
measurement of 15 September had plain LIKE on six columns at 35–47 ms.
`test_the_header_matches_the_list_it_sits_above` walks every page
on a real index over the shapes that used to diverge; `test_transactions_search_list.py` holds #1389's
own cases and the palette's order on the route, `test_transaction_search.py` those of #1557.

### Session persistence

- **DB-first** via tables `enable_banking_sessions` + `enable_banking_session_accounts`.
- `data/eb_session.json` is only a one-time bootstrap fallback for migrating old installs; once
  imported it is renamed to `eb_session.json.imported-<stamp>`, so an emptied table does not
  import it a second time (#1098).
- Helpers: `load_sessions_db`, `upsert_session_db`, `remove_session_db` in `app/services/session_store.py`.
- The callback flow must import the legacy file into the DB **first**, then insert the new session — not the other way around.
- The callback stores the session rows from the `POST /sessions` account list (IBAN, name); the
  `GET /sessions/{id}` refresh carries uid strings only and must not overwrite it (#1176). It closes
  an older open session of the same bank only when the new one covers every account it holds, or
  its consent has run out (#1177) — a bank that grants one account per consent keeps one session
  per account.

### Balance precedence

- Provider balance (from `/balances`) is authoritative; transaction-derived running balance
  is only a fallback when the provider provides nothing.
- A refused `/balances` keeps the last measurement and says so (#1399): `balance`,
  `balance_source` and `balance_as_of` stay as it wrote them, and an account that neither
  `/details` nor a running balance rescued carries `balance_unavailable: status=… code=… at
  <UTC minute>` in `account_errors`. The main run writes it after the upsert, through
  `live_uids`; `force_sync_account` writes it directly. An answer without a readable amount
  keeps the figure the same way, noted `balance_unavailable: no readable amount in the answer at
  <UTC minute>` (#1776). Details in `enable-banking.md`.
- A balance nobody stated is never written as one: `POST /accounts` without a `balance` creates
  the account with `balance_source` `absent` (totals withheld until the reader states a figure),
  and `?force=true` without one keeps the existing account's balance, source and date — the
  import dialog used to send `balance: 0` for an account it never asked a balance for, and the
  force branch wrote that zero as `user` on a reactivated account with no audit row (#629). A
  stated balance on `?force=true` is a restatement and logs an `AccountBalanceAdjustment`.
  **Per currency (#1999):** a force that names no currency keeps the account's own, where it took
  the country's, the schema's default (the import dialog names none); one that names another is a 409 while the
  account holds money in its own (a stated balance, a booking, a restatement or a day's balance),
  since a restatement across two currencies is no figure (`test_the_currency_edges_hold.py`).
- Manual accounts: balance is only editable by the PSU; the matcher must never mutate
  manual `balance` or `updated_at` (regression test in `test_engine.py`).

### Consistency rules for combined data (ASVS V2.1.2, #2110)

Where two stored values only mean something together, one function or the database's own
triggers keep them together and a test measures it. Each row names that function, or the function
that defines the triggers, as `path::symbol`, and the test files;
`backend/tests/test_selfhosting_and_rules_docs_follow_the_code.py` reads every name back, so a
renamed function or a moved test goes red, and holds the kinds #2098 names to their rows. A rule
found unenforced is an issue, not a row.

| Rule | Enforced by | Test |
|---|---|---|
| A transfer's two legs are linked both or neither, and a leg the reader filed while the matcher weighed it stays as filed | `backend/app/services/transfer_matcher.py::_link`, `backend/app/services/transfer_matcher.py::_write_if` | `backend/tests/test_a_choice_made_while_the_matcher_runs_stands.py` |
| A leg the reader says is no transfer, or that is hidden or undone, frees its partner | `backend/app/api/v1/endpoints/transactions.py::_unlink_transfer_pair` | `backend/tests/test_undo_and_hide_free_the_other_leg.py` |
| The other leg the reader picks for a transfer is a row on another account with the same amount the other way, exactly in minor units, in the same currency, and neither row is hidden as a duplicate (422 otherwise); a leg either row had before is freed | `backend/app/api/v1/endpoints/transactions.py::link_transfer_partner` | `backend/tests/test_two_rows_are_linked_as_a_transfer.py` |
| A split's parts are non-zero, carry the row's sign and add up to its amount exactly in minor units, also when a hand-typed row's amount is retyped (422 otherwise) | `backend/app/api/v1/endpoints/transactions.py::_validate_splits`, `backend/app/api/v1/endpoints/transactions.py::_retype_manual_row` | `backend/tests/test_transaction_splits.py`, `backend/tests/test_accounts_transactions_exact.py`, `backend/tests/test_manual_transaction_delete_and_retype.py` |
| A move between envelopes is two postings of opposite amounts under one source id, and leaves the pool to assign where it was | `backend/app/services/budget_envelopes.py::move_between_envelopes` | `backend/tests/test_ready_to_assign.py` |
| A change the reader makes to an envelope's assigned amount is booked as a posting of that same amount | `backend/app/services/budget_envelopes.py::apply_manual_change` | `backend/tests/test_budget_envelopes_exact_read.py` |
| A trace's steps add up to its figure in whole minor units, or the trace is refused | `backend/app/services/budget_envelopes.py::_refuse_a_difference` | `backend/tests/test_budget_envelopes_conditions.py` |
| A hand-kept balance moves once per change of a row's state, also under two requests at once | `backend/app/services/transfer_matcher.py::_shift` | `backend/tests/test_two_requests_move_a_hand_kept_balance_once.py` |
| A pot gets back exactly what a transfer moved it by | `backend/app/services/transfer_matcher.py::reverse_pot_move` | `backend/tests/test_a_pot_gets_back_what_it_was_moved.py` |
| A money figure's minor-unit twin is that figure in whole minor units of the row's currency, its owner's or the base (none where the figure is no number or too large to hold exactly), on every kind of write (the ORM, a bulk update, raw SQL), and follows when that currency changes | the triggers: `backend/alembic/versions/20260930_4f7a2c9e1b85_money_minor_units.py::trigger_ddl` on a migrated database, `backend/app/models/money_minor_triggers.py::trigger_ddl` after a `create_all`; every ORM write computes the same twin itself by their rule (#1852), `backend/app/models/money_minor_writer.py::minor_of`, and a Core update rewrites its row's twins with `backend/app/models/money_minor_writer.py::restamp_sql` | `backend/tests/test_money_minor_triggers.py`, `backend/tests/test_writers_write_their_twins.py`, `backend/tests/test_writer_twin_equals_trigger_twin.py` |
| An exchange rate changed without a new quote loses the quote the old rate was read from | the triggers: `backend/alembic/versions/20260930_4f7a2c9e1b85_money_minor_units.py::trigger_ddl`, `backend/app/models/money_minor_triggers.py::trigger_ddl` | `backend/tests/test_money_minor_triggers.py` |
| A row the bank has not booked (`same_booking.is_pending` of its payload) is marked in `transactions.bank_pending` on every kind of write (the ORM, a bulk update, raw SQL, code older than the column), and the balance walks leave it out by that column alone | the triggers: `backend/alembic/versions/20261114_6b1e4d9a2f37_transactions_bank_pending.py::add_bank_pending` on a migrated database, `backend/app/models/transaction.py::bank_pending_triggers` after a `create_all`; the walks' filter `backend/app/services/duplicate_pairs.py::moved_its_balance` | `backend/tests/test_the_balance_walk_reads_no_payload.py`, `backend/tests/test_migration_bank_pending.py`, `backend/tests/test_schema_matches_migrations.py` |

### Internal transfer matcher (`app/services/transfer_matcher.py`)

- Classification depends on `accounts.is_own_account` (since migration 004).
- **A change to an account re-sorts what the matcher wrote, not the ledger (#1529).**
  `PATCH /accounts/{id}` schedules a rematch (`services/account_rematch.py`) when `is_own_account`,
  the payment-service kind or the settlement IBAN changes. It runs the matcher, then
  `recategorize_all(transaction_ids=…)` over the rows whose `updated_at` is at or after the run's
  start — the sync's pattern (#1188) — and nothing when there are none: the categoriser reads no
  account's ownership, only what the matcher writes. The whole-table pass it replaces took 60–127 s
  on a copy of production (25 September 2026, 26,000 rows) and changed 0 rows. The start is taken
  a second early: SQLite stamps `updated_at` as whole-second text and a bound datetime carries six
  decimals, so a row stamped in the start's own second sorts below it. One run goes and one waits;
  a change arriving while both exist joins the waiting run, which has not read the ledger yet
  (three quick changes used to run four full passes). `tests/test_account_rematch.py`.
- **A debit to a stranger's IBAN takes its credit last (#2826, APP-8).** A debit that resolves to no
  own account (a stranger's IBAN, or no IBAN and no own account's name) finds a credit only by the
  reverse cross-reference (a credit on another own account naming the debit's account); it waits
  until every debit that names an own account has taken its credit, and then pairs as before, in
  the walk's order among those that waited. First in
  the walk, a rent of 500 to the landlord took the savings credit of the real transfer of 500 made
  the same day, and the rent left spending (`tests/test_audit_finance_c_rent_keeps_spending.py`).
- **The name is a fallback for a missing counterparty IBAN, never for a foreign one (#1625).** A
  row without a counterparty IBAN resolves by a counterparty name that exactly one own account
  carries, in the pair path and in the one-sided pass alike. A counterparty IBAN that is present
  and resolves to no own account names the party the money went to, and the name is then not
  read, the rule the one-sided free-text fallback already followed: a payment of 40 to a
  stranger's IBAN under the name "Emma" was a transfer to the hand-kept pot called "Emma" and
  raised that pot by 40. The cost: an own account kept under another identifier than the IBAN the
  bank sends is no longer found by its exact name beside that IBAN, and the row is spending until
  the reader marks it. Two things are deliberately not changed. The pair path's text fallback
  still runs beside a foreign IBAN, so an own account's name of eight characters or more (or its
  identifier) in the counterparty name or the description can still pick the account the other
  leg is looked for on; a pair then also needs that leg. And `reconciliation._resolve_target`
  still reads the name there, so a flag an earlier run left on such a row counts under `name`
  instead of vanishing into `unresolved`. `tests/test_transfer_matcher_external_iban_beats_name.py`.
  **Such a flag comes off by hand (#1654)**, because the pass does not lower it:
  `scripts.fix_external_iban_transfers` takes it off a visible, unpaired row the reader did not
  mark, whose counterparty IBAN no own account holds (a closed one included; a card's settlement
  IBAN is the matcher's own step, #1553) and whose name exactly one other active own account
  carries. The mark comes off as the matcher lowers one: out of the internal category, and the
  next sync files the row. A row naming or moving an account kept by hand is counted and left, as
  the pass may have moved that balance; taking the mark off in the app gives a recorded move back
  (#1609). A dry run by default, a backup before `--apply`, a record beside it that `--undo` reads,
  counts only. `tests/test_fix_external_iban_transfers.py`.
- **Candidate ranking (K1, owner-confirmed):** among a debit's amount/window-matching credits,
  rank (0) counterparty-IBAN equals the debit's IBAN, (1) counterparty-name equals the debit's
  account name, (2) no counterparty-IBAN at all; a candidate whose counterparty-IBAN
  *contradicts* the debit's IBAN was already excluded by a guard before ranking. Rationale for
  "no IBAN" ranking above "different IBAN": **absence of evidence beats contradictory
  evidence** — a missing counterparty field is a provider data gap (common on batch bookings),
  while an explicit different IBAN positively identifies a different counterparty, so it is
  never an acceptable reverse leg. Ties break on closest booking date, then id (deterministic).
- **A credit the reader confirmed takes one debit, over every run (#2826, APP-9).** Both pair
  paths take a credit the reader marked internal as a candidate only while no visible row links to
  it (`transfer_matcher._linked_to`); a link the reader made FROM the credit does not take it, as
  `_link` keeps theirs. Linked to its debit by one run, it was a candidate again for the next sync,
  which linked a rent of the same amount to it as well, and the rent left spending
  (`tests/test_audit_finance_c_confirmed_credit_taken.py`). A pending row hidden behind its booking
  still holds its pair (#2904): the booking takes the flag, not the link, so a row is taken too
  when a hidden row links to it whose booking holds the transfer flag, or when it is the booking of
  a hidden row that is paired (the walk's rule for a one-sided debit, APP-14, on the credit side);
  read as visible linkers only, the credit the hidden row links to, or the booking of a paired
  pending credit, took a rent of the same amount
  (`tests/test_pot_leg_typed_after_the_bank_and_hidden_pending_pairs.py`).
- **A second link to one credit comes down on the next run (#2859, item 2).** What APP-9 stops for
  new links, every run repairs in a ledger that holds one already
  (`transfer_matcher._lower_second_links`, step 1c, before the walk): of the visible debits that
  link to one visible credit, the one the credit links back to keeps its pair; with no link back the
  nearest day, then the lowest id, unless the reader linked one of them by hand, whose link stands.
  Each other debit the matcher linked, and that moved no pot, is unmarked again (`cat_internal`
  cleared, as step 1b does), so the walk pairs it with a credit of its own in the same run, the
  one-sided pass flags it, or it counts as the spending it is
  (`tests/test_audit_finance_c_second_link_lowered.py`). A pending debit hidden behind its
  booking counts as a linker when the booking took its flag and links nowhere itself, one leg with
  that booking (#2924): a rent a run linked to a credit the hidden row holds comes down too; a
  hidden row is never written.
- **Each condition of the main pass has a test of its own (#1652).** What the counted mutation
  run of 26 September 2026 left alive of `match_internal_transfers` (the window a caller passes,
  the settlement lowering's filters, a leg's direction, a hidden row in each query, the ranking,
  the cent buckets, and what the pass logs and counts) is pinned one condition per test in
  `tests/test_transfer_matcher_conditions.py`. Its docstring says why the fourteen it does not
  read are equivalent, and why one more is left alive on purpose.
- **A one-sided debit pairs with a credit a later run finds (#2826, APP-14).** The pair walk reads
  the unflagged debits first, then those an earlier run flagged one-sided (internal, unlinked, not
  the reader's, no hand-kept pot moved), so a credit that syncs a run later still becomes the
  debit's other leg; read after them, they take no credit an unflagged debit pairs with, and a debit
  to a stranger's IBAN waits for both (APP-8). Unwalked, a
  credit sent without a counterparty stayed income (`tests/test_audit_finance_c_late_credit_pairs.py`).
  Not walked again: the booking of a pending row that was already paired (`same_booking._hand_over`
  hands on the flag, not the link; the hidden pending row holds the pair), which otherwise took a
  genuine credit of the same amount and dropped it from income.
- **A credit flagged one-sided is a candidate leg again (#2924, APP-14).** The savings account that
  syncs first has its credit from the current account flagged one-sided; the debit that syncs a run
  later found no credit in the pool, which held only unflagged credits and credits the reader
  confirmed, so both legs stayed one-sided for good. The pool now also holds a credit flagged
  internal by the matcher with no link, no pot it moved and nothing linking to it (the walk's rule
  for a one-sided debit, `_ONE_SIDED_ROW`, plus `_linked_to`), and `_link` writes it only while it
  is still that. By the reverse cross-reference only a debit that names nothing takes one, neither
  an IBAN nor a name: that path reads only the credit's side, and a rent to a stranger's IBAN or a
  card payment that names only the shop, of the same amount, left spending
  (`tests/test_a_one_sided_credit_pairs_again.py`).
- **A one-sided debit is walked again only when what its walk reads changed (#2924, APP-14).** A
  walk that finds a one-sided debit no credit leaves a key on it, `transactions.one_sided_walk_key`
  (`ce72d869c538`): a digest of the row's own fields, every pool credit of its amount, the own
  accounts as the run read them (in id order), the two windows and the matcher's own source. The next run lists
  the one-sided debits with those columns alone and loads and walks only those whose key differs,
  so a new or freed credit of the amount, an account added or changed, a new window or a new
  version walks them again. No key is left when a credit of its amount went to a pair of this
  run (a pair changes the flags the walk reads), nor on a debit that waits for a pot's leg typed by hand (APP-10), whose pairing reads
  more; the write keeps `updated_at`, so the re-sort after a rematch does not take the rows. A run
  that skips gives the ledger a run that walks them all gives
  (`tests/test_an_unchanged_one_sided_debit_is_not_walked_again.py`). Measured on an invented
  ledger of 54,000 rows with 8,000 one-sided debits, three rounds of seven runs with nothing new,
  alternated: median 7.42 s before, 7.05 s after. The pair walk loads 40,410 rows instead of 48,491;
  what is left is the unflagged walk and the one-sided pass, which read every unflagged row.
- **Both legs are in one currency (#1343).** The pair filters compare the currency as well as the
  amount (`_same_currency`); EUR -100 was paired with an unrelated USD +100 on an own dollar account,
  and that credit — income — left the totals. A cross-currency transfer is a conversion whose legs do
  not share a figure, so no real pair is lost; its dollar leg is still flagged by the one-sided pass.
- **Exact since #1849 (ADR-0045): the same amount is the same whole number of minor units.** Every
  pass compares the rows' `amount_minor` twins in one currency, and the twin is the lookup key
  itself: a pair, a card's settlement, the pair without an IBAN, a payment service's funding, and
  the hand mark that blocks a one-sided transfer, whose key now carries the currency (the same
  figure in another currency no longer blocks, #1343). The half-cent tolerance and the three cent
  buckets it needed went; a row without a twin pairs with nothing. The windows and the name rules
  stay. There is no rate tolerance in the matcher: two currencies never pair. A pot moves by
  `Money` in its own currency, the balance read from the float the object holds by the twin's rule
  (`_money`, because the twin is written at a flush) and written back from the exact figure: a
  move in another currency is converted once, rounded once to the pot's own grid (a yen pot in
  yen, a dinar pot in fils, where every pot was rounded to two decimals), and a pending row's move
  handed to its booking is the difference of two moves, each rounded once, so the pot stays on the
  grid. Parity (`tests/test_transfer_matcher_parity.py`, `backend/scripts/money_parity.py` and a
  dump of the linked pairs): on both demo households every pair, flag, pot move, take-back and
  figure is the same; the tables name each changed decision (half a cent off the grid, two amounts
  either side of a half cent, three-decimal currencies, the block in another currency, a converted
  half cent, a pot off the cent grid, the hand-over's difference).
- **The internal-transfer reconciliation is exact too (#1849).** `reconciliation_in_base` weighs
  each one-sided leg by its twin, converted once into the installation's base; two legs that
  reference each other reconcile when the offset, in whole minor units of the base, is at most
  3 % of the larger leg (the module's band), compared exactly: a band about a rate difference, so
  it stays relative, and its floor of half a cent (float noise) went. The residual is each currency's
  total of the orphans' sizes converted once (#1956: a signed total let two opposite legs cancel to
  nothing); the dashboard endpoint and the monitor read it as it is (its float view went with its
  last caller). The push still sends the count, never the residual (#1722).
  An offset of exactly 3 % is now inside the band; the float put about half of those outside.
  `tests/test_reconciliation_parity.py`.
- **A payment service's funding is one spend (#1395, ADR-0036).** An account the reader types
  `payment_service` (PayPal) books the shop; the bank books the money that paid for it — two
  debits, which the pair path cannot join. The last pass, `_match_payment_service_funding`, flags
  the bank row internal and links it ONE way (`matched_transfer_id` on the bank row only) to the
  service's row, which stays the spend and is never written; refunds mirror it. Proof, all of it: a
  linked, active, own service (a hand-kept one's rows are outside the cashflow scope); its row not
  internal, not hidden, not left out of the totals; the bank row on an own account that is not a
  payment service, not filed or marked by hand, same currency and signed amount in whole minor
  units (#1849; within `MONEY_EPSILON` before),
  within four days either way (the module's own constant, measured on production on 25 September
  2026, not the transfer-window setting); its counterparty a payment channel (`merchant_lookup.payment_channel`), and the one the
  service's name names (`payment_channel_named`) when it names one. One to one, nearest date first,
  a tie logged. Two rows of ONE sign linked is a funding link by construction, because every pair
  joins a debit to a credit, so the pass re-reads its links every run and lowers one whose service
  row no longer counts, handing its category back to the categoriser; the reconciliation reads a
  funding row as paired. Turning the kind on or off on the card rematches at once (the accounts
  endpoint's PATCH). `tests/test_transfer_matcher_payment_service.py`; each condition of the pass on
  its own, with the links made and lowered it returns, in
  `tests/test_transfer_matcher_payment_service_conditions.py` (#1645).
- **A card's settlement pairs, or it is spending (#1553, ADR-0037).** A debit to a card's
  `settlement_iban` resolves to every active own card that carries it (an own account's IBAN is
  never read as one), and the pair path joins it to a credit on that card of the same amount in
  whole minor units (#1849; within `MONEY_EPSILON` before),
  in the same currency, within four days either way (a constant in `transfer_matcher`) instead of the
  transfer window. Without such a credit it is spending: the one-sided pass skips it, and a
  one-sided flag an earlier run left on it (internal, unlinked, not the reader's mark, not hidden)
  is lowered before the pair path, its `cat_internal` handed back to the categoriser. The settlement
  IBAN is not in `own_iban_select()`, so only the pair's flag keeps the payment out of the figures.
  `tests/test_transfer_matcher_card_settlement.py`.
- **The text fallback never reads a card's number that is no IBAN (#1552, the owner's decision of
  25 September 2026).** The last fallback finds an own account's `iban` value inside a row's counterparty name
  and description. A hand-kept card made from an ICS statement keeps the customer number there,
  and a description naming it made the payment a transfer to the card by the text alone:
  one-sided, or paired within the transfer window, where ADR-0037 pairs a settlement only through
  the card's `settlement_iban`. The fallback reads `text_ibans`, every own account's identifier but
  a `card`'s that is not IBAN-shaped (`_IBAN_SHAPE`); a card with a real IBAN is read as before, the
  names half is unchanged (a card's name in the text can still make a transfer), another account's
  number that is not an IBAN (an ING sub-savings number) is still read, and `account_ibans` keeps the card for the cross-reference and
  the credit pool. `tests/test_transfer_matcher_card_number_in_text.py`.
- When toggling `is_internal_transfer=true` via API: force `category_id=cat_internal`.
- When toggling off and current category is `cat_internal`: fall back to `cat_uncategorized`.
- `cat_internal` is the matcher's conclusion, never a destination: a row's PATCH, the bulk write
  (#357), a hand-typed row, a split part and a rule's create or edit (#1956) refuse it (422). A
  hand-typed transfer is the `transfer` kind, which files it there itself.
- **The reader names the other leg (#1075):** `GET /transactions/{id}/transfer-candidates`
  (`endpoints/transfer_candidates.py`, read-only, its own file) lists the rows on another account
  with the same amount the other way in the same currency, exactly on the `amount_minor` twins
  (#1849, where half a cent let a leg four fils off through), within a fortnight either way (the
  module's own constant — wider than the matcher's window because a missed pair is one that window
  did not hold),
  not hidden as a duplicate, not yet paired; nearest date first, ten at most.
  `POST /transactions/{id}/transfer-partner` (in `endpoints/transactions.py`) makes the pick: both
  rows `is_internal_transfer=true`, `category_id=cat_internal`, `matched_transfer_id` each way,
  `is_manual_override`/`is_locked_by_user` like any override, a feedback row per row whose category
  changed; a leg either row had before is freed as #1019 frees it, and a leg the reader's own
  earlier pick had locked is handed back to the engine, which decides it again through the cut (#1354 — it used to get its remembered default back, a guess the cut would hold as a question). Refused (422) when the two rows share an
  account, a sign, a currency mismatch, a minor unit of difference, or one is a duplicate. Undo is the
  flag button: lowering it frees both legs, and the other leg, locked by the pick, is handed back to
  the engine the same way — `_unlink_transfer_pair` does it on every path that frees a leg — so it
  waits as a question when nothing files it, instead of locked in Uncategorized (#1586). The leg
  the reader lowered the flag on (`PATCH` with only `is_internal_transfer: false`) keeps the
  override, because that is the refusal the matcher reads (manual and not internal; handed back to
  the engine, the next pass paired the two again, measured), but not the lock: the reader said what
  it is not, not what it is, so `questions.waiting_conditions` asks it too (#1742). **A leg the
  reader marked as a transfer by hand keeps that mark (#1982)** when the matcher paired it (the
  matcher gives such a row only the link) and the other leg is freed by any of those paths: only the
  link goes. A partner is handed back to the engine only when the link was the reader's own, both
  legs the reader's before the step (`was_manual`, which `PATCH` reads before it sets the override);
  `tests/test_a_partner_marked_by_hand_keeps_its_mark.py`.
- **A row hidden by the reader, and the reader's own name for a counterparty (#1234):**
  `POST /transactions/{id}/hide` is ADR-0013's soft-merge with the row as its own survivor
  (`duplicate_of_id = id`; addendum on the ADR) — no new column, every exclusion holds, `unmerge`
  restores, a manual row's balance moves as on a merge. The other leg of a transfer is freed
  through `_unlink_transfer_pair`, on this route and on the import undo, which hides each row the
  same way (#1725), and on `POST /duplicate-suspects/merge` for each copy it hides and
  `POST /duplicate-suspects/hide-again` for each row it hides again (#1775: a row hidden before
  #1725 came back still linked, and a put-back row can be linked again before that Undo): it used
  to keep its flag and its link to a hidden row. **The merge hands the reader's work over (#2825, TXN-5)**, as the
  repair does (#1964): a hidden copy's receipts go to the row that stays, and its counterparty label
  when the survivor has none; exclusion is not carried (the survivor counts as before). `unmerge`
  does not take them back: the endpoint keeps no record, and they stay on the same booking. A
  survivor deleted (`put_copies_back`: one typed row, or a hand-kept account) gives its receipts to the
  copy that comes back in its place, the first by id, so a handed-over receipt is never deleted with it. **A delete frees it too (#2270):** `DELETE
  /transactions/{id}` of a typed row and `DELETE /accounts/{id}?force=true` of a hand-kept account
  free the other leg of each row they delete (the foreign key took only the link, and the bank row
  stayed flagged internal, out of every total), and a copy merged into a deleted row comes back as
  `unmerge` puts it back (`put_copies_back`: with its move, the loan check first), where the
  foreign key's `SET NULL` showed it again without the move;
  `tests/test_a_deleted_row_frees_what_leaned_on_it.py`. **One loan check for the whole delete
  (#2757):** the deleted row's own give-back and its copies' put-backs are added up per account
  (`transfer_matcher.steps_would_lift_a_loan`) and refused (422 `loan.in_credit`) only when the sum
  raises a hand-kept loan above zero; asked one by one, a row whose copy takes back what it gives
  was refused, and so was a force-delete whose copy's move lands on the account being deleted. **A
  force-delete takes back its rows' moves (#2779):** a row of the hand-kept account whose one-sided
  pass moved ANOTHER hand-kept account gives that move back as deleting the one row does
  (`put_copies_back` with the rows as `deleting`: a merged copy among them gave its move back when it
  was hidden and gives nothing again), in the same loan check; the cascade used to leave the move on a
  pot no row named. A copy on another account merged into one of them comes back with its move in
  that check, so where that move and the taken-back one cancel out on a loan the delete goes through
  (#2781). A hidden row on a LINKED account still
  moved the bank's balance, so the balance walks count it: `duplicate_pairs.moved_its_balance` is
  the predicate for the net-worth walk (which a past month's Ready to assign reads), the reconcile
  sum, the transaction list's running balance and the sync's snapshot backfill (#1345); a merged
  copy, a hidden hand-kept row and a row an undone import hid (its own survivor, the run's
  `undone_at` set) do not count, while a statement row the reader hid by hand counts like a synced
  one (#1574). Nor does a row the bank has not booked, pending or on hold (`same_booking.is_pending`),
  standing or hidden: the balance the sync stores is the booked one (#1612, #1743), so such a row
  gets no running balance in the list either. The walks read that status from
  `transactions.bank_pending` (#2827, F1; migration `6b1e4d9a2f37`), never from a row's payload:
  searching every payload's text cost about half of the first screen's backend time on a long
  ledger. The column is not mapped; two triggers keep it equal to `is_pending` of the payload on
  every write, as the money twins are kept (§8). Today's buffer and budget money take a standing
  pending debit off it (#2005, `same_booking.unbooked_debits`; dashboard-and-features.md). `transactions.counterparty_label`
  (migration `311df03c8ac3`, expand-only) is the reader's name beside the bank's text, written by
  PATCH as an annotation (no override flag), read by the list, the detail and
  `GET /counterparties/{name}` (`label` = the most common one among the rows); rules, the memory
  and the model keep matching on `counterparty_name`.
- **A duplicate is one currency, and the two-cent band holds its edge (#1344).**
  `duplicate_pairs` holds the one amount test the screen (`same_movement`) and the merge share: the
  duplicate tolerance, which on floats needed a slack, because 49.99 - 49.97 is a hair over 0.02 in
  binary. The screen pairs rows of one currency only, and the merge refuses (422) a
  row in another currency than the survivor unless `override_amount_mismatch` is set.
  **Exact since #1849 (ADR-0045):** `same_movement` compares the `amount_minor` twins, and the band
  is two hundredths of the pair's currency in its minor units (`duplicate_band_minor`: 2 cents, 20
  fils, 0 yen), so the edge needs no slack: two cents apart on millions, where the float slack was
  outgrown, is inside it now. `within_duplicate_band_minor` is the same test in Python, and the
  merge guard and the screen's day-apart pairs read it; the float `within_duplicate_band` and
  `same_booking.same_amount` had no caller left and are gone (#1849), and `same_booking.probable_match`
  is `probable_match_similarity`, the name its answer has. `schemas.currency.twin_code` is the code a
  row's twins were written at (a hundredth, XXX, for an imported "€"), the grid `refuse_off_grid`
  checks such a row on, which the rule preview and the tester's sample read a row's amount at. **`duplicate_suspects` decides on the twins
  too:** its stretches are one `amount_minor` each (`same_amount_minor`, a row without a twin in a
  stretch of its own), so the screen, the merge guard and the pairs decide in whole minor units of
  one currency; a stretch split on the float kept two rows of one twin half a cent apart together
  or not by the subtraction's noise, and the day-apart band left out a pair two cents and a bit
  apart off the grid or two cents apart on millions (`test_duplicate_suspects_parity.py`).
  **`same_booking` compares minor units too:** the same amount is the same
  integer (`same_amount_minor`), the pairing's key is the currency and that integer, and a booking
  replaces a pending row by `replacement_drift`, the drift in minor units within the band or a
  fifth of the pending amount, inclusive (on floats a third of the pairs exactly a fifth apart fell
  out). A statement line not written yet carries the twin its float will get (`Booking.amount_minor`).
  What stays a tolerance is no money: the drift share, the windows (days), the name similarity.
  Every decision is the float rule's except where the float answer depended on the values rather
  than on the difference: half a cent off the grid, a drift of exactly a fifth, two cents apart on
  millions, and a three-decimal currency, where half a cent was five fils. `test_same_booking_parity.py`
  and `test_duplicate_pairs_parity.py` hold the two to each other and name those cases, each with
  EUR and USD as the base.
- Frontend shows internal styling if **either** `is_internal_transfer=true` **or** `category_id=cat_internal`
  (covers legacy rows).
- **A pot's leg booked by hand pairs with the bank's leg up to four days off (#2826, APP-10).** A
  debit the walk paired with nothing, naming one hand-kept pot, is then paired with the pot's leg
  the reader typed as a transfer (`_pair_hand_legs`): a `manual_` row, the reader's own, internal,
  linked to nothing, of the same amount and currency, within four days, and
  naming no account (or the debit's own; "cash" is a transfer of its own), nearest day first over
  every such pair, so a credit in the pair window always wins and the order the rows synced in
  decides nothing. The bank books its leg a weekend later, and past the pair window the one-sided
  pass moved the pot a second time for one transfer (`tests/test_audit_finance_c_pot_legs.py`).
- **A pot's leg out booked by hand pairs with the bank's credit for it (#2859, item 1).** The
  outgoing side of the rule above: the walk reads unmarked debits only, so a "transfer out" the
  reader typed on a hand-kept pot is never its debit, and the one-sided pass moved the pot a second
  time by the bank's credit that names the pot. After every pair path, a credit none of them took
  that the one-sided pass would move a pot by (the pot it names by the pass's own rule,
  `named_account`) is paired with the pot's leg out the reader typed (`_pair_hand_legs_out`): the
  same rules, a `manual_` row, the reader's own, internal, linked to nothing and nothing linked to
  it, the same amount and currency, within four days either way, naming no account or the credit's
  own, nearest day first. The credit is linked to the hand row and the hand row, keeping the
  reader's flags, to the credit (`tests/test_audit_finance_c_pot_legs_out.py`). **The order of the
  two legs no longer decides (#2904):** synced first, the bank's leg was flagged one-sided and moved
  the pot, and the hand row typed afterwards moved it again (1,000 to 900 to 800). After 4c, a bank
  row the one-sided pass moved a pot by, still unlinked, pairs with that pot's hand leg of its
  amount by the same rules (a credit with a leg out, `_pair_hand_legs_out`; a debit with a leg in,
  APP-10's `_pair_hand_legs`), and the pot gets the move back as linking the legs by hand gives it
  (#2273, `_link_and_give_back`): once, as the pass converted it, nothing from before the balance
  was stated, never a loan into credit; with no rate to convert it the pot keeps the move
  (`tests/test_pot_leg_typed_after_the_bank_and_hidden_pending_pairs.py`). Such a row is read at
  its move's own figure (`moved_manual_minor_units`), in the pot's currency as the hand row is, so a
  pot in another currency pairs too (#2924,
  `tests/test_pot_legs_foreign_currency_and_hidden_second_links.py`). **A cash move is no bank row's
  copy (#2924):** a pot's leg out naming no account pairs with neither credit (4c, 4d) while another
  hand-kept account holds a leg in of its amount and currency within four days, unlinked, naming no
  account or the pot, with no bank row of its own (none the walk or 4a paired it with, none a debit
  into that account, unflagged or moved, would pair it with by APP-10's rules); one leg in answers
  for one leg out, first a leg out naming its account, then one with a credit it could be the copy
  of (on several pots, each pot's nearest: the data cannot tell which is the cash), then one with
  none, then the nearest day (`_cash_moves_out`). A leg with no credit may wait on one that has not
  booked yet (a weekend, a late sync), so it never frees a pot's leg that has one. Cash from an ATM looks like any payment of its amount, so it is
  no evidence. Paired, the pot moved once for two moves
  and read the credit's amount too high. Where the data cannot tell a cash move from an unrelated
  leg in, the pot reads lower, the safe side. A pot's leg in keeps pairing (4a, 4d): absorbed there,
  the pot reads lower too (`tests/test_pot_cash_leg_is_a_move_of_its_own.py`). **The order of
  typing and syncing does not decide it (#2965, item 2):** a leg in typed after a run linked the
  pot's leg out to a credit (4c, or 4d after its give-back) is read with that link as if both legs
  were still free: the rule sees the linked leg and its credit beside the unlinked ones
  (`_links_out_to_read_again`). Only a link the matcher wrote is read so (a bank credit the reader
  never marked, linking back, moving no pot); a link the reader made stands. A linked leg the rule
  takes comes off its credit (`_free_hand_leg_out`), and in the same run a second leg out of the
  pot may pair with that credit (4c), or else the one-sided pass moves the pot by it: a jar of
  1,000 with a cash move of 100 and a bank transfer of 100 reads 800, not 900, whichever came
  first. A leg in deleted or retyped later answers for nothing, and the next run pairs the pot's
  leg with the credit again and gives the move back (4d): one move, 900. Only a run that moves
  pots reads a link again: in one that does not (a categorisation reset's), the freed credit would
  be flagged with no move and never read again. A 4d link on a pot in another currency (the
  credit's amount is not the leg's) is not read again, and keeps the order-dependent reading.
  **The legs in are read near each leg out (#2965, item 4):** of its amount, within four days of
  its day, never from the oldest leg out on. A cash move the rule holds back never links, so that
  read grew with history; now it grows with the legs that can pair, and decides as before
  (`_hand_legs_out(near=...)`, `test_the_read_of_legs_in_stays_near_each_leg_out`). Two cases stay
  on the safe side because the data cannot decide them (#2965, items 1 and 3): a pot's leg with a
  credit beside another pot's leg with none is held back until the reader names the wallet on one
  of them, and a withdrawal at a cash machine does not count as the wallet leg's bank row (a debit
  of the amount says nothing about where the cash went), so the pot reads lower, never higher.
- **Manual account balance auto-update**: when the one-sided matcher detects a transfer
  to/from a manual account, it automatically adjusts `Account.balance` by `-txn.amount`
  (opposite direction). This is idempotent: only unmatched transactions (`is_internal_transfer=False`)
  trigger updates (the pair walk's second read of a one-sided debit moves no balance); re-running the matcher on already-matched transactions has no effect, and a row
  that already carries a move (`moved_manual_account_id`) never moves a balance again (#1566: a row
  the reader un-marked before #1609 kept its move with the flag down, and the next pass moved the
  pot a second time).
  Bounded two ways: the transfer must be booked on or after `balance_as_of` — the day the
  balance was last stated, falling back to the account's creation day while that column is NULL
  (the form promises "later transactions count from here") — and
  **never on a `card`** (#594) — a payment into a card settles a debt rather than arriving as
  money, so adjusting there moved a hand-kept card's balance *up* by every repayment and net worth
  with it. A card's balance is not derivable from the paying side at all: what is owed depends on
  purchases, and on a hand-kept card those never arrive. The write stamps
  `balance_source='transfers'` (`card_balance.TRANSFERS`, in `COUNTABLE_BALANCE_SOURCES`), because
  the column records who stated a figure and this one was saying `user` about a number no human
  typed. And **never from a row the reader typed** (`manual_` ids, #1388, the owner's decision (b)
  of 24 September 2026): since such a row is no longer locked the pass reads it, but the reader
  stated both figures, and retyping the row's amount would not follow a move made here.
  **A transfer in another currency moves the pot in the pot's currency (#1574):** the pass converts
  the amount through EUR at the ECB quotes of the row's booking day (`transfer_matcher._in_pot_currency`,
  `exact_figures.conversion_on`, #1642: since #1849 converted once by the cross rate, `fx.to_base`
  into the pot's currency, rounded once to its grid; the same currency is not touched and reads no
  rate). It used to flag the row internal and move nothing, which only a DEBUG line said. With no
  quote the pot is left alone, a WARNING names the row, and while the ECB quotes both currencies
  (the quoted codes in `base_currency`, or the euro) **the row is not marked a transfer yet**
  (#1984): a marked row is read by no later pass, so it stayed internal with the pot short for good.
  That WARNING, the hand-over's and the take-back's name the cause (#2154): a pot currency that is
  no ISO code, a balance or a row's amount that is no finite number, and only otherwise the rate.
  Unmarked, every pass (each sync runs one) tries again, and the first one after a quote arrives
  marks it and moves the pot at its booking day's rate. So also a rate typed without an ECB quote
  for a currency the ECB quotes, which converts no exact figure (#1849) until the refresh replaces
  it. Meanwhile the row counts as what it looks like. A pass that moves no balance
  (`adjust_manual_balances=False`, the categorisation reset and `scripts/reset_categorisation.py`)
  leaves such a row unmarked too: it marked it, and the pot never moved once the rate came. A
  currency the ECB never quotes (the dirham) has no rate to wait for, so its row is marked as
  before, the pot stays as stated, a WARNING says the ECB publishes no rate for it, and a total that
  folds that currency is withheld (`test_transfer_matcher_oneside.py`,
  `test_a_legacy_pot_move_is_given_back_as_it_was_made.py`).
  The move is kept on the
  row (`transactions.moved_manual_minor_units`, #1743, migration `ed9f2d47b0b5`: in whole minor
  units of the pot's currency, signed as the row's amount), and taking it back gives back that
  (below). `GET /accounts/{id}/movements` lists what the pot moved by (`transfer_matcher.moved_by`:
  the kept move, else the row at the rate that made it, never today's), and the
  walks back over a past day (net worth history, the Ready to assign roll-back of #1573) take the
  kept move off in the pot's currency (#2273; they took the row's own amount, converted at the
  quotes of the day valued, so a pot moved by 90 euros for 100 dollars read 1010 before the move
  where it held 1000), and only a move made before that column by the row's own amount. And
  **never a hand-kept loan into credit (#1574):** a move that would leave a `debt` pot above zero
  is skipped — `schemas.account.loan_in_credit`, the one check the account create and PATCH
  routes, a typed row, a retyped amount, a typed row moved onto or off the account, and a row
  hidden (on its own or by an import's undo, #1725), merged, deleted or put back whose move would
  raise the loan above zero make too, and since #1952 an import putting back a row an undone
  import hid, the double-import repair and its undo, and a lowered transfer flag (those
  answer 422 with the code `loan.in_credit`; the Undo of a put-back group counts such a row as
  `left` instead). `transfer_matcher.would_lift_a_loan_into_credit` asks it of both halves
  `reverse_manual_balance` moves, read the way that step reads them, or of the pot's half alone
  (`pot_only`) for the lowered flag, which gives back only that; a step that lowers a loan
  is never refused. The import asks after its own check (`_restored_rows_move`): a row put back
  and hidden again behind the bank's copy makes no move, so it refuses nothing. The sync asks
  through `sync_would_lift_a_loan` and, asking no one, leaves the row and its move as they stand
  with a WARNING: a pending row it would hide (on its own or behind its booking), a row it hid
  that is listed again (it keeps its `hidden_by_sync` note, so the next run asks again), a booking it would mark as a statement row's copy, a row the force
  resync would delete.
  Classification is deliberately unbounded by all of this: a transfer to an account you own
  is internal whatever its target's kind or date — only the balance write is refused.
  `balance_as_of` is stamped with today wherever a person or a provider **states** a balance
  (create, restate, `?force=true`, reconcile, and every sync write), and deliberately **not** by a
  movement that carries its own dated transaction, nor by the matcher itself: stamping inside the
  one-sided loop would push the bound past a leg it has not reached yet. Anchoring on the
  `AccountBalanceAdjustment` audit log instead was measured and rejected — that row is written only
  when the number *changes* (`accounts.py:287`), so confirming an unchanged balance, the commonest
  thing a reader does, would leave the anchor behind (#626).
  **Which movements count against a hand-kept balance (rule B, #627, decided 4 September 2026):**
  what comes from outside — a sync row or an imported one, `imp_stmt_` and `imp_` alike (an
  imported one also carries `source_line_hash`, the re-import key of #794: sha256 over account,
  date, amount and the raw source line, unique per account where present, NULL on synced rows and
  on rows imported before #849 that `scripts.stamp_source_line_hashes` has not keyed from their file) —
  counts from `balance_as_of` (the date bound is what keeps a statement the reader already folded into
  the figure from counting twice; the prefix no longer decides); what the reader books by hand
  (`POST /transactions/manual`) always counts, because it is their own fact; and
  `POST /accounts/{id}/reconcile` writes to linked accounts only — on a manual account the stored
  balance is the statement, and the summed figure has no date bound, so the write is refused
  with 409 while the comparison stays readable. The sentence under the balance field
  (`accountsPanel.balanceHint`) says exactly this.
  **Taking a move back is one step (#1566).** `transfer_matcher.reverse_manual_balance` gives back
  what a row moved (a hand-typed row's own account, and the pot on `moved_manual_account_id`
  through its pot half `reverse_pot_move`, which lowering the transfer flag takes alone, #1609),
  and every path that hides or deletes a row takes it: merge, hide, undo import, delete, the
  double-import repair (its undo puts the move back, as unmerge does; a run recorded before #1566
  took none back and puts none back), the sync's check when it hides a pending row the bank no
  longer lists on its own (#1606; listed again, the row takes its move again) or marks a booking
  as a statement row's copy, and the force resync with `clear`, which gives back the move of each
  visible row it deletes — the bank's own rows dated on or after the day its listing starts
  (#1706, #1776) —
  so the reload moves the pot once (a row
  dated before that day keeps its move: nothing brings it back, and the payment did reach the
  pot). It reaches no further back than the pass moves (`moves_count_from`: `balance_as_of`, else
  the day the account was made): a move dated before a restatement is inside the figure the reader
  typed. A pending row the bank books under a new id hands its move to the booking instead
  (`hand_over_move`; the pot takes only the difference in amount), or gives it back when the
  booking, listed a run earlier, already moved the pot itself; and a booking that took a pending
  row over and is then marked as a statement row's copy hands that move on to the row that stays
  when its transfer mark goes there (`hand_over_move`, #1980), never to a row the reader typed
  (#1388), and otherwise gives it back. **In the pot's own currency
  (#1574), as it was moved (#1743):** each of these gives back, or puts back, the move the pass
  kept on the row (`moved_by`), and only a move made before that column kept one is converted
  again, at the rate that made it (`_as_it_was_moved`: `fx.rates_on` of its booking day, a rate
  typed without an ECB quote included — the one place a typed rate is read, and only to undo what
  it did: such a move moved the pot 1000 -> 1090, and the quotes alone gave nothing back); the hand-over moves the
  pot by the booking's move, converted then, less the pending row's kept one, and the booking keeps
  its own. Converting again was the rule until #1743, and it left a rest in the pot: the ECB
  publishes a day's rate that afternoon, so a transfer the pass read on its own booking day was
  moved at the day before's rate and given back at the day's own (1010 where 1000 was right,
  `test_a_pot_gets_back_what_it_was_moved.py`). With no rate and no kept move
  `reverse_pot_move` leaves the pot alone, a WARNING names the row, and un-marking
  (#1609) keeps the row's `moved_manual_account_id`, so the pot still lists the move. A booking
  whose amount would take a hand-kept loan above zero carries no move, and the pending row gives
  its move back: where the pass leaves the loan when it meets such a booking on its own.
  **Once, also for two requests at once (#1994).** Hide, merge, the put-back (`unmerge`), the
  group's hide-again, the import undo and the double-import repair's undo change the row with one
  conditional UPDATE (`soft_hide.mark_hidden`: `duplicate_of_id` set only where it is still empty,
  or cleared only where it is set), and only the request whose UPDATE matched the row moves a
  balance; the other leaves the row out of its count (the import undo counts it as hidden
  already). Deleting a typed row hides it that way first, and gives the amount back only when this
  request hid it; the second delete still answers 204. The move itself is made in SQL from what the
  database holds (`transfer_matcher._shift`: the float set from the minor-units twin plus the
  change; the twin is then restamped from that figure by the triggers' own rule, `restamp_sql`,
  so past the exact range it is NULL as a trigger leaves it), so two requests that each move one balance keep both
  moves. A balance the session has moved and not flushed yet (the transfer pass's, in a sync)
  moves on that figure in Python, which the flush writes. Measured with two connections on a WAL
  file: `test_two_requests_move_a_hand_kept_balance_once.py`.
  **A pot moved before these fixes is repaired by hand, never by an update**, because the repair
  changes a figure the reader is the authority on. `scripts.fix_pending_pot_moves` gives back the
  move a pending row still held after the sync hid it behind its booking before #1566: when the
  pass moved the pot for the booking too, or when neither row is a transfer any more (the pending
  row marked so before #1609, the booking taking the mark over). A pending row the reader merged
  into its booking by hand looks the same in every column but gave its move back when merged
  (#1340). The clock places a row with the sync's hides when it last changed within ten minutes of
  its booking being written, and no later than the booking, which the sync changed there or after;
  a merge by hand within those minutes, whose booking changed after it, passes too, and repaired it
  gave its move back twice. **So the clock does not decide on its own (#1978):** the dry run lists
  the rows it places by id and day, and `--apply` repairs only the ids named after it, never a row
  the clock ruled out (`test_fix_pending_pot_moves.py`).
  `scripts.fix_no_transfer_pot_moves` takes the move back from a visible row marked no transfer
  before #1609, through `reverse_pot_move` as the three PATCH paths do, and clears the record. It
  leaves a hidden row (hiding by hand gave the move back; one the sync hid is the first script's),
  and a row in another currency than its pot, into a card or typed by hand: the pass moved none of
  them before the fix, so such a record comes from the IBAN backfill of #1196. Both are dry runs by
  default, back the database up before `--apply`, print counts (the pending one ids and days as
  well) and never an amount, take nothing back from before
  the balance the reader stated since, and change nothing on a second run. Run the pending one
  first: a booking marked no transfer loses its record to the second, and the first reads that
  record.
- **Two own accounts without an IBAN pair on the amount, the days and the words (#1795).**
  American bank data through SimpleFIN names no IBAN on either side, so a checking row paying the
  card and the card's row of it stood as spending and income: measured on the code before this
  pass, `match_internal_transfers` linked 0 of them. `_match_without_iban` runs after the pair
  path: a debit and a credit on two different synced (non-manual) own accounts whose `iban` is no
  IBAN (not a payment service, which has its own pass), neither row naming a counterparty IBAN,
  booked rather than pending, the same amount in whole minor units of one currency (#1849), within
  the pair window (the card settlement's four days when the credit lands on a card), and BOTH rows
  saying "transfer", "payment", "autopay", "pmt", "thank you" and the like in their own text. Each
  must have exactly one such partner, both ways, or nothing pairs (R1). An account with an IBAN
  keeps its rules: an issuer's IBAN on a European row still pairs only through the settlement IBAN
  (ADR-0037). Its pairs count under `pairs=` in the pass's closing line.
  `tests/test_transfer_matcher_without_iban.py`. **Measured** on the synthetic American ledger
  (#2002; the ledger and where it comes from: "The American variant" below), on ten moves with no
  IBAN on either leg, as SimpleFIN delivers them (checking paying a card, checking and a second
  bank's checking by an online transfer, a Zelle and an Interac e-Transfer to the reader's own
  name): 8 pairs linked leg to leg, and no link to a wrong row in the whole ledger. The two left
  are the pass's own rules: a card's credit six days after the debit, and a debit with two credits
  of its amount (R1). The floor is `test_the_american_ledger.py`. **A pair that fits on everything
  but the words is asked, not linked (#1843):** when the credit lands on a card,
  `questions._card_payment_pairs` (the same accounts, booked rows, amount — in whole minor units —
  currency, days and one candidate each way, counted over every row rather than the worded ones,
  and not both rows worded) puts it on the question screen; the answer links it through the manual link. The matcher is unchanged
  and reads none of it. `tests/test_a_card_repayment_without_the_words_is_asked.py`.

### Categorisation (`app/services/categorization.py`)

- Regex rules are validated on create/update (no broken patterns in DB). **A repeat inside a
  repeat is refused (#1970):** `schemas/rule.py::nested_repeat` flags a quantifier over a part that
  holds a variable-length quantifier (`(\w+\s?)+`, `(a*)*`, `(.*,){2,}`) or over two parts of
  varying length, where a `?` counts and so do alternatives of unequal length (`(\d?\d?)+`,
  `(\s?\w\s?)+`, `(a|a?)+`), since two such parts share one run in every way; it reads `re`'s
  own parser. A fixed count (`(\d{2})+`) or one optional part (`(ab?)+`) passes, as every shipped
  and demo pattern does.
  `POST`/`PATCH /rules` and `POST /rules/test` answer 422 with `detail.code`
  `rules.nested_repeat` (the form says what to change), and the copilot's `create_rule` refuses
  it. `re` keeps the GIL through one match, so a worker thread or a time limit cannot cut such a
  match short: the refusal, and the skip of a pattern stored before it, are the guard. The engine
  (`compile_rules`), `/categories/suggest` and the re-apply scan behind a rule edit or delete skip a
  stored one; `RuleRead.pattern_skipped` marks it and the Rules page shows *pattern skipped*. Every
  field is cut at two thousand characters before a rule reads it, the preview's bound, so the engine
  reads what the preview counts. A pattern that nests nothing can still be polynomial (`.*.*x`):
  that bound, not a refusal, is what limits it.
- **A rule write re-files the history it reaches** (`api/v1/endpoints/rules.py::_reapply_rule_change`).
  `POST`/`PATCH`/`DELETE /rules` used to commit the `Rule` row and return, so the engine only met a
  rule on the next sync — up to `SYNC_INTERVAL_HOURS` later — while the copilot's own `create_rule`
  action (`assistant_agent.py`) re-filed immediately, and the same app answered the same question
  two ways. The re-apply is **scoped**: the rows matching the old AND the new `(match_field,
  pattern)` are scanned, then `recategorize_all(transaction_ids=…)` runs over just those. Measured
  on a 12,828-row ledger — full table 26 s, scoped 0.3–0.8 s. The scan reads a field as the engine
  does (`_rule_field_match_span`, a wrapped description glued back), so a save reaches the rows the
  engine files (#2025). `POST`/`PATCH` return `RuleWriteResult` (`rule` + `matched` +
  `recategorized` + `timed_out`); `DELETE` returns `RuleDeleteResult`, the same three without the
  rule, and the Rules screen's undo bar says what moved (#2056). The scan has a 5 s limit, past which the
  immediate re-file is skipped, the answer says `timed_out` (both counts 0, never "nothing moved")
  and the save owes the whole table a pass: a row in `app_settings` (`rules.refile_owed`, no
  migration) makes the next sync, Enable Banking or SimpleFIN, re-file the whole table instead of
  only the rows it touched (`categorization.rows_to_refile`), and any pass over the whole table
  settles it, unless a later save owed it again while that pass ran. The scan thread stops with
  the limit, as the rule preview's does (#1597). A `PATCH` may leave out any field, but
  `null` only for the three a rule may be without (`category_id` and the two amount bounds): a null
  `pattern`, `match_field`, `priority` or `is_active` is a 422 (#1801), where `pattern: null` on an
  IBAN rule was a 500.
- **An IBAN rule comes with the party behind the number** (`GET /rules`, the designer's 2a of
  18 September 2026). Only when the pattern IS one plain account number (`schemas/rule.py::plain_iban`
  — no alternation, no anchor, no wildcard; a leading `(?i)` is tolerated): one lookup per rule,
  the most recent transaction carrying that IBAN, served by `ix_transactions_counterparty_iban`.
  `RuleRead.single_iban` says whether the ledger was asked; `counterparty_name` is null when it
  holds no transaction with the number yet, and the screen then says so quietly. A pattern that
  names two accounts or a whole bank gets no lookup and nothing said. On write, a plain IBAN is
  stored the way the transaction column stores it — no spaces, upper case — so what the row shows
  is what the engine matches (`_fold_iban_pattern`). The write responses never carry the name.
- **A rule Balance ships says so** (#2025). `RuleRead.shipped` is `shipped_rules.as_shipped`: the
  rule exactly as shipped and switched on, the engine's own test, so a rule the reader changed or
  switched off is theirs. The Rules page draws the engine's order (ADR-0026, the #1925 amendment):
  the reader's rules by priority, then Balance's under a heading of their own, and its reading line
  says so. The overview's `rules` (`categorization_governance.sorting_overview`, the "Your rules"
  row) counts the reader's own active rules only. A row's source mark says *Categorized by a rule*:
  the row does not say which rule filed it.
- **A correction is the rule for its counterparty, at once and undoable** (R8, owner's rule of
  22 September 2026; `services/correction_propagation.py`). `record_feedback` already taught the memory
  and the alias table; now it also re-files the counterparty's other rows — the same memory key: the
  name, or the IBAN where it is not a collection account — that the reader did not file by hand, through
  `apply_categorization`, so they follow the choice now rather than at the next full run. A reader's
  rule still comes before the memory; a counterparty the reader filed under two categories by hand is a
  split and nothing propagates. The row's "back to automatic" (`reset_to_default` on the PATCH) forgets
  the memory and the learned alias and asks the engine again, through the cut, with or without a
  remembered default (#1354 — it used to re-learn the old default as a `user` alias, which the cut never
  holds back, and a row without one kept the override's aliases), rebuilds what the reader's other hand-filed rows of that
  counterparty still say (`propagate_unlearning`), re-files the rows the memory had decided, and then
  asks the engine about the row itself once more (#1354): it first met the engine with the memory
  forgotten, so a counterparty the reader still files by hand elsewhere left it waiting as a question
  that the next re-sort filed. A memory key those other rows carry under two categories is a split and
  is not rebuilt (`category_memory.split_keys`), so the row waits as a question rather than following
  whichever of them was read last. The
  engine writes `categorization_source` on every re-derivation, so a row the memory had filed reads as
  the lexicon's after the undo. The rebuild covers the learned names too (#1554,
  `merchant_lookup.relearn_carried_aliases`): the reset forgets every `user` alias of the counterparty
  and an alias does not say which row taught it, so each name or IBAN it forgot that another row the
  reader filed by hand, and not with "don't remember", would teach is learned again from that row, under
  that row's category and today's rules. Any hand-filed row counts, not only the counterparty's (two
  branches of one shop share a name, not a raw name or an IBAN); only the forgotten strings are written;
  a name those rows carry under two categories is a split and stays forgotten.
- **One answer files its rows in one pass, and ends where one `record_feedback` per row ended** (#1531).
  `POST /transactions/bulk-categorize` (the selection bar, and every answer on the question screen) hands
  its rows to `categorization_governance.record_feedback_bulk`. The rows keep their order and every row
  that moved keeps its own savepoint, so a row that an earlier row's propagation already re-filed under
  the answer did not move and gets no feedback row, as before. What is no longer done per row is the
  reading: the rows the propagations can reach and the shared-IBAN verdict on every IBAN among them are
  read once (`correction_propagation.PropagationBatch`, two reads of the IBAN column for the whole answer
  where a 130-row question made 395); a memory key is written by the first row that brings it and the
  later rows' hits on it go into one update at the end, also when such a row brings a new key beside it;
  an alias is learned once per name and IBAN, and each of its search strings is read once per answer; the
  memory index and the merchant cache last across the answer's propagations and are told of every write;
  what the engine reads before its first row (the income and known category ids, the rules and the
  policy, `categorization.EngineTables`) and the latest decision of every row the answer can reach are
  read at its first propagation and handed to every later one, 1,845 statements for the benchmark's
  130-row question where it sent 3,262; and a
  counterparty's propagation is skipped when nothing was learned since its last one, because the engine
  would answer its rows the same. A test files one ledger both ways and compares the rows, the memory,
  the aliases, the feedback and the decisions; `backend/scripts/bench_bulk_answer.py` times a 130-row
  question on a synthetic 26,000-row ledger. Past 2,000 candidates for one row, which ones a propagation
  takes was never defined; the batch takes them in the order it read them.
- **The inline rule prompt is gone (#1313, 23 September 2026).** It climbed a ladder off the reader's
  manual history for a counterparty — a blanket rule, an amount-band pair, or a question — after every
  manual categorisation (`services/rule_suggestions.py`, `POST /categories/rules/suggest-smart`,
  `build-split`, `suggest/dismiss`). The question screen replaced it (`/questions`, see
  `dashboard-and-features.md`): Balance asks about a counterparty once, and one answer files every row
  of it through the memory. A rule is still written by hand, on the Rules page.
- `recategorize_all()` **skips** rows with `is_manual_override=True` (and `is_locked_by_user=True`),
  which is what makes the rule re-apply safe to run without asking.
- **A second call waits for the run in progress; it never skips (#1456).** `recategorize_all`
  runs one at a time behind a module lock, and a caller that found it held used to `return 0`
  with an info line. The import calls it over the rows it just wrote, so an import during the
  Settings re-file or a sync's categorisation phase left rows uncategorised: the running walk
  goes up `Transaction.id` and never comes back for a row that lands behind its position, and
  import ids are hashes, so which rows it missed was chance. A rule save, the model's proposals
  and the sync had the same hole. Now the caller commits its own session first (a flushed write
  holds SQLite's write lock, which the running walk needs at its next batch) and waits its turn.
  Callers are counted from entry to exit rather than read off `Lock.locked()`, which is False in
  the tick between a release and the next waiter waking. The cost is time: an import started
  during the Settings re-file answers when that re-file is done. The task routes still refuse a
  second run of one kind with 409, so one button never queues two full passes.
  `tests/test_an_import_during_a_refile_is_filed.py` holds a real re-file after its first batch
  and imports one row on each side of its position.
- **The reader's choice wins — always (owner, 21 September 2026; pinned in
  `tests/test_the_readers_choice_wins.py`).** A category set by hand is never overwritten by a rule,
  the merchant list, the model, a sync, the transfer matcher or a re-run: the engine, salary
  propagation and the matcher all skip `is_manual_override` / `is_locked_by_user` rows, and the
  dedup merge on re-fetch keeps the stored verdict. **A choice made while a re-sort runs wins too
  (#1982):** `recategorize_all` reads the flags with a batch and writes it a while later, so its
  batch and its salary pass send what they filed with the flags in the WHERE
  (`categorization._file_unless_the_readers`), not through the flush; a category the reader set in
  between stands, and the run does not count it (`tests/test_categorization.py`, two connections
  on a WAL file). So does the transfer matcher: its pair path, its pass without an IBAN and its
  one-sided pass write a row only while it is still unmarked by hand, not a transfer and not hidden
  (`transfer_matcher._write_if`), a pair both legs or neither (`_link`), and a hand-kept pot moves
  only for a row that was written; legs left that way wait for the next round
  (`tests/test_a_choice_made_while_the_matcher_runs_stands.py`). Its settlement lowering and the
  payment-service funding pass still read the flags as loaded. And **only the reader's choices are training
  data**: `retrain_model` trains on `is_manual_override` rows alone (twenty at least),
  `bootstrap_from_consistent_history` reads only hand-filed rows, `learn_merchant_alias` fires only
  from a user correction. Every retrain — whichever door started it — records a `ModelTrainingRun`
  inside `retrain_model` and commits it. Its scikit-learn imports run in a worker thread, as its fit
  does (#420): the first in a process loads scikit-learn and SciPy, and on the event loop it stalled
  every request for seconds after the first bulk answer (#2138). The one thing that clears a reader's choices is the
  reset (`services/categorization_reset.py`, #1289): two levels behind a backup in
  `backend/data/backups/manual` (pruned at each copy like the daily snapshots, the newest of each
  kind kept, #1998) and a confirmation — `learning` forgets the aliases a correction
  wrote (the prune's learned-alias predicate in `merchant_lookup`, which Forget's dialog counts by
  too; what the Shops screen re-pointed stays, #1967), memory,
  feedback, decisions and the model file with its signature and keeps categories and rules, and marks
  every hand-filed row it keeps `memory_declined`, or the bootstrap after the next sync, *Re-sort* and
  the retrain learned it all back from those rows (#1966; a later filing that teaches clears it); `all` also
  deletes the reader's rules and hands every transaction back to the engine, then matches transfers and
  re-files. Both run as tasks (`reset_learning`, `reset_all`, `endpoints/tasks.py`). Forgetting
  deletes only the `user` merchants no alias points at any more — a correction learned on a shipped
  name marks its merchant `user`, and deleting by source took the chain's other shipped names along —
  and puts the shipped names a correction had taken over back before the reset ends: the curated
  seed, and the places loader with its marker emptied (#1585, #1889; behind the lock in `merchant_fixture`
  the start's two loaders share). The emptied marker keeps the own country and the side (#2152): a
  marker without its own country has every places row loaded again, which here, after the seed, put
  the fixture's category back on the names the list re-files before the re-sort read them.
  **What Balance ships stays (#1889):** the ten rules an empty
  database holds after `alembic upgrade head` are the list in `services/shipped_rules` (a test holds
  the two equal); `all` keeps each one exactly as shipped and puts back one that is missing, with a
  `rule.restored` activity row carrying its id. A shipped rule the reader deletes or changes on the
  Rules page is written down for good in `app_settings` (`shipped_rules.decided`) — the activity log is
  pruned after thirty days — and no reset or restore brings it back. So is a correction of a row a
  shipped rule filed (`shipped_rules.off_the_line`, #1946): `all` keeps that record too. The first start after #1889
  (`main._restore_shipped_categorisation`, once per database through `start_jobs`) does the same for a
  reset by the earlier code: a logged `rule.deleted` and an earlier edit become decisions, a missing
  shipped rule without one comes back, logged ("in doubt, it comes back" — the owner, 1 October 2026),
  and the places marker is emptied so the start's loader puts the places names back. A database
  `scripts.init_db` made from nothing had no such reset: it records the job as done, so the first
  start does not empty the marker it has just written and walk all 213,071 names again (#2138).
  **#1925:** the
  state decides what `all` keeps, not a recorded decision — a shipped rule switched off and on again
  is exactly as shipped and stays (`shipped_rules.as_shipped`, `keep_on_reset`). Three patterns were
  tightened (groceries: Plus and Dirk only as a shop line, Aldi not inside a name; insurance: CZ as a
  word; loans: *lening* not inside *dienstverlening*); each keeps its earlier patterns
  (`ShippedRule.earlier`), so an installation that holds one is still recognised, a decision recorded
  under it still counts, and a rule exactly as an earlier release shipped it gets the current pattern
  once at the start (`bring_up_to_date`, the start job `upgrade_shipped_rules`, whose revision counts
  the earlier patterns) and at every `all`, each with a `rule.updated` activity row naming the pattern
  it has now and nothing moved; one the reader changed keeps its pattern. The migrations seed the
  oldest pattern, and the test holds that. The ten are the Dutch set: an installation that
  loads a regional set of its own (the United States and Canada, `region.categorisation_region`)
  gets none restored, at the start or at `all`, and `all` keeps none there. They leave with the
  country (`shipped_rules.follow_the_country`, from `PUT /region` when the country moves into or out
  of a regional set): the migrations seed the ten before the first start's setup chooses a country,
  so choosing the US or Canada takes each one exactly as shipped out, with a `rule.withdrawn`
  activity row, and re-files what it filed as a deletion does; one the reader changed stays. One it
  takes out also loses any decision recorded about it (state decides: off and on again recorded a
  change), so a country outside the set again puts back all that is missing (`restore_missing`),
  ten of ten. One that holds them without that move (a country set before #1925, or in `.env`)
  keeps them until `all`, and there not even a rule at the line files: the line was measured on
  Dutch ledgers.
- **One maintenance button** (#1291, same day): the `recategorize` task is the union of the two
  buttons that existed — memory → retrain → transfers → categories — and the `rematch_all` and
  `retrain` task kinds, `PUT`/`GET /categorization/policy`, `POST /categorization/retrain`,
  `POST /system/ml/retrain`, the feedback queue (`GET /categorization/feedback`, its review) and
  the ML review queue are gone — `/categorization/metrics` (with the `overview` counts behind the
  designer's one sentence; its two feedback counts went in #1313, as nothing read them) remains
  (`/metrics/trace-quality`, which nothing called, went in #1560); the confidence threshold is the
  engine's own constant (0.65, `categorization_governance.py`), no screen sets it. The curated seed fires on `curated_seed_needed()` —
  the list has names the database lacks — rather than on an empty table (#1295), so a seed that
  died mid-way, or a list that grew with an update, heals at the next start; a name whose category
  the database lacks is skipped and logged, never a foreign-key death (the places loader's rule).
  `scripts.init_db` asks the same question before it seeds (#1528): it re-ran the whole upsert at
  every start, 5.6–9.3 s of `init_db` on production for a list that had not changed. The question
  also counts a name the table files under another category than the list (the list moved it, or a
  new places version loaded the fixture's row back over the one the seed had re-filed), so it says
  exactly whether the seed would change an alias. It is asked of the table, never of a marker beside
  the database, so a restored copy answers for itself. A name the reader deletes on the Shops
  screen is written down for good in `app_settings` (`merchant_names.deleted`, #1967, the rule of
  #1889 for a shipped rule), and the curated seed and the places loader leave it out, so no start,
  places version, reset or restore brings it back. A start without `init_db` runs the seed 30 s
  in and the places fixture 45 s in, and the two take turns on one lock in `main.py` (#1801): the
  seed commits for most of a minute, and the places job read the names already taken while the seed
  was still committing, so one of them failed on the alias table's UNIQUE constraint. The Shops
  screen's delete takes the same lock (#2115): the seed reads the deleted names once, so a delete
  between two of its batches was written back by a later one.
  Retiring a seed source (`merchant_fixture.retire_osm_rows` / `retire_places_rows`) deletes its
  aliases, then only the merchants no alias points at any more — a Shops-screen correction marks the
  ALIAS `user` and keeps the merchant's source, and `ON DELETE CASCADE` took it along (#1355).
  That cascade finds a merchant's aliases through `ix_merchant_aliases_merchant_id` (#1378);
  without it SQLite scanned the alias table once for every merchant a retirement deleted.
  The seed's upsert (`merchant_lookup.bulk_upsert_aliases`) makes a merchant only for an alias it
  inserts, and the curated seed deletes the curated merchants no alias points at after it (#2173):
  it made one for every name, so a name already held left an empty merchant behind, 54 after a move
  from the United States to Europe, each counted on the Shops screen.
  It works in batches (#2314): a batch's held aliases and the source's merchants are read in a few
  `IN` queries and its new rows are flushed together, where two reads per name came to about 4,200
  round trips for the curated list. A name twice in one batch is one alias, the last category wins.
  **A merchant-list job gives way to other writers** (#2189). A writer that finds SQLite's lock
  taken sleeps in its busy handler, up to 100 ms between tries, and a job that commits and takes the
  lock again at once frees it for no moment that writer sees: one write request waited out the
  whole job, 10 to 12 s on one core. `write_turn.give_way` commits and pauses 0.15 s once a job has
  held the writer a quarter of a second: in the curated seed (after each batch, which ends where the quarter second runs out, sized by the pace of the batch before it, so a slow machine holds the writer no longer than a fast one), the places loader
  (after each run of names) and the retirement of a places side or version and of the OSM rows
  (#2225), whose aliases and orphaned merchants now go 2,000 at a time instead of in one statement
  each. Each chunk judges again what it deletes (an alias still `places` or `osm`, a merchant no
  alias points at), since a Shops-screen correction can land in the gap. For the same reason the
  places loader inserts its aliases with ON CONFLICT DO NOTHING (#2225): a name a correction took
  in a gap is skipped and counted in the log, and the merchant made for it goes, where its plain
  insert failed the whole job on the UNIQUE constraint until the next start. Measured on one core beside a probe writing every
  0.1 s: the seed's longest wait from 2.1-3.3 s to 0.23-0.33 s, a move from the Netherlands to the
  United States from 1.5-4.4 s to 0.33 s; the seed takes about two seconds longer
  (`test_a_second_writer_gets_a_turn.py`).
- **The American variant (#1798).** Where `region.categorisation_region()` answers "us" (the
  United States and Canada) the installation loads three things BESIDE the Dutch data, which every
  installation keeps loading unchanged:
  - **The American categories** (the `"us"` rows of the regional set in `app/data/shipped_categories.py`):
    `cat_transfers` (a root) with `cat_card_payment` under it — both out of cash flow
    (the regional exclusions beside the set): the payment from checking to the card is a transfer, the
    purchases count on the card, and a Venmo cash-out the matcher cannot pair is the reader's own
    money moving — then `cat_card_fees` (interest and the annual fee), `cat_car_payment`,
    `cat_student_loan` and `cat_sales_tax` under the fixed costs, `cat_property_tax` under housing,
    `cat_tips` under food, and `cat_retirement` (401(k), IRA) and `cat_hsa` under savings. No
    migration builds them: `services/regional_categories.ensure_regional_categories` adds the rows a
    database lacks — never one whose id is there, never one whose name a category of the reader's
    already carries (the name is unique), never one the reader deleted for good (the hard delete,
    `DELETE /categories/{id}?hard=true`, writes the id to the `regional_categories.deleted` record in
    `app_settings`, #2002), never removed — at every start through the curated seed
    (`seed_curated_merchants` adds them first, `curated_seed_needed` asks for them) and when the
    country is chosen (`PUT /region`, which also schedules the seed seconds later,
    `main.schedule_curated_seed`). `is_shipped` covers them while the country loads them.
  - **The American merchant list** (`app/data/curated_merchants_us.json`, 863 names: national chains,
    card-issuer payment lines, auto lenders, student-loan servicers, brokerages, HSA custodians and
    the largest Canadian chains; the file names its sources), read FIRST by `merchant_seed`, so a
    name both lists carry files under the American category there. **It goes with a move to Europe**
    (#2152): the seed only added, so 772 American names kept matching on a Dutch installation. It
    now deletes every curated alias whose name the installation's lists do not carry
    (`merchant_seed.retire_unlisted_curated`; a name the reader corrected is `user` and stays) and
    the curated merchants nothing points at after it; `curated_seed_needed` asks for it (a fifth
    half), and `PUT /region` schedules the seed on a change of side as well as for a country with
    data of its own. The places loaders (`init_db`'s and the places job) retire those names before
    they load, since they skip a name the database holds: the 60 American names the European places
    carry ("Home Depot" among them, 6 October 2026) are the places' again
    (`test_curated_names_follow_the_country.py`).
  - **The American words** (`app/data/business_lexicon_us.json`), read first by `business_lexicon`;
    a word of a transfer category (`cat_card_payment`, `cat_transfers`: "payment thank you",
    "credit card autopay", "cashout") fires on money in and out, every other word keeps its
    direction.
  **The person-to-person rails are payment channels everywhere** (`merchant_lookup`): Venmo, Zelle,
  Cash App, Square Cash and Interac join Tikkie and PayPal, but a statement names their party IN the
  line ("Zelle payment to John Smith Conf# …", "VENMO *JANE DOE", "Cash App*Bob Lee"), so a name that
  starts with one of these rails is always the rail, `channel_party` reads the party off the name,
  then off the description (`_p2p_read`: the rail's own words skipped, the reference cut off), and
  the dictionary searches that party as the name; a cash-out or a top-up names nobody. A Dutch line
  never starts with one of them, and the Dutch rails read exactly as before. Measured per rail on
  the ledger below (#2002), right of rows: Cash App 2 of 2, Interac 5 of 6, Venmo 4 of 5 (the
  household's friend paying back is asked), Zelle 6 of 6. Interac is also Canada's debit network,
  and a purchase line headed by it ("Interac purchase - 4321 SHOPPERS DRUG M") reads "purchase" as
  the party, so the chain is asked.
  **A cleaned payee with the bank's line in the description** (#1872): a bank that shortens the
  payee to the issuer's name ("Capital One") keeps its own line in the description ("CAPITAL ONE
  MOBILE PMT"), and the lists know the line, not the bare name, which is a card, a car loan or an
  account. Where the name finds nothing and the description carries it with more words, the
  dictionary searches the description's phrases that hold the whole name (`merchant_lookup`, step
  4), so the description makes the name more specific and never names another party; a name the
  lists know still answers for itself. Everywhere, not only in the United States: on the Dutch
  household it changes no row (1,594 rows, with and without the places fixture).
  **Measured** — the one figure for this ledger (`backend/scripts/measure_us_ledger.py`, floors in
  `test_the_american_ledger.py`), on 5 October 2026: 1,886 rows filed by a fresh American
  installation in the sync's order (matcher, then engine), without the places fixture (it carries no
  American place yet, and an American installation loads no European one, #1871, below): 95.4 %
  right (precision 99.9 % at 94.5 % coverage), 95 of 95 card payments a transfer, 1,103 of 1,111
  card purchases an expense. **Where the ledger comes from:** it is synthetic — the American demo
  household with its filings taken off (its own fixed seed, built back forty months from the day the
  script runs, so the row count moves with that day), the rows for the cases above, and the moves
  without an IBAN — and not independent of what it measures: the rows for the cases were written in
  the same build as the American lists (#1798), the lists were made to agree with the household's
  names (#1872), and the moves were written for the measurement (#2002). The lists know its names,
  so the figure is a floor against going back, not what a real American ledger scores: that
  measurement is #1910. A Dutch installation files the Dutch demo household row for row as before
  (1,594 rows, none different), and its curated entries, word list and tree are byte for byte the
  same.
- **The category API says what a category is** (#1359): `is_shipped` (from the shipped tree in
  `app/data/shipped_categories.py`) and `is_fixed_cost` (from the owner's list of 24 September 2026
  in `core/constants.py`: housing and energy, insurance, loans, subscriptions, tax, telecom, charity,
  childcare, and the Vaste Lasten head with its other-leaf), the set the Fixed costs filter lists.
  No screen keeps a copy.
- **The demo seeds the shipped tree** (#1293): `app/data/shipped_categories.py` is the 38-row tree
  the migrations build, pinned by `tests/test_shipped_tree_matches_the_migrations.py`;
  `demo_data._seed_categories` lays the designer's budgets on those ids (plus the two put-aside
  categories of her own), and `scripts/check_demo_category_tree.py` refuses a shipped id that is
  missing or under another parent. The demo uses a real install's exclusions (`shipped_categories`;
  that same test holds the list to the migrations, `test_demo_mode` holds the demo to the list),
  holds an account of every kind (a hand-kept car loan since #1360, and a linked PayPal account
  paid from the checking account since #1535; `test_demo_mode` reads the kinds off `AccountUpdate`,
  not off the create form, which leaves out the linked-only `payment_service`: every kind, read
  from the schema), and shows no operator alert (backup, disk) and no `history_gap`, since its
  snapshots are monthly by design. A month left open still says so. The gate is the demo
  SUBPROCESS (`DEMO_INSTANCE` and `BALANCE_DEMO_SUBPROCESS`), never the flag alone: the operator's
  backend that spawns the demo
  carries the flag too, and keeps every alert on its dashboard and in its e-mail alerts
  (`test_the_demo_shows_no_operator_alerts.py`, on a freshly seeded demo database).
- Constants: `app.core.constants.CAT_INTERNAL`, `CAT_UNCATEGORIZED` (do not repeat string literals).
- **The shipped places model** (R9, 22 September 2026; `app/services/places_model.py`, trained by
  `backend/scripts/train_places_model.py`): the long tail of some 700k non-chain place names from 31 countries,
  written into the shapes banks write them in and read through `normalize_name`, plus the readers' certain
  labels (two independent language-model readers, the same category, both "zeker" — 96-99 % in agreement with the owner's own
  choices; the two measuring sticks stay out). Two hashing vectorizers and one SGD logistic layer, ~12 MB,
  loaded lazily by the first row that reaches it, never at boot. It stands BEHIND the reader's own model in
  the ML stage and files only above a threshold `places_model.calibrate` measures on this install's
  dictionary-decided rows (real bank lines, chains the model never saw): 98 % right over at least fifty, else
  never — written to `places_model.state.json` beside the database at start-up and after every retrain. A
  model trained under another normaliser version is not loaded. **Measured and not shipped** (22 September
  2026): on the rows the engine asks about, the model's top-1 was 22 % on the DEV sample and 24 % on the
  production sample, so the 98 % rule shut it off on both ledgers; with the DEV ledger's own certain labels
  in the training set the calibration leaked (those labels cover the dictionary-decided rows it is measured
  on) and it filed one row wrong. The code stays as the measured instrument; `backend/data/places_model.pkl`
  is not in the tree and the engine does nothing without it. A model trained with an install's own labels
  must not be calibrated on that install's dictionary rows.
- **The lookup on the place names themselves was measured too, and is not built** (22 September 2026,
  the step the reader chose after the model above). A table of all 11,480,754 eligible long-tail places
  of the 31 countries — both the spelling the data carries and the bank spelling beside it — comes to
  11,239,526 multi-word names with one agreed category. Six ways of matching a bank line against it were
  measured on the reader's three label sets: exact equality, two prefix rules, token Jaccard >= 0.85,
  character-trigram Jaccard >= 0.85, and containment. Over every labelled row the best reading is 91 %
  right on eleven rows (prefix, exactly one name, production) and the rest sit between 58 and 83 %; over
  the rows the engine asks about no variant answers more than 10 % of them. Three things the measurement
  settled, because they generalise past this instrument: **a near-match buys nothing over exact equality**
  (token and trigram Jaccard select the same rows; the score distribution is bimodal with nothing between
  1.0 and 0.6, so the threshold is not the lever); **the bank truncates the counterparty at 18, 22, 24 or
  26 characters** (28 % of distinct names sit at one of those widths and one in six of the rows that wait
  for the reader is cut mid-word, twice the base rate — a cut name is a PREFIX, which is why prefix
  matching beats every similarity measure here); and **only 24.5 to 43.1 % of the rows that wait are a
  physical place at all** — the rest are people, web shops, machines, employers and payment requests, so a
  place database's ceiling is well under half of what is left. A first run against
  `out/training/longtail_sample.jsonl.gz` reached the opposite conclusion about WHY, and it was wrong: that
  file is a 6.1 % reservoir sample (300k rows for NL, 15k per other country), which an adversarial check
  caught. Measure against the full extract, not the training sample.
- **The owner's twenty rules of 22 September 2026** (`regels-eigenaar`, outside the repo) are the engine's
  where a rule has a mechanical shape: a direct debit or standing order names no category (rule 2 — the
  `txn_code` map is empty but for `SALA`); fashion webshops are Kleding (3); zakgeld-like standing payments
  are Overige vaste lasten (4); bakkerij/slagerij/vishandel/slijterij are Boodschappen by the word in the
  line (7-9); a card payment at a school's or hospital's terminal is the canteen (10); an insurer's premium
  is Verzekeringen and its payment in Gezondheid (11); bank interest is Leningen, bank costs Overige vaste
  lasten (12); a recurring digital service is Abonnementen (13); the ATM marker decides before any name
  (14); money back follows the shop the dictionary knows and otherwise waits, never Overige inkomsten (16);
  a lottery is Overige ontspanning (19). The curated list carries no name on the parent `cat_fixed_costs`
  any more (1). Rules 15 and 18 (a holiday window, a marketplace's payment service) stay questions.
- **The owner's five labelling rules of 22 September 2026 are the engine's too**: bakkerij, slagerij,
  slijterij are Boodschappen (the lexicon); a Tikkie or PayPal line without a party asks (R6); a
  construction-deposit disbursement — money IN with "bouwdepot" — is `cat_construction_deposit` and
  renovation work out is `cat_renovation` (both shipped leaves since #1301, which renamed the owner's
  `cat_bouwdepot` and `cat_verbouwing` to them); a health insurer's premium is `cat_insurance` and its payment IN is `cat_health`
  (the curated insurers moved to `cat_insurance`; the dictionary stage turns an insurer's money in into
  Gezondheid — the direction rule in `categorization.py`); lease is `cat_transport`. Two more direction
  rules sit beside the insurer's, the same shape: money IN from a lender (curated `cat_loans`: DUO, the
  Informatie Beheer Groep, consumer credit) is Overige inkomsten — the study grant, where money out is
  the loan being repaid — and money IN from a mortgage lender is the bouwdepot even when the line says
  only "SEPA Overboeking" (`merchant_seed.is_mortgage_lender`, the `_mortgage_lenders` names in
  `curated_merchants.json`, a subset of its Wonen names — a landlord's or housing corporation's payment
  in stays Wonen). Measured on the production sample: eight Florius disbursements the word could not carry.
  A tree without the leaf keeps Wonen as the answer (the owner, 22 September 2026) and asks it: the
  dictionary stage marks the fallback in its detail, `automatic_filing.held_reason` holds it
  (its fallback reason), and the row waits with Wonen as the question's proposal, never filed in silence
  (#1984, `test_alias_hygiene_and_channels.py`).
- **Two stages left the ladder on 22 September 2026 (#1311).** `mcc` read the merchant category
  code and `ob_hint` the ISO 20022 purpose codes; measured that day on the development ledger
  (3,278 payloads) and on a copy of the production ledger (4,185), NEITHER FIELD APPEARS ON A
  SINGLE ROW, so between them they carried 150 lines of mapping table that had never decided
  anything. Nothing migrates the stored order: `normalize_stage_order` drops a stage the
  allowed-stage set no longer names, and it runs on every read. `txn_code` looked the same and is
  NOT gone — it is inert because it reads `bank_transaction_code.subfamily`, a key no payload has,
  while the same object carries `code`, `sub_code` and `description` on 100% of development rows
  and 94% of production ones (POS NATIONAL, SDD-CREDITOR, PERIODICAL TRANSFER, …). Repairing that
  key is a change of behaviour and waits on the measurement in #1314.
- **The engine answers every row; it FILES only the automatic part (#1310, 23 September 2026).**
  `apply_categorization` still computes and records an answer per row, and the categorisation gate
  measures both that answer and what the cut lets it file (#1319). At the write, `automatic_filing.held_reason` decides whether it is
  filed: only a dictionary or description answer can be, and only when the pair that decided it —
  the stage and the bank's `bank_transaction_code.description` beside it, `None` for a statement
  import — did not measure under 98 % right, and a CERTAIN answer of the opt-in external model does
  not name another category (the cut alone: 72.3 % filed at 97.1 % on production; with that veto: DEV
  71.0 % at 99.5 %, production 71.6 % at 98.0 % — on the line, re-measured on a second ledger in
  #1319). **Turned around on 2 October 2026 (#1914, the owner's decision):** until then a pair had to
  be on the trusted-pair set measured on the owner's ledger, so another bank's code never was, and a
  tester at another bank had 328 of 2,507 rows filed. Now a code that occurs on the owner's two
  ledgers (counted 2 October 2026: eleven dictionary pairs, eight description pairs, eleven codes and
  none) keeps the allowlist's verdict at every stage, so nothing changes on his kind of ledger — a
  dictionary answer beside PERIODICAL TRANSFER, the salary pass's description beside SCT BATCHES CRED
  INDIVUALS, both never counted as a pair, wait as before. A code measured nowhere is read for the
  kind of payment it names (`payment_family`: card payment, direct debit, cash, iDEAL, transfer,
  batch, standing order; English, Dutch and German words, upper-cased, on whole words, a German
  compound's stem such as LASTSCHRIFT or ÜBERWEISUNG inside a word as well, the first family in the
  module's order) and takes the verdict the
  owner's ledgers gave that family for that stage — held when every code of it measured for the stage
  stayed under the line, filed when one cleared it, and with no verdict when none was measured; a code
  that names no family, or a family with no verdict, counts as no code, which measured above the line.
  So the tester's IDEAL and ONLINE BANKIEREN still ask, and BETAALAUTOMAAT and INCASSO (dictionary)
  are filed: 1,084 of his 2,507 rows by his counts, where the rule without families would file 1,505.
  Which of the three cuts the engine applies — the allowlist, the rule without families, the rule
  with them (the default) — is one constant in the module (`automatic_filing.CUT`), and the gate
  measures all three from a tester's labels file (`--labels`, below). Under all three, every
  measured code is held beside each stage exactly as the allowlist held it
  (`test_an_unmeasured_bank_code_counts_as_no_code.py`). Re-sorted with each code on every row, both
  demo households file every row as before for every measured code and for none; only a code measured
  nowhere changes what is filed (BETAALAUTOMAAT: 199 more rows of 1,594 and 173 of 1,799). What the reader taught
  is never held: a rule of the reader's, the memory, the reader's own dictionary alias, an internal transfer.
  **A rule Balance ships is Balance's answer (#1925, ADR-0026 amended):** exactly as shipped, the rule
  stage marks it `shipped` in its detail, and it files only when its key is in
  the set of shipped rules at the line in `automatic_filing.py` (the owner's line of 4 October 2026,
  #1946: 100 % right over at least 50 rows, `automatic_filing.at_the_line`, measured on the owner's
  ledgers by `scripts.measure_shipped_rules`: per rule, the rows it decides alone as on a fresh
  installation and how often the hand-filed rows and the label sample agree; the ledger opened
  read-only, counts only; groceries alone, 71 of 71 right on DEV and its pinned sample), else it is
  held as a proposal like any engine answer. **One error and it asks again (#1946):** a manual
  re-filing of a row whose source is a rule, away from a shipped rule's category, where the row's
  latest decision names that shipped rule as the one that filed it (the rule stage's `shipped`
  detail; a row the reader's own rule filed does not count, even where the shipped pattern matches
  it too; only a row with no decision kept is judged by that rule's pattern, this release's or an
  earlier one), takes that rule off the line on this
  installation for good (`shipped_rules.note_correction`, called by `record_feedback` and
  `record_feedback_bulk`, which every manual re-filing in the transactions endpoint goes through). The
  record is a row in `app_settings` (`shipped_rules.off_the_line`, no migration), read once per engine
  run (`EngineTables.off_the_line`): the rule stage marks such a rule's answer `corrected`, and it is
  then a proposal as under the line; the start's one-off filing skips its held rows too. No reset
  clears the record, *Start over* included; an unreadable record takes every shipped rule off the line. It answers after
  the reader: a rule of the reader's wins over it whatever the priorities, the memory and the
  reader's own alias below it answer first, and under the line any engine step below it that answers
  does. **Only a new answer meets the line; nothing is re-sorted after the fact** (#1925, so the
  existing ledgers stay as they are until the owner decides otherwise): a row a
  shipped rule filed before this version keeps its category, also where a tightened pattern no
  longer matches it. The start's re-sort of filings outside the cut never picks a rule's filing
  (its revision stays 1, so an installation that ran it does not run it again), and every walk of
  the engine keeps it (`categorization._kept_filing`): the manual Re-sort, and the two full passes
  that run with no button pressed, the sync's retrain after twenty answers and an account's Reload.
  A row a rule filed, in the category of a rule exactly as shipped that matches it on this or an
  earlier release's pattern, is that rule's answer at the rule stage, filed past the cut and the
  model's veto; only a rule of the reader's outranks it, and a payment out is still never income. A
  rule the reader switched off, changed or deleted keeps nothing, nor does *Start over* (`all`),
  which hands every row back to the engine. The one-off filing of what the cut now
  files (`held_rows_the_cut_now_files`) takes only a waiting row a shipped rule held whose key is now
  in the set and not taken off the line here, and its start-job revision rises with every key the set
  gains, so the commit that fills the set files those rows at the next start (#1946 filled it with
  groceries: revision 2); a key the set loses keeps what it filed.
  **A brand that is a first name** is the shop only as the shop writes itself (#1925,
  the first-name brands in `merchant_lookup`, the shapes of the shipped groceries rule): the one-word alias
  "dirk" matches "DIRK", "DIRK 1234" and "Dirk van den Broek", never the person in "Dirk Smith", the
  party a Zelle line names, nor a Dutch transfer from a Dirk. "ben", "max" and "zara" the same (#2268:
  alone, behind a store number or as the brand writes itself, "Ben.nl", "Max.com", "Zara Home", so
  "Ben Jansen" and "Max de Boer" are people; a "ZARA AMSTERDAM" without its number goes unread), and
  the American common word "gap" as the chain writes itself ("GAP 1234", "Gap Outlet", never "GAP
  INSURANCE"); a fare line has its own name ("MTA Subway", since both lists know Subway the
  restaurant), and the bare "Card Services" every issuer's line holds is no name. **A shop that is a first name elsewhere**
  is named per country (#2131; `_national` in `curated_merchants.json`, `merchant_seed.national_name_category`):
  read only on an installation in that country, only as the whole counterparty name and beside the
  two-letter brands, before the alias table, and never seeded, so it follows a change of country at
  once and holds no row another country's name would need. "OTTO" and "Otto GmbH & Co KG" are the
  mail-order shop in Germany; "Otto Schmidt" is a person there, and "Otto" one everywhere else. It is
  not on the Shops screen; a correction teaches the memory, which answers before the dictionary, and
  a name the reader taught on the whole line answers before both shipped rules (#2152): it is as long
  as they are, and the reader's beats curated where two are equally long, as the help says. A
  shorter one ("Otto" taught on a person) still loses to the whole name "Otto GmbH & Co KG"
  (`test_a_taught_name_answers_before_a_shipped_rule.py`). Against the two-letter brand a name of
  the reader's of two words or more wins on a longer line too (#2173), since the brand and its
  store number are two words: "AH 1234 DORP" taught as dining filed "AH 1234 DORP NLD" as
  groceries; a one-word name of the reader's still loses to the brand.
  **A brand that is a surname** is no shop
  in a name written as a person's (#2024, the owner's rules 9 and 14; `merchant_lookup.person_surname`):
  initials and a surname in either order ("M. van der Valk", "Kapper, R."; the pseudonymiser's shape,
  the surname-first form only with its comma or dot, `pseudonymise.is_name_with_initials`, since a bare
  letter behind a word is as often a cut-off shop name; read in NFC as its siblings are, so a decomposed
  "J. Müller" is one too, #2149), or one first name before it ("Jan Zeeman", "Marco van der
  Valk" — a chain writes its own name first), a hyphen joining the parts of one name ("Anne-Marie Zeeman",
  "Petra Blokker-Jansen", "Jan Flink-de Vries"). The dictionary answers nothing when every hit lies in the
  surname, so a chain whose whole name is a person's
  (Leen Bakker, Jan Linders, Hans Anders, Bart Smit) is still found, and so is "Q PARK", whose letter
  belongs to the brand. **A name written as a person's is asked, not filed (#2268,
  `merchant_lookup._person_hit`, held `person` under every cut):** a places or built-in hit on it
  ("Albert Jansen" is no Czech Albert, "Jan de Vries" no British shop of that name), since those
  lists know no first names, and a curated one only where an American rail names the party ("Zelle
  to Ann Taylor"): a curated chain writes its own name first, so "Shell Amsterdam" and "Jumbo Veghel"
  still file. The question offers the hit as its proposal. **A correction never widens to a name
  stub** — an initial or a first name with only its particles behind it ("p van", "jan de",
  `_name_stub`): "P. van den Berg" teaches its whole name, not every "P. van Dijk", and a stub learned
  before is no answer of the reader's but a `person` question, unless it is the whole line. The lexicon leaves the
  surname of a name with initials unread and still reads "Linda Pedicure" and "Kapper Jansen": a trade
  behind or before a first name is how a small business names itself. A word the lexicon files list
  under `_surnames` ("kapper", "loon", "church", "barber") is no trade as the surname behind a
  first name (#2268: "Kees Kapper", "Jan van Loon", a rail's "Tom Church"). The
  ATM code is cash only as the bank books it: "GEA" with a card, a pipe, "NR:", a date or nothing
  behind it (`is_cash_withdrawal`, in both stages), so "Gea de Vries" waits; and **cash is money taken
  out** (#2268, `cash_taken_out`, in both stages, beside the lookup's cache since its key leaves the
  amount out): money in at the machine, or a deposit or a fee in the line ("Geldmaat Storting", "ATM
  DEPOSIT", "ATM FEE"), is no withdrawal, unless the reader taught the name as cash. A HELD row waits in
  `cat_uncategorized` with no `categorization_source` and `default_category_id` also
  `cat_uncategorized` (so resetting an override does not file the guess, and neither the source
  badge nor the places calibration reads it as the dictionary's filing); the answer stays in its
  decision row (`chosen_category_id`, `explanation_json.held`), where the question screen reads it
  as the proposal. A re-sort rewrites a decision whose reason changed even where its stage and
  category did not (`record_decisions_batch`, #1914): before, a row a new cut filed kept a decision
  saying it waited. The model's answers are a cache beside the database (`model_answers.py`), read
  only while `CATEGORY_PROPOSALS_ENABLED` is on; a question and a veto use the same key,
  `category_memory.question_key` — the name key first, because a payment processor puts many shops
  behind one IBAN.
- **A stage the stored policy order lacks is put in its default place** (`normalize_stage_order`, same
  day): the active order is data per install, the migration that added the description stage rewrote
  only the row active in June 2026, and a copy of the owner's production ledger showed an active order
  without `description` — the lexicon never ran there. The reader's order is kept; a missing stage lands
  right after its default predecessor that is present. Measured on the production sample: fresh
  accuracy 59.7 → 65.4 %, precision of what was filed without asking 81.2 → 85.5 %.
- **The gate measures two truths** since 22 September 2026: the DEV sample and a 500-row production
  sample the owner labelled, both frozen for a block (the label page writes every choice at once, and a
  truth that moves under a run reads as a regression — the floors carry the truth's fingerprint and the
  gate says when it differs). The production sample's rows live in a copy older than the models, which
  the gate reads by name as detached `Transaction` objects with the shipped tree.
- **The counterparty IBAN is a memory key beside the name, and a chain's store numbers do not make its
  IBAN a shared account** (R7, 22 September 2026). The memory has always keyed on both; the shared-IBAN
  guard (`category_memory._is_shared_iban`, `merchant_lookup._iban_serves_multiple_merchants`) counted
  distinct RAW names, so "AH 1234 VOORBEELDSTAD" and "AH 5678 DORP" on one IBAN made it look like a
  collection account and the one key that generalises across a chain's stores was never written — on
  the owner's ledger 92 of 285 IBANs read as shared that way. Both now count merchants by
  `merchant_lookup.merchant_identity` — the first word of the normalised name, store numbers dropped
  (one IBAN has one holder, so a different first word is another party, a different tail is a
  spelling) — and a payment channel among the names makes the IBAN a collection account outright.
  The count normalises the column, which `ix_transactions_counterparty_iban` cannot serve, so it
  has an index of its own (#1530): `ix_transactions_counterparty_iban_normalized`, built on the
  expression `models.transaction.normalized_counterparty_iban()` spells. The count and the
  correction's queries compare that function, with its literals inline — SQLite matches an
  expression index by its text, and `replace(counterparty_iban, ?, ?)` is another expression — and
  the correction's OR queries mark `duplicate_of_id IS NULL` as `likely()`, or a planner without
  statistics walks every live row through that column's index instead. The count is asked once per
  IBAN per piece of work (#1378). One
  `record_feedback` shares one verdict map between the memory, the alias and the propagation, and
  `recategorize_all` keeps one map for the whole run instead of one per batch of 1,000. The
  dictionary stage's cache (`lookup_merchant_match`) keys on the description only where the lookup
  reads it — a cash-withdrawal marker, a name that gives the search nothing, or a description that
  carries the name with more words (#1872) — because a statement line differs on nearly every row.
- **A re-sort asks each model a hundred rows at a time and reads the dictionary and the memory once per run**
  (#1533). `apply_categorization` takes every row of its batch through the hard constraints and the
  deterministic stages first, then asks the reader's model and the places model once each for every
  hundred rows that reach the ML stage (`_predict_batch`: `categorization_ml.suggest_many_from_text`,
  `places_model.suggest_many`), then files each row. Both models read a row on its own, so every
  row gets the answer it got when asked alone; `backend/tests/test_recategorize_batched.py` files
  a ledger with a row for every stage both ways and compares category, source and decision per
  row. A row evaluated on its own (`_evaluate_ml_fallback` without the batch's answers) still asks
  for itself. `recategorize_all` keeps the dictionary stage's cache and the memory index for the
  whole run, as it keeps the shared-IBAN map. A change made while a re-sort runs still counts
  (#1971): every batch reads the memory again, and of the learned names their count, their highest
  id and every name the reader taught (`source = 'user'`), and renews the memory index or the
  dictionary's cache where either moved — a correction, "back to automatic" (it forgets and writes
  no feedback row) and a name refiled in the shop list alike. It used to compare the count of
  feedback rows, which only a correction moves. About 28 ms a batch over 250,000 names (a synthetic
  table, 5 October 2026); a shipped list re-seeded in place mid-run is read at the next run
  (`test_categorization_recategorize_streaming.py`). Measured
  before, on a copy of the owner's 26,000 rows: the reader's model asked 26,055 times (~34 s under
  the profiler), 11,740 alias queries, the whole re-sort 60–127 s;
  `backend/scripts/benchmark_recategorize.py` times it on a copy of a ledger. Every deterministic
  stage still runs after a hit: stopping at the first one changes what the trace shows, and waits
  for whoever reads the trace.
  **Each step lets the event loop run every hundred rows** (#1597): the stages, the models'
  questions and the filing. With the run's caches warm, nothing a batch of 1,000 awaited suspended
  and the models answered for the whole batch in one synchronous call, so a re-sort held every other
  request for a whole batch at a time. `backend/tests/test_a_resort_lets_the_event_loop_run.py`
  gives each row a fixed cost in each step and finds no stall of half a second. The passes after the
  batches (the salary pass, the subscription flags, the decision prune) each read the ledger once
  and are not split.
- **The model files without asking only where it was measured 98 % right** (#1302,
  owner's rule of 22 September 2026). The threshold is not a setting: `categorization_ml.retrain_model`
  calibrates it at every retrain (`calibrate_auto_threshold` — three group folds by counterparty over the
  reader's corrections, the cold case, since a corrected counterparty is answered by the memory first; the
  lowest confidence above which at least 50 held-out predictions were 98 % precise, a never-files value
  when none qualifies), writes it into the pickle (`auto_threshold`) and the `ModelTrainingRun`, and the engine
  files a suggestion only at or above `max(policy threshold, calibrated threshold)`. An older pickle
  without a calibration answers at the policy's 0.65 as before. Measured on the owner's 470 old corrections
  the answer is "never": a model of one reader's exceptions is 27 % precise on a fresh sample above 0.65,
  and below the threshold it still suggests — in the trace and to the suggest endpoints — while the row
  goes to the reader as a question. The gate measures the model at that effective threshold.
- **A model file is unpickled only after it has been checked** (#1770). The reader's model:
  `categorization_ml._fit_and_persist` writes an HMAC-SHA256 of the pickle's bytes to
  `categorization_model.pkl.hmac` beside it (signature first, then the model, each through a temporary
  file), under a key derived from `SECRET_KEY` for this alone (`security.ml_model_signature_key`, HKDF
  info `balance-ml-model-signature-v1`). `_ModelCache._try_load` reads the bytes, compares them in
  constant time and unpickles those same bytes only on a match. A model without a signature (written
  before #1770), signed under another key (after a `SECRET_KEY` rotation, which does not re-sign it) or
  with changed bytes is refused: no model, one warning naming the file, and the file is not read again
  until it or its signature changes. A signed model that does not unpickle (a library upgrade can
  leave one) goes through the same `_ModelCache._refuse`, its line naming the kind of error only
  (#1780). `retrain_if_new_feedback` counts a refused model as none, so every
  hand-filed row with feedback counts against it and the next sync (with `ML_AUTO_RETRAIN` on) or the
  weekly job retrains and writes a signed one. The signature goes wherever the model goes: the reset
  (`categorization_reset.forget_learning`) and `scripts/erase_instance.py` delete it with the model,
  and the erasure its half-written `.hmac.tmp` too (#1780).
  The places model: `places_model._load` unpickles only the file whose SHA-256 is
  `places_model.MODEL_SHA256`, printed by `backend/scripts/train_places_model.py`; while it is None
  (no model ships) a file at `backend/data/places_model.pkl` is not loaded. A file refused for any
  reason — its digest, its format, its normaliser, an error reading or unpickling it — goes through
  `_refuse`: no model, one warning with the file's name and the kind of error (never the exception's
  text, which for an `OSError` holds the full path), and that path at that mtime is not read again
  in the process (#1780; every call read the 13 MB and logged it again).
- **The description stage is a lexicon of type-of-business words** (#1302, 22 September
  2026): `app/services/business_lexicon.py` over `app/data/business_lexicon.json` — ~440 generic nouns
  (bakkerij, kapsalon, parking, fysio, …) in 25 categories, matched on word boundaries in the normalised
  name + description, the longest word wins, a spending word fires on money out only and an income word
  on money in only. It replaced a substring list that matched "pide" inside "rapide" and filed
  bakkerij and slagerij as Eten & Drinken — the owner's largest correction pattern; they are Boodschappen.
  Brands are not in it: the ones the old list carried moved to `curated_merchants.json`, where the
  n-gram matcher finds them with source trust, and the words the ledger measured ambiguous ("store",
  "shop", "winkel", "sport", "tuin", "mobiel", "premie", "tickets", the bare surnames "bakker" and
  "slager") are left out. Confidence 0.70; its precision is the gate's to measure, not this file's to
  assert. Health insurance (`zorgverzekering`, `zorgverzekeraar`) is `cat_insurance`, as the curated insurers are. A reimbursement coming IN from the insurer is `cat_health` (rule 11).
  The words for money back (restitutie, teruggave, retour, refund, …) are in no lexicon file, only in
  the refund check's own list (#1965): "restitutie" and "teruggave" also stood under Overige
  inkomsten, and the description stage, which answers before the fallback's refund check, filed money
  back from a party nobody knows as income. Now such a row waits; the Belastingdienst's teruggave is
  still Belastingen, because its curated name answers in the dictionary stage, before the lexicon.
- **The places loader keeps what it has** (#1383): it touches nothing when its file is missing,
  cannot be read (a broken deflate block too: its `zlib.error` went past the loader and failed
  `scripts.init_db`, and with it the unit, at every start, #1585) or holds no records (a WARNING says
  so), and checks its marker against the ledger —
  a database with OSM rows or without places is loaded as if the marker were not there. `/health`
  carries what the last start found as `places.fixture` (`ok`, `missing`, `unreadable`; `null` before
  the first adoption since start), because a kept list is otherwise a list that quietly stays old.
- **The places follow the country** (#1871). An installation in the United States or Canada
  (`region.categorisation_region` answers "us") loads the places of those two countries, every other
  installation every country but those two (`merchant_fixture.places_countries`) — a Dutch one
  exactly what it loaded before. On the synthetic American ledger (its figure and where it comes
  from: "The American variant" above) the European places cost 4.5 points of accuracy and 5.1 of
  precision when this was built: "Maple Court Apartments" filed as travel and "Charlotte Water" as
  dining, 40 rows each; `test_the_american_ledger.py` holds the score with the places at or above
  the score without them. The marker names the side it was written for (`region`; a marker without
  it is a European one); a marker of the other side, no marker, or a ledger that disagrees with it
  has the places of every country the installation does not load retired — by source and by the merchant's
  country, so a curated name, a reader's correction and the merchant a Shops-screen correction
  points at stay (`retire_places_rows` with the countries to keep). A complete marker that names no
  country (an American installation while the fixture carries no American place) is checked against
  the ledger the other way round: no places alias may be there. `PUT /region` schedules the loader
  on every country change (`main.schedule_places_adoption`, the start's lock), so the places follow
  without a restart, and `scripts.init_db` loads the settings kept in the database before its seeds:
  it read the country from `.env` and the defaults, the Netherlands, so an American installation's
  every restart would have loaded Europe for the backend to retire — and filed the names both curated
  lists carry under the Dutch list's category until the backend's seed filed them back. Until the
  reader chooses, the country is the Netherlands: the first start's `init_db` runs before the setup
  asks, so an American installation loads Europe once and has it retired seconds after the answer.
  **A cash machine is the installation's own country's** (#2131): the places' cash machines
  (`cat_cash`) are loaded for that country alone. **And only a cash machine is cash** (#2152): the
  fixture files Raiffeisenbanken, Kreissparkassen, building societies, exchange offices,
  money-transfer services and payday lenders under cash beside the machines, and a loan payment or a
  fee to one is no withdrawal, so the loader leaves a cash place out unless its name is a machine's
  (`merchant_fixture._CASH_MACHINE`: an ATM word in the fixture's languages, or a network — Otto,
  Euronet, Planet Cash, Bancontact Cash), in every country, before the hold below: a place left out
  holds no name, so a garage chain another country files under that name is the garage. The 20
  machines it keeps are listed in `test_money_services_in_the_places.py`. Finland's network "Otto" was
  the one places name that is the bare word, so on every European installation it filed
  "OTTO GMBH & CO KG", "Otto" and "Otto de Vries" as cash. Another country's cash record is skipped
  before the dedupe (`iter_fixture_entries` with `cash_country`), and its names are held for the own
  country's records: a cash name two countries carry (four such names on 5 October 2026, Travelex
  and Western Union among them, none a machine) is the own country's row, not the first in the
  file's order, and never the next country's shop of that name. Western Union was cash in Belgium, Germany and the Netherlands and a
  shop in Britain and Poland, so a Polish installation filed a transfer abroad as groceries; the
  shipped file carries it under cash in all five since #2152 (two rows corrected in this
  repository and recorded in `NOTICE-places.md`, a new fixture version that every installation
  loads at its next start; `test_money_services_in_the_places.py`), where as a money-transfer
  office it loads nowhere. That new version is also what takes the banks and exchange offices an
  installation loaded before out of it: every places row is replaced. **Hans Anders**, an optician
  chain, stood under clothing in two Dutch rows and one Belgian, so a Dutch installation filed
  "HANS ANDERS OPTICIEN" as clothing; the three rows carry health since #2173, the category of the
  chain's other rows (corrected here and in `NOTICE-places.md`; known chains and their categories
  in `test_merchant_names_match_where_they_should.py`).
  **Any name two countries carry is the own country's row** (#2152): the loader kept one set of the
  names taken across every country in the file's order, so the first country decided: "Sports
  Direct" is clothing in Austria and sport in the Netherlands, and a Dutch installation filed it as
  clothing. The own country's names (`own_country_names`, a pass of its own over the file, since
  the file reaches that country after others) are held for its records as the cash names are; a
  name the own country does not carry still goes to the first country in the file. Measured on the
  shipped fixture on 6 October 2026: 134 of a Dutch installation's own names the curated list does
  not carry were another country's row under another category (99 for a German one, 172 for a
  British one), "Aldi Nord" shopping from Belgium among them. The holds are read on every pass,
  whatever countries it loads, so a fresh load, a load resumed halfway and an upgrade agree
  (`test_places_prefer_the_own_country.py`). The marker names that country (`cash_country`); a
  marker of another country, or from before, or none, has every places row replaced and every
  country read again (some 40 s in the background, once), since which country's row a shared
  name went to is not written down: a change of country, the first answer of a new non-Dutch
  installation included, then answers as an installation made there. **The rows are replaced in
  place** (#2173; `seed_places_fixture` with `rewritten`): a places name whose row is the one the
  load gives it stays, one whose row is not is replaced in the transaction of the country that
  takes it, and the names the load no longer gives go at the end. Retired and committed first, the
  places list was empty for the whole reload (37-56 s), and a sync in that window found no places
  name. Until the reload ends the marker names no own country, so one stopped halfway is replaced
  again at the next start, whatever the country is by then. A row the reload replaces carries the
  fixture's category, also where the curated list had re-filed the name, so the places job runs the
  curated seed after it when `curated_seed_needed` says so (`main._scheduled_places_seed_adoption`):
  on a change within Europe no seed is scheduled, and where one is, it may run first. The
  categorisation gate builds its aliases the same way.
- **A places country is loaded when the marker says so** (#1585). The loader writes a country into
  its marker once that country's last row is in, and "every country" only at the end, so a load
  stopped between two batches of one country finishes it at the next start. It used to count a
  country as loaded once one merchant of it carried `source='places'`, and the merchant a
  Shops-screen correction keeps through a retirement (#1355) kept its country from loading at the
  next version. The marker check counts OSM aliases rather than merchants for the same reason: the
  OSM merchant a correction keeps turned the fast path off at every start after it. **The marker
  names the curated list it ran against** (#2173; `merchant_seed.curated_fingerprint`, the names of
  the installation's lists): the places skip every name that list holds, and a start that found its
  marker complete returned before any pass, so a name an update took off the list matched nothing
  until the fixture or the country changed. Another list reads every country again, which writes
  only the names the database lacks; a marker from before names none, so it is read once.
- **An alias must mean something, and a payment channel is never a shop** (#1302,
  22 September 2026). `merchant_lookup.alias_is_hygienic` refuses letter soup — every token two characters
  or fewer and three letters or fewer in all ("c a", "h m", "q 8") — from every source, and a single token
  of three characters or fewer from every source but the curated list, which is the whitelist (kfc, vgz,
  kpn). The curated seed, the places loader and `learn_merchant_alias` all apply it, and
  `curated_seed_needed()` is also true while the table still holds a seeded alias the rule refuses, so
  the start prunes them once (`prune_unhygienic_aliases`). `normalize_name` reads `&` as the word "en", so
  "C&A" is the phrase "c en a" on both sides rather than two letters that sit inside PayPal's legal form —
  the shape that filed 107 PayPal rows as Kleding. Banks do not agree on the ampersand ("GALL & GALL" at
  one, "Gall Gall" at another), so a shipped name is seeded under both readings (`alias_search_strings`:
  "gall en gall" and "gall gall"; the curated seed and the places loader use it, hygiene still refuses
  "c a") — measured on the production sample, where the single reading had lost three rows of a chain the
  list knew. Letters without a Unicode decomposition read as their ASCII spelling, ø, ß, ł and æ as o,
  ss, l and ae (#2024, normaliser version 4): they were word breaks, so the list's "Søstrene Grene" was
  "s strene grene" and never met the "SOSTRENE GRENE" a card terminal prints; ı, đ, ð, þ, œ and ħ
  read as i, d, d, th, oe and h since #2173 (version 5: "Ö. Yılmaz" had the surname "lmaz", and a
  Turkish, Serbian or Icelandic name lost a letter in every match). A new normaliser version
  re-seeds the places rows of every installation at its next start; the list held that shop under two
  categories, one per spelling, and keeps the one its ASCII line was filed by. For a payment channel (`is_payment_channel`: Tikkie,
  Mollie, PayPal, …) the party is what the description names (`channel_party`), or nothing: the memory
  keys on the party or not at all (`category_memory.derive_keys` takes the description), a correction
  learns an alias on the party or none, the model's text is the party or the description alone, and a
  channel row whose description names no party skips the model and falls to the fallback — a question,
  never a guess. On the owner's ledger 372 of 400 channel rows carry only "SEPA iDEAL" as description.
- **Every change to categorisation is measured before it lands** (`scripts/measure_categorisation.py`,
  #1302, 22 September 2026). The gate walks the engine read-only (`mode=ro&immutable=1`,
  the model fitted in memory and never written) over the reader's own truth — a hand-labelled sample
  (`keuzes.json`, outside the repo; **a measuring stick, never training data**) and the
  `is_manual_override` rows of a ledger or a pre-reset backup (the reader's OLD corrections: the
  training pool of the "with corrections" scenarios and a reported set, never a floor, because the
  reader distrusts them) — under four conditions: **live** (the ledger as it stands), **fresh** (a new
  install: no memory, no user aliases, no model), **cold** (a reader with corrections meets a
  counterparty they never corrected: model from group folds on the corrections), **corrections**
  (memory, user aliases and model rebuilt from the corrections outside the fold). The seeded merchant
  aliases are rebuilt in memory from the shipped lists by the current code — a ledger's table is that
  seed's history (it held "&"-aliases in a form the normaliser no longer produces), not the tree under
  test; `--aliases-from ledger` reads the table as it stands, `--countries NL` loads one fixture
  country the way an install did before all 31 became the default (the honest "before" of a Dutch
  ledger). Per set and condition it reports accuracy (a question counts as wrong), precision of what it answered without the fallback, the
  silent-wrong rate, the ask rate, the model's calibration per band and one fit's cost, and how often
  the old corrections disagree with the sample on a shared counterparty. **Since #1319 it also
  measures what is FILED**: the cut applied as `apply_categorization` applies it
  (`automatic_filing.held_reason`, imported; the places model judged under the engine's ML stage;
  a question or an internal transfer not judged at all, and an internal transfer counted as filed,
  as the engine files it), reported as the precision of what is filed with its Wilson lower bound,
  the coverage and the rows left to ask about — also over the whole ledger. The external model's
  certain veto is measured beside the cut only when `--veto` names a file of its answers (the
  engine's `model_proposals.json`); without it the cut + veto figures are NOT RUN, so a cut-alone
  number is never read as the published cut + veto one. **The salary pass is mirrored since #1647**:
  its decision is the engine's own (`salary_candidates` and `salary_held` in `categorization.py`,
  apart from the session), run under each condition over the whole incoming history of every
  employer a measured row belongs to — the rows under measure as the condition answered them, the
  reader's own rows as he filed them (the ledger's under live, none under fresh, the corrections
  outside the fold under cold and corrections, the drawn ones on the curve), every other row as
  the main loop left it — and what it files replaces the row's answer, behind the cut and behind
  the cut + veto each, and over the whole ledger. Not mirrored: the other writers of #1354 that
  file outside the main loop. **A tester's labels file is the second ledger (#1914, #1319):**
  `--labels <file>` reads a test round's `/tester/labels.csv` instead of walking a ledger and prints,
  per cut in `automatic_filing.CUTS`, measurement 2 of #1314 unchanged — the engine's own
  `held_reason` under that cut over the file's answer, stage, reader-taught mark and bank code, then
  `cut_figures`: coverage over the rows labelled with a category ("I don't know" and unlabelled rows
  left out and counted; a row whose decision the retention prune dropped counted as not filed, and how
  many said), precision and the Wilson lower bound. The salary pass is not mirrored there: fifty
  sampled rows hold no employer's history. A row the file
  says the model vetoed is handed a certain other answer, so every cut that lets its pair through holds
  it; a row held outside the cut when it was decided was never put to the model, and the run counts
  how many a cut files without that question. Nothing is written; a file written before the engine
  columns is NOT RUN (`test_the_gate_measures_each_cut_from_a_labels_file.py`). **The run is floored
  at the line (#1926):** it compares what the cut the engine files by files, and how many of those are
  right, with the owner's line (#1946: at least 50 rows and none wrong, `automatic_filing.at_the_line`),
  prints the figure it compared ("files N, R right; the line: 50 rows, none wrong"), and exits 1 when a
  file is under it (a cut that files none of the rows is) — the figure the start's one-off filing above
  waits for (`scripts/test_measure_categorisation.py`).
  `scripts/categorisation_floors.json`
  holds the best figures so far on the sample under fresh, cold and corrections — accuracy, precision
  of what was answered without the fallback, the precision AND the coverage of what the cut files (a
  precision floor alone passes a cut that holds everything, a coverage floor alone one that files
  everything), the model's precision (only from ten rows: under that it is reported and a floor on it
  is not measured, #1985) — and only ratchets up (`--ratchet`). The
  file names the truth and corrections files it was made from and carries a fingerprint of each; the
  preflight reads exactly those (`--pinned`), and a run against ANOTHER truth reports every figure,
  fails on none and ends NOT RUN: the reader keeps labelling, and eight rows he added mid-block read as a four-point
  regression of code that had not changed. `--rebaseline` then sets every floor to what that run
  measured, up or DOWN, and writes into the file which figure fell and against which truth it stood —
  the only way a floor goes down, and it is on the record. The file itself is pinned in
  `scripts/test_measure_categorisation.py` (preflight and CI): an edit that is not also an edit of
  the pin fails, and a floor that went down or a fingerprint that changed without a new `reset_note`
  line is named as unexplained. The
  ask rate before the cut and the silent-wrong count are reported, never floored: accuracy already refuses moving a
  correct row onto "ask" while allowing a wrong one to move there — the trade the owner's rule asks for:
  **file automatically only where precision is >= 98 %** — and a floor on the silent-wrong share of all
  rows would refuse any growth in coverage at constant precision. Exact match against the reader's word is the
  measure; a parent given where the reader chose the leaf is counted separately as information.
  `--rebaseline "<reason>"` takes the owner's own sentence and refuses without one — a floor falls
  only with his word (22 September 2026). `--corrections-curve 20,50,100` adds a condition per point: the sample walked with the memory,
  the aliases and the model that many random corrections leave behind, several draws pooled. What
  it shows is where a correction pays: on the owner's ledger 100 of them move the whole sample
  about a point, and the rows of a counterparty he HAD corrected move 57 → 67 %. The
  full preflight runs it when the truth is on the box and says NOT RUN otherwise. NOT RUN is its own
  exit status (66, the stage runner's reserved status in `scripts/lib/stage_runner.sh`): a moved
  fingerprint, a named file missing, zero rows of the truth in the ledger, a floored figure left
  unmeasured or a figure the ratchet floors measured with no floor in the file is listed with the
  checks the run did not measure. Until #1319 each exited 0 and read as green; the last one did
  until #1591, because the file was not ratcheted after #1319, so nothing stood under the filed
  precision and coverage and a filed precision of 50 % passed. `--ratchet` and `--rebaseline` write
  the backup's fingerprint (`corrections_sha`) from the backup itself; the one #1319 added by hand
  was empty, and an empty one compares a run against any backup.
- **Salary is an employer-level property, not per-payment text.** Banks include "Salaris" in the
  remittance only some months (the rest read just "SEPA Overboeking"), so keyword-only detection
  splits one paycheck stream. `_propagate_employer_salary` (a 2nd pass in `recategorize_all`; its
  decision is `salary_candidates` and `salary_held`, apart from the session, so the categorisation
  gate runs the same one, #1647):
  once a counterparty is a confirmed salary source (≥1 keyword-identified `cat_salary` payment) and
  a real recurring source (≥3 incoming), its substantial recurring payments — amount ≥ ½ the
  employer's median incoming (monthly pay + holiday pay/13th month) — become `cat_salary`; small
  one-off declarations stay other income. Respects manual overrides; idempotent. Files only inside
  the cut: (`description`, the row's bank code) must not be held by it (`held_reason`), and a certain
  answer of the opt-in external model must not name another category (the engine's veto), so a row the
  engine held for a question stays waiting (#1354). Nor does it re-file what the reader taught (#1354):
  a row a rule, the memory or the reader's own alias filed keeps that answer
  (`automatic_filing.filed_by_the_reader`, which reads a dictionary filing's latest decision to tell the
  reader's alias from a shipped one). A dictionary filing whose decision the retention prune dropped is
  left as it is until a full re-sort decides it again, rather than guessed to be the engine's. The pass
  had read such a row as its own guess: with the rules "salaris" → Salary and "vakantiegeld" → other
  income, the holiday pay stood under Salary after every re-sort.
- **"Don't remember" is stored** (#1354, the owner's ruling): a bulk filing with `remember: false` sets
  `Transaction.memory_declined`, as Forget does on every row it keeps (#1966), and neither
  `bootstrap_from_overrides`, `bootstrap_from_consistent_history`, `prune_derived_memory`,
  `propagate_unlearning` (which rebuilds the memory from the counterparty's other hand-filed rows after a
  "back to automatic"), `prune_unsupported_user_aliases` nor the local model's training set
  (`categorization_ml._retrain`, the owner's decision of 24 September 2026) counts such a row as a
  lesson; a later filing that teaches clears it.
- **A split is not a habit to the memory's rebuilds either** (R8, #1354; `category_memory.split_keys`).
  `bootstrap_from_overrides` wrote every hand-filed row in turn, and `remember_override` clears a key
  before it writes, so for a counterparty the reader filed by hand under two categories whichever row
  it read last won; `bootstrap_from_consistent_history` wrote a four-to-one majority over the reader's
  latest correction; and the rebuild of "back to automatic" did as the first. A memory key the
  hand-filed rows carry under two categories is now written by none of the three: it stays as the
  reader's latest correction left it, or forgotten after a reset, as a split name is
  (`relearn_carried_aliases`) and as the propagation (`_is_split`) treats a split.
  **A key speaks only for its own rows (#1742):** `bootstrap_from_consistent_history` writes a
  group's majority (80%, per IBAN or per name) under the keys of one sample row, and that row may be
  filed otherwise: of five hand-filed rows through one payment IBAN, a restaurant under dining and
  four shops under shopping, the restaurant's name was remembered as shopping. A key is written only
  when every hand-filed row that carries it holds the category
  (`test_the_memory_keeps_a_rows_own_filing.py`).
- **Filings from before the cut come back as questions** (#1354, the owner's decision). A sync re-sorts
  only the rows it touched, so a row the engine filed before the cut kept its guess. Once per revision of the job (below), 180 s
  in and behind the memory prune, `_scheduled_resort_filings_outside_the_cut` asks
  `automatic_filing.filings_outside_the_cut` for the rows the engine filed (a source, no override, no
  lock, not a transfer) with a pair outside the cut, and re-sorts just those with `recategorize_all`; the
  cut then holds their guesses as questions. A dictionary filing from the reader's own alias is
  reader-taught and stays filed; the source column cannot tell it from a curated alias, so the selector
  reads the row's latest decision (`alias_source`), which is what makes a second pass find nothing. A
  row whose decision the retention prune dropped is re-sorted once more and comes out the same. The
  pass and the memory prune before it run once per revision of the job, not at every start (#1528,
  `backend/app/services/start_jobs.py`): at every start they walked their tables to find nothing, and
  on production the re-sort held the event loop for 19 s three minutes after a restart. A row in the
  database's own `app_settings` holds the revision each last ran at, a number per job in
  `start_jobs.py` that the commit giving the job work again raises (a new cut, a new rule for what
  supports a memory). A new revision, a restored copy or the demo's own database runs them again and
  a failed run writes none; a deploy that leaves the number alone runs nothing (#1597: the row held
  the version the install reports, `core.version.current_version`, a new one at every deploy). A row
  the engine cannot place (its category is gone) is tried again at the next revision.
  The bank code is read with SQLite's `json_extract` rather than by loading every payload.
- **What waited only for the old cut is filed once** (#1914). The cut of #1914 files a dictionary or
  description answer beside a bank code the owner's ledgers never measured, but a row the allowlist
  had already held kept waiting: a sync re-sorts only the rows it touches, and the re-sort above picks
  filed rows. 210 s in, behind it, `_scheduled_file_what_the_new_cut_files` asks
  `automatic_filing.held_rows_the_cut_now_files` for the rows that wait (Uncategorized, no source, no
  override or lock, not a transfer or a hidden duplicate) whose LATEST decision chose a category with
  a stage that, beside the row's bank code, the allowlist held and the cut now files — whether or not
  the decision says why it waited: one kept from before the cut has no reason recorded. It re-sorts
  just those with `recategorize_all`. A question the reader closed with "I don't know" stays closed
  (its id in the question screen's state), a vetoed row waited for the model and is not picked, and
  the reader's own answers were never held. Once per revision of the job (`file_what_the_new_cut_files`);
  a second pass finds nothing anyway. The log says that it ran and no figure of the ledger, as the
  re-sort above (the owner's decision of 25 September 2026) (`test_the_start_files_what_the_new_cut_files.py`).
  **It waits for the labels (#1926).** The cut files, on a tester's ledger, rows the allowlist held
  before any labelled row of his measured it (#1319). So the cut's part of the job files nothing until
  the labels' measurement in `automatic_filing.py` records, for the cut the engine files by, the labelled rows it
  files and how many are right, at the owner's line (#1946: at least 50 rows, none wrong;
  `automatic_filing.at_the_line`, `cut_at_the_line`). Until then the job is not marked done, so the start
  after the version that records the measurement files those rows once; a shipped rule's part (#1925)
  does not wait, since the owner's ledgers measured it. Every re-sort waits with it, not
  the job alone: the manual re-sort, a force sync, the retrain after twenty answers and a reset send
  the same rows through the engine. So until then the engine and the salary pass judge a waiting row
  whose latest decision only the cut files by the allowlist (`automatic_filing.waiting_for_the_labels`),
  and its decision keeps what the job picks it by. A row that arrives has no decision and is filed by
  the cut as before (the owner's decision in #1914). Outside this wait: the salary pass still relabels,
  under the cut, a waiting payment of a confirmed employer whose latest decision a stage the code does
  not judge held (the fallback, a model), since a payment that arrives has such a decision by then too.
- **A learned alias lasts while a hand-filed row carries it** (#1354, the owner's decision of
  24 September 2026). `merchant_lookup.prune_unsupported_user_aliases` deletes every `user` alias that
  no hand-filed row (not one filed with "don't remember") still matches under the alias's category — a
  phrase of its name or description, or its IBAN — and returns the engine's dictionary filings that hold
  a removed one, to be sorted again. Such an alias is what "back to automatic" wrote before #1421, or
  what a bulk `reset-manual-overrides` or a later "don't remember" leaves behind; its filings counted as
  the reader's own, so the cut never held them. It asks backwards like `prune_derived_memory` and is
  subtractive and idempotent. What the Shops screen re-pointed stays: its PATCH sets the alias's
  category and never its merchant's, while `learn_merchant_alias` gives both the same source and
  category, so only an alias that still looks the way a correction left it is a candidate (Forget
  takes only these too, #1967). A removed
  name the curated list ships comes back as curated in the same pass, since a correction can take a
  curated alias over in place. It runs first in the start-up re-sort above, whose selector would leave
  those filings as the reader's, and first in the Re-sort task's memory phase, whose full walk files
  them again.
- **The Shops screen's PATCH takes only a destination** (#1948). An id that does not exist, an
  archived category, `cat_uncategorized` and `cat_internal` (the two the picker leaves out) are refused
  with a 422 that names the id, and the alias keeps its category. An empty id is the picker's "No
  category" and goes through; a system category that is a destination, such as other income, does too.
- **An archived category gets no new row** (#1968). A delete without `hard` archives, and
  `load_category_ids` reads only the categories that are not archived: a stage that names an archived
  one steps aside (trace layer `rejected_category_missing`) and the row waits as a question — the
  reader's rule, the memory, a shop name, the lexicon and the model alike — unless the row already
  carries it (`_category_absent`'s `carried`): what the archive kept stays on every walk, as its dialog
  promises. The salary pass files nothing under an archived Salary. The external model is offered no
  archived category (`model_proposals._category_list`), and a question is `certain` only when the
  model's own category leads its chips, because Enter files the first one. A certain answer it gave
  before the archive holds no row back from the engine or the salary pass (#2115). The two transaction
  writers take the same list: `PATCH /transactions/{id}` and `bulk-categorize` refuse an archived
  category with a 422 that names it, a `PATCH` only when the row does not carry it already (#2115),
  and a split part too, unless one of the row's stored parts holds it already (#2148).
  `GET /categories/suggest` proposes none either: a rule, the memory or the model that names one
  leaves the proposal to the next (#2115). Rule writes take the
  Shops screen's list: `POST`/`PATCH /rules` refuse an unknown or archived id and the two the picker
  leaves out with a 422 that names it (a `PATCH` only when it sends `category_id`, so the switch
  still works), and the copilot's `create_rule` finds no such category by name; housing and other
  income, system categories that are destinations, go through. A rule to a category archived later
  stays: the Rules page names the category with the pill *category archived*, its form's Save waits
  for a live one, and it files again once the category is brought back; meanwhile the next rule
  that matches answers in its place (#2115).
- **Feedback governance** (`categorization_governance.py::record_feedback`): a direct user action —
  a single override (`user_override`) AND a deliberate bulk categorize (`bulk_action`) — is
  authoritative: stored APPROVED with learning promoted immediately (no quarantine queue). Only
  `admin_review` lands PENDING. Bulk categorize also sets `is_manual_override`+`is_locked_by_user`.
- **The engine's answer must name a category this database still has (#1219).** The merchant and
  description maps name ids by hand, the seeded spend categories carry `is_system = 0` — so a
  reader may hard-delete one once nothing on the one holder list (`services/category_holders.py`,
  #1357) still points at it — transactions, their automatic filing and split parts, rules,
  merchants and their names, corrections, saved reports; split parts and reports are
  FK-less JSON and walked in Python (#1024; `b7e3d9a1c5f2` repointed the parts and report filters #1301's
  rename had left on its four deleted ids, #1357); the places that keep an id as text block nothing
  and let go of it instead (#1587: the forecast's income categories, the picker's recent categories
  and the Insights row, the model's answers) — and SQLite runs with
  `PRAGMA foreign_keys = ON`. Filing a row under a deleted id therefore did not misfile one row:
  it raised `IntegrityError` and abandoned the whole re-run, having filed nothing.
  `load_category_ids()` reads the ids once per run, beside `load_income_category_ids()`. A stage
  whose target is gone steps aside (trace layer `rejected_category_missing`) so the stage behind it
  can answer; a row whose hard fallback is gone as well is left exactly as it was, counted, and the
  missing ids are named once per run in a warning.
- **The direction rule refuses one side (#1018, owner decision 2026-09-12).** A payment OUT under
  an income category is refused at every stage — the reader's rule, the memory, the dictionary and
  the model alike — and the refused stage keeps its evidence under trace layer
  `rejected_sign_contradiction`, so the next stage answers. Money IN under a spending category is
  NOT refused: a refund from a shop lands in that shop's category, where reports expect it. Until
  12 September the guard was symmetric and every refund fell to the default (`cat_income_other`),
  against the reader's own rules. One guard and one income loader live in `categorization.py`
  (`_sign_contradicts`, `load_income_category_ids`) and serve the engine, the suggest endpoints
  and the rule preview — `POST /rules/test` takes the rule's `category_id` and reports the rows
  the engine would refuse as `refused_by_direction`, so its count is the count the engine reaches.
  Two consequences the change does not carry: rows already filed by the fallback move only on a
  full pass ("Re-check everything"; the sync re-files what changed), and the envelope board's
  spend filters `amount < 0`, so a refund is excluded from that envelope rather than subtracted.
- **The rule preview reads the whole table (#1391).** `POST /rules/test` scans every transaction
  except the re-imported copies (`duplicate_of_id`), however old, and `total_scanned` — the number
  after "of" on the form — is that count. It used to stop at the 10,000 newest rows while the save
  re-files the whole table, so a ledger past that size read "160 of 10,000" for a rule that files
  far more. The one bound is the scan's 2 s wall-clock limit. The query reads eight columns rather
  than the entity, because loading entities (two joins, a second query for attachments, JSON per
  row) happens before the thread and so outside that limit. A timeout is a 422 with code
  `rules.test_timed_out`, distinct from the schema's 422 for a pattern that does not compile; the
  form clears the previous answer and says which of the two it was, rather than leaving another
  pattern's count on screen. The timeout stops the scan too (#1597): the endpoint sets a stop flag
  when it stops waiting, and the thread reads it before every row, where it ran on through the rest
  of the table after the 422 had gone (`tests/test_a_timed_out_rule_preview_stops_its_scan.py`).
- **What "income" is, once (#1042).** `Category.kind` is `income` for `cat_income` and every
  category under it, `expense` for the rest. It is never written by hand: a `before_flush`
  listener in `app/models/category.py` sets it on every new or moved category, and migration
  `7c4e2a9f1b36` backfilled it from the tree. Every start walks the tree again (`app/main.py`,
  #1380): older code writes past the listener, in the minutes between an update's migration and
  its restart and after a rollback that keeps the migrated column. Four readers use the column — the income loader above,
  the envelope board's `expected_income`, `scripts/fix_income_sign_rows.py` and the copilot's budget
  refusal — where each used to derive the set its own way. Writers that bypass the ORM set it
  themselves (`scripts/erase_instance.py`, the test fixture's Core insert); `tests/test_category_kind.py`
  lays the column against the tree after each writer. The business lexicon keeps its two income
  target ids as static data, pinned to the shipped tree by the same test.

### Activity log (`app/services/activity_log.py`, `endpoints/activity.py`)

- **One row per thing that happened, written where it happens.** The owner's ruling of
  19 September 2026: a real log, nothing silly in it, no access log — "Activiteitenlogboek" used to
  show the last two hundred journal lines, and 9,246 of the 9,344 lines a day were access-log
  noise. Nine kinds (the designer's panel 39): `access` · `sync` · `import` · `rule`
  · `category` · `receipt` · `backup` · `update` · `setting`. A tenth is a decision, she wrote, and
  the owner's #2080 is one: `waitlist`, every look at the waitlist's addresses (opened, searched,
  exported, erased) and the launch mail, with how many rows and never an address.
- **`record(session, kind=, event=, detail=)` only adds to the session**; the caller's own commit
  carries the row, so a rolled-back action leaves no row saying it happened. Jobs with a session of
  their own (the scheduled sync, an update) use `record_and_commit`, which never raises — a log
  line that cannot be written must not take the thing it describes down with it.
- **`event` is a key (`rule.created`, `sync.failed`), never a sentence**: the screen renders it
  through the reader's language file, so a row written today reads right in Polish tomorrow.
- **A correction that taught nothing says so (#1971):** `record_feedback` and `record_feedback_bulk`
  keep what a correction teaches (the feedback row, the memory, the learned name, the propagation)
  in a savepoint, so a failure there never takes the category change down; when one rolls back they
  add a failed `category.not_remembered` row with `rows` (how many rows taught nothing; one per
  answer), carried by the caller's commit beside the change. It was a journal WARNING alone, and
  the counterparty's other rows not following had no reason on any screen
  (`test_a_failed_remember_is_reported.py`).
- **The redaction line of the table: counts, file names, patterns, ids, an error's sentence —
  never an amount, never a counterparty.** `_bounded` caps strings at 200 characters and drops
  nested values. A failed sync's sentence, the button's and the scheduled job's, is the error's
  text through `redact_sensitive_text` (#1983): a database error's carries its bound values.
- **Access comes from `login_audit`**, merged in at read time as the kind `access` with a negated
  id; the security record is written once, by `auth_service`, and read twice. **Each event is a
  line of its own (#1961)**, as it succeeded or was refused (`_ACCESS_EVENTS`, `_REFUSED_EVENTS`):
  only a sign-in shares its line across the ways in (`access.login`; a refused one `access.refused`,
  the way in named in the detail). A passkey added, a sign-out everywhere, new recovery codes, a new
  authenticator, an API key, and each refused confirmation (setup, a password change, a backup
  download or restore, …) read as what they were; an event the table does not know reads
  `access.other`, never as a sign-in. `tests/test_activity_log.py` scans the app for every event it
  writes and holds each to its line, and the screen (`logs.tsx`) to a word for each. **The demo
  names no visitor (#1978):** every visitor there signs in as the one demo user, so in the demo
  subprocess an access row carries no `ip` or `agent`, the search does not reach them, and the kind
  `journal` reads no lines, because the journal is the host's (`test_the_demo_log_names_no_visitor.py`).
- **Timestamps leave marked as UTC** (`_on_the_wire`): the columns are naive UTC, and a bare
  `2026-09-19T08:12:03` is LOCAL time to every browser. The date range's edges are the reader's
  local midnights converted to naive UTC, for the same reason in the other direction.
- **The technical log is a kind of its own, `journal`** (the owner, 19 September 2026: one log, not
  two) — the service's journal read for the date range (journalctl `--since`/`--until`, newest
  first, the rotating file as the fallback), redacted by `_sanitize_log_message`, at most 2,000
  lines per question. Read only when named: `kind=None` is the ten kinds and never the journal,
  because on the owner's box the journal ran to nine thousand lines a day.
- **Read with four filters** — kind, a date range (`date_from` / `date_to`, local days, both
  inclusive), failures only, a search over event and detail (folded by `unicode_lower`, and each of
  the detail's text values through `json_tree`, whose JSON spells "Ü" as `\u00dc`, #2115; the
  report archive's search folds its titles the same way) — a page at a time with the total and
  the span the log covers (`span_from` / `span_to`, over all rows, the picker's edges); **pruned nightly** past
  `ACTIVITY_LOG_RETENTION_DAYS` (30, the owner's number) by `_scheduled_prune_activity_events` —
  all but the newest successful sync, which "Last" reads (#1296).
- **`GET /activity/recent` feeds the activity row** — the account menu's sync row since #1454: the
  long jobs in one shape. `running` reads the sync from `get_sync_status()`, the `task_queue` jobs
  (an import with the `file` it is on, #1541), and a retrain from `categorization_ml.retrain_running()` unless a queued job is running (whose
  phase it then is); `finished` covers the last 24 hours, newest first — the sync rows
  `sync_history` counts as a success and every failed one, `import.committed`, `import.failed`, `category.resorted`,
  `category.reset`, the `model_training_runs` that failed (with the redacted `error` its run kept,
  as `detail.error`, #1660) or learned from at least one example,
  and a `task_queue` job that stopped badly (not an import: its `import.failed` row stands for
  it). Ids are stable (`event:<id>`, `retrain:<run>`,
  `task:<kind>:<when>`) so the screen can tell a new outcome from one it has shown. One limit,
  said out loud: a re-sort or reset that failed leaves no log row, so its failure lasts until a
  restart. (An import in flight was the browser's until #1541 made it a task.)
  Read-only — nothing here starts, stops or decides.

### Demo mode (optional, default off)

- `DEMO_INSTANCE` toggle (via `/settings`, writes `.env`). Intended for screenshots/demos
  without real numbers. The **real DB is never touched** — demo runs as a fully
  separate instance against its own database file.
- When on, `main.py` seeds a demo database per household (its list of demo backends, #1822):
  `balance_demo.db` for the Dutch household and `balance_demo_us.db` for the American one, in the
  main database's directory whatever the main file is called (`demo_data.py::_demo_db_url`, #2100:
  a main file by the demo's name, or a main database that is no SQLite file, stops the start
  instead of being seeded over; `test_demo_db_url.py`), each via
  `scripts/seed_demo_db.py --household nl|us` (a third, `tight`, is seeded only for the recorded demo
  on the website, `demo_data.RECORDED_HOUSEHOLDS`), run as a process of its own in that backend's
  environment (there it seeds the `DATABASE_URL` it was given; run by hand anywhere else it derives
  the demo's file, so the ZAP scan's provisioning hands it `balance.db` to fill the
  `balance_demo.db` its backend reads), and spawns a **uvicorn subprocess per household** (loopback-only `127.0.0.1:8100` for the Dutch household and `:8101` for the American
  one, `BALANCE_DEMO_SUBPROCESS=true`, `DATABASE_URL` pointed at its own demo DB, a data directory
  of its own — `demo/` and `demo-us/` — and nothing else of the operator's: #1636, below). The
  externally-reachable surface is the one demo *frontend* (:3001, spawned by
  `server.mjs`), which proxies `/api/*` to `localhost:8100` or `:8101` — the same loopback-backend +
  LAN-frontend split as the real app, and with local TLS on the same HTTPS listener and
  certificate (#1764: the dashboard's HSTS holds the box's name on every port, `security.md`). The
  Dutch dataset is deterministic (`demo_data.py`, fixed seed): eight accounts, **40 months** of
  transactions (deliberately more than 1,095 days, so the yearly buckets have something to bucket),
  net-worth snapshots and matched internal transfers. The nightly reset re-seeds both. Five texts
  its rows carried in English are the Dutch a Dutch bank writes since #2169 (*Salaris*,
  *Overboeking ontvangen*, *Boodschappen*, *Inleg vakantiesparen*, *Maandoverschot*;
  `tests/test_the_dutch_demo_writes_dutch.py`); its other descriptions are still English.
- **Two households, one frontend (#1822, the owner's decision of 30 September 2026).** The Dutch
  household serves `nl` and every other visitor who does not read English; the American household
  in dollars (`demo_household_us.py`, its own fixed seed, 40 months) serves every English reader —
  the designer's household: checking, a savings account, two credit cards carrying most of the
  spending, a 401(k) and a Roth IRA among the investments, a car loan and a student loan among the
  debts, and checking paying the rent, the utilities, the loans and each card's monthly settlement
  as a matched internal transfer (#1553). It tells the Dutch household's stories in its own version,
  one test each (`tests/test_the_american_demo_household.py`), and reuses the Dutch seeder's helpers
  with its own rows. Each files its tax refund under `cat_tax`, where its merchant list files the IRS
  and the Belastingdienst (#1872, #1874: `tests/test_the_dutch_demo_tax_refund.py`). The demo frontend picks the backend per request (`frontend/lib/demo-household.mjs`):
  `?household=us|nl` on the address wins, else the `balance_demo_household` cookie, else the first
  visit's `Accept-Language` (English as the most preferred language → `us`, anything else or none →
  `nl`); the answer is written back into the cookie on a page response, so the page's API calls go
  where the page went. **A visitor switches in the app (#2199):** the Demo pill in the header is a menu
  of both households (`DemoHouseholdSwitch`), the one on screen checked by the installation's
  country. The visitor names the household; nothing is inferred, because the country came out of
  the query cache the previous household left in the browser, and a switch then went where the
  visitor already was. A choice aborts every read in flight (one that came back under the new
  session answered 401 and showed the sign-in), signs in at the other backend through the open
  `POST /auth/demo-login?household=…` (the query routes that one call; the session cookie it sets
  replaces the first backend's), takes the previous household's figures out of the browser as a
  sign-out does (`purgeSignedInData`: the persisted cache would draw them on the new page), and
  loads `/?household=…`, so the visitor lands signed in; a failed sign-in still loads the page,
  where the demo's sign-in is one click. No reset per visitor: the database is shared, and the
  nightly reset stays the only one. Only the demo frontend has the second backend (`BACKEND_URL_US`,
  `lib/demo-env.mjs`); every other server has `BACKEND_URL` alone. **Its accounts, rows and
  holdings are in USD, and so is every figure that folds them together** (#1851): the household is
  an installation in the United States, its country US and its base currency USD (two
  `app_settings` rows the seed writes, as a first start there would), so net worth, cash flow,
  Safe to spend, the budgets and envelopes, the savings goal and Insights are in dollars, and the
  budgets, targets, envelopes, goal and net-worth moments are stored as the round dollar amounts
  they are. The ECB's rates are still seeded (stored EUR per dollar, the way `fx.refresh_rates`
  stores a publication — the Dutch household stores its rates the same way since #1828, and writes
  its learned memories under the keys `category_memory` looks a row up by,
  `tests/test_the_dutch_demo_rates_and_memories.py`). One of the Dutch stories the product cannot tell from American data
  yet: the week abroad is in the ledger, but trip detection reads only the "…, Land: MEX" a Dutch
  bank writes (`questions._location`). The payment listed twice sits on one day; since #1830 the
  duplicates screen offers two rows without a counterparty IBAN a day apart as well
  (`duplicate_suspects.a_day_apart_without_iban`).
- **The demo renders its PDFs on its own frontend (#1360).** A template export parks its payload
  in the backend process that asked for it, and the render page fetches it back from the backend
  its frontend proxies to. The demo inherited the operator's renderer (`:3000`, whose page asks
  `:8000`), so a demo export could never find its session. `main.py` gives the subprocess
  `REPORT_PDF_RENDER_URL` on `:3001` and `server.mjs` gives the demo frontend
  `RENDER_SELF_ORIGIN` on `:3001`; `test_the_demo_renders_on_its_own_frontend.py` reads the first
  from `demo_subprocess_env` and the second off the source of `server.mjs`, against the port
  `server.mjs` gives the demo frontend. The American backend's `REPORT_PDF_RENDER_URL` carries
  `?household=us` (#1822): `report_pdf_renderer._resolve_template_render_url` keeps the query, the
  template route opens the render page with it, and the page reads its payload from
  `BACKEND_URL_US` (`render/report-template/household.test.ts`). Measured live on 30 September 2026
  with both backends and the demo frontend on free ports: the American render printed a PDF, and
  the same render with the household left out got the page's 404 from the Dutch backend.
- **The demo subprocess has no bank surface (#1117).** The sync router 404s there
  (`_block_in_demo` in `sync.py`, the way `/system/*` does) and the two bank jobs are not
  registered, because the subprocess inherited the operator's environment — app-id, certificate,
  `SECRET_KEY` — and `enforce_auth` lets everyone in there.
- **The demo subprocess starts with nothing of the operator's and talks to no one (#1636).** Both
  backends' whole environment comes from `main.demo_subprocess_env` (the American one's differs only
  in its directory, file, key and render address: `test_the_demo_talks_to_no_one.py`): an empty env file of its own
  (`BALANCE_ENV_FILE`, because `Settings` reads `backend/.env` by its path), its own data directory,
  a `SECRET_KEY` new at every start, a machine token derived from the operator's (the demo frontend
  gets the same one from `server.mjs`, and of the operator's environment only what
  `frontend/lib/demo-env.mjs` keeps), a placeholder app-id the validator accepts, and of the
  operator's settings only `ENVIRONMENT`, `CORS_ORIGINS` and `TRUSTED_PROXY_IPS`. The seed runs as
  a process of its own in that environment. Every route that sends something out, or stores an
  address to send to, answers 404 there (`api/demo.py::block_in_demo`), and the jobs that send or
  fetch come off its scheduler (`_DEMO_SILENT_JOBS`). The boundary, route by route, is in
  `security.md`; `test_the_demo_talks_to_no_one.py`.
- **The demo keeps its own model and places marker (#2100).** Both live beside the database, and
  the demo's databases lie beside the operator's: one shared file let a reset in the demo delete
  the operator's model, a re-sort there overwrite it under the demo's key (which the operator's
  backend then refuses), and a demo's start write the operator's marker. `config.beside_database`
  names them after any database but `balance.db`, the demo's `balance_demo.categorization_model.pkl`
  (its signature beside it) and `balance_demo.places_fixture.state.json`, while `balance.db` keeps
  the bare names it always had; `scripts/erase_instance.py` erases the model under both names.
  The external model's answers and the places model's threshold follow the same rule since #2143
  (`balance_demo.model_proposals.json`, `balance_demo.places_model.state.json`): a demo visitor's
  hard delete of a category rewrote the operator's answers, and a demo's calibration would have
  written the operator's threshold. The erasure takes the answers under both names too. What the
  demo wrote before (#2173): a released answer (no category, "doubt") is never asked again, and
  `scripts.fix_released_model_answers` counts them and with `--apply` has them asked again; a state
  of the threshold under another model version is measured again at the start (`calibrate` keeps
  only its own), and none was written, since no places model ships.
  `test_the_demo_shares_no_file_beside_the_database.py`.
- **A demo visitor has the account to themselves (#1572).** Every visitor signs in as the one
  demo user (`/auth/demo-login`), so that user's other sessions are strangers' and its password
  is published. In the demo subprocess `GET /auth/sessions` lists the caller's own session only,
  and `_refuse_in_demo` in `endpoints/auth.py` answers 403 "Not available in the demo." to
  `POST /auth/logout-all`, `POST /auth/logout-others` (#2123), `DELETE /auth/sessions/{id}` (the
  caller's own too: signing yourself out is `POST /auth/logout`), `POST /auth/change-password` and
  the setup pair. The setup pair is on that list because the demo user has no authenticator:
  setup never counts as complete there, and `/auth/setup` rewrote the password for anyone, with
  no session. Closed, it also keeps
  every route that asks for a second factor (new recovery codes, a new authenticator, a passkey)
  out of reach, since the demo user never gets one. The auth routes detect the demo with
  `deps._is_demo_subprocess()` (the alerts carry an inline copy of the same two-part check), which
  needs both the `DEMO_INSTANCE` setting and the
  `BALANCE_DEMO_SUBPROCESS` marker `main.py` gives the process it spawns. The operator's backend
  carries the flag as well and keeps every act. On the phone, each settings view follows the
  desktop's `demoLocked` in `registry.ts` through a view-to-topic map in `mobile-settings.tsx`.
  `test_the_demo_keeps_the_account_to_itself.py`, `mobile-settings-security.test.tsx`.
- **The demo's process refuses an import, never the setting alone (#2017).** The statement imports
  (in `endpoints/transactions.py` the one-step route, the reviewed commit and the import task; the
  re-import keys in `endpoints/source_keys.py`) answer 403 "Import is not available in demo mode.",
  and the re-read after an account change (`accounts._trigger_rematch`) stays off, in the demo
  subprocess alone, by the same `deps._is_demo_subprocess()`. They read the setting, so while the
  demo ran the operator's own installation refused every import at its last step and never re-read
  the ledger after an account change. `test_the_demo_flag_alone_refuses_no_import.py`.
- **What a visitor leaves on the demo's disk goes at the nightly reseed, and is capped (#2017).**
  The reseed empties the demo's receipt and report folders and writes the seeded archive's PDFs
  again; a visitor (an IPv6 /64 is one) leaves ten files a day, all visitors five hundred, and none once the demo's data
  folder holds 250 MB; starting over in Settings takes no copy of the demo's database. The route by
  route account is in `security.md`; `test_the_demo_fills_no_disk.py`.
- **The demo must be as full as the product.** A feature arrives with its model, endpoint, tests
  and help section, and none of that touches the seeder — so the demo falls behind one feature at
  a time and nobody notices, because an empty table looks exactly like a finished screen. Measured
  for the first time on 11 September 2026: thirty-two tables empty, the whole report builder among
  them. `backend/scripts/check_demo_completeness.py` runs the seeder into an in-memory database and counts
  every table, so a new model is either seeded or carries a written reason in the gate's own
  exemption list — which only ever shrinks, because its names are pinned in the gate (#1594). Rows are `_build_dataset`'s job; the bytes behind a row (the
  archived report PDFs) belong to `scripts/seed_demo_db.py`, because a data seeder must not touch
  the disk. The gate judges both households (#1872), each seeded on its own: its tables, its target
  kinds and the screens built on its rows. The American one (#1822) holds no crypto wallet and no
  broker account, by the designer's list of its accounts, so those two tables stand in a list of its
  own (the American household's pinned list in the script, only shrinking like the first), which excuses
  nothing in the Dutch household; `check_demo_category_tree.py` judges both households' trees.
- **What the demo's rows add up to is measured too (#1588).** A table with rows can still leave its
  screen empty or wrong, and the demo did both. Its net-worth moments summed five cash accounts
  while the live figure (`net_worth.compute_net_worth_traced`) also counts the card's debt, the car
  loan, the holdings, the wallet, and the house and car less the mortgage, so every net-worth screen
  and Insights read a jump of some two hundred thousand euros into the running month; and the newest
  moment was the month's last day, days after today. Each moment now counts every part at its value
  that day (a holding runs from where it started to its own figure; the house carries the valuation
  in force, from one dated the day the demo opens), an opening moment on that first day leaves no
  day to be calculated from the rows, and the running month's moment is today, which makes it the
  live figure. The seeder also books rows the engine held back (four businesses and a standing
  payment to a person, with the engine's answer in their decisions), so the question screen and its
  pill have something to ask. The model's answers are there only as such held answers: the
  decisions of the filed rows name steps that file, never the model, which files nothing since
  #1310 (#1982, `tests/test_the_demo_model_files_nothing.py`). Their names are in no rule, no dictionary list and no lexicon word:
  the dictionary and the lexicon file what they know on their own, and the demo loads the curated
  list and the places fixture at start, so a held row for a known chain is a state the engine never
  produces. It also books a week of card payments in Lisbon, a trip on Insights and on the question
  screen; one payment listed twice a cent apart, for the duplicates screen; a booking left out of
  income this month and last; the spend of both envelopes put aside, in the month each ended, paid
  from the checking account with a transfer from savings, so the balance each keeps is walked from
  bookings rather than reading as the whole budget (#2117, both households); a savings goal with a
  date it has not reached; and a month-end sweep
  of what a closed month left on the checking account above a working balance into the emergency
  fund, with the fixed-costs top-up sized to its bills, so Safe to spend starts from a plausible
  figure. `check_demo_completeness.py` reads those screens through the product's own code on a
  freshly seeded database: at least one question, a duplicate pair, a goal with a pace, no moment
  after today, the live figure closer to the last moment than a typical month moves it, and the last
  two moments within a tenth of net worth of each other. It reads them on the seeder only, never
  with `--db`. `test_the_demo_fills_the_screens_built_on_its_rows.py` seeds on three days of the
  year, and holds the held names to the two lists and the lexicon.
- **The demo is paid on the first (#2198).** Both households' salary fell on the 24th, so a visitor
  who opened the demo early in the month saw no income for the running month at all. It falls on the
  1st now, which is never after today, so the running month carries its salary on every day of the
  month (`test_the_demo_is_paid_on_the_first.py` builds both households on the 1st, the 2nd, the
  23rd and the last day).
- **The demo stops at today (#1927).** Both builders booked the whole running month, so a bill due
  later in the month was already in the balances Safe to spend starts from and among the bills it
  sets apart as well (on 3 October eleven bills twice in the American household, ten in the Dutch),
  and the transaction list showed rows dated after today. Each builder still books the running month
  as it books every other, and at its end takes back every row dated after today with the row it is
  linked to, and what those rows moved each balance (`demo_data._take_back_ahead`): a bill keeps its
  day of the month and is not booked until that day has come, and a purchase on PayPal waits with
  the bank's payment for it. What is meant to lie ahead is no transaction and stays: a goal's date, a
  contract's end, a target's date. Those dates are counted from the day the demo is built (#2003):
  two Dutch targets and both households' gym contract were fixed days that ran out at the end of
  2026; the contract's cancel-by day now falls a month ahead, inside the notice warning's window
  (`test_the_demo_dates_stay_ahead.py` builds both households on days years apart). Every balance a builder carries along with its rows is its opening
  plus the rows it booked, to the cent (the Dutch Fixed Costs account added its bills without the
  jitter its rows carry, 24.65 off). `check_demo_completeness.py` refuses a transaction after today
  and names the count under its household; `test_the_demo_stops_at_today.py` and the gate's own test
  build both households on the 1st, the 15th and the last day of a month. The Dutch card is settled
  on the 5th and its first purchase of a month falls on the 2nd, which that settlement does not
  cover, so the card owes something on every day (#2033): with the first purchase on the 9th it owed
  nothing from the 5th to the 8th, and `test_demo_mode.py` was red on those four days.
  `test_the_demo_card_owes_every_day.py` builds the household on each of them. The purchase draws
  from a generator of its own, so every amount the demo had before keeps its value.
- Because demo is a separate process on its own DB, write actions (e.g. `/act`) there only
  affect the demo DB; the primary instance is unaffected. A rematch does not run there: the sync
  routes are refused in the demo and the re-read after an account change stays off (above). There is
  **no per-request overlay** — `app.api.deps.get_overlay_db` is now just an alias for
  `get_db` (kept for the historical `get_overlay_db as get_db` imports). Tests:
  `test_demo_mode.py`.
- **The seed must describe a state the product can reach.** It is what a stranger sees on the
  public demo and what the review instance was built from, so a rule the API enforces but the seed
  breaks turns every measurement taken there into fiction. It did: seven subcategories carried
  budgets the API refuses in both directions, income stood at top level with a spend budget and no
  `cat_income` root, and one envelope was seeded for a child of a budgeted parent — written to the
  database and then filtered straight back out of the board. #906 was filed against that tree and
  had to be withdrawn. `test_demo_tree_obeys_the_api.py` asserts the five rules against the SEEDED
  DATABASE rather than the source list, so a future seeding path is covered by the same check.

## 8. Migrations

Notable: `a72d8a128112` is a one-time data backfill of clean counterparty names — it applies the
`refine_counterparty_name` derivation (SEPA `Naam:` + `via <rail>` stripping + **BEA/GEA card-terminal
merchant extraction**, `app/services/sepa_remittance.py`) to all rows, so an existing install gets clean
merchant names automatically on `alembic upgrade head` (idempotent; supersedes the earlier
`579732738628` backfill which ran before BEA support).
Also notable: `21d88ae1872a` (#2187, point 6, the owner's ruling A of 12 October 2026) is a one-time,
one-way data migration that clears the legacy budgets on subcategories under a budgeted parent — the
rows the board drops (`_without_budgeted_descendants`) and the category screen still showed. It clears
a child only when its parent is a row of the board and it has no subcategory, so no board row,
Ready to assign or total moves; older data's three-level branch is left whole. The update's database
copy is the safety point and the way back (its downgrade changes nothing), pinned by
`test_migration_clear_shadowed_child_budgets.py`.
Also notable: `ce72d869c538` (#2924, APP-14) adds `transactions.one_sided_walk_key`, the transfer
matcher's key of the last walk that found a one-sided debit no credit (the matcher above). One
nullable column with no default and no index, a plain `ADD COLUMN` on SQLite and PostgreSQL alike;
it fills nothing, so the first run after it walks every one-sided debit as before. Its downgrade
drops the column, which holds nothing the matcher cannot write again
(`test_migration_one_sided_walk_key.py`).
Also notable: `6b1e4d9a2f37` (#2827, F1) adds `transactions.bank_pending`, the bank's pending status
of each row, with the two triggers that keep it, and fills it from the payloads in one UPDATE. The
whole run is one transaction (its first write is a row, as the money migration's is), so a run that fails leaves the database as it was; every step is also
taken only where missing and the fill compares every row with the rule, so a run over its own partial
state ends exact (the triggers are dropped and made again). The fill holds no row in Python:
measured on invented ledgers, the process peaked at 105 MB on 2,000 rows and 112 MB on 100,000 (a
422 MB file). The pages of the rows it marks sit in the write-ahead log until the commit, so a ledger
of nothing but pending rows grows the log to about its own size. Like the money twins, the triggers
exist on SQLite only. The update's database copy is the safety point; `test_migration_bank_pending.py`
takes it, migrates, restores it and migrates again.
Also notable: `ac35b27a0af9` fixed the `transactions_fts` triggers to delete-by-rowid (the 032 triggers
used the external-content `'delete'` command on a content table → "SQL logic error" on any text UPDATE;
any future `batch_alter_table("transactions")` must still re-create all three triggers — see
`test_fts5_triggers.py` — and the two `bank_pending` ones, which `test_schema_matches_migrations.py`
counts). The same rebuild would lose `ix_transactions_counterparty_iban_normalized`
(`5d2f8a1c7e30`, #1530): SQLAlchemy does not reflect an expression index, so batch mode's copy of
the table is made without it, and `test_schema_matches_migrations.py` names it when that happens.
Verify the live head with `cd backend && uv run alembic heads`. Migration files are named
`YYYYMMDD_<revision>_<desc>.py` and chain via `down_revision`. Order conventions:

- **Three file-name shapes are in use, and all three are accepted** (owner decision,
  2026-09-12 — measured on 2026-09-19: 105 files, 52 legacy, 53 dated, of which 27 carry the
  revision in the name and 26 do not). Legacy migrations 001-049 use a numeric prefix
  `NNN_<short_description>.py`. A migration generated with `alembic revision` gets the full
  dated form above (`alembic.ini` `file_template`). A hand-named migration since 2026-07-25
  carries the date and the description only — `20260908_envelope_targets_and_note.py` with a
  twelve-hex `revision` inside — and that is the ordinary shape, not a slip. Nothing reads the
  file name: the chain is `down_revision`, and a second head is caught three times over by the
  `alembic upgrade head` runs in CI, in the preflight's fresh-database stage and in
  `test_schema_matches_migrations.py`. Files are not renamed to match the template.
- Use `op.batch_alter_table` for changes SQLite cannot make in place (it cannot `ALTER COLUMN`
  without table recreation). Adding a nullable column is not one of them: `op.add_column` is a plain
  `ALTER TABLE … ADD COLUMN` and rebuilds nothing, so it needs no batch, and on `transactions` a
  batch is refused outright (it loses the FTS5 triggers, above; #1847 adds its columns that way).
- IBAN normalisation (migration 009) **intentionally fails hard** on conflicts — no silent merge.
- Implement downgrade unless destructive.
- **A contraction waits for its release, and that is checked** (#1320). A migration that removes
  what earlier code still read declares `upgrade_floor`, the first revision written after that code
  stopped reading it, and `upgrade_floor_refusal`, what to do instead. `alembic/env.py` refuses a
  run that would apply it to a database not at or past the floor, before the run's first migration:
  refused inside the migration, the ones before it would already have committed, because Alembic
  commits each migration on its own on SQLite. The database's revision is the anchor because every
  route leaves it (the updater, the installer, the unit's `init_db`, `alembic upgrade` by hand),
  and the code the updater rolls back to is the code that migrated it there. A new database, a
  downgrade and a run that stops short of the migration pass. The first is `0e946cf7605d`, the drop
  of `rule_suggestion_dismissals`, with the floor `7c4e2a9f1b36` that v0.3.0 carries. A floor covers
  only the code that is gone by then: every version from that floor up to the drop still empties the
  table in the reset (`forget_learning`), so after a rollback onto the dropped schema both reset
  levels fail before they change anything, until an update gets through (measured on v0.3.0 and on
  the main before the drop). For a contraction that must leave no such gap, take the last statement
  that names what goes out one release earlier, and put the floor after that release. The second is
  `975cf049d1bf` (#1911): the three scenario tables and `report_archives.is_scenario` and
  `scenario_name`, which nothing has read since #1392, with the floor `77dbe0b419fe` that v0.4.0
  carries. Its gap is closed by the next paragraph instead: every version from that floor up still
  names the tables (the account takeover, the category holders, the archive's model), and every one
  of them also reads the newest contraction (#1953 is older than the floor), so code rolled back
  onto the dropped schema refuses to start rather than failing in those places. Its downgrade takes
  the money twin's two triggers from `4f7a2c9e1b85` itself. A database below both floors is told the
  older one, the step that goes through: `env.py` reads the pending revisions from the oldest up
  (#2224; from the head down it named v0.4.0, which then asked for v0.3.0).
- **Code rolled back past a contraction does not start** (#1953). `scripts.init_db` leaves a
  database ahead of the code alone and starts (#1361): a newer revision that only adds keeps all
  the older code reads. One that removes does not, and the older code cannot see it in migration
  files it lacks, so the database says it. `alembic/env.py` keeps the newest revision with an
  `upgrade_floor` among the database's revisions in the `app_settings` row
  `schema.newest_contraction`: after every step, up or down, inside that step's own transaction (a
  run that fails at a later migration still leaves it), and at the end of every upgrade, downgrade
  or stamp (a database that went through `0e946cf7605d` before this gets it at its next start),
  written only when it changes. `init_db` reads it when the database is ahead, and a revision it
  does not know refuses the start (exit 1) with one sentence naming the revision and the way back:
  update again, or restore the copy from before the update. No migration was needed: the table is
  on every database a contraction can run on. Code from before this change does not read the row,
  so a rollback is covered for a contraction whose floor was written after it: the code an update
  rolls back to is the code that took the database to the floor or past it. Pinned by
  `backend/tests/test_init_db_leaves_a_database_ahead_alone.py`, whose newer code is this tree's
  `env.py` and migrations with one more revision in a second version location.
- **A start at the head loads no Alembic** (#2291). The backend runs `alembic upgrade head` at
  start, so a pull and a restart land on the latest schema; through the unit and the cloud image
  `scripts.init_db` has already run it in a process of its own, so in the backend's process the run
  changed nothing and left Alembic, its script directory and every migration module loaded, about
  10 MiB for the life of the process. `main._migrate_at_start` first asks
  `core/migration_head.at_head`, which reads the one head and the newest contraction on its chain
  from the migration files' text (`ast`, no import) and the database's `alembic_version` and
  `schema.newest_contraction`, and skips the run only when they all agree. Anything it cannot read
  for certain — two heads, a value that is no literal, a `depends_on` or branch label, a parent no
  file defines, a merge before the first contraction, a `version_locations`,
  `recursive_version_locations` or `sourceless` in `alembic.ini`, an unreadable database — answers "not at the head", and the start migrates as before.
  `test_a_start_at_the_head_loads_no_alembic.py` holds the reading to Alembic's own answer.
- **A cold start answers `/auth/status` without building every route first** (#2827, F4). FastAPI
  builds an included router's prefixed routes on their first use, and the metrics middleware named
  each request by flattening every route before it matched one, so the first request after a start
  built all 325: 0.27-0.31 s before the first byte, on top of the import and the lifespan.
  `main._routes_as_they_are_reached` replaces the instrumentator's `_effective_routes` with the same
  walk read one route at a time: the first full match ends it with its own router built (29 for
  `/auth/status`), same routes in the same order, so every label is the library's.
  `/health` is declared before the included routers (#2973): behind them, the first `/health` after
  a start waited for all 325 to be built, about 0.2 s of every start; now it builds none, and the warm
  below builds them between answers (or the first screen, when it follows the sign-in at once).
  Measured under real uvicorn, one box at load 8-13 on 16 cores, the demo ledger, 28 starts each
  alternated (medians from spawn): `/health` 1.71 to 1.55 s, the sign-in 1.85 to 1.67 s, the first
  screen sent straight after it 2.77 and 2.83 s; sent 0.3 s after it, 3.05 to 2.86 s (14 starts each).
  `main._warm_route_names` builds the rest from the end of the lifespan on (after the start's fill of
  the first screen's memos since #2973, the memo rule above), one route per turn of
  the event loop and only while no request is in flight (`main._requests_in_flight`, counted in the
  access-log middleware), and after 10 s of waiting it stops waiting. FastAPI's own matching builds
  every router it passes on the way to a match, so a first screen that met unbuilt routes paid for
  all the routers before its own; two seconds after the start was in the middle of a slow box's
  first screen. Measured on one busy box (load 12-16 on 16 cores), the demo ledger, ten starts each
  alternated, the first screen's 21 reads sent at once 0.3 s after `/auth/status`: 2.69 s before,
  2.41 s after (medians); sent straight after it, 2.54 and 2.52 s. The import no longer builds
  every route a first time only for FastAPI to build it again on first use (#2973, the next rule).
  The curated merchant list's question (`curated_seed_needed`, 0.1-0.2 s) moved from
  the lifespan into the job 30 s in, `main._scheduled_curated_seed_if_needed`, now planned at
  every start. The lifespan's other work stays before the first answer: the migrations and the
  key check guard the data, and the plan and close of the month that just ended (about 0.2 s) must
  land before any read can see that month. Measured on one busy box, a five-year invented ledger,
  two rounds of 12 starts alternated: first byte median 2.43 and 3.64 s before, 2.15 and 3.34 s
  after; the first request 0.26-0.37 s before, 0.03-0.04 s after; the lifespan (7 starts) 0.56 s
  before, 0.43 s after. The import, about 1.5 s on a quiet box, is the routes and their schemas (FastAPI's dependency
  analysis and pydantic's model building); no heavy library is left to make lazy since #2291
  (`test_the_start_loads_what_it_uses.py`), and the import is now also held to load neither the
  statement reader, the report workbook, the models nor the notification senders. It also paid
  the garbage collector: the 340,000 objects it leaves for the life of the process were walked in
  three full collections (about 0.1 s) to free a few dozen, and again by the next one. `main.py`
  lifts the oldest generation's threshold for its own import and ends by freezing what it built
  (`gc.freeze`) and putting the thresholds back; the young generations collect as before.
  Measured on one busy box with the runtime dependencies alone: the collector's time inside the
  import 0.20 s before, 0.085 s after, and the next full collection 0.058 s before, nothing after
  (medians of 9); the import itself, 21 interleaved runs each, 1.58 s before and 1.53 s after
  (median), 1.47 and 1.32 s fastest. `test_a_cold_start_answers_sooner.py` counts the routes built for the first
  request, and the full collections and the libraries of the import.
- **Each endpoint route is built once, where it is included** (#2973). FastAPI builds an
  `APIRoute` when its decorator runs (the dependency analysis and the response model's validator)
  and builds an included router's routes again on first use, with the include's prefix and
  dependencies; only that second build answers requests. `api/v1/router.py` imports the endpoint
  modules inside `api/route_once.endpoint_routers()`, so the routers they make declare
  `route_once.DeclaredRoute`s: the decorator's arguments with the fields FastAPI's include reads,
  normalised as `APIRoute` does, and the rest (`dependant`, the response and body fields, `app`,
  `unique_id`) built on first read, so a route read or served directly still behaves as an
  `APIRoute`. A streaming endpoint is built in full at once. Routers made outside that import (the
  app's own routes, `cloud_status`) are ordinary. A declaration FastAPI refuses now fails when its
  route is first built rather than at the import; the suite builds every route.
  `test_route_built_once.py` holds every declared route's fields to an `APIRoute` built from the
  same arguments, the routes the app answers with and its OpenAPI document to those of the app
  without the declared routes, and counts the builds: 5 at the import, none of a declared route
  after the warm-up, the OpenAPI document and the first screen's reads. Measured on one busy box
  (load 10-20 on 16 cores), the demo ledger, three rounds of 12 starts alternated: the import 1.39,
  1.56 and 1.46 s before, 1.19, 1.29 and 1.25 s after (medians); start to first screen answered
  4.68, 4.49 and 4.50 s before, 4.50, 4.22 and 4.08 s after. The first screen itself is unchanged
  (2.30-2.64 s): it never used the import's build.
- **The routers a start does not answer with wait until a request needs them** (#2973). Eighteen
  of the endpoint routers (SimpleFIN, reports, insights, the assistant, the rules, the API keys, the
  waitlist screens and the like) are read by neither the sign-in nor a first screen: the bundle's,
  the mobile dashboard's or the budget card's. Importing them was part of every start, and FastAPI's
  matching also built each one it passed; ten of them stand before the dashboard. Budgets and
  investments stay in the start set: the mobile dashboard and the budget card read them as they
  open. `api/v1/router.py` names each waiting module in full (the PR test selector reads a dotted
  string as an import) with `later_under`, the path all its routes lie under, and
  `api/later_routers.include` puts an empty placeholder router at its place instead;
  `include_the_rest()` imports the modules and includes each router into its placeholder with the
  same arguments, so the routers stand in the written order behind the same prefix, tags and
  dependencies. The app includes them before it answers a request under one of those paths
  (`main._BalanceAPI.__call__`, ahead of every middleware, so the body gate, the API-key scope and
  the metric label read the whole tree), before its OpenAPI document, and between answers after the
  start: `main._warm_route_names` builds the other routes first, then imports one waiting module per
  pause, includes them all at once and builds their routes. FastAPI's include caches the routes it
  built under a count that adds those of every router below it, so filling the placeholders made it
  build again all 219 routes the start had built (545 builds for 326 routes); a placeholder
  (`later_routers._Placeholder`) answers that count unchanged to the routers above it and changed
  to its own include, so each route is built once. The other caches that read the count from above
  never see the filling either: the OpenAPI document, which `_BalanceAPI.openapi` only makes after
  `include_the_rest()`, and the frontend routes, which no endpoint router declares.
  Measured on one box at load 8-11 on 16 cores: the warm's builds 545 to 326, the time in them 0.41
  to 0.24 s (medians of 7 alternated); under real uvicorn on the demo ledger, 10 starts each
  alternated per case, the sign-in, the first screen, a first read under a waiting router before
  it, and a first screen 1.5 s after the sign-in all within the noise (paired medians -76 to +28
  ms): the second build ran between answers, so it cost a start CPU rather than a wait.
  No route of a waiting router can match a path outside the one it
  waits under, so every other request answers as with every router there. `tests/test_later_routers.py`
  holds the routes (paths, order, names, ids, tags, models, the dependency tree with the session
  gate and the API token, the override provider, the metric label) and the OpenAPI document equal to
  those with every router included at once, the routes before to exactly the others, each waiting
  route under its path, the answers to the same requests equal, every first screen's reads routes
  that include nothing, the import free of the waiting modules, the warm's imports between
  answers and its build of each route once. A test that walks `app.routes` includes the rest first (`test_auth_coverage_walk.py`).
  Measured on one box at load 8.7-10.5 on 16 cores with the runtime dependencies alone: the import
  1.21 to 1.09 s (medians of 16 interleaved runs); under real uvicorn on the demo ledger, starts
  alternated, medians from spawn: the bundle's first screen answered straight after the sign-in 2.90
  to 2.81 s over 36 starts each (paired median 0.20 s sooner, one round of 12 of the three showed
  none), the mobile dashboard's 25 reads 3.52 to 3.29 s over 24 (paired 0.16 s), `/health` 1.54 to
  1.46 s, the sign-in itself 0.13 s before and after. The lifespan (0.2-0.3 s, the migration check
  and the month close) is unchanged.
- **The expand-only gate takes a marker only beside a floor, and reads what `upgrade()` runs**
  (#1933, before the contract step of #1852). `scripts/check_migration_expand_only.py` let a
  contraction through on its `# balance:allow-contract` marker alone, so a revision could drop a
  column with no floor at all. The marker now counts only in a revision that defines
  `upgrade_floor`, one of its own ancestors through `down_revision` (the gate walks the versions
  directory), and `upgrade_floor_refusal`; without them the line is reported with what to add.
  The gate also read `upgrade()`'s own body and SQL written straight into the call: it now reads
  every module-level function `upgrade()` names, called or passed on, however far down, as if it
  were the body, and follows the SQL handed to `execute`, `exec_driver_sql`, `text()` or `DDL()`,
  by position or by keyword, through a name assigned in the function or the module, an f-string,
  `%`, `.format` and `.replace` with their arguments, `+`/`+=`, `.join`, a loop over a literal or a
  named collection, a helper's parameter (the argument of every call to it) and a helper's return.
  In that SQL it reports `DROP COLUMN`/`TABLE`/`CONSTRAINT`/`VIEW`, `RENAME`,
  `CREATE UNIQUE INDEX`, a `CREATE TRIGGER` that `RAISE`s (it refuses the previous code's write),
  and an `ALTER TABLE … ADD` with `NOT NULL` and no `DEFAULT`; `NOT NULL` in a new table or in
  `IS NOT NULL` is no contraction. Since #1995 it also reports the same contractions through
  SQLAlchemy's own objects (`Table(…).drop(bind)`, `Index(…, unique=True).create(bind)`, a unique,
  check or foreign-key constraint in a batch recreate's `table_args`) and `alter_column` with
  `server_default=None`. A SQLAlchemy statement (a chain rooted in
  the sqlalchemy import, or in a name assigned from one) is no SQL text and passes. What it cannot
  follow to a string, an attribute, an imported name or a call from elsewhere, is refused unless
  marked, and the marker then needs the floor too, so write such SQL where a name or a helper
  leads to it. A part of an f-string, `.format` or `%` it cannot follow counts as a name or a
  value, and the SQL around it is still read, only where one stands: inside quotes, joined to a
  word, after an operator or a bracket, or after a keyword such as `FROM`, `SET` or `ON`. A
  statement made of such parts alone, or one standing where the verb or a clause goes (at the
  start, after a table's name, or ending an `ALTER TABLE` right after `TABLE` or `COLUMN`), is
  refused the same way. `waitlist_drop_user_agent` is grandfathered: marked, and
  released before a marker needed a floor. Measured on the main of 3 October 2026: every revision
  passes, the whole run takes 0.2 s.
- **The live service does not migrate from a development branch** (#1362, the owner's decision of
  24 September 2026). `balance.service` runs `scripts.init_db` on every start, from whatever the
  tree under it holds; a feature branch checked out there and a restart moved the live ledger to
  that branch's schema. `scripts.check_live_branch` runs first and refuses a named branch other
  than `main`, reading `.git/HEAD` itself; since the owner's decision of 27 September 2026 it
  also refuses a detached HEAD, a `main` whose index shows uncommitted changes, and a `main`
  holding a commit `origin/main` does not (a `main` merely behind it starts). No `.git`, or
  anything it cannot read, starts as before, and says on stderr which check it could not run, so
  the journal tells a start it did not judge from one it passed (#1984). The git its refusal names
  is `sudo setsid -w runuser -u balance -- git` on a tree the service user owns, as the installer's hints say:
  root's own git refuses that tree as of dubious ownership (#2238). CI's install test therefore installs on a clean
  `main` updated from a bare copy of the commit under test (`install-test.yml`). `init_db` itself
  is not braked, so a development clone migrates its own database on any branch — and development
  belongs in such a clone, not in the live tree. The two scripts that migrate the live tree
  themselves stop first on the same rule, before anything moves: `apply_update.sh` runs
  `check_live_branch` before its snapshot and its pull (a refusal writes the status file and
  exits, outside the rollback trap), and `install.sh` run from inside its own install stops at its
  start on a named branch other than `main`, a detached HEAD, or a `main` with changes to tracked
  files, instead of building and migrating what is there (ADR-0042). An untracked file on a path
  the update writes is still refused by name and built, since it does not brake the unit, but not
  where the service user exists: there the run stops too (#2190), since root would build code that
  user could change.

### Exact money: the minor-unit twins (`4f7a2c9e1b85`, #1847)

Step 3 of the exact-money plan (#1811), the expand half. Every one of the 29 money `Float` columns
has an `INTEGER` twin `<column>_minor`: the amount in whole minor units of its currency (ISO 4217
exponent: 2, or 0 for JPY/KRW/ISK/…, or 3 for KWD/BHD/…). The currency is the row's own, else its
owner's (account, asset, investment, the booking of a receipt), else the base currency, the new
`app_settings` row `BASE_CURRENCY` (EUR on every installation that existed). `savings_goal`,
`low_balance_threshold` and `expected_monthly_payout` take the base although their row has a
`currency`, because their readers compare them in euros. The money paths move to the twins module
by module (#1849, and #1852's readers), and the Floats go in the contract step (#1852).

- **The migration refuses before it changes anything** a value further than 1e-6 of a minor unit
  from a whole one, a non-finite value, one beyond what a double holds exactly, and an
  `exchange_rates`/`exchange_rate_history` rate whose ECB quote cannot be recovered, naming table,
  column and row count, never a value. `DERIVED_COLUMNS` in the migration lists the five columns
  the app computes (net-worth and balance snapshots, `crypto_wallets.balance_eur`,
  `investment_snapshots.value_eur`, a correction's `delta`); `ROUND_DERIVED_OFF_CENT` is the one line
  that rounds those instead of stopping, on since #1878 (the owner, 1 October 2026): each such value
  once, half away from zero, by the triggers' own SQL run in SQLite, so the fill, a later firing
  of a trigger and the verifier give a row one integer (`Decimal` alone makes 12.344999996 1234
  cents, the triggers' two steps 1235); the control table counts the rounded rows per column
  (phase `rounded`), its before side summing those columns row by row as the fill rounds them. A
  stated amount off a cent still stops the migration.
- **Its first write is a row, on purpose.** The driver opens a transaction only before its first
  INSERT/UPDATE/DELETE; an ALTER before it commits on its own, and a later failure left the column
  behind with `alembic_version` unmoved (measured). With the base-currency row first, a failure rolls
  the whole migration back and it can run again.
- **The dual write is SQLite triggers**, `money_minor_<table>_<column>_{ins,upd,ref}` plus
  `money_minor_base_{ins,upd}`, because a bulk `update()` and a raw `text()` UPDATE never reach an ORM
  event. The rule in SQL is `ROUND(ROUND(x * 10^e, 6))`, half away from zero: a plain
  `ROUND(x * 100)` gets 1,144 of 20,000 half-cent ties wrong (1.005 → 100), the two-step form none.
  `test_money_minor_triggers.py` names every trigger that is missing at head, so a later
  `batch_alter_table` that drops one goes red.
- **A `create_all` database gets the same triggers** (#1849): the suite's, the demo households',
  `scripts/seed_demo_db.py`'s and the measuring scripts'. `app/models/money_minor_triggers.py`
  holds a copy of the migration's trigger text (a migration imports no app code) and creates it
  from an `after_create` event on the metadata: each trigger that is not there yet and whose
  tables all are, since SQLite checks the tables in a trigger's body only when it fires. A money
  table brings the tables its twins' triggers read, `app_settings` and a twin's owner (accounts,
  assets, investments, the booking of a receipt), so a `create_all` of a few tables (the property
  walks' four, the demo checks' categories) gets its twins' triggers; the pair that rebases the
  base-currency twins names all eight base tables and exists only where they all do, so a partial
  database takes its base before its rows.
  `test_schema_matches_migrations.py` holds the two builds' trigger text equal, and
  `test_money_minor_triggers.py` runs every write test on both builds and checks every twin on
  both demo households. No `BASE_CURRENCY` row is written: an absent row is the euro, the
  migration's reading, and a row inserted later rebases the twins (`money_minor_base_ins`). The
  cost: a demo household seeds in about 3.1 s instead of 2.4 s; a raw bulk insert of 20,000
  bookings takes about 1.0 s instead of 0.5 s.
- **The ORM reads back what the triggers wrote** (#1849). A trigger runs after the ORM's INSERT or
  UPDATE, so the object that was written held None or its old twin while the row held the right
  one, and the app's sessions keep an object's values past the commit (`expire_on_commit=False`).
  Each twin is a `minor_twin()`: `server_default` and `server_onupdate` are `FetchedValue()`, no
  DDL, so SQLAlchemy leaves the twin out of an INSERT and unloads it wherever an UPDATE or an ORM
  `update()` reaches its row. An `after_flush` listener, `read_back_money_twins`, then puts the
  stored twins on every object the flush inserted or updated, and on the held objects whose twins a
  trigger rewrote from another row (an owner's new currency, a new base): one SELECT per table per
  500 rows. After an ORM `update()` (no flush) a held object's twin is unloaded, never old: an async
  session needs `await session.refresh(obj)` before reading it. Not `eager_defaults`, measured:
  SQLite's `RETURNING` gives a row as it was before its AFTER triggers ran (None after an insert,
  the old twin after an update), and without `RETURNING` it reads each row back with a SELECT of
  its own (20,000 rows: 20,000 SELECTs, 7.0 s against 0.6 s on a bare table). The cost measured
  (30 September 2026, a loaded box): 20,000 ORM bookings in one flush send 40 SELECTs more, 0.1 to
  0.3 s of a 1.7 to 3.3 s flush; a one-row flush sends one, about 0.5 to 0.9 ms;
  `test_budget_envelopes.py` sends 232 statements more (3,470 against 3,238).
  `test_money_minor_triggers.py` holds object and row equal after an insert and an update, flushed
  and committed, on both builds.
- **`quote`** beside both rate tables is the ECB's figure as published (units per euro) as exact
  text, recovered from the stored inverse as the shortest text that reads back to it; CoinGecko rows
  keep NULL (that source publishes the other way round). A `_quote_stale` trigger empties a quote
  whose rate moved without it, so a quote is exact or absent; a refresh writes both together
  since #1848 ("Exact rates and the conversion to the base").
- **The control table `money_migration_checks`** holds every figure twice, `before` from the Floats
  with float arithmetic and `after` from the twins with integer arithmetic: each money column per
  currency (count and sum), each account the totals count (its balance by `card_balance.is_unverified`'s
  rule), each account's bookings per currency, each envelope's closing identity, each month's last
  net-worth snapshot. One figure that differs fails the migration. The `before` figures are read
  inside the migration's write transaction, so no other writer lands between them and the fill; a
  computed column's figures come from the SQL that filled it, so each of its twins is also held to
  its Float in Python's Decimal, no further than one rounding takes it; and the run logs how many
  values of the computed columns it rounded, per column, or that it rounded nothing (#1997). It is
  migration bookkeeping, not a model (`test_schema_matches_migrations.py` ignores it as it ignores
  `alembic_version`).
  `scripts/verify_money_migration.py` re-reads it and re-derives every figure, read-only; a money
  table of the migration's list may be missing only when a later migration drops it
  (the script names it: `scenario_events`, `975cf049d1bf`), and any other missing one fails the run
  with its name and nothing else checked (#2221, item 3: it passed as "dropped");
  `scripts/rehearse_money_migration.py` runs the whole migration, the verifier and a
  downgrade/upgrade on a copy of a database and prints the verdict without data.
- **No snapshot, no migration:** `apply_update.sh` stops before the pull when its pre-update
  snapshot fails (it used to warn and go on), and when `DATABASE_URL` names no SQLite file it could
  copy; `install.sh` stops in its step 3 when its copy fails. The copy is of the database the app
  reads (`scripts/database_path.sh`, the installer's reading) and its name carries the revision;
  a failed update names the copy to restore, the one from before the first failure since the last
  success while the database still holds that failure's mark (the revision it left, and a revision
  or schema unlike the copy's), and pruning never takes that one (#1930). A restore, an installer's
  migration and an update that succeeds clear the record. A restored older `.bkp` goes through the same
  migration at the next start (`init_db`).

---
