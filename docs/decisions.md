# Architecture Decisions

A lightweight, **append-only** log of notable decisions — the *why* behind the settled choices, so
supersession and history are traceable without ADR ceremony. Fuller context lives in
[ARCHITECTURE.md](ARCHITECTURE.md) and [rules/deferred-issues.md](rules/deferred-issues.md).

**How to use:** add a new entry at the bottom with the next number. Never rewrite a past entry —
if a decision changes, add a new entry that says it *supersedes* the old one, and set the old
one's status to `Superseded by ADR-NNNN`. Dates are absolute (YYYY-MM-DD).

---

## ADR-0001 — Single-user, self-hosted, AIS-only

- **Date:** 2026-07-13 · **Status:** Accepted
- **Context:** Balance is one person's finances on their own box, not a SaaS. PSD2 payment
  initiation (PISP) requires a licence and adds a write-surface we don't want.
- **Decision:** No multi-tenant code paths; read-only bank access (AIS) only, via Enable Banking.
- **Consequences:** No account-scoping/tenant isolation to maintain; household/multi-user is
  deferred. No PISP licence obligations.
- **Amended 2026-10-04 by ADR-0046 — the bank link follows the country.** Read-only access goes
  through Enable Banking in the EEA and the UK and through SimpleFIN Bridge in the United States and
  Canada; everywhere else Balance imports statements. AIS-only holds on both routes.

## ADR-0002 — SQLite (WAL), one file, Alembic-migrated

- **Date:** 2026-07-13 · **Status:** Accepted
- **Context:** A single-user host doesn't justify a separate database server.
- **Decision:** One SQLite file in WAL mode via `aiosqlite`, schema managed by Alembic; tests run
  against the same real async engine.
- **Consequences:** Trivial backup/restore (file copy + tested restore drill); no DB ops surface.
  Postgres/PITR is explicitly out of scope at this scale.

## ADR-0003 — Money stored as `Float`

- **Date:** 2026-07-13 (re-affirmed) · **Status:** Superseded by ADR-0045 (it still governs
  the code not yet converted, until #1852)
- **Context:** Cent-accurate money usually argues for integers/Decimal; this app's scale is small.
- **Decision:** Store amounts as `Float`. Safe here: exact to the cent ≤ €1M, reconciliation
  compared within a €0.005 tolerance (exactly, to the smallest unit of the currency, since #1849
  under ADR-0045), balances round to 2dp, and the only exact `==` on money are
  fail-safe SQL matches on same-origin values. Rationale in `rules/deferred-issues.md`.
- **Consequences:** No new numeric type/rounding on money paths without approval; property + FX
  tests guard the invariants. Revisit if multi-currency precision or scale grows materially.

## ADR-0004 — Dual AI copilot with a local-compute privacy invariant

- **Date:** 2026-07-13 · **Status:** Accepted
- **Context:** An LLM copilot must not invent figures or leak data by default.
- **Decision:** A deterministic local engine plus an agentic cloud engine; **all figures are
  computed locally and only narrated by the LLM.** Transaction rows leave the box only when the
  user explicitly enables it.
- **Consequences:** Amounts can't be hallucinated; the privacy default holds even with a cloud
  provider configured.

## ADR-0005 — Loopback-only backend, frontend proxies `/api`

- **Date:** 2026-07-14 · **Status:** Accepted
- **Context:** Shipping a separate reverse proxy adds ops surface for a single-user host.
- **Decision:** The backend binds `127.0.0.1:8000`; the frontend serves the LAN and proxies
  `/api/*` to it. No standalone reverse proxy in the shipped setup.
- **Consequences:** The API is not directly reachable from the LAN; the frontend is the only
  network entry point.

## ADR-0006 — Non-root, sandboxed systemd services

- **Date:** 2026-07-14 · **Status:** Accepted
- **Context:** Running as root on a host holding decrypted bank data makes any RCE catastrophic.
- **Decision:** Both units run as a dedicated non-root `balance` user with systemd sandboxing
  (`NoNewPrivileges`, `ProtectSystem=strict`, `PrivateTmp`, `ReadWritePaths=<data>`, …); a
  preflight check keeps them hardened.
- **Consequences:** Blast radius of a compromise is bounded to the `balance` user and its data
  paths. Requires the non-root file-ownership migration on upgrade.
- **Amended 2026-09-26 by ADR-0043 — what the services write is theirs alone.** Both units carry
  `UMask=0077`, and the hardening step closes what they wrote before under `backend/data`.
- **Amended 2026-09-28 (#1765) — the frontend is a user of its own.** `balance-frontend.service`
  runs as `balance-frontend`, which cannot open `backend/.env` (0600) or `backend/data` (0700) and
  does not see them (`InaccessiblePaths`). Its environment is a recorded allowlist: the unit loads
  `backend/.env.frontend`, the lines of `.env` it reads, which the backend writes; the hardening
  gate refuses any other name.

## ADR-0007 — Secrets: Fernet+HKDF for a few fields; the database is not encrypted at rest

- **Date:** 2026-07-14 · **Status:** Accepted
- **Context:** Some secrets (TOTP seeds, notification webhook URLs) and the manual encrypted-backup
  download warrant reversible encryption; full at-rest DB encryption is a larger change with
  key-management trade-offs.
- **Decision:** Encrypt only those with Fernet, using per-purpose keys derived from `SECRET_KEY`
  via HKDF-SHA256 (`totp-secret-v1`, `notification-channel-v1`, `backup-v1`). Passwords/sessions/
  API-keys are **hashed** (Argon2id / SHA-256). The SQLite database (bank data, EB session state),
  the EB private key, and the automated/plain backups are **not encrypted at rest** — they rely on
  filesystem permissions, the non-root sandbox, and the loopback backend.
- **Consequences:** Do not describe Balance as storing bank data "encrypted at rest." At-rest DB
  encryption remains a possible future hardening step. See ARCHITECTURE.md → *Security & crypto
  model*.
- **Amended 2026-09-24 by ADR-0033 — the copy that leaves the host is encrypted.** The automated
  backups on this host stay as described above. The off-host copy of the latest one goes only to an
  rclone crypt remote, and `scripts/backup_offsite.sh` refuses every other destination.
- **Amended 2026-10-06 (#2081, the owner's decisions of 5 October 2026) — every copy on the host is
  encrypted, always.** The daily copy and the copies before an update, an installer run, a restore, a
  reset or repair and a key rotation are encrypted (`app/services/backup_cipher.py`): AES-256-GCM in
  numbered chunks under a random data key, which the header holds under a key derived from
  `SECRET_KEY` (label `balance-backup-server-slot-v1`) and, once the owner has a recovery key, under
  that key's X25519 public half, the only half the server keeps (`balance-backup-recovery-slot-v1`;
  that slot carries the `SECRET_KEY` the copy was made under). The plaintext step is a 0600 file
  beside the copy, gone once it is written, and wiped at the next start after a crash; the first
  start encrypts every copy made before, once the update that started it has passed its checks (a
  rollback puts back a restore helper that cannot open an encrypted copy). A rotation wraps the
  server's slot again. Honest about its
  reach: the server's key is in `.env` on the same host, so this protects a copied backup file, not a
  reader of `.env`. The live database itself stays as this ADR describes.
- **Amended 2026-10-06 (#2081, part B) — the recovery key, and a restore without `.env`.** Setup
  makes the recovery key right after the account and the authenticator and shows it once, in the
  first-run screen and never in `install.sh`'s output; Settings → System makes a new one behind the
  password and the authenticator code, shown once, and seals every copy on the host to it through
  the server's slot. The server keeps the public half (`app_settings`, `backup.recovery_public_key`)
  and nowhere the secret half. Both slots name the `SECRET_KEY` the copy was made under, so a copy
  restores on a new machine with only the file and the recovery key
  (`scripts.restore_with_recovery_key`, the key typed at a prompt, or the restore under Settings →
  System), the encrypted columns re-keyed onto the new key by the rotation's own step; `.env` is no
  longer needed to restore. Who loses both `.env` and the recovery key restores no copy at all.
  `backend/tests/test_restore_on_a_new_machine.py` is the owner's test of it. The other side of that
  slot: a leaked recovery key, with any copy sealed to it, gives away the `SECRET_KEY` the copy was
  made under, which opens every copy on the host and the encrypted columns. A new recovery key alone
  does not end that; a `SECRET_KEY` rotation does, and the off-site copies sealed to the old key stay
  a risk until their retention removes them.

## ADR-0008 — Objective test-quality floors (coverage ratchet + property + mutation)

- **Date:** 2026-07-14 · **Status:** Accepted
- **Context:** ~900 tests but, until now, no objective regression floor over the money engine.
- **Decision:** Coverage floors set just below measured actuals (backend `--cov-fail-under`,
  frontend vitest thresholds) as a ratchet; Hypothesis property tests on the money invariants;
  mutmut scoped to the money modules (manual, not CI).
- **Consequences:** Coverage can only climb; money-path edge cases and weak assertions are caught
  before merge. Floors are raised as coverage grows, never lowered. Since #1368 "just below" is
  checked: a floor more than 3 points under the last recorded measurement fails
  (`scripts/check_coverage_floor.py`), after the frontend floors had drifted ~40 points under.
  Since #1593 that measurement is the CI run's own, handed to the check by the job that made it,
  and more than 2 points under it fails; the backend meter also counts the lines after a database
  `await` (`concurrency = ["greenlet", "thread"]`).
  Since #1369 the mutation run is scheduled as well (`.github/workflows/mutmut.yml`, weekly on
  main): it publishes its counts rather than gating, and a run that killed every mutant is red.
  Since the survivor ceiling (also #1369) the count gates as well: a run that killed no mutant is
  red, and so is one that leaves more alive than `scripts/mutmut_survivor_ceiling.json` allows. The
  ceiling ratchets the other way from the coverage floors: it only comes down.

## ADR-0009 — No error-tracking service (GlitchTip/Sentry deferred)

- **Date:** 2026-07-14 · **Status:** Accepted
- **Context:** An engineering audit flagged the absence of error tracking. Sentry SaaS is out — it
  ships stack traces (which can carry financial context) off-box, against the privacy pitch. The
  only palatable option is **self-hosted GlitchTip**, but that is a multi-container service
  (Django + Postgres + Redis + workers) to run, secure, patch and back up — it inverts Balance's
  "one SQLite file, two systemd services, no Docker" operational model, and its store would hold
  error payloads with financial context. For a single-user app whose owner *is* the only user,
  server errors are already visible in the journal (`journalctl -u balance.service`,
  redaction-filtered) and are surfaced operationally by the availability SLO's `5xx` signal
  ([ops/slo.md](ops/slo.md)); systemd `OnFailure` operator alerts are planned
  but not yet shipped.
- **Decision:** Do **not** run error tracking for now. Server-error visibility comes from
  redaction-filtered journald logs + the `/metrics` `5xx` SLI ([ops/slo.md](ops/slo.md)) — and,
  once shipped, systemd `OnFailure` alerts. Revisit **only if** Balance ever
  operates a hosted/cloud tier where
  server-side error visibility for users *other than the operator* becomes necessary — and even
  then self-hosted GlitchTip (never third-party SaaS) is the reference option, weighed against the
  same privacy bar.
- **Consequences:** No new always-on service / attack surface / off-box error store. Error triage
  stays log- and metric-based; there is no aggregated error dashboard or alert-on-new-error-type.
- **Follow-up (2026-07-18, superseded 17 Oct 2026, the owner's decision):** the `OnFailure` alerts (an ntfy push
  from a `balance-alert@` handler) shipped on 2026-07-15 and were removed again; the "planned …
  but not yet shipped" wording above is historical. A failed unit is seen via
  `systemctl --failed` and the journal.

## ADR-0010 — Expand-only migrations per deploy (enforced)

- **Date:** 2026-07-15 · **Status:** Accepted
- **Context:** `scripts/apply_update.sh` rolls the *code* back to the previous commit on a failed
  smoke check but leaves the *schema* at head (auto-reverting the live financial DB would silently
  drop writes made since the update). A **contracting** migration (drop/rename a column or table,
  add NOT NULL, narrow a type) shipped in the same deploy as the code that stops using it therefore
  leaves **old code vs new schema** after rollback.
- **Decision:** A migration must be **expand-only** (additive) within a deploy; a destructive change
  is split across two deploys — first ship the code that stops using the column, then contract in a
  *later* deploy. Enforced by [scripts/check_migration_expand_only.py](../scripts/check_migration_expand_only.py)
  in `release_preflight.sh` + CI: it inspects each migration's `upgrade()`, and a contraction
  must carry a `# balance:allow-contract: <reason>` marker (revisions predating the rule are
  grandfathered). Since #1732 it also reads SQL wrapped in `sa.text`, a DROP at the start of a
  statement, a new NOT NULL column without a server default, and a unique constraint; since #1784
  a check constraint, a foreign key and a unique index as well. Since #1933 the marker counts only
  in a revision whose `upgrade_floor` is one of its ancestors, the helpers `upgrade()` uses are read
  as its body, and SQL held in a name, built in an f-string or a helper, or sent through
  `exec_driver_sql` is read; SQL it cannot read is refused unless marked.
  A **manual-only** [scripts/restore_pre_update_snapshot.sh](../scripts/restore_pre_update_snapshot.sh)
  finishes a rollback if a migration still turns out to be the cause; a DB restore is never
  automatic.
- **Consequences:** Code-only rollback stays safe — for the START too since #1361: the unit runs
  `scripts.init_db` on every start, and its `upgrade head` failed on a revision the rolled-back code
  did not know, so the schema was fine and the backend was down. It now leaves a database stamped
  ahead of the code alone and says so. Destructive schema changes cost two deploys (by
  design). No automated live-DB restore on deploy failure. New contractions must be a conscious,
  marked decision. Since #1320 the second deploy is checked, not hoped for: updates fetch `main`,
  so an install can skip the first one, and a contraction names an `upgrade_floor` revision that
  `alembic/env.py` requires the database to have reached before the run starts. Since #1953 the
  database keeps the newest contraction it went through, and rolled-back code that does not know it
  refuses to start, naming the way back, instead of starting on a schema without what it reads.

## ADR-0011 — Cloud-forward design constraints

- **Date:** 2026-07-15 · **Status:** Accepted · **Applies to:** both (self-hosted now, cloud later)
- **Context:** Balance is single-user and self-hosted today (ADR-0001), and that is not changing
  now. But some choices are cheap to keep open and expensive to retrofit. Baking single-instance
  assumptions or a tangled crypto boundary deep into business logic would quietly foreclose a
  future hosted/multi-user tier — and features such as key-sharing or read-only third-party access
  — without anyone ever deciding to. This ADR records the constraints that keep that door open at
  near-zero present cost. It does **not** authorise building any cloud/multi-tenant feature.
- **Decision:** New code honours four forward-compatibility constraints:
  1. **No single-instance assumptions deep in business logic.** `services/*` and `models/*` must
     not hard-code "exactly one user / one host / one process" — e.g. a global mutable singleton
     standing in for per-user state, on-disk-path assumptions inside domain logic, or "*the*
     account" where "*an* account" belongs. Keep such assumptions at the edges (config, wiring),
     not in the domain layer.
  2. **Crypto boundaries stay clean.** Encryption and key derivation stay behind a clear seam
     (per-purpose HKDF keys derived in `core/security.py`, ADR-0007) so key-sharing and read-only
     third-party access remain *possible* to add later without rewriting call sites. Do not scatter
     raw key material or `Fernet`/HKDF calls through business logic.
  3. **Data export/import stays complete.** The user's data must remain fully exportable and
     re-importable (accounts, transactions, categories, rules, settings) with no field silently
     left behind — so a self-hoster, or a future migration to/from a hosted tier, can always take
     their data with them. New user-owned state ships with export **and** import coverage.
  4. **ADRs state their scope.** From this entry on, every ADR carries an **Applies to:**
     `self-hosted | cloud | both` line, so a future cloud tier can tell which settled decisions
     travel with it. Earlier ADRs predate the line (append-only — not retro-edited); infer their
     scope from the text.
- **Consequences:** No cloud/multi-tenant code is added now — ADR-0001 stands. These are cheap
  design-hygiene rules that keep a hosted/multi-user path viable. A change that would violate one
  (a new global singleton for per-user state, a crypto call inlined into a service, a new
  user-owned field with no export) becomes a conscious trade-off to raise, not a silent default.

## ADR-0012 — SECRET_KEY rotation + placeholder self-heal

- **Date:** 2026-07-17 · **Status:** Accepted · **Applies to:** self-hosted
- **Context:** Every existing self-hosted install carried the historical `.env.example` placeholder
  `SECRET_KEY` (`install.sh` only regenerated it when missing/empty). A hardened startup validator
  (`secret_key_weakness()`, `app/core/config.py`) was added to reject that placeholder family, but a
  validator that refuses to boot is the wrong upgrade path: it would brick every existing install on
  update, with `apply_update.sh`'s smoke check then auto-rolling the code back. A `SECRET_KEY`
  replacement is not key *loss* — the old key is still in `.env` — so it can be healed by
  decrypting with the old key and re-encrypting with a new one, not by discarding data.
- **Decision:** Add a re-encrypting rotation core (`app/core/key_rotation.py`) and CLI
  (`scripts/rotate_secret.py`) that re-encrypts the two `SECRET_KEY`-derived DB columns
  (`auth_users.totp_secret`, `notification_channels.target_encrypted`) from an old key to a new one
  in a single DB transaction, with a crash-safe order (back up `.env` + stash the new key, both
  `chmod 0600` and gitignore-verified, before touching the DB; commit the DB re-encryption; only then
  write `.env`). `scripts/apply_update.sh` runs the healing form (`--auto`) on every update, right
  after `uv sync` and before `alembic upgrade`, so a placeholder install self-heals automatically; no
  boot-time or systemd-level heal was added (updates already run outside the service sandbox, and a
  fresh install never has the placeholder once `.env.example` ships with `SECRET_KEY` empty). The
  hardened validator remains the last-resort backstop, and its error message now points the operator
  at the rotation command. A companion host-only CLI (`scripts/reset_2fa.py`, not exposed via the
  API) resets a locked-out operator's 2FA to the setup wizard without touching the password. See
  `docs/rules/security.md` and `docs/self-hosting/backup-and-recovery.md` for the operator-facing
  rotation runbook,
  and `docs/rules/deferred-issues.md` for the deferred `SECRET_KEY_PREVIOUS` multi-key alternative.
- **Consequences:** Rotation does not log anyone out (sessions are keyless SHA-256) and does not
  touch WebAuthn, Enable Banking, or Argon2 password/recovery hashes. Exported `.bkp` backups are
  encrypted with a third `SECRET_KEY`-derived key but live off-box, so rotation cannot re-encrypt
  them — an operator must take a fresh backup after rotating; the CLI prints this reminder.

## ADR-0013 — Duplicate transactions: reversible soft-merge, never hard-delete

- **Date:** 2026-07-22 · **Status:** Accepted · **Applies to:** self-hosted
- **Context:** A user can end up with two rows for the same real-world transaction — most often a
  CSV/PDF import re-covering a period Enable Banking already synced, or a bank re-sending a
  corrected copy of a transaction under a new id. The existing internal-transfer matcher
  (`transfer_matcher.py`) only handles *pairs of real transactions on different accounts*; it has
  no concept of two rows describing the *same* transaction. Hard-deleting the loser is
  irreversible and risky in a money app: a wrong merge would destroy data with no recovery path,
  and a delete also has to be re-applied on every future re-sync (a bank resending the same period
  would just recreate the "duplicate"). The fix needed to be reversible, sync-stable, and cover
  every place a transaction amount is read — money figures, reports, the categorization/detection
  pipeline, and the transfer matcher — not just the transaction list.
- **Decision:** Add a single nullable self-referencing column, `Transaction.duplicate_of_id`
  (migration `a1d59e4c7b02`, `backend/app/models/transaction.py:160`), set on the *losing* row and
  pointing at the surviving transaction. Non-null = soft-hidden: the row is excluded from every
  money-aggregation site (`money_agg`, `net_worth`, `cashflow`, `budget_envelopes`, the report
  builder, category totals), from duplicate/transfer detection, and from re-sync (a soft-merged
  row's `duplicate_of_id` is preserved across future syncs so the exclusion doesn't have to be
  re-applied). We never hard-delete the losing row — it stays in the database, just filtered out —
  so an unmerge is a single-column clear, not a data-recovery problem.
  `GET /transactions/duplicate-suspects` (`backend/app/api/v1/endpoints/transactions.py:1212`)
  suggests exact-amount candidate pairs for the user to review; nothing merges automatically.
  `POST /transactions/duplicate-suspects/merge` (`:1363`) and `.../unmerge` (`:1414`) are the two
  money-writing endpoints — merge reverses the losing row's contribution to any manual-account
  balance it touched, unmerge restores it. A dedicated UI (the duplicate-suspects dialog + a hidden-
  duplicates recovery view) drives this; nothing is hidden without an explicit user action.
- **Consequences:** Every present and future money-summing site must filter
  `duplicate_of_id.is_(None)` — the 2026-07-23 milestone audit found this
  had been missed on two sites (`GET /dashboard/daily-spend`, `backfill_account_balance_snapshots`;
  tracked as #164) despite the ~7-PR rollout that retrofitted the rest of the codebase,
  which is the structural risk this decision accepts: there is no single choke point that
  mechanically guarantees new code respects the flag, only convention + review. The merge endpoint
  also does not yet reconcile that the two rows' amounts are close before merging (#165) —
  a gap this ADR's reversibility mitigates (an unmerge undoes a bad merge) but does not close.
  `list_duplicate_suspects` only ever proposes *exact*-amount pairs, so a pending→settled bank
  correction that shifts the amount by a cent is invisible to it (#165). This ADR does not
  retroactively resolve those — they are tracked separately, flagged as money-logic STOP items
  pending owner sign-off before a fix starts.
- **Addendum 2026-09-21 (#1234, owner's decision of 20 September 2026, form B) — a row hidden by
  the reader is its own survivor.** Hiding one bank row without a duplicate to merge it into uses
  the same column: `POST /transactions/{id}/hide` sets `duplicate_of_id` to the row's OWN id.
  Every one of the 85 exclusion sites already holds (they test for non-null, never for the
  target), the sync preserves it, `unmerge` clears it unchanged, and a manual row moves its
  account balance exactly as a merge does. The alternative — a second column and a second
  filter on every site — was refused for the structural risk the Consequences above name. The
  hidden-duplicates view names such a row *hidden by you*; the merge route still refuses
  `keep_id == hide_id`, so a self-reference is written by the hide route alone.
- **Addendum 2026-09-24 (#1455, the owner's decision of 24 September 2026): the second copy of a
  booking is marked at the door.** "Nothing merges automatically" no longer holds for one case: a
  row an import or a sync writes that is PROBABLY a row the account already had from another
  source (the same amount to the cent in the same currency, a date within two days, the same
  counterparty; one to one, never between rows that arrived together, never outside the days the
  source covers) is written with `duplicate_of_id` → that row and counted in the answer, rather
  than asked about row by row. A pending bank row the bank has since booked under a new id is
  hidden behind the booking the same way. The form is this ADR's: the flag, `unmerge` to reverse,
  never a delete. The rule lives in `services/same_booking.py`.
- **Addendum 2026-09-26 (#1606): the sync also hides a row the bank never booked.** A pending or
  held bank row (`PDNG`, `HOLD`) that the bank no longer lists inside the window it was asked about
  is hidden at the sync, in whichever run that happens: behind the synced booking that replaced it
  when one matches (within two cents or a fifth of the amount), else as its own survivor, the form
  the hide route and an import undo already write, because it moved no money. The sync notes on
  the row's payload that it did so, and that note is what lets the Hidden tab say so, leaves a row
  the reader put back alone, and brings a row back when the bank lists it again. A payment the bank
  rejected or cancelled (`RJCT`, `CNCL`) is not written at all. The form is still this ADR's: the
  flag, `unmerge` to reverse, never a delete. On a linked account the balance walk
  (`moved_its_balance`) counted a row hidden as its own survivor, as it counted the row while it
  stood, until #1743 took every pending or held row out of the walks, standing or hidden: the
  balance the sync stores is the booked one (#1612), and such a row is not in it.
- **Addendum 2026-09-26 (#1577) — the fullest pairing, and an undo that leaves a booking
  standing.** The one to one above is the fullest one: as many pairs as the two-day window
  allows, of those the smallest total distance in days, a likelier name breaking a tie
  (`same_booking.pair_arrivals`). Nearest-first could take one pair that shut out two, and the
  import dialog, which kept a loop of its own, now reads the same pairing. Undoing an import keeps
  a row a duplicate from outside the run is hidden behind, and says so (`kept_linked`): hiding it
  as well would hide the booking, and moving the mark onto the other row instead would let the
  undo's own Undo bring back two. A row an undone import hid and a later import brings back goes
  through the check with the rows that import writes.
- **Addendum 2026-09-24 (#604, see ADR-0032) — a second column for a different question.** The
  refusal above is of a second way to HIDE a row: another column meaning "this row is not there",
  which every one of the 85 exclusion sites would have to learn, and whose one missed site would
  move a balance. `Transaction.excluded_from_reports` is not that. The row it marks is real money
  that moved: it keeps its account, its balance and its place in net worth, and leaves only the
  income, spending and cashflow totals, which already filter on a category's exclusion. The flag is
  read beside that filter, so a reader that missed it would misstate a total, never a balance.
  Hiding a row still uses `duplicate_of_id` alone.

## ADR-0014 — Self-update launch: a systemd user-session, never a sudoers grant

- **Date:** 2026-07-24 · **Status:** Accepted · **Applies to:** self-hosted
- **Context:** The in-app "Update & restart" button (`POST /system/update/apply`) runs
  `scripts/apply_update.sh`, which restarts `balance.service` partway through. With
  `KillMode=control-group` (the hardened default), that restart SIGTERMs every process in the
  service's own cgroup — including the update script itself, if it were a plain child process. It
  is therefore launched as a separate, detached systemd unit via `systemd-run`, which survives the
  restart. On the hardened (non-root, `User=balance`) service, `systemd-run` against the
  system-wide PID 1 instance needs the `org.freedesktop.systemd1.manage-units` polkit action,
  which PID 1 grants to uid 0 only — so the launch silently failed on every hardened install, and
  the button did nothing.
- **Decision:** Launch via the service user's own **systemd user-session** manager
  (`systemd-run --user`) instead of granting any new sudoers rule. Every Linux user with
  `loginctl enable-linger <user>` enabled gets a persistent, independent session-manager instance
  (`user@<uid>.service`) that they have full, unprivileged control over — no polkit action, no
  sudo, because the caller isn't asking PID 1 to manage a *system* unit. `enable-linger` is a
  one-time root action taken during the hardening migration
  (`scripts/migrate_to_hardened_service.sh`), not a standing privilege grant. The resulting
  transient unit lives under a different cgroup tree entirely (`user.slice/...`), so restarting
  `balance.service` does not touch it.
- **Rejected: granting `systemd-run` (or a fixed-unit `systemctl start`) via sudoers.**
  `apply_update.sh` lives under `/opt/balance`, owned and writable by `balance` — it has to be,
  since `git pull` updates it as part of the normal update flow. Any sudoers rule that lets
  `balance` run *that script* (or anything it calls) as root is a direct privilege escalation: a
  compromised `balance` account can rewrite the script, then trigger the sudo-permitted launcher to
  execute the rewritten version as root. Scoping the sudoers command to a fixed path doesn't help —
  the path is fixed, its contents aren't. A fixed, root-owned unit file whose `ExecStart` still
  points at a `balance`-writable script has the identical problem in a different shape. There is no
  safe way to grant "run this specific script as root" when the account requesting the grant can
  edit the script.
- **Consequences:** A legacy (pre-hardening, root) install keeps using the system-wide launcher —
  a root process creating a system-wide transient unit has no equivalent privilege question. A
  hardened install that somehow lacks lingering (`loginctl show-user balance -p Linger` ≠
  `Linger=yes`) falls back to the inline (non-detached) launch path with a clear log line, same as
  `systemd-run` being entirely absent — rollback may not survive the restart on that host, but the
  update still runs. `loginctl enable-linger` itself needs a reachable logind/D-Bus session bus,
  which some minimal or containerized environments don't have (this repo's own CI fresh-install
  check is one); `ensure_linger()` degrades to a warning rather than aborting the whole install
  when that call fails, leaving the hardened install functional minus this feature until re-run
  somewhere the bus is reachable.
- **Verified live** on a real hardened install (2026-07-24): `loginctl enable-linger balance` +
  `systemd-run --user` as `balance` launches and runs a unit correctly under
  `balance.service`'s actual sandbox (`ProtectSystem=strict`, `PrivateTmp=yes`, `NoNewPrivileges`).
  One caveat found in the process: `journalctl --user` run *as* `balance` can't read anything,
  even after lingering — journald's per-UID journal split (and the read ACL that would let a
  non-root user read the system journal for their own unit) is normally granted by the PAM login
  hook, which a lingering-only account never triggers by logging in. The unit's output still lands
  in the system journal, readable by root — just not via the `-u`/`--user-unit` shorthands, which
  filter on the wrong field for a user unit even when run as root. The working root-side query is
  `journalctl _SYSTEMD_USER_UNIT=balance-self-update.service` (documented in
  `docs/self-hosting/updating.md` and in the endpoint's own log line).
- **Addendum 2026-09-25 (#1523) — never as root once hardened.** Run by hand as root on a hardened
  install, `apply_update.sh` did every step as root and left root-owned files in the service user's
  tree, and the next launch from the button stopped on them. It now refuses as root when the
  `balance` user exists, `balance.service` runs as that user and the tree is theirs, and names the
  command that runs it the way the button does:
  `sudo runuser -u balance -- bash /opt/balance/scripts/apply_update.sh`. An install that is not
  hardened yet still runs it as root, because its first hardening needs root. The cost is that an
  update no longer installs changed unit files; re-running the installer as root does. Its pull
  runs as `balance` too, so a private repository needs a credential that user can read: the owner
  chose a read-only deploy key (25 September 2026), set up by hand as "Read access for the service
  user" in `docs/self-hosting/updating.md` describes, the section both the refusal and a failed
  pull name. Nothing in the tree creates or holds the key.

## ADR-0015 — Auditable numbers: server-side figures with machine-checkable traces (retro)

- **Date:** 2026-07-24 (recorded retroactively; program shipped ~2026-07-13..21) · **Status:**
  Accepted · **Applies to:** all user-facing money figures
- **Context:** The app surfaces ~88 user-facing EUR figures (dashboard, reports, insights). Several
  were historically recomputed client-side or derived twice server-side — the "same number computed
  two ways" drift class. There was no mechanism proving a displayed figure reconciles with the data
  it claims to summarize.
- **Decision:** One server-side source of truth per figure (e.g. `compute_net_worth_traced` in
  `backend/app/services/net_worth.py`, with `sync_service.compute_net_worth_eur` delegating to it;
  the financial-health score moved server-side, initially as a verbatim mirror of the client hook —
  that mirror was superseded on 2026-08-30, see #750: it faithfully reproduced a score that read
  absence as excellence, and the server now withholds rather than rescaling a grade out of one or
  two measurable components). Traced figures
  carry a `FigureTrace` (signed calc steps that must satisfy `reconciles()`) or a composite
  `DerivationTrace`; the traced-figures registry (`backend/app/schemas/traced_figures.py`) plus a
  reconciliation sweep test enforce that registered traces stay attached and reconciling, with a
  ratchet floor (mirrors the ADR-0008 coverage-ratchet pattern: raise as
  figures gain traces, never lower). Adoption is deliberately opportunistic — figures gain traces
  as they are touched (~19 of ~88 today), not via a big-bang retrofit of every money path.
- **Rejected:** client-side recomputation as the audit check (the drift class this program
  eliminates), and a trace-everything retrofit in one campaign (too much churn concentrated in
  money-math STOP files). The end-user trace UI was built, then retired (#70): traces are a
  backend/test contract, not a product surface.
- **Consequences:** New EUR figures should ship with a trace where practical; the registry floor
  only ratchets up. Money stays `Float` (ADR-0003) — traces detect and flag degraded conditions
  (e.g. `fx_fallback_used`) rather than altering values.
- **Amendment, 2026-07-26 — a TRACE is an explanation; a FLAG is a warning. Retiring the
  explanation UI did not retire the warning.** The retirement above ("traces are a backend/test
  contract, not a product surface") was read as covering both, and the result was that
  `fx_fallback_used` was computed on six surfaces and displayed on none — a compensating control
  that existed only in the backend. A trace answers *how was this derived*, which is genuinely a
  developer artefact. A flag answers *is this number degraded*, which the person reading the number
  is entitled to know. So:
  - **Degraded-condition disclosure is a product surface.** Flags may be rendered; trace steps stay
    a backend/test contract, and the drawer stays retired.
  - **Where a degraded value would be PERSISTED, refuse instead of disclosing.** A flag rides on a
    response body and cannot reach a number already written to a table. `crypto_service` established
    this by raising rather than storing a 1:1-valued coin; `record_net_worth_snapshot` and
    `close_month` now do the same, because both would otherwise write an estimate that later reads
    replay as fact.
  - **Prefer one global statement over many per-figure ones while coverage is partial.** 45 money
    surfaces can hit the 1:1 FX fallback and 6 declare it, so per-figure captions would leave 39
    showing a silence that reads as "this number is fine". One app-wide line and one PDF footer line
    on the global condition are more truthful for a fraction of the work. Per-figure captions are
    the refinement once coverage is complete, not the starting point.
- **Superseded in part, 2026-08-14 — there is no 1:1 fallback left to disclose.** The amendment
  above solved the problem it could reach: a global line saying some figures were estimated. The
  reader still had to choose between a warning and a number standing next to it, and a number wins
  that every time. `fx.to_eur` now yields not-a-number for a currency with no rate, so the figure
  becomes unanswerable exactly where its amounts are added, and the read paths withhold it with the
  currency named beside the dash — `withheld_for_fx` / `codes_withheld_by`
  (`backend/app/schemas/figure_trace.py`), `unconvertible_currencies` on the responses.
  Consequences:
  - **A degraded figure is no longer displayed anywhere, so the global disclosure line is gone**
    (`FxEstimateNotice` deleted; `currency.fallbackRateEstimated` and `currency.fallbackRateHint`
    removed from all 22 locales). `currency.fallbackRate` stays: "No exchange rate available" is
    still true.
  - **The `fx_fallback_used` flag is retired from any response that also carries the figure.** A flag
    reading "valued 1:1" beside a field that is null *because nothing was estimated* inverts the
    very claim it was added to make. `AnnualReport.flags` became `unconvertible_currencies`.
  - **The refusal is made where the amounts are summed, not at the boundary.**
    `FiniteJSONResponse` (`backend/app/main.py`) stays as a net so a forgotten path cannot emit
    invalid JSON and break a page — but a null arriving there carries no reason, and that is the
    definition of an unfinished surface, not the design.
  - **Two boundaries that JSON alone does not cover:** an f-string renders not-a-number as the
    text `nan` (the insight analyzers), and `json.dumps` writes the bare token `NaN` into a prompt
    (the copilot's tool results). Both go through `app.core.jsonsafe.finite` or refuse to make the
    claim at all.
- **Amendment, 2026-09-26 (#1626) — a refusal to persist covers what the stored figure folds, and
  nothing wider.** `record_net_worth_snapshot` and `close_month` refused on
  `fx_health.currencies_valued_without_a_rate`, which reads every row of every account, closed
  ones and old bookings included. A code the ECB never publishes (AED, VND and the like) never
  gets a rate from the daily refresh, so one such row stopped the net-worth history and every later
  month close for good. The snapshot now refuses exactly when its own figure is withheld, the close
  when an open envelope's spend for that month does not convert. The ledger-wide set stays the
  global disclosure and gates no write; for an unpublished code the way out is deactivating the
  account or leaving the booking out of the totals.

## ADR-0016 — Categorization: per-stage confidence + plain-language governance (retro)

- **Date:** 2026-07-24 (recorded retroactively; shipped as PR #94, 2026-07-23) · **Status:**
  Superseded by ADR-0026 · **Applies to:** all
- **Context:** The categorization engine is a staged pipeline (manual override → rules → learned
  memory/aliases → merchant dictionary → ML). Only the ML stage produced a numeric score, so "how
  sure was the engine" was invisible for most transactions, and the governance settings page had
  grown into an expert-only surface.
- **Decision:** Every stage now reports a nominal confidence — see
  `backend/app/services/categorization.py` (dictionary confidence weighted by source trust +
  specificity, curated > OSM) — computed at classification time with **no schema migration**;
  selection order is
  unchanged — confidence is a sortable review signal, not a reordering. It powers the cleanup
  workbench (a Transactions-toolbar modal) and `POST /transactions/bulk-categorize`, which
  triggers a background ML retrain. The governance settings were rewritten as a plain-language
  surface roughly half the size.
- **Rejected:** persisting confidence in a new column (migration + staleness for a derived
  number), and reordering stage selection by confidence (silent behaviour change to settled
  categorization semantics).
- **Consequences:** Confidence values are advisory and recomputed as engines improve; bulk
  actions stay reversible per-transaction. The eval gate (`docs/rules/copilot.md` /
  categorization eval) guards answer quality as stages evolve.
- **Amendment, 2026-08-14 — whether a bulk action TEACHES is the caller's to say, and it must say
  it.** `POST /transactions/bulk-categorize` promoted the learning signals on every call, "exactly
  like N single edits". That made a control the categorisation workbench needs impossible to build:
  a checkbox saying *do not make a rule of this* would have been decoration, because the engine
  learned either way. Assigning is about the transactions that are here; remembering is about the
  ones still to come, and a single transaction moved out of its counterparty is by definition an
  exception that may never become a rule.
  - `BulkCategorizeRequest.remember` is **required and has no default**. A default repeating the
    old behaviour would let a caller that forgot the field keep teaching silently — the same fault,
    in a shape nobody would notice. Required means the validator does the follow-up instead of us.
  - It gates the `record_feedback` call, and with it all three of its effects: the feedback row,
    the counterparty memory, and the merchant alias. A new `feedback_source` value was rejected —
    `categorization_governance` has a CHECK constraint on the three existing ones, so it would need
    a migration to say something the call site already knows.
  - It does **not** govern the rows themselves (assigned and locked as a manual override either
    way) nor the local ML model, which trains on every categorised transaction rather than on
    feedback rows. `remember` is about the rule, not about the statistics.

## ADR-0017 — Design system: lightness-led palette, split danger, sign-not-colour for amounts

- **Date:** 2026-07-25 · **Status:** Accepted · **Applies to:** frontend, reports/PDF
- **Context:** A brand audit of the design **kit** returned six findings (1 PASS, 4 RISK, 1 FAIL).
  Re-tested against the **shipped app**, three dissolved as kit-only, two held and were worse than
  reported, and the audit missed the most serious problem in the product. Full reconciliation,
  measured values and deferred items: [rules/design-system.md](rules/design-system.md).
  - **Kit only:** the Typography FAIL ("amounts in Georgia, no tabular figures") is false of the
    app — light amounts are Hanken Grotesk, dark amounts Newsreader, and Georgia is a
    third-position fallback that never renders. "Sage on charcoal 2.58:1" describes a pair that
    does not exist: the shipped dark **semantic** palette contains no sage — its accent is cognac
    `#c67e3f` at 5.52:1 on card. (Conforming the categorical ladder later put two green steps into
    dark, `--c1` H150 and `--c2` H145; they are marks, never text, and are flagged provisional.) Two of the three
    "missing" dark tokens already ship (`--c-bg-elevated`, `--c-border*`); the third, a lifted
    sage, is deliberately absent because dark is a warm amber family by design.
  - **Held, worse than reported:** `expense` and `danger` were byte-identical in all three token
    surfaces and both themes — and the app's two shared error primitives were hardcoded to
    `expense` classes, so re-hueing the token alone would have fixed neither. Sage-as-text on
    sand measures **3.67:1**, not the audited 4.33:1 — the kit's hexes are not the app's.
  - **Missed entirely:** `income` (`#5f8068`) and `expense` (`#b5786b`) collapse to **OKLab ΔE
    1.8 under protanopia**. (Both figures are as-found. `expense` was subsequently softened to
    `#ac7d72`, which measures ΔE 2.7 — no better in practice, and the reason the sign rule, not a
    re-hue, is the protection.) The shipped 12-slot categorical palette was worse: every slot sat in
    the lightness band L 0.61–0.72, giving a worst adjacent pair of ΔE 4.8 to *normal* vision and
    a worst greyscale pair of **1.00:1** — two categories printed as the identical grey.
- **Decision:**
  1. **Amounts stay sans with tabular figures.** Hanken Grotesk is kept — no new font four weeks
     from launch. Measured from the shipped variable WOFF2s, instanced per weight: Hanken's
     digits are uniform-advance (560/1000) at every weight the app loads, so columns align — but
     it ships **no `tnum` feature**, making `font-variant-numeric: tabular-nums` inert in light.
     Dark amounts keep Newsreader, whose upright is uniform per weight *and* has `tnum`; its
     **italic is not uniform** ("7" is wider) and aligns only because `.dark .num` requests
     `lining-nums tabular-nums`. Light alignment is therefore a typeface property no CSS asserts,
     and the dark italic case depends on the feature firing — both can regress silently.
  2. **Categorical palette "Papier": FOUR slots, ordered by lightness, tail grouped as "Other",
     identity extended by texture.** Lightness is the deciding channel — the only one surviving
     both CVD simulation and greyscale printing, and Balance's reports get printed.
     **Chosen by eye from a paint card, then measured.** Two earlier rounds were *generated from*
     the validator and both were rejected as looking cheap: satisfying the 0.100 chroma floor is
     precisely what cheapens sage. Papier sits at mean chroma **0.039** — below even Linnen's old
     median of 0.058 — and separates instead through a genuinely deep step (`#2b3a31`, L 0.33) and
     a genuinely pale one (`#d8cfbc`, L 0.86).
     The counter-intuitive outcome: **low chroma scored better, not worse** — normal-vision ΔE
     15.9, CVD 13.2, print greyscale 1.68:1, against 15.2 / 9.1 / ~1.20 for the saturated
     alternative. (The print figures are the sine-curve TVI model. A second, equally defensible
     18% TVI curve gives 1.64 for the same palette, so that number carries ~±0.04 of *model*
     uncertainty — unresolved, and far narrower than the gap being described here. See
     *Measurement discipline* in [rules/design-system.md](rules/design-system.md).) When lightness carries identity, CVD simulation preserves it, so chroma was
     never the price of accessibility.
     Four tones × three textures (solid / hatch / stipple) give twelve tone×texture combinations
     without a fifth hue; textures degrade to tone-plus-label on marks too small to carry a
     pattern.

     **Amended 2026-07-27: twelve is a COUNT, not twelve separable identities.** Measured as
     rendered, the worst of the twelve pairs is ΔE **1.9** — two different categories, one
     colour. The cause is that a pattern is part *ground*, so a textured mark composites toward
     the surface, which moves it along **lightness** — the same axis the ladder already spends.
     The two channels are not orthogonal, so they collide. Measured capacity, best achievable
     minimum separation by pool size: **4 → 17.9 · 5 → 14.3 · 6 → 9.7 · 8 → 7.1 · 12 → 1.9**.

     No pattern design escapes this: a texture whose mean differs from its tone collides with the
     ladder, and a texture whose mean matches its tone is invisible to any mean-based metric —
     including at the 8–12px where legend chips live and the mean is all that survives. What
     texture genuinely buys is identity **at size**, where the pattern resolves and ΔE-of-the-mean
     understates it; what it does not buy is more separable slots. `check-palette.mjs` therefore
     asserts the *capacity* (at least six combinations mutually separable at ΔE 8) rather than a
     per-pair floor that would sit permanently red, and prints the whole curve on every run.
     Two dataviz checks are deviated from — the chroma floor and the lightness band — each a
     recorded allowlist entry with its reasoning inline and a bound, so the gate **passes** and
     prints the deviation rather than sitting permanently red.
  3. **Charcoal is the primary button colour; sage is demoted to selection, links and brand.**
     Cognac Noir already used ink here, so this makes light consistent with dark. Sage's **text**
     role darkens to `--c-accent-text` (4.91:1); its mark and fill roles keep `--c-accent`.
  4. **`danger` splits from `expense`** into its own warm-family hue, and every error/destructive
     surface that was hardcoded to `expense` is repointed onto it. Dark then needed a second
     split, by ROLE: `--c-danger` is the fill/border/icon at a deliberately quiet 3.04:1 (above
     the 3:1 non-text bar, below AA) and `--c-danger-text` is the AA-clearing text at 5.01:1, with
     Tailwind's `textColor` override wiring `text-danger` to the readable one. **Quiet fill, loud
     shape** — the alarm is carried by a 2px border and weight rather than by a red the theme does
     not own. Light needs no split and holds one value in both roles.
  5. **A gate enforces sign-not-colour-alone for amounts.** `income` and `expense` remain a
     red/green pair by design — the sign glyph, not the hue, is what carries polarity — so the
     rule is mechanically enforced rather than remembered.
  6. **The palette gate asserts semantic pair separation in BOTH themes.** The danger/expense
     split first shipped light-only: dark `danger` sat ΔE 5.9 from dark `expense`, so in Cognac
     Noir an error still rendered as an ordinary expense, and dark `income`/`warn` were ΔE 2.3
     apart — effectively one colour. The cause was assuming dark follows light; it does not,
     because Cognac Noir is one warm family and tokens that separate by hue in Linnen collapse
     there. A gate that checks one theme is not a gate.
  7. **A colour must sit inside a hue range the theme already occupies, at or below its chroma
     ceiling** — measured over tokens with C ≥ 0.01, per theme: Linnen H 34–42 / 56–58 / 74–95 /
     139–165 at C ≤ 0.073; Cognac Noir a single warm band H 39–88 at C ≤ 0.119. Five existing
     tokens sit outside (light `--c-transfer` H 181, `--c-sky` H 257, `--c-violet` H 338; dark
     `--c1`/`--c2` H 145–150); they are grandfathered, not precedent. If a role appears to need a
     hue outside the vocabulary, **stop and ask** rather than declare a new family. This rule is
     retrospective: an invented "alarm" family drifted to `#cf5975` — H 7.8 at chroma 0.151, 27%
     above the theme's own ceiling — and shipped a magenta delete button into a warm earth-tone
     product. Every per-colour check passed; none asked whether the colour belonged. Post-mortem
     in [rules/design-system.md](rules/design-system.md).
  8. **Every accepted deviation is listed here with its lapse trigger, and the list is kept
     short.** A gate is only worth its green light if the exceptions stay countable — ten
     carve-outs against twenty assertions is a gate that mostly says yes. Three today:

     | # | Deviation | Why the check's rationale does not apply | Lapses when |
     |---|---|---|---|
     | 1 | **Chroma floor** — Papier sits at mean C 0.039 against a dataviz floor of 0.100 (`CHROMA_REASON`, bound 0.08) | The floor exists so *hue* can carry identity. Here hue explicitly does not — lightness does. Two rounds generated to satisfy the floor were rejected as cheap | Only if the palette is judged to under-read in practice. **Settled, no expiry** |
     | 2 | **Lightness band** — light 0.43–0.77 (bound 0.1), dark 0.48–0.67 (bound 0.2) | The band keeps marks visible against the surface. The deep step is *more* visible, not less; the pale step is fill-only with direct labelling as relief | Only if a step drifts toward black or vanishes into the paper. **Settled, no expiry** — but light has consumed 0.098 of 0.1 and dark 0.185 of 0.2, so the next step outward fails rather than warns |
     | 3 | **Dark `expense` ↔ `danger-text` floor 5.5 instead of 6** (`PAIR_EXCEPTIONS`) | Error text and expense amounts never share visual space; the row-level distinction is carried by the FILL at ΔE 18.7, gated at 10 | **PROVISIONAL — expires with the dark redesign (#138).** The entry is deleted then, not renewed |

     Deviation 3 is the first with an expiry, and the distinction matters: 1 and 2 say *this is
     what Papier is*, while 3 says *this dark token is not final*. If a fourth appears without an
     expiry, that is the signal the gate is being negotiated with rather than met.

     **A fourth was proposed on 2026-07-27 and refused on measurement — the count stays at three.**
     An incoming ladder could not clear the normal-vision floor of 15 inside the warm vocabulary
     and reached the floor by moving `--c3` into the stone band; the proposal was to lower the
     floor for the ladder instead, as a bounded exception with a lapse trigger. Refused because the
     premise did not hold: Papier itself is all-warm at mean chroma 0.039 and measures **15.9**, and
     an exhaustive search of the light theme's own warm hue bands returns **17.97** at Papier's
     chroma and **21.09** at Linnen's measured ceiling. What binds is the *lightness budget*, not
     the hue band — an even four-step ladder across the band the existing exception already allows
     yields ΔE 18.0 from lightness alone. So the shortfall is a re-step, and a re-step is not a
     deviation. The supporting argument — that the texture channel had grown since the floor was
     set and could carry part of the load — measured the *wrong way round*: hatch and stipple
     render at 56.4% and 36.1% effective tone coverage, so two slots sharing a texture are pulled
     toward the ground and toward each other, and a ladder at ΔE 15 renders at 5.0 between two
     stippled neighbours. Texture is a reason to hold the floor up. Measurements and method in
     [rules/design-system.md](rules/design-system.md).

     The general rule this settles: **a candidate that misses a floor is evidence about the
     candidate, not about the floor.** Before opening an exception, measure whether the constraint
     is reachable at all — the two questions look identical from inside a failing run.
  9. **Any semantic colour used as BOTH text and fill needs its own `-text` variant, in BOTH
     themes.** A fill is held to 3:1; type is held to 4.5:1. A token that does both jobs is
     therefore being asked to satisfy two different bars with one value, and the fill role always
     wins — because a fill that is legible enough is *visibly* fine, while type that misses 4.5:1
     looks perfectly normal.

     This is recorded because it has now gone wrong **twice, in opposite directions**: the
     `danger` split shipped light-only, and the income fix shipped dark-only. Both times a real
     defect was found, fixed in the theme it was noticed in, and reported as closed. The rule is
     therefore stated as *both themes*, and the gate enforces it — a token that appears in a
     text utility with no `-text` variant fails the build. A variant whose value **equals** the
     fill is a valid answer (dark `--c-accent-text` is exactly that): the rule forces the
     question to be asked, not a particular answer. The token names are derived from the CSS,
     so a colour added tomorrow is covered the day it lands.

     Measured inventory at the time of writing (light theme, worst ground each token renders on):

     | Token | Text sites | Fill sites | Worst as text | Has `-text` |
     |---|---|---|---|---|
     | `accent` | 157 | 233 | 3.50:1 | yes |
     | `danger` | 92 | 62 | — (11.33:1) | yes |
     | `brand` | 30 | 64 | 3.33:1 | yes, via `accent` |
     | `income` | 157 | 82 | **3.76:1** | yes |
     | `expense` | 142 | 72 | **2.93:1** | **no — open** |
     | `transfer` | 4 | 7 | **3.11:1** (and 3.13:1 dark) | **no — open** |
     | `warn` | 55 | 53 | 5.90:1 | not needed |

     `warn` is the proof that the rule is not busywork: it is dual-use and does **not** need a
     split, because it was already moved down to L 0.47. The rule asks a question; it does not
     assume the answer.

- **Rejected:** a new typeface with real tabular figures (cost/risk at four weeks to launch, and
  unnecessary — Hanken's digits already align); lifting categorical chroma to 0.100 across the
  board, which passes the validator unmodified but spends the warm low-saturation identity to do
  it; and leaving the chroma deviation as a standing red check — a check that is always failing
  is one people learn to ignore, the exact failure mode refused everywhere else in this repo.
- **Amended 2026-09-14: a second colour channel for a category's NAME, not a fifth slot.** The
  designer delivered ten category-family tokens (`--cat-*`, light and dark; a child inherits its
  parent's) for the places where a category already carried a colour beside its own name —
  Geldstroom's stems, the row's mark, the picker's squares. The four-slot ladder and its texture
  channel are untouched and keep every shape without a name beside it; R2 (colour only on the
  line that carries the name) is unchanged, and on exactly those places the colour now carries the
  name instead of a rung of the heat ramp. Three of the ten (slate, steel, plum) sit outside the
  warm hue vocabulary of decision 7 — that vocabulary is widened for this series only, by her
  ruling and at the owner's request, not by a generated value. Nine of ten clear 3:1 on the card;
  bronze measures 2.64 and takes the hairline (R3b), a recorded exception in `check-palette.mjs`.
  The resolver is `frontend/src/lib/category-family.ts`; the tokens have no Tailwind utility, so
  they cannot be spent on a shape. Detail and measurements in
  [rules/design-system.md](rules/design-system.md), "Category families".
- **Consequences:** The categorical palette is capped at four **slots**; identity beyond four
  comes from the texture channel (4 × 3 = 12), and a chart's own cap folds its tail into "Other".
  A fifth *hue* is never generated. New colours are drawn from the recorded hue vocabulary, not
  invented; a role that seems to need a new family is a question for the owner, not a design
  choice. A chart series' colour is keyed to its **entity**, never to its position in an array. Colour alone may never distinguish `+` from `−`. The reconciliation is
  recorded so this audit is not re-run from scratch; deferred items carry explicit triggers in
  [rules/design-system.md](rules/design-system.md). Money values and their formatting are
  untouched — this ADR changes presentation only, never `Float` semantics (ADR-0003).

## ADR-0018 — The body face becomes Instrument Sans; digit alignment moves from the typeface into `tabular-nums`

- **Date:** 2026-08-02 · **Status:** Accepted · **Supersedes:** ADR-0017 decision 1 (only that
  clause; everything else in ADR-0017 stands) · **Applies to:** frontend, reports/PDF, design harness
- **Context:** The delivered theme tokens have named `--font-sans: "Instrument Sans"` since the
  v3.2 import. The app rendered Hanken Grotesk, and the disagreement was recorded as a deliberate
  deviation whose stated reason was digit alignment: Hanken's advances are uniform at every weight,
  so money columns aligned through the **typeface**, and swapping the sans was described as moving
  that guarantee "out of the typeface and into CSS that would have to assert it on every amount
  site".

  **Measured, that reason had it backwards.** Rendered in Chromium, per 100px:

  | face | default digits | under `tabular-nums` |
  | --- | --- | --- |
  | Instrument Sans 400–700 | proportional — `0` = 67, `1` = 39, spread 28–29 | **uniform at every weight** |
  | Hanken Grotesk 400–800 | uniform (56.0) | unchanged — the face ships no `tnum` |

  Instrument Sans implements `tnum`; Hanken does not. The declaration that would carry the
  alignment is `font-variant-numeric: tabular-nums`, which `.tabular` and `.num` **already**
  declare (`globals.css`) and which is inert today. So the guarantee does not move into CSS that
  has to be written — it moves into CSS that is already there and currently does nothing. The
  owner, who took the original decision on the stated reason, reversed it once the measurement
  contradicted it.
- **Decision:** The body face is **Instrument Sans**, self-hosted by `next/font/google` (since #1961
  served from `frontend/public/fonts/` by `frontend/src/app/fonts.css`, the same bytes)
  (`--font-instrument`), consumed through the single token `--font-sans` that her tokens already
  define. Weights **400–700**: the axis stops at 700, requesting 800 is a build error, and the 800
  the Hanken call requested was used at zero sites. Amounts keep **Newsreader** in both themes
  (`.num`, `.font-amount`), so money figures are untouched by the swap; what changes face is
  everything the sans carried — labels, counts, percentages, meta lines, and the amounts below
  11.5px that R21 sends to the body face. The report/PDF pipeline embeds the same face as a
  `data:` URI (`report-font.ts`), because that path blocks all network egress and the service user
  has no font directory at all.
- **Alternatives considered:** keeping Hanken (the measurement removed its stated justification);
  keeping Hanken for figures and Instrument Sans for text (two sans faces in one product, and the
  seam falls exactly on R21's 11.5px rung); shipping Instrument Sans without the tabular
  declarations (silently misaligned columns in a financial app — the failure this ADR exists to
  prevent).
- **Consequences:** `font-variant-numeric: tabular-nums` becomes **load-bearing**. It was already
  gated for money by `check-amount-tabular.mjs`, which accounts for all 293 formatter call sites
  and was written for this swap; the gate that did **not** exist covered figures that are not
  money — chart axes above all — and is added with this change. The design harness's reference
  font remap (`refFontMap`) is emptied, and the two hard-coded `?? "Hanken Grotesk"` fallbacks
  that would have kept remapping regardless are removed: leaving them would have turned every
  width the audit reports into a typeface artefact on the one probe whose job is to tell those
  apart. `frontend/public/fonts/` swaps its vendored binary and licence (SIL OFL 1.1). Money
  values and their formatting are untouched — presentation only, never `Float` semantics
  (ADR-0003).

## ADR-0019 — Planning stops at the recurring set: no one-off planned payments, no horizon past this month

- **Date:** 2026-08-21 · **Status:** Accepted
- **Context:** #405 asked for three things at once: server-side detection of recurring *income*,
  a model for one-off planned payments (a tax bill, an insurance excess), and a horizon that
  reaches past the end of the current month. Only the first is a gap the product visibly carries:
  `recurring_expenses.py` states in its own docstring that it handles expenses only, so every
  "in and out" view in the app is out-only and says so. The other two were never built, nothing
  depends on them, and the forecast already derives `projected_balance` from the same buffer that
  safe-to-spend uses — so the recurring set is where planning currently ends.
- **Decision:** Planning is derived from the **recurring set**, not from a planning model. Recurring
  income gets server-side detection alongside the existing recurring-expenses list (#405, rescoped).
  **Dropped, deliberately and not deferred:** (1) a scheduled/planned-transaction model — no table,
  endpoint or UI for one-off future costs that REACH A FIGURE (`scenario_events` does hold a dated
  amount, but only inside a what-if scenario: it changes no balance, no forecast and no card, and
  that is the line this decision draws); (2) any horizon that extends past the end of the current
  month; (3) coupling recurring income into `build_forecast`, which keeps taking `upcoming_fixed` +
  `monthly_recurring` unchanged.
- **Alternatives considered:** keeping #405 whole (40h against a product that shows no reader a
  broken promise for two of its three parts); parking the two dropped parts as a separate issue
  (the closing rule adopted the same day states that what is cut away disappears, and returns as a
  new issue with a new reason if it ever must).
- **Consequences:** A known future cost cannot be entered and therefore cannot reach any figure.
  The month boundary stays the edge of every forward-looking number, which keeps the buffer,
  safe-to-spend and the forecast reading from one horizon instead of two. If a planning model is
  ever wanted, it starts from this entry — the reason it was dropped is recorded here, not in the
  issue, so reopening it needs a new reason rather than a rediscovery.
- **Note (2 October 2026, #1392):** scenario planning left the app by the owner's decision, and
  migration `975cf049d1bf` (#1911) dropped its tables a release later: the `scenario_events` named
  above no longer exist. The decision stands as it is.

## ADR-0020 — A transaction-to-asset link is worth one and a half of the five known limitations, not five

- **Date:** 2026-08-24 · **Status:** Accepted
- **Context:** No column joins a `Transaction` to a `ManualAsset` — measured on `8c52d822`:
  `transactions` carries foreign keys to `accounts`, `categories` and itself, and nothing else;
  `manual_assets` and `accounts` carry no asset/liability/loan/mortgage reference at all. That
  absence is the visible cause under two reader-facing problems (a loan drawdown counting as
  income, a house purchase counting as spending) and it is often read as the ROOT under all five
  entries in `known-limits.ts`, because all five feel the same from the outside: a figure that is
  too high or too low while nothing says so. The question this entry answers is whether building
  the relation would retire the register.
- **Decision:** **It would not.** Measured against the five entries, one by one:
  - `largePurchaseIsAnExpense` — **retired in full.** Money left, a thing was acquired, net worth
    unchanged. That is exactly what the relation expresses, and it needs no interest concept.
  - `loanPaymentIsWholeAmount` — **half.** The relation makes the attribution possible but not the
    split between interest and principal, and there is no interest concept in the app. Without the
    split the app must either lower the debt by the whole payment (overstating equity) or ask. The
    clause changes; it does not go away.
  - `brokerCashCountedTwice` — **no.** That needs `Transaction` → `Investment`, a different
    relation; `investment.py` has no foreign key of any kind.
  - `walletAddressLeavesTheBox` — **no.** A privacy statement, not bookkeeping.
  - `cardBalanceIsOnlyRepayments` — **no.** A card already IS an account, and `settlement_iban`
    already ties the payment to it. What is missing there is the PURCHASES: data, not a relation.
- **Alternatives considered:** treating the five as one family and building the join table first
  (the reading this entry exists to refuse); building nothing and leaving the register to grow
  (the register is doing its job — each entry is true of its own figure).
- **Consequences:** The relation stays a candidate on its own merits — one problem solved, one
  improved — and not as a way to empty the register. If it is built, the cheap part is a nullable
  foreign key plus an index, expand-only, one migration; the expensive part is that every figure
  reading `ManualAsset` needs a rule for what an attributed payment does to it (nine modules
  today), and that is a product decision per figure rather than a schema change.
  **A shared feeling is not the same as a shared cause.** The five entries share an outcome — a
  wrong number that says nothing — which is exactly why `known-limits.ts` groups them for the
  reader. It is not why they would be fixed together, and nobody should start that table expecting
  five clauses to disappear.

## ADR-0021 — No public share link for reports; e-mail carries the PDF

- **Date:** 2026-09-04 · **Status:** Accepted
- **Context:** The report builder's design carried a *share link*: a URL the owner sends to
  someone — an accountant, a partner — who opens the report in a browser without logging in, with
  an expiry, a revoke button and a reader view of its own. The designer parked that design
  (`OPENSTAAND.md` §11 in her package) and asked for a decision on the security side, because it is
  not a drawing question: today every path into this app sits behind the session, and every figure
  behind a login with 2FA (ADR-0001, ADR-0006). A share link would be the first route that reads
  financial data for whoever holds a token — a link in a forwarded mail, a browser history, a chat
  backup is then the whole authorisation.
- **Decision:** **No share link, now or as a planned feature.** Sending a report means e-mailing the
  PDF, which the app already does (`POST /api/v1/reports/share` and
  `/reports/archive/{id}/share` — both render or fetch a PDF and mail it as an attachment; neither
  creates a URL). The builder section is named for what it does: *Verstuur als PDF*.
- **Alternatives considered:** a signed, expiring token with a revoke list (the drawn design — real
  work in an area with no reader-facing auth today, for a need nobody has reported); a
  password-protected PDF (adds a secret to exchange without removing the attachment); leaving the
  design "for later" (a promise on a page is a promise, and the section then keeps a name that does
  not match its behaviour).
- **Consequences:** No public read route, no token table, no expiry or revocation to implement or
  keep correct; the login stays the only way in. A reader outside the household gets a file, not a
  live page — which also means what they hold is a snapshot and cannot change under them. Revisit
  only on a real request from a real user; that would be a new entry superseding this one, and it
  would need the three questions this one avoids: what expires, what revokes, and whether the
  filter and the FX caveat travel with the link.

## ADR-0022 — Settings is twenty routed topics from one register, and crypto sits with what you own

- **Date:** 2026-09-17 · **Status:** Accepted
- **Context:** Settings was ONE page with fifteen menu entries, seventeen rendered sections and a
  scrollspy sidebar, plus three tab wrappers (`holdings`, `notifications`, `system-tabs`) that
  folded six surfaces into three. Menu and content were two hand-maintained lists, and they had
  drifted three separate ways: `trusted-proxies` rendered with no menu entry, the initial active
  id was `"eb"` (nothing answers to that id), and `#investments` was a deep link with no entry of
  its own. The designer's delivery of 2026-09-17 regroups the surface by what the reader wants —
  *where my money comes from*, *what I own*, *how Balance reads my spending*, *when Balance
  interrupts me*, *who can get in*, *under the bonnet* — rather than by subsystem.
- **Decision:** One register (`components/settings/registry.ts`) carries twenty topics; the sidebar
  and the routes both render from it, and each topic gets its own route under `/settings/[topic]`.
  The three tab wrappers are retired. A topic with no component is a **type error**, because the
  id→component map is `Record<SettingsTopicId, ComponentType>` over a union derived from the
  register — so the menu and the content cannot drift again without failing the build.
- **This supersedes the crypto placement ruled on 2026-08-18 (issue #127).** That ruling put the
  crypto surface under *Advanced* rather than beside accounts and investments, because a **tab**
  next to those two read as a promise the feature does not keep (the scope is deliberately BTC +
  ETH, no new chains, no pricing model). The scope is unchanged and still deliberate — but there
  are no tabs any more. In a register grouped by what the reader owns, a wallet holding value is
  simply one of the things they own, reached by its own route rather than by sitting in a row of
  peers. Crypto therefore moves to **"What I own"**, beside Investments and Assets. Owner's
  decision, 2026-09-17.
- **Alternatives considered:** keeping the two lists and adding a test that they match (a test can
  say they differ, it cannot stop a section rendering without an entry); one route with a query
  parameter (no static params, no per-topic bundle, and the back button still walks a single
  history entry); keeping crypto under a sixth *Advanced* group to preserve #127 (that group no
  longer exists — the new sixth group is *under the bonnet*, which is about the machine, and a
  wallet is not machinery).
- **Consequences:** Opening one topic no longer pays for the other nineteen — each section is a
  lazy import behind its own route. Old `/settings#<id>` anchors are resolved client-side (a
  fragment never reaches the server); `#accounts` is deliberately left unresolved, because the
  accounts tab was removed rather than moved and its powers live on the account's own card. The
  demo lock is now a per-topic flag: `salary-cycle` and `integrations` inherited theirs from the
  `sync` and `system` wrappers, and splitting those without the flag would have silently unlocked
  two topics on the demo instance. Five `settings.navGroup*` values were restated and one key
  added; the sixth group could not reuse `common.advanced`, which also labels the *Advanced*
  disclosure inside Sync & matching.
- **Addendum 2026-09-24 — the register carries 21 topics, not twenty.** Devices and sessions
  (`sessions`, in the security group, #1087) joined on 2026-09-21 as the twenty-first topic, through
  the same mechanism: one entry in the register and its component in the typed map.
  `frontend/src/components/settings/registry.test.tsx` pins the count at 21. The title and the
  Decision above keep "twenty" as the count on the day this entry was written.
- **Addendum 2026-09-30 — 22 topics, and one that is offered per bank route.** SimpleFIN Bridge
  (`simplefin`, in the connections group, #1795) joined as the twenty-second topic, the same way.
  It is the first topic with `offeredOnly`: the sidebar leaves it out where
  `lib/simplefin-offered.ts` says SimpleFIN is not this installation's bank route (the country
  setting of #1799 decides; until then it answers yes). `registry.test.tsx` pins the count at 22.

## ADR-0023 — Categorisation runs on the server, so Balance is not zero-knowledge — and says so

- **Date:** 2026-09-20 · **Status:** Accepted
- **Context:** The unpublished launch copy (kept outside the public tree, July 2026) described a
  zero-knowledge cloud: a budget encrypted on the reader's device before it reaches the server,
  "sealed data we can't read", a breach that hands an attacker ciphertext — with a "sync worker
  briefly in the clear" caveat hung off it. Measured on `main` on 16 September 2026 (#1202): the
  codebase has no client-side or end-to-end encryption anywhere — no key exchange, no envelope, no
  per-record key, nothing in the browser that encrypts before sending. What is encrypted at rest is
  Fernet under keys derived from `SECRET_KEY` by HKDF (`backend/app/core/security.py`
  `derive_fernet`), in exactly three places: the TOTP secret, notification-channel targets, and the
  backup download. Transaction descriptions and counterparty names are plain columns
  (`backend/app/models/transaction.py`) because the categorisation — the rule engine and the ML
  layer in `backend/app/services/categorization.py` — reads them on the server. The live site had
  already been corrected to the honest wording; the draft copy had not.
- **Decision:** Balance is **server-side by design and does not claim otherwise.** We do not build
  zero-knowledge or end-to-end encryption: an encrypted blob cannot be categorised, and
  categorisation is what the product is built around. Every public sentence about privacy carries
  the two halves the site already states — self-hosted, the server is the reader's and nobody else
  can reach it; Balance Cloud is hosted by us and we can technically reach the data — and names
  what IS encrypted at rest (secrets, the backup download), that the bank connection is read-only
  (AIS, no payments), and that nothing is sold, mined or shared. The words *zero-knowledge*,
  *end-to-end*, *sealed*, *encrypted on your device* and *ciphertext* do not appear as claims in
  any launch material; a negation ("not zero-knowledge, and we say so") is allowed. The draft copy
  was corrected on 20 September (owner's decision of 19 September, option A: one patch on the
  nine files, applied by the owner, with this note as the record).
- **Alternatives considered:** building client-side encryption for the budget with server-side
  categorisation on a plaintext copy (that is the draft's "sync worker" story, and it is not
  zero-knowledge either — the plaintext copy is the data); categorising in the browser (the ML
  layer, the curated rules and the transfer matcher all run over the whole ledger on the server,
  and moving them would rebuild the product); keeping the claim and calling the sync path "the one
  exception" (the exception was the whole dataset).
- **Consequences:** Copy and code say the same thing, and the next person writing copy finds the
  reason here rather than inheriting the draft's model. A future zero-knowledge design is a new
  ADR that supersedes this one, not a wording change. The launch-copy folder's own README carries
  the rule for that folder.
- **Addendum 2026-09-24 (ADR-0033).** The three places above are what Balance encrypts with a key
  derived from its own `SECRET_KEY`. Since 2026-09-23 there is a fourth encrypted artefact, of a
  different kind: the off-host copy of the daily snapshot, encrypted by the operator's rclone crypt
  remote under a key Balance never holds. The snapshots on the host and the database are not
  encrypted at rest, as ADR-0007 says.
- **Addendum 2026-10-06 (#2081).** The snapshots on the host are encrypted now, under a fifth key
  derived from `SECRET_KEY` and under the owner's recovery key (ADR-0007's amendment). The live
  database still is not.

## ADR-0024 — The standard category tree is one list in code, and the API says which categories ship

- **Date:** 2026-09-24 (recorded retroactively; decided 22–24 September 2026) · **Status:**
  Accepted · **Applies to:** both
- **Context:** The tree a fresh install ships with lived in the migrations alone, and three places
  kept a copy of their own that drifted. The demo seeder wrote a tree with names and ids no install
  has. The places fixture, loaded per category, skipped 2,937 of its 9,447 Dutch names on an install
  that lacked eleven of its categories. Settings kept a hand list of the standard ids that fell eight
  behind, so Huisdieren, Kinderen, Wonen and five more showed as the reader's own categories: a raw
  Dutch name in an editable box, with a Delete button (#1359).
- **Decision:**
  1. `backend/app/data/shipped_categories.py` is the tree: 38 rows, fifteen at the top and 23 under
     them, with icons and without budgets or colours.
     `backend/tests/test_shipped_tree_matches_the_migrations.py` runs the migrations on an empty
     database and refuses a drift in either direction.
  2. The owner's reshaping of 22 September 2026 (#1301): six rows joined the standard tree, two of
     which (Bouwdepot and Eenmalige inkomsten) start excluded from cashflow, because a construction
     deposit is the mortgage paying itself out and an inheritance or a house sale is not a month's
     income. Particulier was merged away, Kinderopvang moved under Kinderen, and the owner's own
     `cat_bouwdepot` and `cat_verbouwing` became the shipped `cat_construction_deposit` and
     `cat_renovation`.
  3. The category API says which categories ship (`is_shipped`, read from the shipped list), and no
     screen keeps a list of its own. A shipped category is named in every locale, and Settings shows it
     without a rename box or a Delete button; `backend/tests/test_shipped_categories_named_and_marked.py`
     holds the names and the marking.
  4. A fixed cost is the owner's list of 24 September 2026 (#1359): under Wonen the rent or mortgage
     and the energy, then Verzekeringen, Leningen & Aflossingen, Abonnementen, Belasting &
     Toeslagen, Telefoon & Internet, Giften & Goede doelen and Kinderopvang. It is the fixed-cost
     list in `backend/app/core/constants.py`, sent to the frontend as `is_fixed_cost` beside
     `is_shipped`. The same list also keeps the Vaste Lasten head and its Overige leaf, which were
     on it before; that part is an assumption the owner reviews, not his decision.
- **Alternatives considered:** reading the standard tree from the database (an install's tree is
  the reader's to change, so it cannot say what shipped); keeping the per-screen lists with a test
  that they agree (a test reports the drift, one list removes it).
- **Consequences:** A new standard category is a migration and a row in this list together, and the
  tests refuse one without the other, or without a name in every locale. The demo seeds these ids,
  and `backend/scripts/erase_instance.py` returns an erased instance to exactly this tree
  (ADR-0034).

## ADR-0025 — Merchant names come from open places data instead of OpenStreetMap, and a city lookup stays on the machine

- **Date:** 2026-09-24 (recorded retroactively; decided 21–22 September 2026) · **Status:**
  Accepted · **Applies to:** both
- **Context:** The merchant fixture that seeds a fresh install carried ~4,700 OpenStreetMap brands
  (source `osm`, pulled through the Overpass API). Measured on the owner's ledger before the swap
  (9,254 transactions that can carry a category, through the app's own matcher), the OSM rows
  answered 4.7 % of them and the curated list 59 %. The curated list plus the chains from open
  places data answered 63 %, agreeing with 97.8 % of the categories the ledger already carried.
  Separately, the map asked nominatim.openstreetmap.org for any place its own table did not hold,
  so a place from a transaction left the machine to draw a map.
- **Decision:**
  1. `backend/data/merchant_fixture.jsonl.gz` carries chains (three or more locations) from
     Overture Maps Places and Foursquare OS Places, for the 31 countries the bank connection
     supports. There is one record per line with its `country_code`, source `places`, and every
     country is loaded from the first start. Balance ships no OpenStreetMap data.
     `backend/data/NOTICE-places.md` records where each source comes from, which release, and
     under which licence (CDLA-Permissive-2.0, Apache-2.0, CC0-1.0), and travels with every copy of
     the file. On an existing install the `osm` rows are retired once, when the places rows arrive;
     an alias the reader taught on top of one stays.
  2. The single-location long tail is not shipped. It matched 73 % of the ledger but agreed with
     only 33 %, because a one-word local name matches every statement line that carries the word.
  3. When two aliases match equally specifically, trust decides: the reader's own (`user`) over
     the curated list over `places` over the legacy `builtin` rows (the source rank in
     `backend/app/services/merchant_lookup.py`). The loader never writes over a curated or a `user`
     alias. The curated list is the accurate source and the fixture is the breadth behind it.
  4. The city lookup reads Balance's own `city_coordinates` table and nothing else (#1312). A place
     the table does not hold answers "not known yet" instead of starting a request to Nominatim.
     The only map traffic left is the tiles the browser fetches from CARTO when a known place is
     opened, and the external-services catalogue lists that row.
- **Alternatives considered:** keeping the OSM rows (4.7 % answered); shipping the long tail (see
  2); keeping Nominatim for a place the table lacks (a place per transaction sent to a third party,
  to draw a map).
- **Consequences:** ADR-0016's "curated > OSM" no longer describes the dictionary; ADR-0026
  supersedes it. A place the table lacks draws an empty frame until the places list brings
  coordinates. A new fixture is a release artefact: its fingerprint differs, so the next start
  replaces the `places` rows once.

## ADR-0026 — The filing contract: Balance files on its own only where 98 % was measured, and a certain model answer can hold it back

- **Date:** 2026-09-24 (recorded retroactively; the owner's decision of 23 September 2026, #1310,
  after the measurements of #1314) · **Status:** Accepted · **Supersedes:** ADR-0016 ·
  **Applies to:** both
- **Context:** Measured on two ledgers, the engine filed 79–83 % of a fresh ledger at about 95 %
  right: the goal failed on precision, not on coverage. ADR-0016 no longer described the engine
  either. It made confidence a sort key for a cleanup workbench, and the workbench, the policy,
  retrain and feedback endpoints and both review queues are gone (#1291, #1313). It ranked
  dictionary trust as "curated > OSM", and the second source is now the places fixture (ADR-0025).
  Its amendment of 2026-08-14 says the local model trains on every categorised transaction, but
  the model trains on the reader's own filings alone (ADR-0027).
- **Decision:**
  1. **The engine answers every row, and it files only the automatic part.** The answer is
     computed and recorded in the row's decision row, and the categorisation gate measures it. A
     row is filed only when the pair that decided it is in the trusted-pair set in
     `backend/app/services/automatic_filing.py`, where every pair measured at or above 98 % right on
     the DEV sample. The pair is the stage plus the bank's own `bank_transaction_code.description`
     beside it, which is none for a statement import.
  2. **The model's veto.** When the reader has switched on proposals from an external model
     (ADR-0029), a certain answer that names another category holds the row back. The model never
     files a row itself.
  3. **What the reader taught is always filed:** a rule, the memory of a correction, a dictionary
     alias the reader made by correcting a row, and an internal transfer. The cut judges the
     engine's guesses, never the reader's answers.
  4. **A held row waits** in Uncategorized with no source and an Uncategorized default, so
     resetting an override cannot file the guess. The answer stays in its decision row as the
     proposal the question screen shows (ADR-0030).
  5. **The models are held to the same line.** The local model and the places model answer a row
     only above a threshold calibrated on this install: the lowest confidence above which at least
     fifty held-out predictions were 98 % precise, and never when none qualifies. The model stage
     is not in the trusted set either, so even that answer is a proposal until a measurement puts
     the stage there.
  6. **Confidence stays an annotation.** Every stage still reports one, kept on the row and in its
     decision row as before, and selection order is unchanged, as ADR-0016 decided. The row's source hint and the decision
     drawer show it. It no longer feeds a review surface, and the cut, not the confidence, decides
     what is filed.
  7. **`remember` stays required** on `POST /transactions/bulk-categorize`, with no default, as
     ADR-0016's amendment of 2026-08-14 decided. The reason that amendment gave, the workbench, is
     gone. The reason that holds has the same shape: the question screen files a counterparty with
     `remember: true`, the selection bar asks in two verbs whether the ticked rows alone move or
     their counterparties get a rule, and an exception moved out of its counterparty must never
     become a rule because a caller forgot a field. The field governs the memory and the alias.
     Since #1354 a filing made with `remember: false` is stored as such
     (`Transaction.memory_declined`), so the memory's later passes do not learn from it either. It
     does not govern the model (ADR-0027).
- **Measured** (chosen on the DEV sample, read off unchanged on the production sample):

  | | DEV filed | DEV right | production filed | production right |
  |---|---|---|---|---|
  | the engine alone, every answer | 83.3 % | 94.6 % | 79.2 % | 94.9 % |
  | the cut | 71.7 % | 98.4 % | 72.3 % | 97.1 % |
  | the cut and the model's veto | 71.0 % | 99.5 % | 71.6 % | 98.0 % |

- **Alternatives considered:** filing every answer (the table's first row); keeping the
  confidence-sorted workbench as the way to catch mistakes (it asked the reader to review the
  engine rather than to answer about their money, ADR-0028).
- **Consequences:** Some 28 to 29 % of rows become questions instead of filings, and a question is
  answered once per counterparty (ADR-0030). 98.0 % on 303 production rows sits exactly on the line
  (Wilson lower bound 95.7 %), and the owner said so when he decided. The cut is re-measured on the
  day there is a second reader's ledger (#1319). A new stage or a new bank code files nothing on
  its own until a measurement puts it in the trusted set.
- **Amended 2026-09-25 (#1313) — the selection bar no longer asks.** Point 7's second example is
  gone: picking a category on the selection bar files the ticked rows at once with
  `remember: false`, and asking about a counterparty is the question screen's alone (the owner's
  decision of 24 September 2026). `remember` stays required, for the reason point 7 gives: an
  exception must never become a rule because a caller forgot a field.
- **Addendum 2026-09-26 (#1589) — "don't remember" governs the model too.** Point 7 ends "It does
  not govern the model". Since 25 September 2026 it does: the local model's training set leaves out
  every row filed with `remember: false` (`Transaction.memory_declined`), the owner's decision of
  24 September 2026 that such a filing is no lesson, applied to the model as to the memory
  (`_retrain` in `backend/app/services/categorization_ml.py`). ADR-0027 carries the same addendum.
- **Amended 2026-10-02 (#1914) — a code never measured is not a reason to ask.** Point 1 and the
  last sentence of the consequences ("a new bank code files nothing on its own until a measurement
  puts it in the trusted set") held every answer beside another bank's code: a tester at another
  bank had 328 of his 2,507 transactions filed. The owner's decision: a code that occurs on his two
  ledgers keeps the allowlist's verdict at every stage, so nothing changes there; a code measured
  nowhere is read for the kind of payment it names (card payment, direct debit, cash, iDEAL,
  transfer, batch, standing order) and takes the verdict his ledgers gave that kind for that stage,
  and a code that names none counts as no code, which measured above 98 %. The allowlist, the rule
  without the kinds and the rule with them are one constant apart in `automatic_filing.py`, and a
  tester's labels file measures all three (#1319). A new stage still files nothing on its own.
- **Amended 2026-10-03 (#1925) — a rule Balance ships is Balance's answer, not the reader's.**
  Point 3 counted every rule as taught, so the ten rules a fresh installation carries filed without
  the cut, and their broad patterns filed "Disney Plus" and a law firm called Dirkzwager as
  groceries. A rule exactly as Balance ships it (`shipped_rules.as_shipped`; switched off and on
  again counts as untouched) now files only where it measured at the line, a Wilson lower bound of
  98 % on the owner's ledgers (the set of shipped rules at the line in `automatic_filing.py`, measured by
  `scripts.measure_shipped_rules`), and is a proposal everywhere else. It answers after what the
  reader taught: the reader's own rule wins over it whatever the priorities, and a correction the
  memory holds or the reader's own alias below it answers first. Under the line it also waits for
  any engine step below it that answers, so an unmeasured rule never holds back a measured
  dictionary answer. A rule the reader changed is theirs and is filed as point 3 says. The line was
  measured on Dutch ledgers, so in the United States and Canada no shipped rule is at it, and the
  ten leave an installation when its country moves there. Only a new answer meets the line: what a
  shipped rule filed before this amendment keeps its category through the start and every later
  walk of the engine, the Re-sort and the full passes a sync runs on its own included, so the
  existing ledgers stay as they are until the owner decides otherwise. On the owner's ledger no
  shipped rule reached the line on the labelled sample (groceries 71 of 71 right, a Wilson bound of
  94.9 %), so the set ships empty.
- **Amended 2026-10-04 (#1946) — the line is 100 % right over at least 50 rows, and one error
  makes a rule ask again.** The Wilson lower bound of 98 % above, and the same bound on a tester's
  labels (#1926), needed 189 rows without a mistake: groceries measured 71 of 71 and stayed under,
  and a labels file of fifty rows could never clear it. The owner's decision: a shipped rule, and the
  cut measured on a tester's labels, are at the line when they are right on every one of at least 50
  rows they file. So the groceries rule files from this version on (71 of 71 on the DEV ledger and
  its pinned sample; telecom 4 of 4, dining and tax 3 of 3, clothing 2 of 2, the rest none), and the
  start files once what it held. One error counts on an installation too: a row a shipped rule filed
  that the reader then re-files by hand takes that rule off the line there, for good, *Start over*
  included; its next answers are proposals, as under the line, and what it filed before stays.

## ADR-0027 — The reader's choice wins, always

- **Date:** 2026-09-24 (recorded retroactively; the owner's principle of 21 September 2026) ·
  **Status:** Accepted · **Applies to:** both
- **Context:** A category has many writers: rules, the memory, the merchant dictionary, the model,
  the sync, the transfer matcher, and a re-run of all of them. Without one rule for all of them,
  any one could undo what the reader chose. A model that learns from filings nobody chose also
  learns from the engine's own mistakes.
- **Decision:**
  1. **A category the reader set by hand is never overwritten**: not by a rule, the dictionary, the
     model, a sync, the transfer matcher or a re-run. Every writer skips rows with
     `is_manual_override` or `is_locked_by_user`, and the de-duplicating merge on a re-fetch keeps
     the stored verdict, pinned in `backend/tests/test_the_readers_choice_wins.py`.
  2. **Only the reader's choices are training data.** The local model trains on
     `is_manual_override` rows alone and needs at least twenty of them. A row that the dictionary,
     a rule or the model filed is not a label, because nobody chose it. The memory's history pass
     reads only hand-filed rows, and a merchant alias is learned only from a correction. A filing
     made with "don't remember" is still a manual override, so it trains the model, but it is
     stored as declined (`Transaction.memory_declined`, #1354) and the memory's passes do not learn
     from it.
  3. **The reset is the one thing that clears the reader's choices** (#1289). It has two levels,
     each behind a backup and a confirmation. `learning` forgets the aliases the reader taught, the
     memory, the dismissals, the feedback, the decisions and the model file, and keeps categories
     and rules. `all` also deletes the rules and hands every transaction back to the engine.
- **Consequences:** A reader's filing is final until the reader changes it or resets. This
  supersedes the training clause of ADR-0016's amendment of 2026-08-14 ("trains on every
  categorised transaction"). What is filed automatically is ADR-0026's contract, which never holds
  back what the reader taught.
- **Addendum 2026-09-26 (#1589) — a "don't remember" filing does not train the model.** Decision 2
  says such a filing still trains the model. Since 25 September 2026 it does not: the local model
  trains on `is_manual_override` rows without `Transaction.memory_declined`, so a filing the reader
  declined to have remembered teaches neither the memory nor the model. Pinned by
  `backend/tests/test_dont_remember_is_kept.py`.

## ADR-0028 — No technical knobs for the reader

- **Date:** 2026-09-24 (recorded retroactively; applied since 21 September 2026) · **Status:**
  Accepted · **Applies to:** both
- **Context:** The categorisation settings had grown into a control panel for the engine. There
  was a stage order and a confidence threshold to set (`PUT /categorization/policy`), a retrain
  button, a queue of feedback to review, a queue of model suggestions, two maintenance buttons on
  two screens that each did half of one job, a workbench that sorted rows by confidence, and an
  inline prompt after every correction. Each one asked the reader to operate the machine rather
  than to say something about their money. The principle was applied case by case (#1291, #1313)
  and written down nowhere.
- **Decision:** **Balance decides how it works; the reader decides about their money.** The
  engine's parameters are constants the categorisation gate measures, not settings: the stage
  order, which no screen sets; the model's 0.65 confidence floor (`categorization_governance.py`);
  and the 98 % cut and the calibrated thresholds (ADR-0026). Maintenance is one button, the
  `recategorize` task, which runs memory, then retrain, then transfers, then categories (#1291).
  The policy, retrain and feedback endpoints, both review queues, the workbench and the inline rule
  prompt are gone.
- **Where it stops**, because a principle without a boundary gets applied to everything:
  - **Rules stay the reader's, written by hand** on the Rules page. A rule is a statement about the
    reader's money, not a setting of the engine, and it wins over everything the engine guesses
    (ADR-0027).
  - **What leaves the machine is the reader's choice.** The switch for proposals from an external
    model sits on the Filing page, which shows a line exactly as it would be sent before it is
    turned on (ADR-0029). That is a privacy decision, not a tuning knob.
  - **Resetting what Balance learned is the reader's** (ADR-0027).
  - **Operator settings are not the reader's surface.** `ML_AUTO_RETRAIN` in `backend/.env` still
    exists and `GET`/`PUT /system/config` still carry it, but no screen draws it. It describes how
    the host runs and is set by whoever runs it.
- **Consequences:** A new engine parameter is a constant with a measurement behind it, never a new
  setting. Surfacing one to the reader needs a question about their money that it answers, and a
  new entry that amends this one. The reader's questions go to one place (ADR-0030).
- **Addendum 2026-09-26 (#1589) — where `ML_AUTO_RETRAIN` is set.** The last point of "Where it
  stops" places it in `backend/.env`. It is one of the settings the app keeps in its own database
  (`backend/app/services/settings_store.py`): `PUT /system/config` stores it there, and a stored
  value wins over `backend/.env`, which counts only while nothing is stored. No screen draws it,
  so whoever runs the host sets it with that call, or in `.env` on an install that never stored
  one. The generated configuration reference marks it `app` and says in its row that no screen
  draws it.

## ADR-0029 — Category proposals from an external model are opt-in, sent once per counterparty, and never file

- **Date:** 2026-09-24 (recorded retroactively; the owner's decisions of 22 and 23 September 2026,
  #1303 and #1310) · **Status:** Accepted · **Applies to:** both
- **Context:** ADR-0004 keeps transaction rows on the box unless the reader explicitly enables
  otherwise, and ADR-0023 says categorisation runs on the server. An external model was measured
  as a second reader of the rows the engine is unsure of (#1314, with the prompt used since). What
  it calls certain was 97.0 % right on the DEV sample and 99.3 % on production, and 92.5 % of
  everything it answered was right. Using it means ledger text leaves the machine.
- **Decision:**
  1. **Off by default** (`CATEGORY_PROPOSALS_ENABLED`, false). The reader switches it on from the
     Filing settings page, which shows a line exactly as it would be sent before the switch is
     turned on. It also needs an Anthropic key.
  2. **What leaves the machine**, per counterparty: its name and one description line as the bank
     writes them, with payment metadata stripped and a person's name replaced by a code that is
     the same for the same person. It never sends a row's amount, date or balance, or an account
     number or IBAN, and what the bank wrote of them into the text is taken out as well; a bare
     number of up to four digits stays in the name, because nothing tells it from a shop's number
     (#1723). The category tree and the owner's filing rules go with it as the fixed instruction.
  3. **When:** from a nightly job, and once when the reader switches it on, once per counterparty. An answer is kept beside the database, and
     the counterparty is not asked again under the same prompt version. Requests hold at most 100
     items, because above that a model was measured inventing ids, and every answer is matched back
     to an id that was actually sent.
  4. **What it can do is propose.** A certain answer is the first proposal on the question screen
     (ADR-0030), and it can hold back the engine's own automatic filing when it names another
     category (ADR-0026). It never files a row, and it never holds back what the reader taught.
- **Consequences:** With the switch off nothing is sent and the veto reads nothing. With it on, the
  external-services catalogue lists the row, and `docs/rules/copilot.md` names this as the one
  place besides the copilot where ledger text reaches a model. ADR-0004's privacy default holds:
  nothing leaves until the reader turns it on.

## ADR-0030 — One question system: Balance asks about a counterparty once, in one place

- **Date:** 2026-09-24 (recorded retroactively; decided 23 September 2026, #1310 and #1313) ·
  **Status:** Accepted · **Applies to:** both
- **Context:** Balance used to ask about categories in several places, each in its own way. There
  was a rule prompt under a row after every correction, which climbed a ladder of a blanket rule,
  an amount-band pair or a split question. There was also a "Categorise" workbench, an envelope
  inbox of rows without an envelope, and a drawer line counting what waited. Once the engine files
  only what it measured at 98 % (ADR-0026), what it holds back has to be asked somewhere, and
  asking in several places would ask about the same row several ways.
- **Decision:**
  1. **One screen, `/questions`, and every door leads there:** the pill in the dashboard's month
     row, the Categorise button on Filing, and the drawer's "{n} questions about your spending" line. What waits is one predicate in
     `backend/app/services/questions.py`, and Settings' count uses it too, so the two numbers are
     one number.
  2. **One question per counterparty, never per row.** Rows are grouped by the memory's key and
     ranked by how many rows an answer files. The amount is shown and never ranks.
  3. **One answer files the whole group** through `POST /transactions/bulk-categorize` with
     `remember: true`, so the memory learns it and the next row of that counterparty is filed
     without asking.
  4. **The proposal comes from what is already known:** the engine's own held answer, and a certain
     answer from the external model when the reader switched it on (ADR-0029). "I don't know"
     closes a question for good; skipping does not.
  5. **The old ways of asking are gone** (#1313): the rule prompt and its service, the workbench,
     the envelope inbox and the drawer's "Waiting for a category" line. A rule is still written by
     hand on the Rules page (ADR-0028), and the selection bar still files what the reader ticked,
     because there the reader is acting, not being asked.
  6. **The numbers are computed, never copied.** A round's promise is computed from the questions
     in it. Its end states the share measured after the round, which is lower than promised when
     "I don't know" was the answer.
- **Consequences:** A new place that wants to ask about a category sends the reader to
  `/questions` instead of asking itself. The round and the closed questions live in
  `reader_preferences`, so they follow the database, not the browser.

## ADR-0031 — Whether a category is income is one column, `Category.kind`, and it follows the tree

- **Date:** 2026-09-24 (recorded retroactively; built 23 September 2026, #1042) · **Status:**
  Accepted · **Applies to:** both
- **Context:** Five places derived "is this an income category", each in its own way.
- **Decision:** `Category.kind` is `income` for `cat_income` and every category under it, and
  `expense` for everything else. It is never written by hand. A `before_flush` listener in
  `backend/app/models/category.py` sets it from where each new or moved category hangs, and walks
  down to the children of any category whose kind changed (#1347). The migration that added the
  column backfilled it from the tree the same way. Writers that bypass the ORM set it themselves:
  a migration, `backend/scripts/erase_instance.py`, a Core insert. The readers that
  `docs/rules/backend-architecture.md` lists ask the column instead of deriving the set.
- **Consequences:** Moving a category into or out of income changes its kind and its subtree's at
  the next flush, and every figure follows. `backend/tests/test_category_kind.py` checks the column
  against the tree after each writer, so a writer that forgets it fails there.

## ADR-0032 — One booking can leave the totals on its own: `Transaction.excluded_from_reports`

- **Date:** 2026-09-24 (recorded retroactively; built 23 September 2026, #604) · **Status:**
  Accepted · **Applies to:** both
- **Context:** A loan paid out onto a current account counted as income. The only way to keep one
  booking out of income, spending and cashflow was to create a category for it and exclude that
  category. ADR-0013's addendum of 2026-09-21 had just refused a second column and a second filter
  on every site for hiding a row.
- **Decision:** A boolean on the booking, `Transaction.excluded_from_reports` (expand-only, false
  by default), set and cleared from the row's menu with an undo. Saving a debt offers the incoming
  bookings that look like its payout, each with its own yes. The row keeps its account, its balance
  and its place in net worth, because the money moved. It leaves only the totals that honour a
  category's exclusion from cashflow: the cashflow filter behind the gauges, the spending pulse, the
  category trends, envelope spending, the report scopes and the list filter the gauges open. In
  `backend/app/services/report_scope.py` it is its own clause, so `for_own_transfers` never lifts it
  along with the category net.
- **Why a second column is acceptable here** (the question ADR-0013's refusal raises; that entry's
  addendum of 2026-09-24 points here): `duplicate_of_id` says a row is not there. It leaves
  balances, net worth, every total, detection and matching, and a site that missed a second column
  with the same meaning would move a balance. This flag says the opposite: the row is there and the
  money moved, but it is not a month's income or spending. Its readers are the ones that already
  filter on the category exclusion, and a reader that missed it would misstate a total, never a
  balance. Hiding a row still uses `duplicate_of_id` alone.
- **Consequences:** A new total that honours the category exclusion honours this flag beside it.
  An export does not carry the flag yet, which goes against ADR-0011's third constraint; the gap
  is tracked in #919.
- **Addendum 2026-09-26 (#1589) — the export carries the flag.** The gap above closed with #919 on
  25 September 2026: every transaction in the JSON data export (`GET /system/export/data`,
  `backend/app/services/data_export.py`) carries `excluded_from_reports`. The per-resource CSV
  export of transactions does not, as it leaves out the splits too.

## ADR-0033 — The off-host copy of the backups is encrypted, or it is not sent

- **Date:** 2026-09-24 (recorded retroactively; the owner's decision of 20 September 2026, #1124)
  · **Status:** Accepted · **Amends:** ADR-0007 · **Applies to:** self-hosted
- **Context:** ADR-0007 leaves the automated backups unencrypted at rest and relies on the host's
  permissions and sandbox. That protection ends at the host. `scripts/backup_offsite.sh` copies the
  latest daily snapshot, which is the database as it sits on disk with every transaction readable,
  to another machine. On somebody else's disk the host's protection counts for nothing.
- **Decision:** The copy that leaves the host goes to an rclone **crypt** remote, or it does not
  leave. The script checks the destination remote's type (`rclone listremotes --long`) and refuses
  anything else: a plain remote, a local path, or the rsync route (`BALANCE_BACKUP_RSYNC` without
  an rclone remote), which would send the database as it is. A refusal is recorded as `refused` and exits non-zero, so the unit fails
  visibly and the dashboard keeps saying there is no off-host copy. The crypt remote's passwords
  belong to the operator and live in the operator's rclone configuration. Balance does not hold
  them.
- **Alternatives considered:** keeping the rsync route beside rclone (refused, because it copies
  the file as it is).
- **Consequences:** The snapshots on the host and the database itself stay as ADR-0007 describes.
  ADR-0023's list of what is encrypted at rest gains a fourth artefact of a different kind (see its
  addendum). A restore from the off-host copy needs the crypt remote's passwords, so they have to
  be kept somewhere other than the host that might be lost. `backend/tests/test_backup_offsite_set.py`
  holds the script to the refusal.
- **Addendum 2026-10-02 (#1908, the owner's decision of 2 October 2026) — the off-host copies are
  kept 30 days.** Nothing pruned the destination, so something deleted in Balance stayed in every
  older off-host copy for good, and a Balance Cloud customer who has data erased could not be told
  when it leaves the backups. After each copy lands, the script deletes from the same crypt remote
  the copies whose name dates them the retention or more days back (`BALANCE_BACKUP_OFFSITE_RETAIN_DAYS`,
  30 by default, for self-hosters as well; `0` keeps every copy). The date is read from the name,
  as `backup_health` reads it. The newest copy and the one just sent always stay, so a daily
  snapshot that stopped cannot empty the destination. A failed prune keeps the new copy, leaves the
  stamp at `ok` (the copy did land) with the failure in its detail, and exits 1 so the unit's
  unit shows as failed; a delete that fails leaves that one copy, and the others past the
  retention still go. What a delete means is the storage's: one that keeps deleted files (B2
  without hard delete, a versioned bucket, a trash) keeps them past the retention, so the guide
  makes a storage that deletes for real a condition of the 30 days, and the provider of a Balance
  Cloud's off-site copy has to meet it. Removing an installation stops its prune with it: its
  copies there have to be deleted as well. `backend/tests/test_backup_offsite_retention.py` holds
  the script to it.
- **Addendum 2026-10-06 (#2081) — what leaves carries the recovery slot only.** The copies on the
  host are encrypted now (ADR-0007's amendment). The file sent is the newest daily copy with its
  recovery slot only, so the off-site copy and `.env` together still open nothing; the backend's own
  script makes it, run as the owner of the data, and root runs none of that user's code. A copy
  without a recovery slot is not sent (`no_recovery_key`, exit 1). Rclone crypt stays required: the
  off-site copy is now encrypted twice. `backend/tests/test_backup_offsite_set.py` holds it.
- **Addendum 2026-10-06 (#2081, part B) — never together with the key.** The recovery key is not
  kept with the off-site copy: the first-run screen, Settings → System and the runbook say to keep it
  in a password manager, not on the server and not in the cloud account the copy is in, and the
  advice to keep `.env` beside the backups is withdrawn. A new recovery key leaves the copies already
  sent on the old key until the retention removes them.

## ADR-0034 — Erasing an instance: an operator script that empties everything except what holds nothing of the owner's

- **Date:** 2026-09-24 (recorded retroactively; the owner's decision of 20 September 2026, option
  B, #919) · **Status:** Accepted · **Applies to:** both
- **Context:** Balance had no operation that removes a person's data. Deleting a bank account, a
  conversation or a remembered fact is not erasure. When self-hosted, deleting the box is erasure by
  construction. On a box somebody else runs, it is not.
- **Decision:** `backend/scripts/erase_instance.py`, an operator script with no screen and no
  endpoint, run at the owner's request.
  1. **Everything is emptied except what is named.** Every table is emptied except five, each kept
     for a stated reason: the schema revision, the public exchange rates, the engine's stage
     policy, and the landing page's waitlist and survey, which are other people's rows rather than
     the owner's. A table added later is erased by default, so
     forgetting to list it errs toward erasure.
  2. **Three tables are handled row by row.** `categories` returns to the shipped tree (ADR-0024)
     in its shipped state and loses every category the owner made. `merchants` and
     `merchant_aliases` keep the shipped dictionary and lose what the owner taught it, the same
     line the reset draws (ADR-0027).
  3. **The owner's files outside the database go too:** attachments, archived and shared reports,
     the daily database snapshots, the categorisation model trained on the owner's transactions,
     the external model's answers per counterparty, the legacy bank-session file with its imported
     copies, and the logs (a tracked `.gitkeep` stays); since #2022 also the statements an import
     stopped halfway left in `import-uploads` and the upload a restore stopped halfway left beside
     the database.
  4. **What the script cannot reach, it names.** Off-host copies of the snapshots are out of its
     reach (the script cannot see the rclone remote, ADR-0033), and so are the systemd journal,
     which only root can clear, and the instance's own secrets (`backend/.env`, its backups, the
     Enable Banking key), which the instance needs to start and which go with the host. The report
     says all three.
  5. **A dry run by default, with the services stopped.** The first run counts and changes
     nothing; `--yes-erase-everything` erases, after which the app starts at the setup wizard.
- **Alternatives considered:** an endpoint or a screen before launch (not chosen in the same
  decision: an operator script, no UI).
- **Consequences:** The four gaps the audit of 23 September found are closed (#919). The
  place-coordinates table is emptied: nothing ships a row into it, and every row was a place
  earlier versions looked up for the owner. The external model's answers file, keyed by
  counterparty, goes; so does the old bank-session file, which the next start would otherwise
  import into the emptied sessions table; and so do the logs.
  `backend/tests/test_erase_instance.py` holds the script to its lists.
- **Amended 2026-10-05 (#2080) — the waitlist's fingerprints and their key stay.** Six tables are
  kept: the fingerprints an unsubscribe from the waitlist leaves are other people's too. And
  `app_settings` is handled row by row: every row goes but the waitlist's sealed key, without which
  the kept fingerprints match nothing and an address that left could be added again.
- **Amended 2026-10-06 (#2145) — and the launch mail's date.** Every kept waitlist row goes 30 days
  after the launch mail, and that date is an `app_settings` row as well; erased, the rows the mail
  never reached stayed up to their 24 months. It is the waitlist's state, so it stays with the key.

## ADR-0035 — Passkeys and signed-in devices are listed one by one, and each can be removed

- **Date:** 2026-09-24 (recorded retroactively; decided 20–24 September 2026) · **Status:**
  Accepted · **Applies to:** both
- **Context:** Passkeys, sessions and the authenticator app could each be handled only all at once,
  or not from the app at all. Passkeys were wiped together, one device's session could only be
  ended by ending all of them, and a new authenticator app needed the host-side 2FA reset.
- **Decision:**
  1. **Passkeys are listed and deleted one at a time** (#1084, the owner's decision of
     20 September 2026: no name column, so nothing migrated). The list says which passkey belongs
     to this device, and whether a key lives on several devices or only on this one. It never shows
     the public key or the sign count. The wipe-all stays for *Reset & try again*.
  2. **Devices and sessions** (#1087): the live sessions, one row per device, with this device
     first. A device is named by browser family and platform, never by model. Its network is
     described (local or unknown) and the address is never shown. One row signs out on its own,
     and *Sign out everywhere* signs out all of them, this device included.
  3. **A new authenticator app, set up from the app** (#1235), behind the password and either the
     current code or a recovery code, which the use spends. Nothing is written until the first code
     from the new app verifies, and the old app keeps working until then.
  4. **Passkeys go with the sessions** (#1353, the owner's decision of 23 September 2026): *Sign
     out everywhere* and a new password also remove every passkey, because a passkey signs in on
     its own. The screens say so.
  5. **Adding a passkey asks for the password and the current code first** (#1353, the owner's
     decision of 24 September 2026), the same step-up that regenerating recovery codes asks for.
  6. **Deleting every passkey asks the same, and a failed registration deletes nothing** (#1583).
     The wipe-all of decision 1 stays for *Reset & try again*, behind the step-up of decision 5;
     the app no longer calls it when a registration fails, and says in a sentence when the device
     already holds one of the account's passkeys.
- **Consequences:** Every step-up shares the login's per-IP rate limit, and a step-up code works
  once. The login audit records passkeys added and deleted (one at a time or all at once),
  sign-out-everywhere and passkey logins. Decision 5 was taken before it was built, and is built
  since #1447. The tests are
  `backend/tests/test_passkeys_are_listed_and_deleted_one_at_a_time.py`,
  `backend/tests/test_devices_and_sessions.py`,
  `backend/tests/test_two_step_verification_is_re_enrolled_from_the_app.py`,
  `backend/tests/test_passkeys_go_with_the_sessions.py` and
  `backend/tests/test_deleting_every_passkey_asks_first.py`.

## ADR-0036 — A payment through a payment service is one spend: the service's row counts, the bank row that funds it is a transfer

- **Date:** 2026-09-24 · **Status:** Accepted — the funding window and the rule for a bank row filed
  by hand were provisional until the owner's count on production (#1395); measured 25 September 2026
- **Context:** A purchase paid through PayPal reaches the ledger twice when both PayPal and the bank
  are linked. The PayPal account books a debit to the shop; the bank books a debit of the same
  amount to "PayPal Europe S.a r.l. et Cie, S.C.A." a day or so later — the money that paid for it.
  Both are debits, and the transfer matcher's pair path joins a debit to a credit, so it could not
  join them; the bank row names PayPal's collection IBAN rather than an own account, so no other
  pass flagged it either. Counted on production on 23 September 2026 (counts only, rows hidden as
  duplicates left out): 141 PayPal debits and 5 PayPal credits, 1,033 bank debits and 22 bank
  credits that name PayPal, and not one row on either side flagged internal. 73 of the 141 PayPal
  debits have a bank debit within half a cent and three days that names PayPal; those 73 counted
  twice as spending on the dashboard, in reports and in envelopes.
- **Decision (owner, 23 and 24 September 2026, #1452):**
  - **The service's row is the spend.** It names the shop, and the category follows the shop. **The
    bank row that funds it is not spending:** it is flagged `is_internal_transfer`, the one flag
    every figure already honours, on the bank side only. Refunds are the mirror image: the credit
    on the service counts, the money it moves back to the bank does not.
  - **Which account is a payment service is a kind the reader chooses** on the account's card: a
    new value of `manual_account_kind`, `payment_service`. The column is free text, so there is no
    migration. The kind is the switch, not the account's name: the acceptance holds for every
    account of that kind.
  - **Pairing is on amount and date, over the household's own accounts, one to one, nearest date
    first**, refunds likewise. The pair path's two-day window is too narrow for it.
  - **A bank row paid to PayPal with no service row beside it stays spending.** The PayPal feed
    reaches back less far than the bank's (1,033 bank debits name PayPal against 141 PayPal
    debits), and an older payment is real spending whose shop the app cannot see.
  - **Not used:** a fixed "paid from" account, and the card's `settlement_iban` model. Registering
    PayPal's collection IBAN as an own account would flag every bank row paid to PayPal, the ones
    with nothing beside them as well, and turn a double count into a missing one.
- **Follows from it (derived when it was built; for the owner to confirm):**
  - **The link runs one way, and a link between two rows of one sign is a funding link.** The bank
    row names the service's row in `matched_transfer_id`; the service's row names nothing. Every
    pair the matcher or the reader makes joins a debit to a credit, so a same-sign link needs no
    column of its own, and the reconciliation reads the bank row as paired rather than as a loose
    leg.
  - **A funding flag comes down when its proof does.** The rest of the matcher never lowers a flag;
    here that would contradict the rule above. When the service's row is hidden as a duplicate,
    marked internal or left out of the totals, or its account stops being a linked payment service,
    the bank row is a bank row with nothing beside it: spending again, and back to the categoriser.
  - **Only a linked service proves anything.** A hand-kept account's rows are outside the cashflow
    scope, so taking its funding out as well would leave the purchase in no figure at all. The card
    offers the kind on linked accounts only.
  - **The same service must be named.** The bank row's counterparty must be a payment channel, and
    when the service account's name names a channel it must be that one: an account called PayPal
    is never funded by a Tikkie of the same amount. An account whose name names no channel is
    paired on the channel alone, because the kind is the reader's statement and the owner ruled
    that the name does not decide.
- **Provisional until the count:**
  - **The window is three days either way**, the window the owner's count used. The window that
    finds the 73 pairs without a false link is measured on production, and the constant follows it.
  - **Measured, 25 September 2026: four days.** The owner's count on production, read-only: one
    linked PayPal account; PayPal debits with a funding bank debit at 0-7 days apart: 0, 13, 60, 73,
    94, 96, 96, 96; bank rows beside two PayPal rows: 0, 2, 4, 5, 5, 6, 6, 6. Four days pairs 21 more
    than three (a purchase on a Friday funded on the Monday or Tuesday) with no more ambiguity; five
    adds two and one more ambiguous row. The owner chose four. None of the 73 has a PayPal or bank
    row filed by hand, so the standing rule below leaves no pair out, and it stays without a
    migration.
  - **A bank row filed or marked by hand is not paired**, which is the matcher's standing rule. The
    working rule was that a category alone does not block the pairing. For the service's row that
    holds: the row is only read, so a category the reader chose on it stands and the pairing goes
    ahead. For the bank row it cannot be built without a new column: the reader's refusal of a
    funding flag and a category chosen by hand leave the same row behind, so the pass would put
    the flag back after every refusal. The owner counts how many of the 73 bank rows are filed by
    hand before this is decided.
  - **Not built:** suggesting the kind when a bank is linked, from the connection's bank name. That
    lives in the guarded sync flow and comes separately.
- **Consequences:** The funding row is filed under `cat_internal` by the categoriser's first layer
  on its next run, replacing the shop category the payment-channel lookup gave it; the help says
  why the row reads as a transfer. The dashboard, report and envelope filters need no change: they
  already leave out a row flagged internal. A payment service is spendable money like a checking
  account (Safe to spend, budget money, the cash line of the balance statement), and it raises no
  low-balance warning, because its balance is zero on an ordinary day. Pinned by
  `backend/tests/test_transfer_matcher_payment_service.py`.

## ADR-0037 — A card's monthly payment is a transfer only beside the card's own row of it

- **Date:** 2026-09-25 · **Status:** Accepted. It was provisional until the owner's count on
  production (#1553); #1553 closed on 26 September 2026 with #1605, and the window and the rules
  below stand as built (see *No longer provisional* below) · **Amends:** the settlement IBAN of
  #410 · **Applies to:** both
- **Context:** Since #410 a card can carry the issuer's collection IBAN (`Account.settlement_iban`).
  With it set, the monthly payment from the current account to the issuer left every figure in two
  ways. The matcher flagged it internal: paired with the card's own row of it, or one-sided when the
  card had no such row. And both cashflow filters counted the settlement IBAN among the household's
  own IBANs, which kept the payment out even without a flag. On a card whose own rows are not in
  Balance, that month's card spending then showed nowhere. The ICS statement reader (#1552) brings a
  card's rows in, and "like PayPal" (ADR-0036) could mean either of two things for the payment:
  (a) a transfer only when the card's row of it is there, or (b) always a transfer once the IBAN
  is known.
- **Decision (owner, 25 September 2026, #1553): (a).**
  - **The purchases on the card are the spending.** The payment that settles them is a transfer
    only when the card holds its own row of it: a credit of the same amount within
    `MONEY_EPSILON`, in the same currency, booked within the window either way. The two rows are
    paired both ways, like any transfer between own accounts.
  - **Without that row the payment is spending**, as a bank row to PayPal with nothing beside it is
    (ADR-0036). The figures never lose a month of card spending.
  - **The one-sided pass skips a payment to a settlement IBAN.**
- **Follows from it (derived when it was built; for the owner to confirm):**
  - **A flag the one-sided pass left comes down.** A payment it flagged before (internal, not
    paired, not marked by the reader, not hidden) is spending under the rule above, so the matcher
    lowers it on its next run and hands its `cat_internal` back to the categoriser. It lowers before
    the pair path, so a payment whose card row is there pairs in the same run. A row the reader
    marked keeps its mark, and a paired row keeps its pair.
  - **The settlement IBAN leaves the own-IBAN list** (`own_account_ibans.own_iban_select`), which
    the dashboard, the reports and the envelopes share. Only the pair's flag keeps the payment out.
  - **The window is four days either way** (a constant in `transfer_matcher`), not the pair window's
    two. The issuer's statement announces the collection for "around" a date, and on the owner's
    statements the card booked it the day after; a date on a Friday puts the card's row on the
    Monday, three days on.
  - **A settlement IBAN reaches every card that carries it.** Two cards from one issuer share one,
    and the payment is now paired or spending, so the first card alone would leave the other card's
    payment beside its purchases. An IBAN of an account the household holds is never read as a
    settlement IBAN.
  - **A hand-kept card pairs like a linked one**, which is what the matcher already did. ADR-0036
    pairs only a linked service, because a hand-kept account's rows are outside the dashboard's and
    the reports' scope. For a hand-kept card whose rows are imported that choice is open: pairing
    leaves the dashboard without the month's card spending and the envelopes right; not pairing
    counts it once on the dashboard and twice in the envelopes. It stays as it was until the owner
    decides whether an imported card's rows join the cashflow scope.
- **No longer provisional (#1553 closed, 26 September 2026).** This bullet held the decision until
  the owner's count, read-only on a copy of production: the cards with a settlement IBAN, and the
  payments to one by flag, link and hand mark, because a card with a settlement IBAN and no rows
  of its own has its payments counted as spending again and a payment flagged on its own comes
  down. #1553 was closed by #1605, which built the proposed settlement IBAN (the amendment below);
  no count is recorded on it, and the four-day window and the rules derived above stand as
  built. The window follows the days between a payment and the card's row of it once a card's
  rows are in.
- **Not built here:** ICS's creditor ID on the SEPA collection as a second key.
- **Amended 2026-09-25 (#1552, #1553) — the ICS customer number and the proposed settlement
  IBAN.** The owner's decisions of 25 September 2026: an ICS statement names its card by the
  customer number, which a hand-kept card made from it carries where an IBAN goes; the transfer
  matcher's text fallback skips a card's identifier that is no IBAN, so that number in a
  description never makes a transfer (a card's name in the text still can, as before). The
  import's done panel offers the IBAN in the statement header to a card without a settlement IBAN,
  and only the reader's press sets it.
- **Consequences:** A month whose card row is missing, or falls outside the window, counts the
  purchases and the payment, and nothing says so yet: the `card_settlement_unknown` alert fires only
  while the IBAN is unset. Pinned by `backend/tests/test_transfer_matcher_card_settlement.py`; the
  #595 tripwire in `backend/tests/test_card_settlement_iban.py` now asserts the payment as spending.

## ADR-0038 — Net worth in the past is calculated from dated facts; a stored snapshot stays a measurement

- **Date:** 2026-09-25 · **Status:** Accepted — the owner's decision of 25 September 2026 (#1559);
  lands after the owner's counts on a copy of DEV and of production · **Supersedes:** the note in
  `backend/app/main.py` ("A missing net-worth day is left missing") for reading a past day; it
  stands for writing one · **Applies to:** both
- **Context:** Net worth for a past day came only from the stored daily snapshots, and
  `record_net_worth_snapshot` writes today only. Before the first snapshot there was no net worth:
  the reader answered with the earliest snapshot under its own date, so a year paged back to
  showed a figure from months later, on a young install a 0. The note in `main.py` ruled a
  reconstruction out because only the accounts had a stream of dated changes. Assets and debts have
  had a dated history since #1089 (`manual_asset_valuations.as_of`), and investments have
  `investment_snapshots`. A component entered after a snapshot day was also missing from that
  day's figure when its value on it was known: a house typed in with a valuation from 2020 counted
  from the day it was typed.
- **Decision:**
  - **A component counts from the first day Balance knows its value.** Before that day it does not
    count, and the figure names the legs it could not count yet.
  - **Known on day D**, active components only, as the live figure counts them: an account is its
    balance now minus the bookings after D that moved it (`duplicate_pairs.moved_its_balance`),
    the balance through `card_balance.measured`. One rule holds for every account, linked or
    hand-kept, with bookings or without (#1559): it is known from the first of its first booking
    and, when the balance is the reader's, the day it was stated for (its creation, or
    `balance_as_of` when that is earlier). With neither, it is known from the first day its balance
    was measured (its first daily row in `account_balance_snapshots` written on that day itself,
    not one the backfill filled in later), else from its creation. A bank's `balance_as_of` is not
    one of these days, because every sync stamps it with today. An asset or a debt is its last
    valuation on or before D, known from the first; an investment is its last
    `investment_snapshots` value on or before D, known from the first, and a holding with none
    has its own figure as its one dated value, on the day `last_valued` names (#1559); a crypto
    wallet has no history and counts only inside a stored snapshot.
  - **A booking in another currency than its account's ends every walk back from a balance**
    (#1559): this one, the sparkline's backfill (`sync_service.backfill_account_balance_snapshots`)
    and the transaction list's running balance (`account_balances.running_balances`). What it
    moved in the account's own currency was the bank's rate of its day, which is not on file:
    taken off raw it adds two currencies, and at today's rate it carries the rate's drift into
    every earlier day. So nothing beyond it gets a figure (the account is not known before it
    here, the backfill writes no day before it, the list withholds every older row), and what lies
    on this side of it keeps its figure.
  - **Three cases for a past day.** A day with a stored snapshot is that snapshot plus the late
    entry: each component created after that day whose value on it was known (a debt subtracts).
    A day before the first snapshot is calculated in full and marked computed. A day in a gap
    between snapshots is the last snapshot before it, with that snapshot's date. Today and later
    stay the live figure.
  - **One module answers for every reader:** `backend/app/services/net_worth_history.py`, a pure
    function over the rows and a loader. `_dashboard_helpers._net_worth_as_of_in_base` (and through it the
    summary, the forecast and the copilot), `/dashboard/networth`,
    `/dashboard/net-worth-history`, Insights, the report builder's `net_worth_history` and the
    copilot's net-worth chart read it. The entry marker (`net_worth_entries`) follows the series:
    a component enters on the first point that counts it (`entry_day`): its first known day when
    that comes before the first snapshot, otherwise the first snapshot that holds it.
  - **The answer says how it was reached:** `computed` on every point, `net_worth_computed` and
    `net_worth_unknown_legs` on the summary.
  - **A calculated day is never stored.** Nothing writes a past day, because `NetWorthSnapshot` has
    no provenance column and a written figure would read as a measurement forever after.
  - **Money stays Float** (ADR-0003): no rounding is added, every amount is converted per currency
    at the rate of the day it is valued on (today's rate until #1688, see the amendment of
    28 September 2026 below), and a missing rate or an unverified card withholds the day as it
    withholds the live figure.
- **Limits:**
  - Bookings before the bank's window do not exist, so an account counts from its first booking;
    importing an older statement moves that day back.
  - A valuation corrected after a snapshot was taken does not change that snapshot. The late entry
    covers only components created after it.
  - A past day used today's exchange rates, as the live figure does, until #1688: it now uses the
    rates of that day (the amendment of 28 September 2026 below).
  - A hand-kept account follows the one rule for accounts. What the one-sided transfer pass moved
    into it is walked back with the bank row that moved it (`moved_manual_account_id`), so that
    money counts once on every day. A restatement moves `balance_as_of` on but not the day the
    account is known from, so it no longer takes the account out of the days before it; it has no
    dated row, though, so every calculated day before it reads the restated balance, less what the
    rows after that day moved (#1559). The adjustment log is not walked back: a restatement that
    catches the balance up with statement rows imported since would take those rows off twice.
  - An account without bookings is its balance now on every day it is known: a balance that moved
    with none (a loan the bank amortises, interest typed in) reads today's level back to the day
    it is known from.
  - A daily row does not start a linked account that has bookings, even when it is older than the
    first of them: a reload can drop the bookings before the bank's window, and a walk across that
    gap would read the balance as flat. Such an account counts from its first booking.
  - An investment valued only by hand has one dated value. Typing a new figure moves
    `last_valued` on, and with it the first day the holding counts on a calculated day.
  - An account with a booking in another currency than its own is not known on a calculated day
    before the newest one, and the figure names `account` among the legs it could not count yet.
    A past month's Ready to assign (`budget_rollover`) converted each currency's bookings at
    today's rate until #1743 (the amendment of 29 September 2026 below).
  - Switching a component off has no date, so it leaves every calculated day as well; it stays
    inside the stored snapshots taken while it was on, and enters the series with the first of
    them.
  - Late is by calendar day. A component typed in on a snapshot's own day, after that day's
    snapshot was written, is in neither: not measured, and not late. It counts from the next one.
  - A part that replaces one a stored snapshot already held counts twice on each stored day that
    measured the old one and on which the new one's value is known, whatever its leg (#1634): an
    account (the same bank linked again under a new id, a hand-kept account re-created), an asset,
    a debt or an investment, deleted or switched off and entered again with values that reach back
    before that day (a pension read in again from the same UPO file carries the file's dates). The
    late entry adds every part created after the day, and nothing tells it that the new part was
    measured already: a snapshot is one number that does not say which parts it held, a deletion
    leaves no row and a switch-off no date. A dated record of a deletion or a switch-off, or asking
    on entry whether a new part replaces an old one, would close this. Neither is built: the probes
    on a copy of production (26 September 2026) found no double count. Pinned by
    `backend/tests/test_net_worth_history_limits.py`.
  - A mirror, the same money under two rows that both exist (a holding entered as an investment
    beside the linked broker account that carries it, a mortgage entered as a debt beside the
    linked loan account), counts twice in the live figure already. When one of the two was entered
    after a stored day on which its value was known, the late entry repeats that on the stored day.
    The same probes found no mirror.
- **Consequences:** The "as of" stand-in on the Vermogen card is gone; a calculated figure carries
  a caption, in the form the amendment below gives it. The demo's holdings are dated to its first
  month, because its forty months of snapshots are written in one go. Whether
  `net_worth_history.py` joins the money STOP list is the owner's call. Pinned by
  `backend/tests/test_net_worth_history.py`,
  `backend/tests/test_a_walk_stops_at_a_booking_in_another_currency.py`,
  `backend/tests/test_transaction_list_running_balance.py` and
  `frontend/src/components/dashboard/kpi-computed-net-worth.test.tsx`.
- **Amended 2026-09-26 (#1559) — how a figure from the past looks, the designer's answer of
  26 September 2026.** A calculated figure keeps its caption where it stands, with a middle dot
  before the legs not known yet (*Calculated from bookings and valuations · not known yet:
  accounts*) and nothing from the dot on when every leg was known; the amount carries no mark. The
  line in the drawer and in the resting spark is dotted over its calculated points, in the same
  colour and width, and solid from the first measured point; the fill under it is unchanged. A
  stored day that a late entry completed says so on the figure's panel: the figure for that date,
  plus what was entered later. `resolve` reports it as `late_entry` and the summary as
  `net_worth_late_entry`; no amount changes. A stored day without one keeps the recorded sentence,
  which is then true, and a calculated day shows the caption. The limit that said a stored day
  with a late entry was still labelled a recorded figure is lifted. Pinned further by
  `frontend/src/components/dashboard/net-worth-trend-calculated.test.tsx`.
- **Amended 2026-09-27 (#1635) — the bank's own figures correct the walk of an account whose
  balance the bank states.** The probes on a copy of production (26 September 2026) found the walk
  of five linked accounts off their own daily rows: by a fixed offset, what today's balance holds
  beyond the bookings; by one that grows back in time, bookings missing or doubled since; and on
  one account whose balance at the bank never moved while its bookings came in. The owner's
  decision of 27 September 2026 takes parts 1 and 2 of the proposal there; part 3, the booked
  balance before the available one, is #1612. Both apply to every balance the bank states: its
  answer to `/balances` (`balance_source` `provider`), or the running balance of its newest
  booking when that answer had none (`transactions`). Every other account is walked as above.
  - **From the bank's oldest running balance.** On and before the oldest booking that carries the
    balance the bank left after it (`balance_after_transaction`, in the four spellings
    `sync_extractors` reads), not pending, alone on its day among the rows `moved_its_balance`
    keeps and in the account's own currency, the account is that balance minus the bookings after
    the day up to it; after it, the walk from today stands. What today's balance holds that the
    bookings never explain then stays after that booking instead of reaching every earlier year.
    A day with two bookings has no closing balance of its own, since their order is not known,
    and never anchors. Neither does a running balance the sign rule refuses, nor any on an account
    whose balance today it refuses (#410), so a figure withheld now stays withheld on every day.
    The one-day read sums what was booked after the anchor apart, so a booking in another currency
    there still ends the walk, and the two reads agree.
  - **Not walked when the bank's balance does not follow its bookings.** When the account's daily
    rows written on their own day (not filled in afterwards) stood still around more than half the
    days its walked bookings moved it, over at least five such days, its bookings are not taken
    off: it counts its stated balance on every day it is known, from the same day as before.
    Around a booking day means from three days before it to the day after, every such row the
    same, because a bank may move its balance before the booking date (a card payment held at the
    till) or after it (a booking posted after that day's last sync). Walking such an account back
    put the money its bookings moved into days on which the bank never showed it.
  - **Limits:** a bank that sends no running balance leaves the walk from today in place. Between
    the anchor and today that walk still carries what today's balance holds beyond the bookings,
    so the line steps by that difference on the day after the anchor. The stand-still test reads
    only the daily rows there are, and its verdict holds for every past day alike; a bank that
    moves its balance more than a day after the booking date on most days reads as standing
    still. The sparkline's backfill and the transaction list's running balance, the other two
    walks above, still start from today's balance. Both answers are worked out again on every
    read and never stored. Pinned by `backend/tests/test_net_worth_history.py`.
- **Amended 2026-09-27 (#1635) — every day from the next balance the bank sent.** The owner's
  second answer of 27 September 2026 widens the first sub-bullet above. Every booking that meets
  the rules there anchors, not only the oldest: it carries the balance the bank left after it, is
  not pending, is alone on its day, is in the account's own currency, and neither it nor the
  account's balance today is refused by the sign rule (#410). A day is walked back from the first
  anchor on or after it, over the bookings between the two, and only a day after the newest
  anchor from today's balance. What today's balance holds beyond the bookings now stays after the
  newest anchor instead of reaching back to the oldest, and where two of the bank's figures agree
  with the bookings between them the line runs on across the older one without a step. The
  stand-still rule is unchanged. The one-day read sums what was booked after the first anchor on
  or after its day apart, as before, so the two reads still agree. The limit above that the line
  steps on the day after the anchor now holds for the newest anchor only; after an older one it
  steps only by what two of the bank's figures hold beyond the bookings between them, a booking
  missing or doubled there. The anchors are read from the payload fields they need, in SQL, since
  an account can carry a running balance on most of its bookings. Pinned by
  `backend/tests/test_net_worth_history.py`.
- **Amended 2026-09-28 (#1688, landed in #1693) — a past day at that day's rates.** A calculated
  day, and each late entry on a stored one, converts every amount at the rates as they stood on
  that day: per currency the last ECB publication on or before it (`fx.rates_on`, and
  `net_worth_history.rates_as_of` over the history read once, held to one answer by a parity
  test), and the rate stored now for a currency the history does not reach back to. A stored
  snapshot is a EUR total and is not converted again. This replaces "today's rate" in the
  Money-stays-Float bullet and in the limits above; the live figure and everything outside these
  walks still convert at the latest rate (a past month's Ready to assign did too, until #1743).
  Pinned by `backend/tests/test_net_worth_at_its_days_rate.py`.
- **Amended 2026-09-29 (#1743, points 1 and 3; #1728 merged into it) — one balance for one past
  day.**
  - **A row the bank has not booked moves nothing.** `moved_its_balance` leaves out a row whose
    status is pending or on hold (`same_booking.is_pending`), standing or hidden, in every walk:
    the balance the sync stores is the booked one (#1612), and such a row is not in it. Walked
    back, it moved every earlier day by its amount.
  - **Ready to assign reads these walks.** A past day's accounts total is the sum of the same
    accounts' walks (`Holding.walked_on`, into the installation's base since #1849), less the
    tracking kinds, at that day's quotes: the
    bank's own figures anchor it as they anchor net worth (#1635), and a dollar balance is valued
    at the rate of its day, not today's (#1728). A day before an account is known, where net worth
    leaves the account out, still takes its walk back over the rows on file, as the budget always
    did: a pool withheld or shrunk because an account was linked later would move an old month
    for no reason in the money.
  - **Limits:** before an account is known, Ready to assign converts a booking in another currency
    than the account's at the day's rate, not at the rate of the booking's own day. Point 2 of
    #1743, taking an account the reader hid out of the stored days that still held it, waits for
    a `hidden_on` column in the migration of its point 4: nothing on file says on which day an
    account was hidden, so a stored day cannot be told to hold it or not. (Built: the amendment
    of 1 October 2026 below.)
  Pinned by `backend/tests/test_a_walk_skips_a_pending_row.py` and
  `backend/tests/test_ready_to_assign_reads_the_net_worth_history.py`.
- **Amended 2026-10-01 (#1743, point 2) — an account hidden since leaves the stored days that
  held it.** A stored snapshot is a total of the accounts the totals counted that night, and every
  figure since the reader hid an account leaves it out (#1621): a stored day of 20,000 beside a
  live 15,000 read as a loss of the 5,000 hidden. The hide now records its local day
  (`accounts.hidden_on`, migration `ed9f2d47b0b5`), and while the account is hidden a stored day
  before it is read less the account's walk on that day, the value a calculated day would give
  it, so the stored row is still never rewritten. The nightly snapshot (23:55) of the hide day
  itself is written after the hide and never held it: it is read as stored. Such an account is
  then in no point of the series, so it marks no entry either (`entries`). A hidden account whose
  value that day cannot be stated (a card whose sign was never established, a currency with no
  rate) is not taken off: it stays in the day as measured and withholds nothing, as an account
  that counts nowhere must not. A day an account was taken off is no longer the figure recorded on
  that date, so the summary says so (`net_worth_less_hidden`) and the figure's panel names it
  (`figures.recordedLessHidden`; the wording is ours, for the designer to confirm).
  - **Only the first hide has a day.** A restore keeps it and a second hide writes none: with the
    later day, an account hidden, restored and hidden again was taken off the stored days of its
    first hidden spell too, which never held it, so days that read right read wrong. The days from
    the first hide on are read as written. A restore from a hide made before the column writes a
    mark for "hidden on a day not on file" (the earliest date there is), so its second hide takes it
    off no stored day either. (Replaced: the amendment of 4 October 2026 below keeps every period.)
  - **Limits:** an account hidden before the column has no day on file and stays inside the
    stored days, as before. So does one whose walk does not know it on that day (a booking in
    another currency after it), and then it still marks its entry. A day it held while it was
    restored between two hides keeps it, as before #1743 (lifted by the amendment of 4 October
    2026 below). A component switched off (an asset, an investment, a wallet) still has no date and
    stays inside the snapshots taken while it was on.
  Pinned by `backend/tests/test_a_hidden_account_leaves_the_stored_days.py`.
- **Amended 2026-10-04 (#1974) — every period an account counted in no total is kept.** Only the
  first hide had a day, so an account hidden, restored and hidden again stayed inside the stored
  days written while it counted again, and the change over such a day read as a loss nobody made;
  an account switched off had no day at all. Moving the one day to the last hide would not do:
  the stored days of the earlier period, written without the account, would lose it a second
  time. So every period an account counts in no total, hidden by the reader or switched off
  (`Account.counts_in_totals`), is kept in `account_hide_periods` (migration `77dbe0b419fe`): the
  local day it left and the day it counted again, none while it still counts in none. One write
  point opens and closes them on the flush that changes either flag, whoever writes it: the hide,
  the delete of a linked account, a switch-off, the sync's `is_active`
  (`app/models/account_hide_period.py`). While an account counts in none and its period is open,
  a stored day it counted in, from its creation on and inside no period, is read less its walk on
  that day, as in the amendment above. A day's snapshot is written at 23:55, so a period holds the
  day it began and not the day it ended. A switched-off account now enters the series nowhere
  either, on the same terms as a hidden one (`entries`).
  - **What carries over.** The migration makes an open period of an account hidden now on a day on
    file, and a period up to the migration's own day of one restored since: nothing kept the day
    it came back, so its stored days up to the update are read as written, as they were.
    `accounts.hidden_on` is still written, for the code before this one that a code-only rollback
    puts back, and read by nothing here.
  - **A start nothing kept.** An account out since a day not on file (hidden before the column of
    1 October, hidden again after a restore from such a hide, or switched off before this change)
    has no open period and is taken off no stored day, as before. Its return writes a period from
    the mark for a day not on file: the stored days before the return are read as written, and the
    account still marks its entry there; once it leaves again, it comes off the days after it.
  - **Limits:** the days a legacy account spent restored before the update keep it. A Core
    `UPDATE` of either flag passes no flush and opens no period; nothing writes one today. The
    figure's panel said "less the accounts you have hidden since" for a switched-off account as
    well: the app offers only the hide, and a switch-off comes from the API or the sync. Since
    #2130 it names both, "without the accounts that have since been hidden or are no longer active".
  Pinned by `backend/tests/test_a_hidden_account_leaves_the_stored_days.py` and
  `backend/tests/test_migration_account_hide_periods.py`.
- **Amended 2026-11-14 (#2826, APP-16) — a past month's pool is one sum at one rate.** Ready to
  assign is the accounts less the envelopes, and the envelopes come from the board's walk at one
  conversion. Valued at the day's quotes (#1728, the amendment of 29 September above), the accounts
  term held a foreign spend at that month's rate while the envelope beside it held the same spend
  at the board's: a dollar purchase moved the pool with the rate alone. The pool still walks the
  same balances as the net-worth history, and now values them at the board's conversion, an
  answer #1728 left open (it asked for the booking day's rate or a record that today's is meant). Net worth on a past day keeps its
  own day's quotes (#1688): that figure is the day's worth, not one term of the board's sum.
  Pinned by `backend/tests/test_a_past_months_pool_values_one_spend_at_one_rate.py` and
  `backend/tests/test_ready_to_assign_reads_the_net_worth_history.py`.

## ADR-0039 — A named API key goes with the sessions, and one is made only in a signed-in session behind a step-up

- **Date:** 2026-09-26 · **Status:** Accepted — the owner's decision of 26 September 2026 (#1584)
  · **Applies to:** both
- **Context:** A named API key signs in on its own, without the password or a code, and it
  outlived everything that ends a way in. *Sign out everywhere*, a new password and the host-side
  2FA reset took the sessions and the passkeys (ADR-0035, decision 4) and left every key working.
  An open session alone could make a new key, and so could the machine `API_TOKEN` and a named key
  with the `admin` scope. Neither making nor deleting a key was written to the login audit.
- **Decision** (the owner: "build your advice"):
  1. **Sign out everywhere, a new password and `scripts/reset_2fa.py` switch every key off.** The
     row stays, `is_active` false, drawn *Revoked* in the list, so a script that still sends the
     key can be traced to it. Its name stays taken until the reader deletes it.
  2. **A key is made only in a signed-in session, after the password and the current code**, the
     step-up a new passkey asks for (ADR-0035, decision 5): the login's per-IP rate limit, the code
     accepted once. The machine `API_TOKEN` cannot answer a step-up, so it makes no key, before
     setup or after; neither does a named key. Before setup there is no account to ask.
  3. **The login audit records `api_key_created`, `api_key_create_refused` and
     `api_key_deleted`.**
- **Consequences:** A refused step-up answers 403 where the passkey's answers 401. `/apikeys` is
  called through the frontend's own request layer, which reads a 401 as an ended session and
  shows the sign-in screen. A script that made its own keys with the machine token or an admin key
  now gets a 403; its key is made in Settings. After signing out everywhere the reader makes new
  keys for the scripts that still need one, deleting a revoked row first when the new key should
  carry its name. Pinned by `backend/tests/test_api_keys_go_with_the_sessions.py`,
  `backend/tests/test_reset_2fa.py`,
  `frontend/src/components/auth/api-key-step-up-panel.test.tsx` and
  `frontend/src/components/settings/sections/api-keys.test.tsx`.
- **Note, 2026-09-28 (#1731):** the `admin` key named above reached `/apikeys` only on an
  instance without an `API_TOKEN`. Once one is set, and production requires it, the router's
  `require_api_token` admits a session or the machine token alone, so the `admin` scope grants
  nothing on a production install (`rules/security.md`, *Named API keys*).
- **Note, 2026-10-04 (#1993):** one exception to the note above. `POST /simplefin/connect` and
  `DELETE /simplefin` now ask a named key for `admin` (a `write` key could swap the bank feed or cut
  it), and neither sits behind `require_api_token`, so on a production install an `admin` key
  reaches those two routes and nothing else. Pinned by
  `backend/tests/test_api_key_scope_follows_the_route.py`.

## ADR-0040 — The public demo has keys of its own and no way out

- **Date:** 2026-09-26 · **Status:** Accepted — the owner's decision of 26 September 2026 (#1636)
  · **Supersedes:** the deferral of #1117's second part in `rules/deferred-issues.md` ·
  **Applies to:** self-hosted
- **Context:** The demo subprocess lets every visitor in (`enforce_auth`), and it started from the
  operator's environment and read the operator's `backend/.env`, since `Settings` reads that file
  by its path. #1117 closed its bank surface and deferred the rest for want of a certificate on the
  demo host. An audit then found what needs none: a visitor could make the box send requests into
  its own network through an Apprise channel and its test or `/assistant/models`, push with the
  operator's VAPID key, fill the data directory through report shares, and sign a login challenge
  the real instance accepted, because both processes held one `SECRET_KEY`.
- **Decision:** The demo subprocess starts from an environment of its own: an empty env file, its
  own data directory, a `SECRET_KEY` new at every start, a machine token derived from the
  operator's, of the operator's process only what a process needs to start, and of its settings
  only the environment, the CORS origins and the trusted proxies. Everything that reaches outside
  is closed there with a 404, as `/system` and `/sync` are: every route that sends something out
  or stores an address to send to, and every job that sends or fetches. Reads stay, so the seeded
  screens still draw.
- **Consequences:** A token or a ciphertext made in the demo means nothing on the real instance,
  and nothing a visitor does makes the box talk to anyone. The Settings topics whose acts are
  closed there (Crypto wallets, Notifications, Notification channels and Assistant) are
  demo-locked in `frontend/src/components/settings/registry.ts` (`demoLocked`), so a visitor meets
  the lock notice rather than the 404; the report builder's share by mail and the report
  schedules sit outside Settings, still offer their acts, and answer the 404. The demo shares the
  service user and the disk, and the demo frontend still starts from the operator's environment:
  this closes the application's paths, not a compromised process. The boundary, route by route, is in
  `rules/security.md`; `backend/tests/test_the_demo_talks_to_no_one.py`.

## ADR-0041 — Insights takes the reports page's place: one month, findings about categories, and a "Why?" that is off by default

- **Date:** 2026-09-26 (recorded retroactively; the designer's brief of 25 September 2026, built
  the same night) · **Status:** Accepted · **Applies to:** both
- **Context:** The reports page held tabs of charts over a free period beside the report builder.
  The designer's brief of 25 September 2026 asked for one page that says what stood out in a
  month, and for a way to have a finding explained in words. A page like that can grow sums and a
  scope of its own that disagree with the dashboard, and an explanation can send the payments
  behind a finding to a model.
- **Decision:**
  1. **One page, one month.** `/insights` has no tabs and asks the server for one calendar month
     (`GET /api/v1/insights/month`). The old addresses redirect to it permanently, the report
     builder moved unchanged to `/insights/builder`, and the phone keeps its reports screen until
     its own design exists.
     *Note, 28 September 2026 (#1747): this describes the page as built on 26 September.* It
     reads across years since: every earlier year in Over the years (#1666), All at once over the
     whole ledger (#1667) and Where the money goes over the years
     (`GET /api/v1/insights/years`, #1663). Earlier years are shown in the prices of the shown
     year through the consumer price index that ships with Balance
     (`backend/app/services/price_index.py`, the Netherlands only). No ADR records the years or the
     price index; their rules are under Insights in `rules/dashboard-and-features.md`.
  2. **The dashboard's count.** The page counts the dashboard's cashflow scope, reads each
     category's series from `money_agg`, and works out every sum, mean and percentage on the
     server (`backend/app/services/insights_page.py`); the page only formats and positions.
  3. **Findings about categories, never about a transaction.** The findings are pure functions in
     `backend/app/services/insights.py` over category totals: furthest above and below the
     normal, a streak, the share of income kept, and none before three observed months. A trip is
     read from the country a bank writes on a card payment and is never guessed.
  4. **"Why?" is opt-in.** It shows under a finding only with `ASSISTANT_INSIGHTS` on (off by
     default) and a provider set, and the route refuses otherwise. The server recomputes the
     finding from the month and its number, so the client cannot hand the provider a figure. The
     provider receives the category's name, the finding's figures and a trip as its country, days
     and number of payments, never its dates; the merchants and the largest payment behind the
     finding only with `ASSISTANT_SHARE_TRANSACTIONS` on. A cloud call spends the digest's daily
     budget, `ASSISTANT_DIGEST_DAILY_CALL_CAP`.
- **Consequences:** A month's spending on Insights is the Expenses figure the dashboard shows for
  the same days. The trip's country is part of what leaves the box with "Why?", and Settings →
  External services says so (#1589). Pinned by `backend/tests/test_insights_page.py`,
  `backend/tests/test_insights_category_level.py` and `backend/tests/test_insight_why.py`.

## ADR-0042 — The live service does not start from a development branch

- **Date:** 2026-09-26 (recorded retroactively; the owner's decision of 24 September 2026, #1362)
  · **Status:** Accepted · **Applies to:** self-hosted
- **Context:** The backend unit migrates the database on every start (`scripts.init_db`), from
  whatever the tree under it holds, and starts again after a crash. Where the checkout that serves
  the app is also used for development, that tree can be on a feature branch: a restart then moved
  the live ledger to the branch's schema, a migration nobody approved for it and one `main` may
  never carry, and going back to `main` left the database ahead of the code.
- **Decision:** A brake before the migration. `backend/scripts/check_live_branch.py` is the backend
  unit's first `ExecStartPre`. It reads `.git/HEAD` itself, with no git binary and nothing the
  sandbox could refuse, and refuses a named branch other than `main`, naming the branch and the
  way back. No `.git` or a HEAD it cannot read start as before: a brake that cannot see the tree
  must not take the app down (a detached HEAD started too until #1689; see the amendment below).
  `apply_update.sh` runs the same check before its snapshot and its pull, and `install.sh` run
  inside its own install on another branch stops before it builds or migrates anything, so neither migrates a branch first and meets the refusal
  after. `init_db` itself is not braked: a development clone migrates its own database on any
  branch, and development belongs in such a clone.
- **Alternatives considered:** running the live service from a clone of its own that only the
  update touches, as the review stack does. It removes the shared tree instead of guarding it, but
  it moves every install's code and the units that name its place; the brake needed neither.
- **Consequences:** A refused start is a failed unit, with the branch and the way back in the
  journal. The frontend unit has no brake, so a build in the live tree still replaces the running
  bundle. Pinned by `backend/tests/test_check_live_branch.py`.
- **Amended 2026-09-27 (#1362, landed in #1689) — the three cases that started are refused.** The
  owner's decision of 27 September 2026: `check_live_branch.py` also refuses a detached HEAD (a
  release tag or a bare commit), a `main` with uncommitted changes (a tracked file that differs
  from the index), and a `main` holding a commit `origin/main` does not. A `main` merely behind
  `origin/main` is an older reviewed commit and starts; an untracked file does not brake the
  unit. Anything the
  script cannot read (no `origin` remote, an index format it does not know) still starts.
  `install.sh` run inside its own install stops at its start on the same cases it can see (a
  named branch other than `main`, a detached HEAD, a `main` with changes to tracked files), and
  `apply_update.sh` runs the script itself before its snapshot and its pull. #1362 is closed.

## ADR-0043 — The render routes answer only the backend, two at a time, and what the services write is theirs alone

- **Date:** 2026-09-26 (recorded retroactively; built 24 September 2026, #1351 and #1352) ·
  **Status:** Accepted · **Amends:** ADR-0006 · **Applies to:** both
- **Context:** ADR-0005 keeps the backend on loopback behind the frontend's `/api` proxy, and
  ADR-0006 runs both services sandboxed as `balance`. Two things sat outside that. The routes under
  `/render/` run inside the frontend, where the proxy does not reach: measured from another machine
  on the LAN without a cookie, `/render/report-pdf` put the caller's HTML into a Chromium that runs
  without a sandbox, in the process that holds the app's environment, and every request launched
  another browser. And both units ran with the default umask, so the ledger, its backups,
  attachments and report archives were created readable by every account on the host, while
  ADR-0007 relies on file permissions to protect them.
- **Decision:**
  1. **The render routes answer only the backend.** The three POST routes accept only a caller
     that shows the machine `API_TOKEN` as a bearer, compared in constant time
     (`frontend/src/lib/render-caller.ts`), and the backend's renderer sends it. Without a
     configured token they refuse in production and allow outside it, where the tests and a
     development box run without one.
  2. **Two renders at a time.** A third gets 429, and the slot is given back in the route's
     `finally`, so a failed render frees it too.
  3. **The render page talks to no one.** It closes every WebSocket before it connects, and
     `/render/report-pdf`, which prints HTML the caller sent, runs with page script off.
  4. **What the services write is theirs alone.** Both units carry `UMask=0077`; the hardening
     step sets what was written before under `backend/data` to 0700 for directories and 0600 for
     files; `scripts/check_systemd_hardening.py` refuses a unit without the `UMask`.
- **Consequences:** The deploy smoke check and the install test show the token to the render
  route as the backend does. The two-render limit is held in the frontend's memory, per process.
  The umask keeps other accounts on the host out; the service user and root still read
  everything, so it does nothing against a compromised service. Pinned by
  `frontend/src/lib/render-caller.test.ts`,
  `frontend/src/app/render/report-pdf/route-no-script.test.ts`,
  `backend/tests/test_render_calls_carry_the_machine_token.py` and
  `backend/tests/test_systemd_hardening.py`.

## ADR-0044 — "Last sync" is the last round that succeeded, and one function says when that was

- **Date:** 2026-09-26 (recorded retroactively; built 22 and 25 September 2026, #1296) ·
  **Status:** Accepted · **Applies to:** both
- **Context:** "When did a sync last succeed" had four answers. The status line read the process's
  memory, seeded at start from the newest `accounts.last_synced`; `/health` read the process's own
  stamp; the freshness gauge read the newest `last_synced` without asking whether a bank was ever
  linked. One install could be fresh on one reader and stale on another, and after a restart
  "Last" showed a date that could be a real success, the moment before a deploy, the last success
  before every round began to fail, or a stamp a seed script wrote. The columns reached the
  browser as naive UTC, two hours behind in the Dutch summer.
- **Decision:** One function answers it: `last_success_at` in
  `backend/app/services/sync_history.py`, from the ledger's own record. A success is a `sync.ran`
  activity row that fetched at least one account. Without one, the newest `last_synced` of the
  active accounts stands in, and only on an install that ever held an Enable Banking session: a
  seed's stamps are not a sync. The answer is in aware UTC. `GET /sync/status`, `GET /health`, the
  freshness gauge and the start-up seed of the in-process stamp all read it. Both sync paths write
  their round through one recorder, and a round that synced no account while a bank session
  exists is a failure. The activity log's nightly prune keeps the newest success past its thirty
  days.
- **Consequences:** "Last" moves only when an account was fetched; a failed round shows beside it
  as the newest failed attempt, and a quiet month does not turn it back into "never". The
  scheduler's catch-up still asks for the newest `last_synced`, because it asks when an account
  was last fetched, not whether a round succeeded. A new reader of "last sync" calls this
  function. Pinned by `backend/tests/test_sync_last_success.py` and
  `backend/tests/test_metrics_endpoint.py`.

## ADR-0045 — Exact amounts and a base currency per installation

- **Date:** 2026-09-30 · **Status:** Accepted — the owner's decision of 30 September 2026 on the
  plan of #1811, with his four choices; built in #1845–#1852 · **Supersedes:** ADR-0003, module by
  module: until the contract step (#1852), ADR-0003 still governs the code that has not been
  converted · **Applies to:** both
- **Context:** Amounts are `Float` (ADR-0003), and that was safe for a dashboard: a double holds a
  personal ledger's amounts to the cent, and comparisons go through a half-cent tolerance. Two
  things changed. Accounting links are coming before the public launch, and a figure handed to
  bookkeeping has to be the figure, not one within a tolerance of it; at the tolerance's own
  boundary the answer already depends on the values rather than on the difference
  (`rules/deferred-issues.md`, "what stopping would cost"). And the launch is worldwide (SimpleFIN
  for the US and Canada), while every total is in euros. ADR-0003's objection to `Numeric` stands,
  since SQLite stores it as a float; it does not reach integers, which SQLite stores and sums
  exactly. Measured on a copy of the production database (22 September 2026): no stored amount
  lies off a whole cent, so the conversion loses nothing.
- **Decision:**
  1. **Storage.** Every amount is an `INTEGER` in the minor unit of its currency (`*_minor`
     columns). The decimals come from ISO 4217 — 2 by default, 0 for JPY, KRW, ISK and the like,
     3 for KWD, BHD, OMR, JOD and TND — in one table in the money core. A crypto balance is a
     quantity, not an amount: exact decimal text, no minor units.
  2. **Python.** An amount is a `Money` — a `Decimal` with its currency — from
     `app/core/money.py`; converting to and from minor units happens there and nowhere else.
  3. **The wire.** The app's API keeps sending JSON numbers, with exactly the currency's
     decimals, through one serializer; a double carries every amount below 90 trillion minor
     units exactly. What is meant for export and for accounting links sends amounts as text
     (`"12.34"`), so no float sits anywhere on the way. The frontend computes in whole minor units
     through `lib/money.ts`, and reads typed input into minor units from the text.
  4. **Rounding.** One rule: commercial rounding, half away from zero. It is applied exactly once
     per figure and in three places only: converting to another currency, per currency total and
     never per row; dividing (per day, per month, an average); and allocating (splits, monthly
     targets), where the remainder goes by the largest-remainder method so the parts add up to the
     whole exactly. Adding and subtracting never round.
  5. **Rates.** The ECB quotation as published — units per euro, at most seven significant
     digits — stored as exact decimal text; the stored inverse goes. Conversion to the base goes
     through the cross rate over the euro. A currency the ECB does not publish cannot be a base.
  6. **The base currency.** Each installation has one, chosen at the first start from the
     country: that country's currency when the ECB publishes it, otherwise EUR. It is fixed once
     the ledger holds data, because stored history (net-worth snapshots, envelopes, closed months)
     is in the base, and re-valuing it would need a rate for every past day. An existing
     installation keeps EUR and nothing changes for it. Thresholds are in the base. Every answer
     with a base amount names `base_currency`; the `_eur` fields become `_base`, with the old name
     kept one release as an alias. The frontend reads the base from the region setting, never from
     a default.
  7. **What may stay a float:** percentages, ratios and quantities. They are not amounts and are
     never added to one.
  8. **The transition** follows ADR-0010: new `*_minor` columns beside the `Float` ones, filled
     with a check to the cent (a value more than a millionth of a minor unit off a whole one stops
     the migration and names its table, column and rows; nothing is rounded silently), written
     both ways, the money paths converted module by module each with a parity test, and the
     `Float` columns dropped in the next release (#1852). A module moves from ADR-0003 to this
     ADR when its conversion lands; nothing converts ahead of its step.
- **Consequences:** Until #1852 two rules stand side by side, and the module decides which one
  applies: unconverted code keeps ADR-0003 (float, compare with `MONEY_EPSILON`, no new rounding,
  no exact `==` on money). The earlier entries that cite ADR-0003 (0015, 0017, 0018, 0038) are not
  rewritten; they describe the code as it was built, and read as ADR-0003 for code not yet
  converted. Two gates in report mode hold the build to its direction, each a count per file that
  may only fall: `scripts/check_money_float.py` (a float annotation, a `float()`, a round to the
  cent or a `MONEY_EPSILON` read on a money path; zero at #1852) and
  `scripts/check_base_currency_read.py` (a `"EUR"` literal or the base-currency constant outside
  the money core, the tests and the places where the euro stays on purpose). For the duration of
  the build the STOP list also carries the money-critical modules that were not on it. API-key
  users see the `_eur` names change with a one-release alias, and the data export's format
  version moves when its amounts become text.
- **Amended 2026-10-01 (the owner's decision V8, #1849) — lines add up to their total.** Where a
  screen shows lines and their total, the total (each currency's total converted once) is spread
  over the lines by the largest-remainder method (`money.allocate`, through
  `exact_figures.spread`), so the lines as printed add up to it; a line in another currency
  converted on its own could leave them a cent off. It is the third rounding place above,
  allocating, and applies to the category lines of the Money flow card and of Insights
  (`money_agg.category_totals_in_base(..., spread=True)`).

## ADR-0046 — The bank link follows the country: Enable Banking, SimpleFIN Bridge, or import

- **Date:** 2026-10-04 (recorded retroactively; decided 29 September 2026, built in #1795–#1799
  and #1844) · **Status:** Accepted — the owner's decision of 29 September 2026 · **Amends:**
  ADR-0001 · **Applies to:** both
- **Context:** ADR-0001 put read-only bank access "via Enable Banking", which reaches the 31
  countries of the EEA and the UK. On 29 September 2026 the owner decided that Balance launches
  worldwide, so a reader in the United States or Canada needed a bank link too, and a reader
  anywhere else needed to be told what works.
- **Decision:**
  1. **One answer per installation, from its country** (`core/region.bank_route`, served on
     `GET /region`): Enable Banking in the EEA and the UK, SimpleFIN Bridge in the United States
     and Canada, statement import everywhere else. Every screen that offers to link a bank reads
     that answer (`frontend/src/lib/bank-route.ts`) rather than deciding for itself.
  2. **The reader's own key or subscription on every route.** Enable Banking runs on the reader's
     own registration; SimpleFIN Bridge on the reader's own subscription and one setup token,
     which Balance exchanges once for an access URL and keeps encrypted at rest. Balance holds no
     account with either and stands between no reader and their bank.
  3. **Read-only on both.** SimpleFIN Bridge reads accounts, balances and transactions and cannot
     move money, so ADR-0001's AIS-only line holds. Disconnecting forgets the access here; revoking
     it at SimpleFIN Bridge is the reader's own step, and the app says so.
  4. **One set of rules after the fetch.** A SimpleFIN row passes the same same-booking check,
     transfer matching and categorisation as an Enable Banking row, and both share the one sync
     slot.
  5. **Import everywhere:** CSV, CAMT.053, MT940, OFX and QFX, the last two being the download most
     banks outside Europe offer.
- **Consequences:** ADR-0001's "via Enable Banking" reads as "via the route the country is
  given". The second bank client and its secret at rest are STOP areas like the first (CLAUDE.md).
  SimpleFIN Bridge's own limits apply on its route: a daily request budget and 90 days per request.

## ADR-0047 — The LAN is served over HTTPS, from a certificate authority of the installation's own

- **Date:** 2026-10-04 (recorded retroactively; decided 28 September 2026, built in #1764; the
  three rules of #1814 on 30 September 2026) · **Status:** Accepted — the owner's decisions of 28
  and 30 September 2026 · **Applies to:** self-hosted
- **Context:** The dashboard was served over plain HTTP on the LAN. A service worker, an
  installable app and passkeys need a secure context, and the session cookie carries `Secure`
  only over HTTPS. A public certificate needs a public name, which a box on a home network has
  not got.
- **Decision:** The installer makes a certificate authority of the installation's own and a
  certificate for the box's name (`scripts/local_tls.sh`). The authority is held by a critical
  NameConstraints extension to the names and addresses it was made for, its key is root's and out
  of the frontend's reach, and a timer renews the certificate before it runs out. The frontend
  answers one port three ways (`frontend/lib/tls-listener.mjs`): HTTPS to a TLS handshake, plain
  HTTP to loopback and trusted proxies, a 308 to `https://` to anyone else. Behind a proxy that
  does TLS, or where the operator set a certificate of their own, nothing is made, and an update
  never changes the name existing passkeys work under (#1814).
- **Consequences:** Every device that opens the dashboard trusts the authority once, which puts a
  trust anchor on it; that is why the authority is constrained to the box's own names and why a new
  one is made only on request (the steps: `docs/self-hosting/expose.md`). The backend stays on
  loopback (ADR-0005). The TLS script and the listener are STOP paths.

## ADR-0048 — One English for every English reader: American words, the country's notation

- **Date:** 2026-10-04 (recorded retroactively; decided 30 September 2026, built in #1822 and
  #1841) · **Status:** Accepted — the owner's decision of 30 September 2026 · **Applies to:** both
- **Context:** With the launch worldwide (ADR-0046), a separate American version would double every
  English text — the app, the help and the landing — and two Englishes drift apart. The words and
  the notation are separate questions: a reader in London and one in Boston read the same words
  and write their dates differently.
- **Decision:** `en` is American English for every English reader (*categorized*, *checking*,
  *cash flow*), and the page's language says `en-US`. The notation — dates, numbers, currency, the
  first day of the week — follows the installation's country (#1799), not the language. There is
  no separate American version of the app, the help or the landing, and English copy never
  assumes the euro.
- **Consequences:** `frontend/src/lib/i18n/en-us-spelling.test.ts` holds `en.json` and the English
  help to American spelling; a help page's keywords may list the British word for search. Dutch
  stays hand-written; the other twenty languages follow the English.

## ADR-0049 — Scenario planning leaves the app

- **Date:** 2026-10-04 (recorded retroactively; decided 2 October 2026, built in #1913) ·
  **Status:** Accepted — the owner's decision of 2 October 2026 on #1392 · **Applies to:** both
- **Context:** Scenario planning — a what-if line beside the real figures — was built and stayed
  switched off behind one frontend constant from the first public commit. On 25 September 2026 the
  owner kept ADR-0019 whole: a scenario changes no real figure. #1392 measured what finishing it
  would take, and on 2 October 2026 the owner chose to take it out instead.
- **Decision:** The screen, the routes, the service, the report builder's sandbox flag, the help,
  the translations and the tests go. The tables and their models stay one release, so a code-only
  rollback finds them, and leave with a migration behind an upgrade floor (#1911), as ADR-0010
  asks of every contraction.
- **Consequences:** ADR-0019's mention of `scenario_events` describes a table migration
  `975cf049d1bf` dropped (#1911, behind v0.4.0); its decision stands, as its note says. Bringing
  scenarios back starts from this entry, with a new reason.

## ADR-0050 — A month left open is closed after a start, after a copy

- **Date:** 2026-10-06 · **Status:** Accepted — the owner's request of 6 October 2026 on #2186 ·
  **Applies to:** both
- **Context:** A month counts as open while it holds any open envelope row, and the close refuses
  a month while an older one is open, so one month left open held every month after it for good.
  On production 2026-09 stayed open over two rows the close did not reach, and the only remedy was
  `scripts.close_stuck_months` by hand. Its rule, and the scheduled close's, was that a late close
  is never an update step: it converts the month's foreign spend at today's rates, so when a stuck
  month pays that was the reader's decision.
- **Decision:** The rule is lifted. Two minutes after every start, so after every update route,
  the catch-up close (`month_catch_up`) closes the recorded past months still open, oldest first,
  foreign spend included, after an encrypted copy, and changes nothing without one. It still
  refuses a month with spend in a currency without a rate (#166), the running month and a month
  whose plan is not recorded yet; the Budgets line names the month with its year and says why, with
  no button (the ruling of 20 September 2026 stands).
- **Consequences:** It rests on B2: the board, the walk and Ready to assign read none of the
  columns the close writes, which `test_the_close_moves_no_board_figure.py` pins for every kind of
  row, so the timing of a close moves none of them. One figure was outside that premise: the
  dashboard's category breakdown budgeted a month without a stored row at the plan alone, so the
  close's carry, writing the next month's row, moved that month's budget mid-month. The owner chose
  (a) on 9 October 2026: the breakdown reads the walk's carry-in for a month without a row too, so
  the close moves none of its figures either (#2186, item 1.9). A board read already
  rewrites an open month's stored spend at that day's rates, and the startup close already closes
  the previous month during an in-flight update, with no copy; the catch-up waits for the update's
  verdict, and its copy is the recovery point that close never had. If B3 removes the close, the
  catch-up goes with it.

## ADR-0051 — A hosted tenant's password reset: a link the host mints, the app spends

- **Date:** 2026-10-26 · **Status:** Accepted — the owner's order to build self-service password
  reset for Balance Cloud · **Applies to:** cloud (self-hosted unchanged)
- **Context:** A hosted customer who lost the password had no way back without the operator: the
  app knows no email address (single-user, ADR-0001), and `scripts.reset_2fa` is a host step. The
  hosting side's billing knows the customer's address.
- **Decision:** The app holds one-time tokens (SHA-256 only, 30 minutes by default, one live at a
  time, spent once) and two open routes that spend them; the host mints them with
  `scripts.password_reset_token`, and billing mails `/reset-password#token=...`. Scope `password`
  still asks the second factor of an account with 2FA and, as every new password, ends every
  session, API key and passkey (#1353); scope `full` resets 2FA as `reset_2fa` does
  and is issued by billing only after its own identity proof and waiting period. A token is a
  stored row, not a signed one, because it must end on use, on a newer token and after five wrong
  codes. The sign-in page links to `FORGOT_PASSWORD_URL`, read only on a cloud tenant.
- **Consequences:** The proof of identity, the mail and the waiting period live on the hosting
  side; the app never sends mail and never learns the address. A self-hosted installation shows no
  link and keeps the host-side reset.
