# Known deferred decisions

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

## 13. Known deferred issues

- **Waitlist email encryption at rest — decided against (2026-07-17).** `waitlist_signups.email`
  is stored in plaintext. App-level column encryption (Fernet/AES-GCM) was considered and
  **declined at this scale**: the key would live on the same box, so it protects only the at-rest
  file (a stolen backup or disk snapshot) and does nothing against a compromised running process or
  root — and off-site backups are already encrypted at the backup layer, which was the only real
  threat that option addressed. The cost (breaking the `email` UNIQUE constraint + case-insensitive
  dedup, needing a keyed-HMAC lookup column) is not worth it for a pre-launch marketing list.
  **Revisit when Balance Cloud launches with real user data and the E2EE layer lands** — at which
  point the key belongs off-box (KMS/HSM), not next to the data. Read-back surfaces are already
  minimal by design: no list/export endpoint, a membership-blind signup response, email-redacted
  logs, and a tokenized self-service unsubscribe + operator delete (see `docs/rules/security.md`).
- **2.3** — `Float` → `Numeric/Decimal` migration: **decided against (2026-06-02)**.
  `Numeric` is physically stored as `REAL` on SQLite and `SUM()` stays float, so the
  migration solves nothing. 64-bit float is exact to the cent for amounts ≤ €1M; the money
  comparisons that used to rely on exact `==` (`transfer_matcher`) now go through the shared
  `MONEY_EPSILON` half-cent tolerance (see the M3 entry below). Integer cents would be the only real fix but is a
  large rewrite with no practical benefit. Do not reopen without amounts ≫ €1M or
  computed exact comparisons. **Re-affirmed (2026-07-13):** owner re-reviewed `Float` vs integer
  cents and decided to **keep `Float`**. Supporting evidence: reconciliation compares stored vs
  derived balance with the shared `MONEY_EPSILON` (0.005) tolerance (`accounts.py`), balances are
  rounded to 2dp on mutation, money aggregations sum per currency and convert to EUR
  (`services/money_agg.py`) rather than raw-mixing currencies, and the internal-transfer matcher
  pairs legs within that same `MONEY_EPSILON` band (`transfer_matcher`) — a near-miss (≥ 1 cent
  apart) simply fails to match, it never corrupts data. **Superseded (2026-09-30):** the owner
  decided exact amounts before the public launch, for the accounting links, with a base currency
  per installation (#1811): ADR-0045, integer minor units in the database and `Decimal` in Python,
  built module by module in #1845–#1852. Until the contract step (#1852) this entry still
  describes the code not yet converted, and ADR-0003 governs it.
- **Mixed-currency aggregation — RESOLVED (2026-07-13).** Money aggregations no longer
  raw-sum unlike currencies. `services/money_agg.py` sums per currency and converts each to EUR
  (`fx.to_eur`); the dashboard summary/cashflow/YoY, annual report, category breakdown and budget
  envelopes route through it, and the category/budget roll-ups are also **split-aware** (a split
  part is attributed to its own category, not double-counted onto the parent). No-op on all-EUR data.
  - **Report Builder datasources — RESOLVED (delta 2026-07-13).** The drag-drop report builder
    (`services/report_planner.py`) was the one surface the first pass missed: every transaction
    datasource (`top_merchants`, `cashflow_by_category`/`_by_account`, `top_categories_by_spend`,
    `income_vs_expense_trend`, `transaction_volume_trend`, `money_flow`, `profit_loss`,
    `cashflow_statement` via `_gross_by_category`/`_net_by_category`, and the `actual` of
    `budget_vs_actual_envelope`) now groups by currency and converts to EUR via a shared FX fold
    (`_grouped_transaction_dataset` / `_fold_records_in_base`, in whole minor units per currency
    and into the base since #1849), and the category-attribution
    datasources are **split-aware** (`_split_part_records`). Net-worth/investment/balance-statement
    datasources were already EUR. Regression-safe on all-EUR data (`tests/test_report_planner_fx.py`).
    **Its budget is the board's (#1335):** what a span was assigned (the months' assignments
    summed) plus what carried into its FIRST month, read as the opening the board derives — not
    the stored `opening_balance` column, and not a carry-in counted again in every month.
    **Since #1578 it is the board's envelope:** a booking on a subcategory of a budgeted category
    counts in that envelope (the board's fold, `report_planner.board_envelope_of`, which the
    drill-down under a row reads too), a split counts per part in the envelope of each part's
    category, a category excluded from totals is left out part by part
    (`report_scope.categories_per_part`), and a month without an envelope row takes the standing
    budget with the opening the walk carries into it (`budget_rollover.boards_with_standing_budgets`).
    `actual` still sums what went out, where the board's Spent is net of refunds (#1236), and
    `transaction_count` counts a payment once in every envelope a part of it reaches.
    **Since #1986 a row is also born from the board:** an envelope the board budgets above 0 in a
    month of the range (or whose budget there is withheld) has its row there at 0 spent and a count
    of 0, booked or not, unless the report filter leaves it out; a month the board budgets at 0
    makes no row of its own (`tests/test_report_planner.py`).
- **Recurring-expense FX** — `RecurringExpenseGroup` (`app/services/recurring_expenses.py`)
  has no currency field, so `monthly_equivalent`/`average_amount` are reported in the group's
  native currency labelled EUR (assistant `subscriptions_total`/`recurring`/`explain`, the
  dashboard recurring list, alerts, digest). **Still a known limitation:** distinct from the
  aggregation FX above (this is a missing field on the recurring-group model, not a raw SUM); a
  no-op for single-currency (EUR) installs. Reopen if a multi-currency user reports wrong recurring totals.
  Since #1849 every row is taken into the installation's base before any figure is made, and
  `figures` carries each one as `Money` with its currency; the float fields are gone, so the group's
  money is that alone.
- **Transfer-matcher pairing tolerance — RESOLVED (2026-07-13).** The internal-transfer
  matcher paired legs on exact float `==`; it now pairs within the shared `MONEY_EPSILON` (0.005) band
  (`core/constants.py`), the single source also used by balance and split reconciliation, so a pair
  whose legs drift by sub-cent FX/fee rounding still links while amounts ≥ 1 cent apart never do
  (`tests/test_transfer_matcher_tolerance.py`). A read-only scan of scratch copies of real databases
  (`scripts/scan_transfer_tolerance_impact.py`) confirmed the change alters **no** existing pairing:
  every current pair has exactly-equal legs and zero unmatched legs fall in the new (0, ε) band.

### Approved deferrals — audit 2026-07-13 (owner-signed, all Low)

- **P5 — OFFSET pagination.** `.offset((page-1)*size).limit(...)` scans+discards on SQLite, so deep
  pages slow. Leave as-is; switch to keyset pagination on `(booking_date, id)` only if deep-page
  latency is actually observed.
- **T5 — LLM-engine contract test.** No mocked-provider contract test asserts the copilot tool-call
  shape. Deferred; add a small mocked-provider test if the LLM engines regress or the contract changes.
- **C5 — mypy non-strict.** `tool.mypy` runs with three error codes globally disabled. Deferred;
  re-enable incrementally (start with `arg-type`) rather than flipping full strict in one step.
- **C6 — very large source files.** `report_planner.py` (~2330 LOC), `transactions.py`, `dashboard.py`,
  `types.ts`, `transaction-table.tsx` concentrate complexity on money paths. Deferred; refactor
  opportunistically when touching these files, not as a standalone churn commit.
- **F2 — report-planner dead defensive branch.** `build_dataset` raises "not implemented yet" for
  datasource keys with no dispatch branch; all 15 allowlisted datasources have branches, so it is
  unreachable and degrades gracefully if reached. Deferred; optionally assert `allowlist ==
  implemented-set` in a test.

### Delta remediation — 2026-07-13 (owner-directed decisions on the remaining Lows)

The delta re-audit's two Mediums (report-builder FX + splits, splits UI) and the trivial security/
money/hygiene Lows were fixed on `fix/delta-2026-07`. The remaining Lows are dispositioned here:

- **CSP `script-src 'unsafe-inline'` — RESOLVED (2026-07-15; originally accepted as a
  single-user tradeoff).** The app-document CSP is now nonce-based and built per-request in
  `frontend/src/proxy.ts` (`src/lib/csp.ts`): `script-src 'self' 'nonce-…' 'strict-dynamic'`
  plus `connect-src 'self'` — no `'unsafe-inline'`. Sole carve-out: the static `/connected`
  OAuth-callback page keeps `'unsafe-inline'` via `next.config.js` (its pre-paint inline scripts
  cannot take a nonce; the page makes no network calls). `default-src`/`style-src` remain unset by
  design (inline `style={{…}}` is pervasive).
- **ESLint flat-config — DONE (2026-07-15), decoupled from the Next 16 bump.** Linting migrated off
  the deprecated `next lint` to `eslint src` on a flat config (`eslint.config.mjs`, bridging
  `next/core-web-vitals`+`next/typescript` via FlatCompat); `.eslintrc.json` removed and
  `eslint.ignoreDuringBuilds` set so the build no longer runs its own pass. Next 16 landed in #870.
  eslint 10 followed on 28 December 2026. `eslint-plugin-react`, `eslint-plugin-jsx-a11y` and
  `eslint-plugin-import` still name eslint 9 as their highest version, so `npm ci` warns about the
  three and installs without a flag. Measured before taking it: a file with nineteen seeded mistakes
  gives the same nineteen findings under 9.39.5 and 10.17.0, and the parked list fires unchanged.
- **mypy posture — UNCHANGED this pass.** See C5 above.
- **Login challenge/rate-limit in-memory state — no action.** `auth.py` prunes the spent-challenge /
  fail-count maps lazily on the next request; minting a challenge needs a valid password and
  `/login/totp` is rate-limited, so growth is small, self-limiting and cleared on restart.
- **Shared client-IP helper — done (#1379).** `core/client_ip.resolve_client_ip` is the one
  trusted-proxy resolver. `auth._client_ip` kept a local copy until #1379, and the copy had
  drifted: it did not skip a range of every address (#1383), so the login brake could be spread
  over any number of buckets. It now returns the shared helper's answer; the name stays for its
  call sites.
- **Test-coverage gaps — mostly closed.** (a) **Done** — the import corpus now covers the
  duplicate-re-import balance invariant, a currency-mismatch-vs-account row and the oversized-file
  (413) guard (`test_transactions_import.py`). (b) **Done** — a software ES256 authenticator drives a
  real `py_webauthn` assertion roundtrip (sign-count advance + tamper / wrong-challenge / replayed
  sign-count rejection, with a spy holding that the verifier is handed the stored count)
  through the **unmocked** verifier (`test_webauthn_real_verifier.py`), alongside the existing
  mocked-boundary lifecycle tests. (c) **Open** — no browser e2e for the import→commit flow (login+TOTP,
  Enable-Banking consent and export e2e already run in CI). Add when the import UI is next touched.
- **Performance tradeoffs — accepted at single-user scale.** The transfer matcher preloads its
  candidate pools into memory (~360 MB at ~60k txns); merchant-alias lookup is one SELECT per distinct
  counterparty (per-batch cache); the split-aware `dashboard_trends` category-trend now issues 12×2
  index-assisted SELECTs (~24 ms) instead of one. All negligible at realistic scale; revisit only if
  profiled hot.

*(Prometheus `/metrics` — formerly item 8.3 — is implemented: token-protected endpoint
via `prometheus-fastapi-instrumentator`, see `tests/test_metrics_endpoint.py`.)*

### Final audit closeout — 2026-07-13 (i18n translation quality)

- **Non-EN/NL locales are machine-translated, pending native review.** `en` is the source and
  `nl` is hand-written native Dutch; the other 20 locales in `frontend/src/lib/i18n/messages/`
  are machine-translated. Word-form/idiom quality in those 20 is not natively verified — treat
  wording there as best-effort until a native speaker reviews it. A CI charset guard now blocks the
  concrete failure mode (foreign-script glyphs / homoglyph mojibake spliced into a word). The final
  audit found and fixed 8 charset issues across de/bg/cs/el×3/sl×2 — Georgian letters in a German
  word, CJK in Bulgarian, Cyrillic homoglyphs in cs/el/sl, an Arabic letter in Greek, and one
  polytonic-Greek diacritic — plus 4 word-form typos in the new split keys (bg/da/hu). `i18n:check`
  now runs a mixed-script scan over every value (`foreignScriptChars`), so charset *corruption* can't
  regress; residual *phrasing* nuance in the 20 non-EN/NL locales is the deferred part.

### SECRET_KEY_PREVIOUS multi-key fallback — deferred (owner-approved 2026-07-17)

- **`SECRET_KEY_PREVIOUS` multi-key fallback.** The rotation CLI (`scripts/rotate_secret.py`,
  `app/core/key_rotation.py`) re-encrypts both `SECRET_KEY`-derived DB columns in place from the old
  key to the new one, so a persistent list of previous keys (e.g. `cryptography.fernet.MultiFernet`,
  trying each key in order on decrypt) is not needed for the DB — it's already handled. The one
  casualty is exported `.bkp` backups, which live off-box and can't be re-encrypted by the rotation;
  after a rotation they no longer restore under the new key. **Deferred, not added,** because: (1)
  for the placeholder-heal case that motivated rotation, the old `.bkp` files were encrypted under a
  placeholder key that came from the shipped examples/installer rather than a per-install random
  secret, so there is no real confidentiality to preserve by adding fallback decryption; (2) a persistent previous-key list changes the crash-safety story for the
  worse — right now a DB-commit/`.env`-write half-state has exactly one safe recovery per crash
  window (documented in `docs/self-hosting/backup-and-recovery.md`) and rotation is otherwise fully re-runnable;
  with a previous-key list, any half-state becomes *decryptable under either key*, which is more
  forgiving but also a materially different (larger) design to get right. **Revisit if** a genuine,
  non-placeholder key ever needs rotating and keeping old `.bkp` archives restorable matters enough
  to accept that added complexity.

### CI-health false-positive: `skipped` on conditional-actor workflows — IMPLEMENTED 2026-07-19

- **`skip_ok` policy flag in `scripts/check_ci_health.py`.** `dependabot-automerge.yml` is
  `on: pull_request` but its job is gated by `if: github.actor == 'dependabot[bot]'`, so on every
  *human* PR the job (correctly) concludes `skipped`. The CI-health check flags any latest run whose
  conclusion isn't `success` (`{wf}: conclusion=skipped (not success) — investigate`), so it WARNs on
  every human PR even though `skipped` is the intended no-op — not a real failure. **Fix (deferred):**
  add a per-workflow `skip_ok: True` policy option (alongside `no_branch`/`ancestor_warn`) that treats
  a `skipped` latest run as acceptable for conditional-actor workflows, so the warning fires only on a
  genuinely broken automerge. **Why it matters:** a gate that cries wolf on every human PR trains the
  operator to ignore it — the opposite of what the CI-health check exists to do. Owner-directed
  2026-07-17; report-only, no tracking issue.
- **Shipped 2026-07-19.** Implemented as `expected_skipped: "<reason>"` rather than the proposed
  `skip_ok: True` — it parallels the existing `expected_red` shape and carries the justification
  inline, so the exemption prints as a visible note (`skipped as expected (…)`) instead of vanishing
  silently. Scope is deliberately narrow and pinned by `backend/tests/test_ci_health_policy.py`:
  only `skipped`, only on workflows that declare the key. `neutral`/`action_required`/`stale`/`None`
  still WARN on the same workflow, and `skipped` still WARNs on every other workflow.
  Note for anyone re-reading the analysis above: a Dependabot **major** does *not* produce `skipped`
  — the job runs (the actor matches) and only the auto-merge *step* is gated off, so it concludes
  `success`. `skipped` comes exclusively from the job-level actor gate on human PRs.

### Preflight guard: warn when a merged PR stranded later commits — IMPLEMENTED 2026-07-17

- **Merge-strand detection shipped** as `_check_merged_pr_tips()` in `scripts/check_ci_health.py`
  (runs in `release_preflight.sh` → pre-push). The motivating incident: on 2026-07-17 PR #39 was
  merged at click time while two more commits (`60171dc0` the install.sh SECRET_KEY heal, `0d9ac22c`
  the disaster-recovery runbook) were still landing on `fix/secret-key-rotate-heal`; GitHub merges the
  branch head *as it was then*, so those stranded off `main` and needed a rescue PR. The guard lists
  recently-merged PRs, and for each whose branch **still exists** and whose live tip **differs** from
  the merged head, uses GitHub's **compare status** (`main...<tip>` = `ahead`/`diverged` ⇒ carries
  commits not on main) to WARN — sidestepping the squash-merge `^2` caveat entirely (no local copy of
  the tip needed). Skips deleted branches (the healthy default), branches that still head an **open**
  PR (legit ongoing work / reuse), and fork PRs. Read-only; degrades to a WARN when `gh` is
  unavailable. On its first run it correctly flagged the very `fix/secret-key-rotate-heal` strand
  above (delete that obsolete branch to clear it).

---

### Terugkerend: the year-ago amount per recurring item — deferred 2026-08-04, BUILT 2026-08-10

Her `terugkerend uitgewerkt` puts a second figure beside each recurring item: what the same item
cost twelve months ago, so a reader sees the creep rather than just the current amount.

**What stands today.** `recurring_expenses.py` computes `monthly_equivalent_year_ago` per item
(#332, six days after the deferral below): the median of the last three payments booked at least a
year before today, in the item's OWN group — so the match rule the deferral feared was never
needed, because the detector's grouping already carries the identity across the year. An item
younger than two payments before the cut gets `None` and is left out of BOTH sides of the
comparison. The card prints the comparison as one sentence for the whole set
(`subscriptions-card.tsx`), not as a second figure per row — that per-row column is the part of
her drawing that is still not built. The paragraphs below are kept as the record of the reasoning
at the time.

**Why it was not built then.** The estimate is half a day rather than the hour it looks like, and none of
that time is in the SQL. Finding "the same recurring item a year ago" needs a match rule, and that
is the problem `services/recurring_expenses.py` already works hardest at **within** a single year:
the counterparty renames itself, the amount moves, the mandate lands on a different account. The
detector's own grouping (`_MIN_OCCURRENCES`, the amount clustering, the SEPA-recurring hint) is
tuned for a window of months. Stretching the same identity across a year boundary means a new rule
with its own false-positive behaviour — pairing two unrelated items would print a creep figure that
is simply wrong, on a card whose whole point is that the figure is trustworthy.

**What would have to happen first.** A decision about how much wrongness a comparison may carry
(and whether "no match" is shown as an em-dash or the row simply stays single-figure), then the
match rule and its tests, then the endpoint. The owner weighed one line of copy against that and
chose to leave it.

**Where it came from.** Measured in the expand pass (`frontend/harness/design/laden.mjs`) against
her drawing; reported 2026-08-03, deferred 2026-08-04.

---

### mypy `arg-type` on the two assistant modules — DEFERRED as its own round (owner decision, 2026-08-17)

`app.services.assistant` and `app.services.assistant_agent` disable `arg-type` (plus `assignment`)
in `backend/pyproject.toml`. The overrides are narrow and ratcheted by
`scripts/check_mypy_overrides.py`, so the arrangement is sound in principle — but `arg-type` is
precisely the code that hides *a `None` reached something that needs a number*, which is the whole
class the withholding work exists to close.

**Measured, by switching it off once (2026-08-17):** 25 errors, of which **three were live
crashes** — `round(None, 2)` on the agent's net worth, and `float(None)` on a recurring group's
monthly equivalent in both modules. All three were figures this round had just made nullable, and
each would have 500'd the copilot on the one surface where the reader is explicitly asking. They
are fixed; the override is unchanged.

**Why the rest is not an appendix.** Underneath sit roughly ten more `float(None)` sites on SQL
aggregates, each needing a judgement about whether the `None` can actually occur (a `COALESCE` in
the query, a `NOT NULL` column, or a genuine gap). Thirteen individual decisions is a round, not a
cleanup, and getting one wrong either adds a dead branch or leaves a crash in place.

**What would have to happen.** Take the two modules one at a time; for each `arg-type` site decide
whether the `None` is reachable, fix or narrow accordingly, then drop `arg-type` from that module
in `pyproject.toml` — the override list is a one-way ratchet, so it may only shrink. Keep
`assignment`: that one is genuine SQLAlchemy `Row`/`Select` noise and reviewing it buys nothing.

---

### The other three hooks, against the same question — NOT SCHEDULED (owner decision, 2026-08-17)

The Bash STOP-guard turned out to be a stateless check in front of a stateful system: it reset its
working directory to the repo root on every invocation while the shell it guards keeps that
directory between them (see "Measurement discipline" in `design-system.md`, the seventh case). The
shape is not specific to that hook.

**The question, one per hook, a few minutes each:** *what does the thing I am protecting remember
that I do not?*

- `fast_test_gate.py` — stands in front of pytest and vitest, both of which keep caches and, for
  vitest, a coverage state between runs.
- `lint_touched.py` — stands in front of ruff and eslint, both cache-backed
  (`node_modules/.cache/eslint`), so "this file is clean" can be an answer about an earlier run.
- `ask_before_push.py` — stands in front of a git remote whose state changes between invocations,
  and decides on the command text alone.

**Nothing is claimed about any of them here.** They have not been looked at, and the point of
writing this down is that the question is cheap and the answer is unknown, not that something is
wrong. Not worth a round on its own — do it when someone is in these files anyway.

---

### The Zen return path — DEFERRED behind an instrument (owner decision, 2026-08-17)

`CardDetail` now leaves the flow at the end of a collapse, which removed 27-54px of dead space on
seven cards (measured, both themes, `harness/design/vorm-lijn.mjs`). **The return out of Zen was
not solved with it**, and the owner took the trade deliberately: dead space stands still on screen
every time somebody looks at Zen, while the return is a 30-43px step inside a 560ms transition.
Eleven cards stepping against eight is noise on the same axis, not a regression of an order.

**Three attempts, and what each cost** — all measured with `harness/design/zen-schakelaar.mjs`,
whose metric requires still neighbours so a steep ease-out is not mistaken for a jump:

| attempt | what it did | out of Zen |
|---|---|---|
| B, the gap correction | cancelled one gap's worth on the block, interpolated with the collapse | worse: 34→113 on Terugkerend. It computed from `--cg` (17px) while eleven of fifteen cards set their own 8-16px gap with a utility class. Sound idea, constant describing something the cards do not use; `--cg` has since been retired |
| the axis fix | collapsed the matching axis so a row neighbour grows over `--t-vorm` | fixed the card it was written for, paid on others |
| `display` + two `requestAnimationFrame`s | out of flow at the end of the collapse, back in one frame before the track opens | removed the dead space; introduced two shape jumps of **118px** and **107px** at the same frame |
| `display` + a forced reflow (shipped) | same, but `offsetHeight` computes the 0fr box instead of waiting for a frame | both 100px+ shape jumps gone; eleven cards step 24-54px where HEAD had eight at 12-54 |

**The entry condition, and it is not "tune it".** The mechanism behind those numbers is still
unverified. A property-level frame probe was written to find it, produced a clean answer ("the
track never interpolates"), and was then shown by its own control to be incapable of displaying a
working transition at all — it reported one step on BOTH variants, including on `HEAD`. It was
deleted rather than left lying about.

So the first piece of work here is an instrument: **a probe that can demonstrably show a working
transition, proven with a planted fault**, exactly as `test_guard_protected_paths_bash.py` proves
the STOP-guard. Until that exists every measurement on this axis is unfalsifiable, and two of the
three attempts above were tuned against readings nobody could check. Do not adjust the flags first.

**The premise moved on 13 September 2026, the deferral did not.** Zen became the board's default,
and `RestModeProvider` now starts at rest and corrects after mount. The trade above counted the
return as the rare direction; for the reader who chose "Everything" it now runs on every load
(the pre-paint stamp in `app/layout.tsx` gives the CSS geometry the right first frame, but
`CardDetail` still seeds its collapse state from the provider's initial value and unfolds on the
mount effect). The Zen reader — the default population now, and the owner — gets the first frame
right instead of the collapse they used to watch. Same instrument condition as before; the
population that pays is what changed.

---

### The API-key touch keeps its write-on-GET stall — ACCEPTED DEVIATION (owner decision, 2026-08-21)

Three of the four write-on-GET paths found in #421 are repaired. The fourth is the API-key
last-used stamp, which commits inside a GET and can therefore wait on the SQLite writer lock for the
full `busy_timeout` before the request fails with a raw 500.

**Deferred, not fixed.** Repairing it means writing `backend/app/services/api_key_service.py` and
`backend/app/api/deps.py` — both guarded by `.claude/hooks/guard_protected_paths.py` — and the
one-line fix used on the other three (capture the ORM values before the touch) does not transfer,
because the stamp is the only write on that path rather than a side effect of one. Against that:
the backend is loopback-only and single-user, and the API-key surface is the least-travelled route
in the app, so the stall needs a writer to hold the lock at the exact moment an API-key request
arrives. Accepted as a deviation; #421 is closed rather than kept open.

Revisit if the API-key path ever becomes a hot route, or if the backend stops being single-user.

---

### Money as `Float`: what stopping would cost — MEASURED, NOT PROPOSED (2026-09-03, filed from #785)

The tolerance band that decides whether two rows are the same movement is `abs(a − b) <= 0.02` on a
`Float` column, and **at its own boundary the answer depends on the values rather than on the
difference** — measured in SQLite: `abs(-18.40 − -18.42)` is `0.020000000000003126` (outside),
`abs(-12.50 − -12.52)` is `0.019999999999999574` (inside). Both are two cents. Not a defect in
the band and not a repair on a money path (ADR-0003, the 2.3 entry above); a symptom of the
representation. The question underneath was measured once so it does not have to be measured
again.

**What is there:** 36 `Float` columns in the models, 31 carrying money over 18 tables; 319
Python sites reading `.amount` across 37 files; 85 SQL aggregations, 40 of which sum an amount;
267 `float` schema fields; 386 `number` fields in the frontend types; on the maintainer's ledger
12,828 transactions, 1,670 balance snapshots, 96 net-worth snapshots to migrate.

**Where it breaks, and it is not where a reader would expect.** SQLite has no decimal type.
`NUMERIC` stores a float and coerces a string to one on the way in (`select 0.1 + 0.2` →
`0.30000000000000004`), so `Float → Numeric` in the model is **not a migration**: SQLAlchemy
would hand out `Decimal` objects over a binary float underneath and the band would still decide
on the values. Two real shapes remain, both large. **Integer cents** — the only representation
SQLite stores exactly; `SUM()` keeps working; every one of the 319 read sites, 267 schema fields
and 386 frontend fields becomes a conversion boundary, and one wrong side is a figure off by a
factor of a hundred, loud on a dashboard and silent in a total. **Text parsed to `Decimal`** —
exact, and it breaks all 40 SQL aggregations outright: `SUM()` over TEXT returns `0.0` rather than
an error, a total that is wrong and confident; every aggregation moves into Python.

**What it would buy:** almost nothing that is broken today. A double carries a personal ledger's
amounts exactly at this scale, and 45 places already compare with `MONEY_EPSILON` rather than
`==`. The one measured symptom bites only a comparison that sits exactly ON its tolerance, which
is why the test that found it uses a cent inside the band and says why.

**Disposition:** post-launch and not small. If it is ever done it needs an ADR that supersedes
ADR-0003, a migration per table (SQLite rebuilds a table to change a column), and a way to prove
the totals before and after are one figure. The cheap thing available today is not this entry:
where a comparison sits on a tolerance boundary, say so at the comparison. **Decided otherwise
on 2026-09-30:** it is done before the launch, as integer minor units (the first shape above), by
ADR-0045 and #1811's plan: new columns beside the old ones rather than a rebuilt table, and a
check to the cent before and after.

---

### The STOP-guard's maintenance shadow — MEASURED, GUARD UNCHANGED (2026-08-21, filed from #508)

An observation about the price of the guard, not a proposal to change it. Unlinking **one
account** got a confirmation dialog in round B2; unlinking the **whole consent** — every account
under it loses access — never did (#474, since closed). The difference was not how dangerous
each is; it was which file each lives in: `account-card.tsx` is editable, `accounts-panel.tsx`
is on the frontend money list for its currency sum. The safe half was cheap to repair, the
destructive half expensive — the reverse of what anyone wants.

**Measured against the hook itself** (`guard_protected_paths._RULES`, 56 open issues, 21 August
2026): the STOP list is 149 of 1,287 files, 11.6 % of the tree. Of the issues **older than seven
days**, 8 of 16 (50 %) touch a STOP path; of the issues seven days or younger, 14 of 39 (36 %).
Mean age 10.8 days in the STOP group against 8.1 in the rest. **11.6 % of the files carries
50 % of the backlog that has outlived a week.** STOP issues are not filed more often; they are
closed less often. The issue→file link is a heuristic (paths in the text plus bare file names
resolved against `git ls-files`), so the ratio is robust and the exact percentage is not.

**Why it is recorded and not acted on.** The guard does what it is for — it stopped two writes
in the session that measured this — and the effect above is its price, not a fault in it. Two
things that would sharpen the figure if it is ever revisited: the guard does not distinguish
*computing* with money from *standing next to it* (`accounts-panel.tsx` is listed for its sum
while #474 was a dialog), and there is no route cheaper than a patch even for a change that
touches no number. The apply-script convention the maintainer runs by hand (dry run by default,
one hunk per issue) is the route that exists.

### The demo subprocess reads the operator's `.env` — deferred 2026-09-20, BUILT 2026-09-26 (#1636)

**What stands today.** Built on the owner's decision of 26 September 2026 (#1636, ADR-0040). The
measurement below looked for a certificate; the audit that reopened it found three paths that need
none. A notification channel or `/assistant/models` sent the box's requests wherever a visitor
named, push went out under the operator's VAPID key, and a login challenge signed in the demo
verified on the real instance, since both held one `SECRET_KEY`. The subprocess now starts from an
environment of its own (an empty env file through `BALANCE_ENV_FILE`, its own data directory and
keys), and every route and job that reaches outside is closed there; `docs/rules/security.md` holds
the boundary. The paragraph below is the record of the deferral.

Parts 1 and 3 of #1117 shipped in #1165: the two bank jobs are not registered in the demo
subprocess and the sync router answers 404 there. Part 2 — a `.env` of its own for the subprocess
via `BALANCE_ENV_FILE`, with its own `SECRET_KEY` and no app-id, so a sandbox process does not read
the same file as the operator — stays unbuilt, by the owner's decision of 20 September 2026, on
this measurement (demo host, 19 September 2026, `ffcf562a`): the process on :8100 carries only
`BALANCE_DEMO_SUBPROCESS` and `DATABASE_URL` in its environment, `backend/data/certs/` does not
exist there, and no `enable_banking_sessions` row has ever been seeded. What the subprocess shares
is the *file* `backend/.env` (`env_file_path()`, `config.py`), and without a certificate on the host
the app-id in it is worth nothing. Defence in depth without a measured gap; one line here rather
than a half-open issue. If a certificate ever lands on a demo host, this is the first thing to build.

### A rate per day instead of one rate per currency — NOT BUILT (owner decision, 2026-09-20, filed from #1047)

`exchange_rates` keeps one row per currency (`currency` is the key), `refresh_rates` overwrites it in
place (`fx.py`), and every `to_eur(` call values a past month at today's rate. That drift is already
documented where it matters (`main.py`, `dashboard-and-features.md`, `history_health.py`) and the
disclosure path — NaN for a missing rate, the stale marker — is intact. The proposal (a dated
table beside it, EUR as the pivot, no cross rates, `rate` a Float per
ADR-0003, NaN for a day without a rate, fed from the ECB history file, with `to_eur` and
`money_agg` made date-aware) is a large change on three STOP paths plus a migration and an ADR, and
it buys stability rather than fixing a fault. The owner's decision of 20 September 2026 was no-go:
one rate of today per currency stays. Two design questions the proposal left open are recorded here
so they are not rediscovered: CoinGecko fills the same table (`crypto_service.py`), and
`load_rates` holds a process cache with no key. Since then the dated table exists after all, for
three readers: a hand-kept pot's moves (#1642), net worth on a past day (#1688) and the investment
value history in `report_planner` (#1979). A past month's pool to assign read it too (#1743) until
APP-16 (#2826): its envelopes are valued at the board's one conversion, so its accounts are as well.
`to_eur` and `money_agg` stay on today's rate, as decided.

### A backup with its own password — NOT BUILT (owner decision, 2026-09-20, filed from #1083)

The backup is already encrypted: Fernet under `SECRET_KEY`, so a copied backup file reads as noise
without the `.env` that holds the key. A second, password-protected zip was proposed as a way to
hand a backup to someone or somewhere without that file. It would need either a new dependency
(`pyzipper`, for AES zip) or a key that only Balance knows, which is the arrangement that exists
today. The owner's decision of 20 September 2026 was not to build it. The consequence to keep in
view is the one `docs/help` already states: the `.env` and the backup belong in the same place,
because a backup restored without its key leaves the encrypted values unreadable.

### wcmatch waits for Semgrep — HELD (2026-12-28)

`.github/requirements/semgrep.txt` pins wcmatch 8.5.2, which two advisories cover
(GHSA-53pm-wgxf-c6qf, fixed in 11.2, and GHSA-5fhc-4v76-7q52, fixed in 13.0.0): matching a long,
hostile path against a pattern with several wildcards can keep a processor busy. Every Semgrep
release up to 1.190.0 requires `wcmatch~=8.3`, so no resolved set holds the fix
(semgrep/semgrep#12098, open). What it can reach here is one CI job with a ten-minute limit: Semgrep
is not part of the app, and the path patterns in `.semgrep/balance.yml` hold one `**` each. This
entry goes when a Semgrep release accepts wcmatch 13 and the file is resolved again; a rule whose
path pattern needs a second wildcard reads this first.

### TypeScript majors wait for typescript-eslint — HELD (2026-09-25, filed from #1308)

`.github/dependabot.yml` ignores TypeScript majors in the frontend, with the reason beside the rule.
Measured on `main` on 25 September 2026: `tsc --noEmit` under TypeScript 7.0.2 gives one error, and
typescript-eslint 8.70.1 requires a TypeScript below 6.1, so a TypeScript 7 bump would run the lint
gate on a compiler its parser does not support. Patches and minors of 5.x keep arriving. #1308
closed with the hold in place, so this entry is where it is tracked: the ignore goes when
typescript-eslint supports TypeScript 7, and this entry goes with it.
