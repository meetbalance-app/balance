# Frontend conventions & i18n

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

### Frontend conventions

- **The sign-in screen downloads none of the signed-in app.** The root layout's `AuthGate` and
  the `/` page reach the signed-in layout (`layout/authenticated-layout.tsx`: header, phone shell,
  command palette, app lock) and the dashboard (`dashboard/dashboard-page-lazy.tsx`) only through
  `next/dynamic`, so a signed-out visit's first JavaScript fell from 2.66 MB to 1.12 MB before gzip
  (793 to 354 KB gzipped) on a production build. `lib/signed-in-chunks.ts` says when those chunks
  are fetched: at once for a browser that held a signed-in session's answers, the moment the auth
  answer says signed in, and on the sign-in screen after `load` and an idle moment.
  `src/app/the-sign-in-screen-waits-for-no-dashboard.test.ts` walks the static imports from the
  root layout and the page and fails when any of them is back; a new heavy signed-in-only import
  belongs behind the same boundary.
- **The sign-in form does not wait for the auth status (#2822).** `AuthGate` shows it at once, and
  the `/auth/status` answer changes the screen only when it says setup is not complete or a session
  is already valid; after eight seconds without an answer the "still starting" sentence stands under
  the form. A device that holds a signed-in session's answers still waits on the loading screen, so
  their first "signed out" empties them before the form appears (#1763); so does a start that holds
  a setup link or its mark (`lib/auth/setup-token.ts`), a first start by construction (#2831, ONB-6,
  `components/auth/activation-link-before-status.test.tsx`). `lib/auth/context.tsx`
  drops an answer read before a sign-in that finished while it was out, and reads again; one read
  before a sign-out it drops too, without a fresh read, so it cannot bring the dead session back
  (#2824). A demo visitor who submitted before the answer lands on the code step, which the demo
  account cannot pass; the answer that says demo takes them on into the demo (`login-form.tsx`,
  #2824), so no other reader's submit waits on it. The shell carries `data-auth-status`
  (`pending`, `answered`): a test that means "the gate kept me out" waits for `answered`.
  `components/auth/sign-in-form-before-status.test.tsx` covers both orders, the sign-out, the
  demo submit and the server-rendered first load as it hydrates.
- **A page change shows at once (#2197).** `NavigationProgress`
  (`src/components/layout/navigation-progress.tsx`, mounted in the root layout) draws a 2px accent
  bar at the top from the click on an internal link to another path, or from back/forward, until
  the new path renders, and gives up after 10 s. It listens in the capture phase, because Next's
  `<Link>` cancels its own click; a new tab, a modifier key, a download, another origin or a
  hash/query change on the same path draw no bar. Envelopes has a `loading.tsx` in its own shape
  (head, top row, board); a route that loads slowly gets one the same way.
- **A typed amount is read by `parseMoney` (`src/lib/money-input.ts`) and by nothing else** (#574,
  #1331). An amount field is a `MoneyInput` (a text field, `inputMode="decimal"`), and its handler
  reads the string with `parseMoney(raw, getActiveBcp47())`; `null` means "not a figure" and is
  refused, never stored as 0 — and refused where the reader can see it (her answer B1 of 24
  September 2026): the field keeps what was typed, carries `aria-invalid` and `aria-describedby`
  and the inset danger ring, and `FieldRefusal` (`src/components/ui/field-refusal.tsx`) says
  `common.amountUnreadable` on the place of the field's hint, which gives way to it (R10, as
  `Field` does), or under the field when it has none (her answer of 25 September 2026; a row of
  fields lines up on its top edge, so the taller cell lifts nothing). Nothing is sent; the
  sentence goes on the next keystroke.
  Any letter makes an amount unreadable — `5.000,0O` is refused, not read as 5000 (the owner,
  24 September 2026); currency signs and spaces are still noise. A figure that reads but breaks
  a rule is refused the same way with its own sentence (`common.thresholdNegative`,
  `common.loanPositive`, `common.valueNegative`, `common.targetNegative`,
  `common.amountNotPositive`, and the goal editor's `savingsGoals.editor.amountEmpty` and
  `savingsGoals.editor.amountNotPositive`): never refused in silence.
  Brackets are a minus, `(12,50)` is -12,50 as every importer reads it, and so is an en dash, as
  U+2212 already was; a repeated separator groups only in threes, so `12,5,0` is refused rather
  than read as 1250 (#1576). A stored figure goes back into a field through `formatNumberInput`,
  in the reader's decimal sign, never through `String(n)`: `String` writes a point, and in Dutch
  `parseMoney` reads `1.234` back as 1234, so a quantity of 1,234 became 1234 on every save of its
  row (#1576; `amount-parsing.test.ts` scans for the shape). A field keeps the TEXT in its state
  and reads the figure from it, never the other way round: the split editor held each part's figure
  and drew its field again from it on every keystroke, so a point or a comma vanished as it was
  typed (#1641).
  `parseFloat("12,50")` is 12 and `Number("250.000,00".replace(",", "."))`
  is NaN — both shapes are refused by `src/lib/amount-parsing.test.ts`, which carries a short
  allow-list of `parseFloat` calls that read something other than a typed amount. The one reader
  on the server is the transaction search (`services/transaction_search.parse_amount`, #1389): the
  same rules as #1389 left them, and both readings of the ambiguous `1.250`, because the server
  does not know the reader's language. It only searches and never saves, and #1576 did not change
  it: brackets, an en dash and a repeated separator that does not group in threes read there as
  they did before.
- **The money core's frontend half is `src/lib/money.ts` (#1846, plan #1811).** Since #1906 its
  exponent table puts the formatters, the balance field, a split's parts and the report's rounding
  line on each currency's grid (below). An amount there is whole minor units with its currency
  (`MinorAmount`): `parseMinor` reads a plain decimal ("12.34") into minor units with string and
  integer steps, never a float, and returns null for anything else or for more decimals than the
  currency has; `minorOf` reads a number the API sent through its shortest text (0.1 + 0.2 is 30
  cents), rounding more decimals than the currency has once, half away from zero, the backend's
  rule, and null for a withheld figure; `addMinor` / `subMinor` / `sumMinor` stay within one
  currency (`CurrencyMismatchError`), `sumMinor` null the moment one part is withheld;
  `divideMinor` is an average rounded once; `allocateMinor` is the backend's largest-remainder
  split, parts that add up exactly; `amountOf` hands the result back as the number a formatter
  takes, `decimalOf` as plain text, and `formatMinor` hands `Intl` the decimal as text. The
  exponent table is the backend's (`app/core/money.py`), held to it by `money.test.ts`.
  **The screens add money there (#1850).** A sum of amounts in one currency (the base, for every
  figure the server computed) goes through `sumAmounts` (`sumMinor` over `minorOf`, back through
  `amountOf`): the budgets list and screen, the budget card, the money flow, income sources, spend
  pulse and its window, the subscriptions card, the split editor, the phone's dashboard, cards and
  reports, the report builder's flows and omitted rows, the month's room and the trend ribbon. A sum
  over SEVERAL currencies is the server's, never converted in the browser: the accounts panel reads
  `GET /accounts/summary`, an account's "why it moved" `GET /accounts/{id}/flows`, the investments
  card and the phone's `GET /investments/summary`, the assets and holdings list that and
  `GET /assets/summary` with each row's `value_base`, the Safe-to-spend floor `SafeToSpend.buffer`,
  the phone's hero `DashboardSummary.investments_total`. `toEur`/`sumToEur` are gone. A typed
  amount still goes through `parseMoney`. A sum rounds on the base the answer names
  (`base_currency`: the envelope board's foot and group heads, the spend pulse), never on the
  region's, which is the euro until `/region` answers and which a memo keyed on the data would
  keep. The spend pulse's "what the busiest day costs above an average day" is the weekday's spend
  less its days' share of the period's total (`allocateMinor`), rounded once: rounding the two
  averages first multiplied each rounding by the number of weeks (€261 for €260 over a year).
  **A server total that is on its way or failed is said as such, never as the dash** (the dash is
  a withheld figure): the investments card shows its error state, whose retry reads the summary
  again; the phone's investments card waits for the summary as for its list and shows
  `MobileCardError` when either failed; the accounts panel's head and the assets list say
  "Loading" or draw `ErrorState`; "why it moved" keeps its largest movements, each in its own
  row's currency, when the three terms cannot be read. Refreshing the rates (`useFxRefresh`) reads
  those totals again. **The euro sign is no UI text**: a rule's amount bounds, the budget field,
  an account's alert threshold, a savings goal's amount (both in the base on the server) and the
  report's money axis carry the base's sign (`currencyAffix`), in a sentence through `{currency}`.
- **An amount is written on its currency's grid, never on two decimals** (#1906): two for the
  euro, none for the yen, three for the dinar, from the money core's table (`minorExponent`).
  `formatEur`'s exact kind, `formatMoney` and `formatBalanceInput` (given the account's currency;
  the base's without one) write that many decimals, so a dinar balance no longer opens its field
  as 1.23 and saves as 1.23. A figure rounded in place goes to its currency's decimals: the
  receipt inbox's search text, the report's flow figures and the envelope's opening shortfall
  through the money core (`minorOf`, rounded once, half away from zero, where `toFixed` rounded
  the binary value), a split's parts on the transaction's grid — and the
  editor's sum, balance and zero check read those rounded parts, the figures Save sends, so a yen
  split of two -600.5 parts under -1201 is not called balanced, nor a dinar split a fil short.
  The report's cells, paper headline and statement ledger print in the base (no currency named),
  and its rounding footnote adds the parts as the formatter prints them, in whole minor units
  (`printedMinor` in `lib/utils.ts`: `Intl` rounds the shortest decimal half away from zero, so
  1.045 prints €1.05, where `toFixed` gives 1.04). `toFixed(2)` or `Math.round(x * 100) / 100`
  on an amount is the bug this closed.

- **`node server.mjs` is a production server unless `--dev` is on the command line.** It used to
  fall back to dev whenever `NODE_ENV` was not `production`, which made `npm run start` — the
  obvious command, and the one the name promises — a dev server. A Next dev server **deletes the
  dist directory it is pointed at**; without `NEXT_DIST_DIR` that is `.next`, the directory the
  running service is serving from. That is the outage where the page answered 200 while every asset
  answered 400 (#537, #563). `npm run dev` asks for it explicitly and has its own `.next-dev`, so
  the two can run side by side.
- **`npm run build` produces two servable things, and only one of them is served today.** The dist
  (`.next`, or `NEXT_DIST_DIR`) is what the systemd unit serves through `server.mjs`; beside it
  `output: "standalone"` writes `<dist>/standalone/` — a self-contained tree with only the
  dependencies the server actually traced (50 MB against 726 MB of `node_modules`), which is what a
  prebuilt release artefact would ship. The build finishes it with `scripts/pack-standalone.mjs`,
  because Next deliberately leaves `<dist>/static` and `public/` out of the bundle — and because
  tracing cannot follow how Playwright reaches its own data: the traced copy loses the Playwright
  CLI and its `browsers.json`, so a bundle renders every page and cannot launch a browser at all
  (measured 16 September 2026 — `chromium.launch()` fails on the missing file, which is 1137
  bytes). The pack restores both, which is what makes PDF export and the landing prerender work on
  an install that never ran `npm ci`. And
  `scripts/check-standalone-boots.mjs` (in the gate, in CI's build job since #1592, and as `npm run standalone:check`) starts it
  and asks it for `/` plus the assets that page names. That gate exists because the bundle answered
  every request with a 500 for seventeen days and nothing on the machine ever started it — the
  tracing exclude that caused it, and why the exclude list now names each dist directory instead of
  globbing `.next*`, is written out in `next.config.js`. **A new dist directory must be added to
  the list of dist directories there**, next to its entry in `tsconfig.json`'s `include`.
- React Query cache invalidation after transaction patch: also invalidate `["categories"]`
  (otherwise budget percentages drift).
- **A change reads again what it can move; the rest goes stale without a request (#1525).**
  Measured on a copy of production, a rename refetched 23 dashboard queries plus one trend per
  open account card, and an answer 28, with the next question waiting behind them.
  `useUpdateAccount` refetches the account list and the savings goals after a name, threshold or
  savings goal, and for any other field also the open cards' trends, the summary, net-worth
  history, safe-to-spend and currency exposure. A hide or a restore (`hidden_by_user`), and a
  close, a reopen or a leave-out (`closed_on`, `counts_in`, #1078), reads the whole board again, as `useDeleteAccount`'s hide does: a hidden account is in no figure at
  all (#1621), so it moves every cashflow card, the alerts and the envelopes (`["budgets"]`) too. `useAnswerQuestion` takes the answered question
  off the cached list at once (back on a failure) and then refetches the questions, the rows, the
  categories and the budgets, once the last answer in flight is back. The rest of `["dashboard"]`
  is invalidated with `refetchType: "none"`: stale, no request, read again when it next mounts.
  `useLinkCardPayment`, the Yes to a card repayment (#1843), reads again the same set.
  `hooks/queries/refetch-after-change.test.tsx` counts the requests against the dashboard's hooks.
- **A failed API call keeps what the backend said.** The five shared verbs in `lib/api.ts`
  (`get`/`post`/`put`/`patch`/`del`) all throw `ApiError` through one builder, `apiError()`:
  - a **string** `detail` (FastAPI's `HTTPException(detail="…")`) becomes the message verbatim;
  - an **object** `detail` (this app's `_sync_error(code, message)` shape) gives both `.message`
    and `.code`, so a caller can branch on the code whichever verb failed;
  - a **list** `detail` (pydantic validation records) is deliberately NOT surfaced — it is written
    for a developer, and a raw field dump is worse than the status line it would replace. The
    caller falls back to `API <VERB> <path> → <status> <statusText> [request_id=…]`, which is also
    what a non-JSON or empty body gets.
  - `request_id` is a **field on `ApiError`**, not part of the message. It ties a screen to a log
    line and belongs to whoever is helping, not to the sentence the reader is reading. It is the
    `X-Request-ID` header, else the body's own `request_id` (#2071); an unhandled 500 carries both
    since #2122: its handler, which answers outside the middleware, sets the header itself.
    `components/help/request-id.tsx` (`RequestId`) draws it on a line of its own with a Copy
    button, after `ProviderReason` and before `HelpForError`, on five surfaces: the link dialog,
    the renewal in the accounts panel and on the phone, the key test under Enable Banking, and an
    account's reload. It draws nothing without an id.
  - **The 16 hand-rolled `fetch` calls in the same file do none of this** — uploads, exports,
    downloads, the assistant stream and four PATCH/DELETE endpoints build a plain `Error`, and
    three of them put the raw response body on screen. Tracked as #445; do not copy the pattern.
- **Every read has a deadline; a write has none (#1786).** `get()` in `lib/api.ts` ends a read
  after `READ_DEADLINE_MS` (15 s, `lib/read-deadline.ts`) with a `ReadDeadlineError`, and the page
  shows its own error sentence. The query client asks a failed read once more, a second later, a
  read that ran out its deadline included, and never twice (`retryRead` in `providers.tsx`, #2087):
  the clock starts at `fetch()`, so it runs while a read waits in the browser's queue of six, up to
  two seconds on a first dashboard load. A read that never answers is given up after about 31 s,
  inside the 40 s the "slow" scenario of `e2e/bad-api-answers.spec.ts` allows. A read that is slow
  by nature says so at its call, never by URL in the client: `SLOW_READ_DEADLINE_MS` (30 s) for the
  sync status poll and the host and GitHub probes (`/system/health`, `/system/ocr/health`,
  `/system/update/check`); `deadlineMs: null`
  for the reads the backend bounds itself — Enable Banking (`/sync/connect`, `/sync/list-aspsps`)
  and the AI-written digest. The auth reads name theirs at their call too (#2004): `/auth/status`,
  which gates every page and checks the session once, takes `READ_DEADLINE_MS`; `/auth/me`, the
  sessions, the passkeys and the recovery-code count take `SLOW_READ_DEADLINE_MS`, since each
  checks the session two or three times and under a long writer's lock each check waits about two
  seconds — a bootstrap that cut `/auth/me` at five opened the app with no CSRF token
  (`auth/context-slow-me.test.tsx`). A start-up whose `/auth/me` fails while `/auth/status` says
  signed in (a 5xx, no network) takes the start-up's own retry instead of opening the app with no
  token (#2103, `auth/context-me-fails.test.tsx`); a refresh after the start-up (the setup form's
  finish) keeps the token it holds and asks `/auth/me` again on the same backoff, and one whose
  `/auth/status` fails keeps the token with the rest of the state, where both cleared it and every
  write answered 403 until a reload (#2146, `auth/context-refresh-keeps-the-token.test.tsx`). Signing in, a passkey ceremony and every other auth write
  carry none. POST/PUT/PATCH/DELETE and the hand-rolled downloads, exports and the
  assistant stream carry no deadline — except a POST that only reads, which names one at its call
  through `post()`'s own option: the report builder's preview (`/reports/preview`) takes
  `READ_DEADLINE_MS`, and a preview that ran out ends in the builder's own sentence, as a failed one
  does (#1792).
- **An answer of the wrong shape reads as empty where a whole page depends on it.** The activity
  row sits on every page, so `useRecentActivity` reads an answer without `running`/`finished` lists
  as nothing running and nothing finished (#1786).
- **The crash screens never quote the error.** `app/error.tsx` (translated) and
  `app/global-error.tsx` (English: it renders outside the i18n provider) say what happened in
  sentences; `error.message` and the stack go to the console through `reportFrontendError`
  (#1786, `src/app/error-screens.test.tsx`).
- **A raw error is never the reader's sentence — but the question is which of the two it is.**
  `frontend/scripts/check-raw-error-text.mjs` (gate 26 in `design:check`, so it runs in the
  `--quick` push gate) sweeps every `.tsx`, **discovers** the state sinks rather than naming them,
  and follows a raw error one hop through a binding across line boundaries. Naming sinks by hand
  is how `setSaveError` slipped past a check that named `setError`; reading one line at a time is
  how five sites four lines further down went unseen for six weeks (#646, #654).
  **What the gate cannot decide, and what it cost to learn:** "a raw error reached the reader" is
  not the same as "the reader was shown the wrong thing". Three of the first sixteen repairs were
  wrong — the copilot's sentence *is* the product's message ("You have reached the daily limit of
  50 questions"), a refused sync carries the **bank's** reason, and the log viewer's content *is*
  backend log lines. Two existing tests caught two of them. So a finding is a question — diagnostic
  or reason? — and only someone reading the site can answer it. A deliberate one gets an `ALLOWED`
  entry with the reason, printed on every green run.
  A site that is the defect but cannot be repaired yet goes in `DEFERRED` **with the number of
  sites it stands for**: the key is per file and per sink, so without a count a new offender using
  the same setter would hide behind an entry written for an older one.
- Empty states + error states required on dashboard widgets
  (see `components/dashboard/error-state.tsx`). **A failed refresh keeps what is shown** (#2087):
  a card that holds figures keeps them, with `CardStale`'s line saying when they were last brought
  up to date (`hooks/use-stale-fallback.ts`; the fourteen dashboard cards and the accounts panel,
  `use-stale-fallback.test.ts` reads each one's source); `ErrorState` is for a read with nothing to
  show yet, and has no "show the last figures" button any more. **A failed read is never drawn as
  an empty one** (#1787): the envelope list said "No envelopes yet.", the accounts panel "no accounts" and the
  Enable Banking section "Loading..." for good; each draws `ErrorState` with a retry now, and the
  accounts panel reads an answer that is not a list the same way. The transaction table draws the
  page it asked for (`page_size`), never more, whatever the answer holds. An answer that should be
  a list and is not reads as none under `ErrorState` (#1792): the categories in the transaction table (its
  category cells and the selection bar read them as none too), the saved templates in the report
  builder's rail, and the stored accounts behind the accounts panel's bank rows. A figure that is
  not there carries no sign either: the phone's forecast card printed "−—" for withheld projected
  expenses.
- Account-kind classification (savings/checking/card/broker) **must** use `accounts.manual_account_kind`,
  not name heuristics.
- **Theme system**: Balance supports both light and dark themes.
  `tailwind.config.js` must use `darkMode: "class"` and semantic color tokens via CSS variables.
  Keep light tokens in `globals.css :root` and dark tokens in `globals.css .dark` — and every light
  colour token a third time in `.report-paper`, which `check-paper-tokens.mjs` holds (a token the
  light palette defines and the sheet omits inherits the dark value on paper). Chrome that no sheet
  draws is named in that script's chrome-only set instead: the stone, and the Insights masthead
  with its mark (her v4.12; the table is in `docs/rules/design-system.md`).
  A theme-toggle (`Light`, `Dark`, `System`) is allowed (next-themes, `storageKey="balance-theme"`).
  **One control, and it cycles** (`ui/theme-switcher.tsx`, owner's ruling of 4 Aug 2026): the glyph
  is the state it is IN — sun / moon / split circle — and pressing it moves light → dark → auto.
  It stands in the header AND on the login screen (`auth/auth-gate.tsx` → `AuthShell`), which is
  the one surface that has no header to correct itself from. **`System` follows the DEVICE, not the
  time of day**; a machine set to dark is dark at noon. Those three are the only values the app
  accepts — next-themes writes whatever it finds in storage onto `<html>` as a class without
  checking it, so anything else would pin the palette behind a control claiming Auto; the switcher
  rewrites an unrecognised value to `system` on mount. `e2e/theme.spec.ts` measures the whole
  contract (3 states × 2 machine preferences, first paint as well as settled, reload, live machine
  flip, the cycle) in a real browser.
  Avoid custom `@media prefers-color-scheme` overrides and `[data-theme="dark"]`; rely on the `dark` class.
  Current themes: **Linnen** (light, sage) + **Cognac Noir** (dark, warm espresso/cognac). Chart/SVG
  fills can't follow CSS vars, so theme-aware chart colours come from `useChartColors()`
  (`hooks/use-chart-colors.ts` → `lib/colors.ts` dual palette), NOT static `lib/colors` imports.
  An HTML mark beside a category's name is not that case: it takes the family token as CSS
  through `lib/category-family.ts` (`rgb(var(--cat-<token>))`: the family's own token, or for Kinderen and Huisdieren the one each borrows), which flips with the theme by itself.
  In dark only, monetary figures use Newsreader serif via the `.font-amount`/`.num` utility (light = sans).
- **Branding**: the logo is the **"Tegenwicht" mark** (two stroke-only circles) + Hanken "balance."
  wordmark with a tan dot — shared component `src/components/ui/brand-mark.tsx` (`<BrandMark/>`,
  `stroke="currentColor"`). Ink `#2b271e` on light, cream `#ece4d3` on dark, tan `#b1a07f` dot. Brand
  assets live in `frontend/public/` — those tracked copies are the canonical source for contributors.
  The old "B" square + serif-italic wordmark is gone — don't re-add it.
- **Right-hand panels**: one shell, `src/components/ui/side-panel.tsx` (`SidePanel`,
  `PanelSection`, `PanelSummary`, `PanelFooter`, `Panel{Primary,Secondary,Destructive}Button`).
  Head (eyebrow? · title + answer? · **exactly one** action slot · close · meta?), a body that is
  the only thing that scrolls, and a footer **only when the panel edits** — destructive left,
  gap, secondary, primary right. 460px, or 640px (`wide`) for a three-column field grid. Never
  put a save button inside a section: a panel with a footer saves in the footer and nowhere else.
  Five panels use it (accounts, budgets, subscription, transaction, change-password); a new one
  goes through it too rather than hand-rolling a sixth `<aside>`.
- **A closed panel asks the server nothing, and a card asks when it can be seen** (#1526).
  Measured on production on 25 September 2026, the dashboard's most expensive request was the
  Set budgets panel's three closed months, sent on every load behind a panel that was closed. A
  panel that stays mounted so its exit can play hands its `open` to the queries only it reads
  (`usePlanSuggestions(open)` in `budget-settings.tsx` since #1977, pinned in
  `budget-settings-suggest.test.tsx` and `dashboard-page-first-load.test.tsx`); a drawer that has never opened
  is not mounted; a count low on the
  page waits for its card to come into view (`useInViewOnce` gates the transactions card's
  duplicates badge and its hidden-row count; the tool button stays while any row is hidden, and
  with no pair open it carries no number and opens on Hidden, #2054); and a yes or no the page
  already holds is not asked again (whether there are transactions is read off the ledger's date
  range). The hooks behind them take an `enabled` flag that defaults to on. Since #2673 the same
  holds for the task list behind a shut import dialog (`useTask(kind, enabled)`, on while the
  dialog is open or follows an import it started) and the version behind the shut account menu
  (`useSystemVersion(open)`), and a load writes nothing: the transactions card writes its saved
  filters when the reader saves or removes one, not on mount.
  `frontend/src/components/dashboard/dashboard-page-first-load.test.tsx` records every request
  of a first load and fails when one of these comes back; `e2e/dashboard.spec.ts` holds a real
  first load to no address read twice, no write, and at most 45 reads (the seeded household's
  count after #2673, from 49).
- **Dialogs**: one shell, `src/components/ui/dialog-shell.tsx` (`DialogShell`, `DialogHead`,
  `DialogBody`, `DialogFoot`). The shell owns every visual property a dialog has — scrim
  (`--scrim` + 8px blur, on `--z-overlay`), `--c-bg-overlay` ground, `rounded-card` (14px — rank 1
  knows one radius), `shadow-overlay`, the three paddings (head `20 22 0`, body `12 22 0`, foot
  `20 22 20`, gap 9) and the entrance: scrim and panel fade up together over `--t-vlak` (300ms)
  with nothing moving, closing is immediate, and `prefers-reduced-motion` drops the fade.
  **Width is a NAMED size, never a class from the call site**: `confirm` 420 · `form` 480 ·
  `wide` 760 · `cards` 720 · `broad` 1080. A dialog that needs another width gets a name here. It also owns Escape, the focus trap, focus restore, the scroll lock and the
  portal.
  Confirmations go through `useConfirm()` (`ui/confirm-dialog.tsx`), never a hand-rolled modal:
  the primary is **ink, not red**, it carries the action *and* the count, red is the line above
  the footer and only when something really disappears (`tone: "danger"`), there is no close
  cross, and focus lands on Cancel. A `message` beside a `detail` without that tone keeps the same
  line in the quiet ink: the archive dialog's balance line on Settings and on the envelope board
  (#1257) was passed that way and never drawn until #2058.
  The undo bar (`ui/undo-toast.tsx`) is placed against the surface that was open when it was
  RAISED, and stays there: a dialog that opens later does not pull an earlier bar onto its own
  footer (measured 3 September 2026 — a save receipt landed over Annuleren/Verwijderen of the
  delete dialog opened after it). Pass `mergeKey` + `mergedMessage` on any bar an action can raise
  twice in a row, or the second bar replaces the first and takes its Undo with it.
  A write the server refuses answers on that same bar, with no Undo (#1574): the row menu's hide
  and its Undo, the detail panel's delete, the duplicates dialog's merge, its Undo and the Hidden
  tab's put-back, the import panel's Undo of an undo, the double-import band's repair and its undo,
  and the row's transfer flag (#2120) each name the loan rule when the refusal
  carries the code `loan.in_credit` (`isLoanInCredit` in `lib/api.ts`), and say
  `common.actionFailed` otherwise. The Budgets envelope row's Undo of a move names the board's
  reason there too (#2227, `budgets-refusal.ts`): the move can empty the row's own envelope, which
  takes the row off the board before its Undo is answered; its Undo of a rename, a group move, a
  put-aside and a delete says a refusal on the bar the same way (#2240). An Undo raised from a row's own menu reads its answer from
  `mutateAsync`, never from an `onError` handed to `mutate`: the row has left the table by the time
  Undo is pressed, and React Query calls a per-call callback only while the component that asked is
  mounted. The bar still draws its check glyph beside a refusal; a refusal form of the bar is hers
  to draw.
- **How a floating surface closes** — one rule, and it holds for all three shells (`DialogShell`,
  `SidePanel`, the mobile `BottomSheet`) and for every popover, which now share
  `lib/use-dismissable.ts` instead of each rolling their own `document` listener. It replaces the
  older sentence that named only `DialogShell` and was broken at six of its fourteen call sites.
  - **A · a surface you are only READING** — closes on a press beside it *and* on Escape. Menus,
    pickers, explainers, previews. This is the default; no prop needed.
  - **B · a surface holding a FORM or a SELECTION** — closes only through Cancel, the cross or
    Escape. `closeOnBackdrop={false}` on `DialogShell`, `closeOnOutside={false}` on `SidePanel`
    and `BottomSheet`. The category is decided by what the surface HOLDS, never by what has been
    typed into it so far: runtime dirty-tracking makes the same dialog behave differently
    depending on what you typed, which is a rule nobody can learn.
  - **C · Escape always closes, and only the overlay in FRONT answers it.** A key is a deliberate
    act where a stray click is not, and a modal with no keyboard way out strands a reader who
    cannot reach Cancel — so category B keeps Escape. Depth comes from
    `ui/overlay-surface.ts`: every shell and popover registers while it is open, and a dismiss
    handler that is not on top of that stack returns. Without it one press closed a confirmation
    *and* the panel it was standing on.
  - The dismiss event is **`pointerdown` with a target check**, never `click`. A click is
    dispatched on the nearest common ancestor of press and release, so a text selection that
    starts inside a surface and ends outside it closes that surface under the reader's own drag.
  - **A surface never registers its own Escape listener** when its shell already has one. Two
    handlers for one surface is how the transaction drawer came to close mid-save: `SidePanel`
    guards Escape on `closeDisabled`, and the drawer's own second, ungated copy did not.
  - **A surface that says `aria-modal="true"` has to mean it.** All three shells now share
    `ui/use-focus-trap.ts`: focus moves in on open, Tab and shift-Tab cycle within, and it goes
    back to whatever opened the surface (only if that element is still in the document — a row
    removed by the panel's own save would otherwise throw focus to `<body>`). Only the TOPMOST
    surface traps, or two traps fight over the focus on every Tab. A shell using it needs
    `tabIndex={-1}` on its panel as the fallback target for a body that has nothing focusable yet.
    `SidePanel` claimed the attribute and kept none of it until 16 August 2026; `BottomSheet` was
    not a dialog at all and now carries `role`, `aria-modal` and a name — from its title, or from
    `ariaLabel` when it shows none.
  - What is still NOT done, so nobody reads the above as more than it is: the background is not
    `inert`. Screen readers that honour `aria-modal` confine the virtual cursor, and the trap holds
    the keyboard, but a reader on a browser that ignores `aria-modal` can still reach the page
    behind a dialog. Making the background inert is a change to every shell's portal, not a prop.
- **Two bands at the top of every page** (her deel 1). The **brand bar** (`layout/header.tsx`) is
  app chrome: the mark on `h-[22px]` and the wordmark at 20px on the left, the icon row on the
  right, the page's own ground, no fill, no shadow and **no rule under it** — the two bands come
  apart on air alone. It takes the content wrapper's padding unchanged — that is what puts the
  mark, the eyebrow, the title and the first card on one left line, and it reverses an earlier 6px
  chrome inset. The
  **page head** (`ui/page-head.tsx`) is the page's: `eyebrow` / `title` / `action`, rendered INSIDE
  the page container, 28px above the eyebrow and 24px below the title.
  - **22px above the mark and 15px below it, and the pair is the construction.** Above must be
    LARGER than below or the row reads as floating between the bands instead of belonging to the
    top one, so neither number may be changed alone — including onto a spacing token. (There is no
    spacing ladder to move onto: measured, none in `tailwind.config.ts`, the design-system doc, or
    any gate.) It replaced a fixed height, which would have let the ratio drift the moment anything
    in the row changed size. `masthead-invariants.test.ts` holds the pair and the inequality.
  - **The three pages share one column.** Dashboard, Reports and Help all sit in the app wrapper's
    1300px. They were 1300 / 1024 / 1180 — three hardcoded numbers in three files, none aware of
    the others, which was never a decision. A page that grows its own `max-w-` has opted out again;
    the same test catches it.
  - **The action slot is singular** — one control or one status line, never both. A head that holds
    two is a toolbar, and the bar above it already is one. `page-head.test.tsx` holds that rule,
    because `React.ReactNode` happily accepts a fragment of two.
  - **The eyebrow carries `label-group`** (9px / `--label-tracking` / `--c-text-muted`), not a size
    of its own: any small uppercase label without one of R28's two classes fails
    `check-micro-label.mjs`. If 9px caps read as a smear in the open band, the CLASS changes at all
    of its sites — never an exception in the gate.
  - `HeaderPortal` is down to two slots (`tool`, `state`). `title` and `alert` existed because the
    header was a level above the page; once the head moved into the page the dashboard could pass
    them as props. The rule for membership: the control belongs to a page, the place to the shell.
  - **Routes that own their top spacing** are the route set at the top of
    `layout/authenticated-layout.tsx`; the wrapper drops its top padding for them so the 28px is not
    served twice. (Named in the code rather than here on purpose: `gen_env_example.py` reads every
    upper-snake word in `docs/**` as an env-var claim, and a frontend constant spelled that way
    fails a gate it has nothing to do with.)
- **Insights replaced Reports (her brief of 25 September 2026).** The page is `/insights`
  (`?m=YYYY-MM&cmp=prev|yoy|norm`, silent until the first change, as Reports was), and the report
  builder has an address of its own, `/insights/builder`, where `?view=archive` opens on the
  archive (`ReportBuilderStudio`'s `initialView`). A quiet link back to Insights stands where the
  tab row stood, with the `reports` help mark beside it — and goes while the archive is open, whose
  own *← Report builder* is then the one way back (`onViewChange`; her answer of 25 September,
  evening: back is always one step up) — and the page still publishes the period
  the builder tab published, so the accounts panel's balance line reads what it read. The old
  addresses are permanent redirects in `frontend/next.config.js` — `/reports?tab=builder` and
  `/reports/builder` to the builder, every other `/reports` to Insights — the builder's first,
  because the first match wins (`frontend/src/lib/reports-redirect.test.ts`). The chrome row's
  link, the command palette (which still finds Insights by the word *reports*) and the PWA
  shortcut name the new page. Both routes are in the auth gate's own-head set — the builder
  without a `PageHead`, only so its sheet keeps the spacing it had under `/reports`. `/reports`
  itself is named by no shell and no navigation any more: the redirect answers before either
  renders (#1560).
  Her answer of 25 September (evening) set three things on the page: the masthead says "about the
  same" under € 15 (`head.same*` with `base.as*`); findings 01 and 02 speak as the masthead does
  ("You spent € 97 more on Clothing than usual", "You spent nothing on …" under half a cent), with
  the normal as the note and no percentage, a trip after it; and 03 as the share kept
  (`savings_rate`) has its *View in the chart* too, which leads to In and out and opens the shown
  month's tooltip (`Ribbon`'s `opened`) without touching the years' row.
- **Icon stroke widths**: the handoff draws on viewBox 16, lucide draws on viewBox 24, so her
  numbers paint a third too thin if copied straight across. Use `stroke16()`
  (`src/lib/icon-stroke.ts`) — measured, see `docs/rules/design-system.md`.
- **DateInput component**: always use `src/components/ui/date-input.tsx` for date inputs.
  Never use `<input type="date">`. `DateInput` is locale-aware, portal-positioned, and
  matches the design system; its week starts on the installation's country's first day (#1799), and it opens on and marks the installation's today, not the browser's (#2118). Pass `mode="day"` (default) or `mode="month"`, plus `min`/`max`
  as ISO strings. For inputs inside dark-background contexts (e.g. the reports hero banner),
  pass `className` to override the button appearance. An optional `emptyLabel` names the empty
  state in place of the dash and adds a row under the day calendar that empties a set date;
  `focusRef` hands the trigger to a caller that has to move the focus onto it.
- **Copy goes through `copyText` (`src/lib/clipboard.ts`) and nothing else** (#1379). Over plain
  http on the LAN — the normal way this app is read — `navigator.clipboard` does not exist, so a
  bare `writeText` throws and the button does nothing and says nothing. `copyText` falls back to
  the textarea trick and returns `false` when even that fails; the caller shows it
  (`common.copyFailed` in the button's label, or in place of its icon). `clipboard.test.ts` walks
  `src/` and fails on any other clipboard write.
- **Mobile app shell (`components/mobile/`)**: phones (`useIsMobile()`, `max-width:767px`) get a
  dedicated mobile UI; `md+` keeps the **byte-identical** desktop layout. The gate lives in
  `layout/authenticated-layout.tsx::AuthenticatedLayout` and **returns the mobile branch BEFORE the
  desktop return**
  — so desktop is untouched (verify with a 1440 vs 392 Playwright pass). `MobileAppShell`
  (header + bottom TabBar) routes `/`,`/transactions`,`/insights`,`/settings` to the four
  `screens/mobile-*.tsx` (`/insights` and the builder under it to the Reports one: Insights
  replaced Reports on the desktop only, and her brief of 25 September 2026 leaves the phone as it
  is until its own design), plus `/budgets` to a fifth that the TabBar does not carry — and since 13
  September the TabBar and the header menu carry no Reports entry either (the owner's decision on
  #644: reports are not a phone surface before launch; the route keeps its phone screen so a
  pasted link never lands in the desktop builder; post-launch direction is read-only on the
  desktop blocks); un-ported
  routes fall through to the existing page under the same shell — which is a defect and not a
  default, so a new desktop route is named here at the same time as it is created (#481, and
  `/budgets` after it). Every registered `/settings/<topic>` opens the phone Settings (#2067):
  a topic with a phone view opens that view, as `?s=` does (the screen's view-to-topic map;
  `/settings/sessions` the devices view, #1377; `/settings/simplefin` the sync's link, #2120), any
  other topic the hub, while an unknown or retired topic still falls through to the route (its
  not-found page or its redirect). The bar over an open view steps back (`router.back()`, #528)
  only to the hub's own `?s=` push with history behind it; a view an address opened, or a fresh
  window, is led to the hub with `router.replace("/settings")` (#2158,
  `mobile-settings-back.test.tsx`). And `/transactions?cleanup=1` is sent on to `/questions` as the
  desktop page sends it (#1377).
  Primitives in `mobile-ui.tsx` map to the same `--c-*` theme tokens (so dark works for free);
  amounts use Newsreader serif in **both** themes here. Writes reuse the desktop dialogs
  (`TransactionDetailDrawer`, `ManualTransactionDialog`, `ImportTransactionsDialog`) — don't
  re-implement them. All copy goes through `mobile.*` i18n keys (nl hand-written). Don't gate the
  mobile branch any later in the tree, and don't import desktop-only layout into it.
  - **The money screens fit a phone, measured (#2655).** `e2e/phone-money-fit.spec.ts` holds Safe to
    spend, the forecast with its next payments, the budget overview, every Insights tab and the whole
    dashboard to 360 and 390 px in both themes, from answers put in at the browser
    (`helpers/phone-figures.ts`), with what is measured in `helpers/phone-fit.ts`: nothing sideways, no
    figure cut, broken or over another, 44 px for a thumb, 10.5 px and 4.5:1 for text. So an `Amount`
    never breaks a line, a row of figure tiles takes the tile classes of `mobile-ui.tsx` (a tile too wide
    goes to the next line) and not a fixed grid, a control drawn lower than 44 px carries that file's
    thumb height, and text someone reads takes `text-text-muted`, because `text-subtle` is decorative
    (R3). A chart's labels
    are measured as drawn: the SVG's scale counts. The app-lock invitation's two 32 px buttons are the
    sign-in side's and outside this check.
  - **Header** (`mobile-header.tsx`): `<LanguageSwitcher compact/>` + a notifications `BottomSheet`
    (`useDashboardAlerts`, insights, and the desktop bell's questions line off `useQuestionsStrip`,
    which the dot counts too) + an account `BottomSheet` (theme, sync via `useTriggerSync`, nav,
    recovery codes and two-step verification — the desktop `RecoveryCodesPanel` and
    `TotpReenrollPanel`, mounted in `MobileHeader` — devices and sessions, logout; #1377). The
    phone Settings carries a `sessions` view (card rows over `groupSessions`, Sign out and Sign out
    everywhere confirmed in place) and lists the passkeys under its app-lock view.
    `useRefreshOnSyncComplete()` is mounted in `MobileAppShell`.
  - **The viewport lock is the phone's alone, and so is `hardScrollReset`, the reset that undoes
    iOS's offset.** `globals.css` pins `html`/`body` below 768px; from 768px up the document
    scrolls (her ground change, #989). `PullToRefresh` (mounted in the root layout, every width)
    calls the reset on every input blur and on every return to the tab, and the app-lock gate
    calls it after a passkey unlock — correct on a pinned document, and on a scrolling one it
    threw every form to the top (the tester, 20 September 2026). The reset gates ITSELF on the
    phone breakpoint query `use-is-mobile.ts` exports (the same query as the CSS lock), asked at
    call time, so every caller is covered. Not "is overflow hidden now": the modal scroll lock
    sets that on a desktop too. A new document-wide scroll side effect goes behind the same gate.
  - **Dashboard parity**: the mobile dashboard reaches feature parity with the desktop widgets —
    a working period picker (`mobile-period-picker.tsx`: month stepper + presets, threaded as a
    `{from_date,to_date}` filter into the period-scoped hooks) plus card ports in
    `mobile-dashboard-cards.tsx` (insights, money flow, spend-pulse heatmap, income sources,
    subscriptions, income-vs-expense, forecast, net-worth trend, category heat-ribbon, investments,
    currency). Charts are hand-rolled SVG/CSS using `fill-*`/`stroke-*` theme utilities (NOT recharts).
  - **The phone's spending lines add up (#1685).** Geldstroom and the Reports shares read the
    whole `/dashboard/categories` answer (`useCategoryBreakdownFull`, the same query key as the
    slices-only hook). Geldstroom takes the desktop waterfall's rule: Uncategorized
    (`uncategorized_total`) joins the posts as an ordinary post, and as one: that total holds the
    spending with no category and the row filed under `cat_uncategorized` alike, so this card, the
    Reports donut and the desktop waterfall leave that row out of the list and draw it through the
    remainder (#2011; drawn alone, it hid the rest). The posts past six fold into one
    `moneyFlow.otherCategories` line drawn last, and the net is income minus `total_spend`, so the
    lines come to it. Where a split has a part in a category left out of the totals, `total_spend`
    leaves that part out (#1707) and the summary's expenses still count it, so this net and the Cash
    flow tile differ there by that part — as the desktop waterfall and its KPI band do; the fix
    belongs in the summary, not here. The Reports list and donut divide by `total_spend`, both
    with that one Uncategorized line, the list at the donut's figure in the filed row's place (#2107:
    it listed the row at its own total, and no line where none was filed); that line opens no month
    trend, which is read per category id and so held only the filed row. A withheld total draws
    no bar and no donut. `money-flow-adds-up.test.tsx`, `mobile-reports-total-spend.test.tsx`,
    `mobile-reports-uncategorized-list.test.tsx`,
    `cashflow-waterfall-withheld.test.tsx`.
  - **The phone's Next payments are the forecast's (#1717).** The block reads `useForecast()`'s
    `upcoming_recurring` — priced by `projected_bill`, held by `bills_due` — and stops
    at this month's end as the desktop Recurring card does, with no lower bound; it took the
    recurring set and priced a bill `last ?? average`, and listed bills of next month.
    `mobile-dashboard-upcoming.test.tsx`.
  - **The phone's transaction list pages, and its header is the server's (#795).**
    `useTransactionPages(filter)` (`hooks/queries/transactions.ts`) asks for page N of a fixed 50
    and keeps the pages it has, with no cap on how many; a changed filter is a new query key,
    which is the reset. It used to ask for page 1 with a page size of everything on
    screen plus fifty, and the server's 1,000-row ceiling was a wall. The "net" line reads
    `useTransactionSummary(filter).data.net_base` — signed, per currency and converted, own-account
    transfers always out — never a sum over the loaded rows, which moved with every tap and
    raw-added currencies; `null` prints the dash. `mobile-transactions-paging.test.tsx` runs the
    real hooks against a mocked API: 160 requests of 50 for 8,000 rows on the hook, the header
    unchanged across taps on the screen. The screen is on the frontend-money guard list.
  - **A desktop link means the same list on the phone (#477; #2825, MOB-8).** The phone reads the
    desktop table's keys for every axis it offers: `txn_q`, `txn_dir`, `txn_accs`, `txn_cats`,
    `txn_min`, `txn_max`, `txn_subs`, `txn_fixed`, `txn_big` (High value: a size of 100 or more,
    in or out, one constant in `lib/types.ts` for both lists) and `txn_sort` with
    its direction `txn_sort_d`. The direction counts only with a date or amount sort; best match, a
    sort the phone does not offer and no sort at all are the date's newest first. The filter sheet
    shows High value beside the two quick filters, and under the date and amount sorts a direction
    pair (*Newest first*/*Oldest first*, *Highest first*/*Lowest first*); Reset clears both.
    `mobile-transactions-link-axes.audit13.test.tsx`.
  - **A failed read on the phone says so (#1788).** A read that failed, or answered in a shape
    the screen cannot read, is drawn empty under the desktop cards' `ErrorState` — its sentence
    (`common.loadError`) and its retry — never as a first-run sentence, a zero count or "€0".
    `components/mobile/answer-shape.ts` is the one reader: `readList(query, pick?)` keeps an
    answer only when it is a list (or `pick` finds one inside it), `readRecord(query)` only when it
    is an object, and each says `failed` when the read failed or the answer had another shape;
    before the first answer nothing has failed. A dashboard card draws `MobileCardError` where
    `MobileCardEmpty` would stand — the two self-hiding cards (investments, currency) included,
    since a failed read has not shown there is nothing to hold — and a screen draws `LoadErrorCard`
    (`mobile-ui.tsx`). On the demo the settings hub asks neither the bank sessions nor SimpleFIN's
    status, whose routes answer 404 there (#1117), and counts neither as failed: the Banks view and
    the desktop panel still ask them under the same query key, and a failure the hub's Try again
    does not ask again would never clear (#2169, `mobile-settings-demo-hub.test.tsx`). The hero, the settings hub (a count whose read failed
    reads "—"), the manual accounts, `/budgets`, the reports totals and each report tab follow it;
    the transaction list reads a page without `items` as a failed read. `e2e/bad-api-answers.spec.ts` measures it
    at 390 px; `answer-shape.test.ts`, `mobile-dashboard-cards.test.tsx` and each screen's own test
    file pin it.
  - **Reuse `BottomSheet`** (`mobile-ui.tsx`) for every mobile menu/picker/filter (period, account,
    notifications, transaction filters). Reports/Settings use real desktop hooks for their tabs/panels
    (e.g. `useNetWorthHistory`, `useDisconnectSession`+`api.sync.connect` for bank reconnect,
    `useStartTask` + `startTask.mutate("recategorize")` for Re-sort, and once it has finished
    `useInvalidateAfterTask` as the large screen does, so the questions and the lists refresh, #2004); a few genuinely desktop-only flows
    (Enable-Banking cert, rules editor, full notification-channel CRUD) fall through to a `Generic`
    "manage on a larger screen" panel. SimpleFIN Bridge and Country and time zone do too (#1932):
    a row each, titled by its topic, the SimpleFIN one only where the register offers the topic
    (`isTopicOffered`, the hub reads `useBankRoute`), so the Bank connections view's "under
    Settings, SimpleFIN Bridge" names a row that exists, and a line of the phone's own beside that
    shared sentence says it is set up on a larger screen. The view's opening line follows the
    route as well (#1936): Enable Banking and its 90 days only on an Enable Banking installation,
    SimpleFIN Bridge's own page on a US or Canadian one, a bare "Active bank connections" where only
    import reaches. The hub's Bank connections row follows it too (#2158): Enable Banking's session
    count only on its own route, SimpleFIN Bridge's state (connected with its accounts, refused, or
    not connected; `useSimpleFinStatus` is asked on that route only) on a US or Canadian one, and
    that no bank links in the country where only import reaches; the view's "No bank connections
    yet" stands on Enable Banking's route alone. No phone view renders a desktop settings section,
    and a full phone view of either needs her design (#1936); `mobile-settings-bank-route.test.tsx`,
    `mobile-settings-banks-row.test.tsx`.
  - **A phone delete that takes data with it asks through `useConfirm()` (#1376).** The phone's
    own idiom — the button turns into its own confirmation, inline — stays for what deletes
    nothing (disconnecting a bank, the bulk re-sorts). Deleting a manual account cascades its
    transactions, so `Manual()` in `mobile-settings.tsx` asks the account card's question word for
    word: the count fetched on the tap, the red line, the count on the button. `DialogShell` is a
    bottom sheet under `sm`, so no phone form was invented. `mobile-manual-account-delete.test.tsx`
    renders the screen and asserts nothing with `force: true` leaves before the dialog is confirmed.
  - **A phone settings row carries its page's one name (#1905).** A row of the settings hub that
    opens a topic of the register (the view-to-topic map in `mobile-settings.tsx`) is titled with
    that topic's `labelKey`, in the hub and in the bar over the open view, so a page is called the
    same on a phone as on a larger screen, in every language: the owner's decision of 2 October
    2026, after her rule that one page carries no two names. Rows with no topic keep a
    `mobile.set.*` key: Bank connections (the list on the Sync & matching page, which takes only
    that page's demo lock), Manual accounts and Envelopes. `mobile-settings-names.test.tsx` holds
    every row to its name in English and Dutch.
- **Three navigations, three places (deel 2).** `/help` with no `?p=` is a START PAGE: five
  questions in the reader's words, then the four group tiles, then the route for a first visit —
  and no sidebar at all. Opening an article gives it two margins: the left column is ONLY that
  page's own group with "All topics" above it as the way back, and the right column is "On this
  page" (`##` only, `xl` and up, never on the phone). Navigation between documents on the left,
  navigation inside this one on the right; they used to be stacked in one column, which is why a
  1207px nav appeared in an 1100px window. The chrome strings — questions, route, group lines,
  headings — live in `components/help/help-ui.ts` with the rest of the English-only chrome, never
  in `messages/`.
- **In-app help (`/help`)**: the corpus is markdown under `docs/help/*.md`, written in English, and
  `frontend/scripts/gen-help.mjs` turns it into JSON at build time. Same bytes in the repo and in
  the app — `release_preflight.sh` runs the generator with `--check` and fails when the committed
  JSON is not what a fresh run produces.
  - **Drawings** are named, not carried: `:::figure <id>` on its own line, where the id is a key
    of `components/help/figures/index.ts`. The SVG lives in a `.tsx` component and is rendered
    **inline** — `var(--c-fig-…)` does not resolve inside an `<img>`, so an image would keep the
    light palette in the dark theme, and that is the designer's one non-negotiable. Her twelve
    `--c-fig-*` colours (four inks × ink/`-bg`/`-line`, both themes) live in `globals.css`; the
    rule is **the colour names the figure, not the verdict** — ochre is the account balance, green
    Safe to spend, blue-grey net worth, terracotta what leaves the household — and those four
    names belong to the help and nowhere else. Every label inside a drawing is an entry in an `L`
    object rendered as `{L.key}`: `eslint.config.mjs` errors on JSX text under `src/components/**`,
    and the object doubles as the labelset a translator would be handed. `gen-help.mjs` refuses an
    id the registry does not hold, so a typo is a build failure; `help-structure.test.ts` holds
    the other direction and the twelve colours in both themes.
  - **Metadata** sits in an HTML comment at the top of each page (`group`, `order`, `summary`,
    `keywords`); no file under `docs/` uses YAML front-matter and a second convention is worse.
    `group` must be one of the **four** in `GROUPS` — an unknown group is an error, not a page
    that silently vanishes off the index. It was five until deel 2: `start` said WHEN a page is
    read where the other four say what it is ABOUT, so every beginner's page had to sit in two
    places at once. It came back on the start page as a route of three steps, which is not a
    category. Each group also carries a `line` — the QUESTION it answers, drawn on its tile in
    place of a list of its first two articles.
  - **The markdown subset is deliberately small**: `#`/`##`/`###`, paragraphs, flat lists, `>`
    quotes (reserved for text the app itself shows, quoted verbatim), tables, and
    `:::note|warn|key` callouts. No fenced code blocks and no nested lists. Inline: `**bold**`,
    `*emphasis*`, `` `code` `` (one or two backticks), links. `code` inside emphasis is the one
    nesting that works, and it comes out as sibling spans rather than a nested type. A bold name
    the sentence calls a control — press **Re-sort**, the **Categorize** button — or a tile — the
    **Coverage** tile (#1837) — must be a label `en.json` has, and on a translated page (`docs/help/de/`) a label of that language's file
    (`scripts/check_help_button_names.py`, #1594); a control that is gone is written in
    `*emphasis*`, because bold says it can be pressed today.
  - **A page stays under about 2,000 words** (#1590): the other half of the owner's rule of 24 September 2026, whose first half is a drawing above 1,500 (`check_help_standard.py`). `scripts/check_help_length.py` refuses an English page past 2,000 words. The pages that were longer on 26 September 2026 are listed in it, each capped at its length that day plus a hundred words, and the list only shrinks: lower a cap when a page is trimmed, drop a page once it is under the ceiling, never add one. Trim where the text gets better for it, never to dodge a drawing.
  - **A link between pages is written as a filename** — `[…](property-and-debt.md)` — and rewritten
    to `/help?p=property-and-debt`. That way the offline link check over `docs/**` catches a
    rename; an in-app URL written literally would be invisible to it.
  - **THREE generated files, and the split is a measurement.** `catalogue.json` (id, title, group,
    order, summary, keywords) is what a LIST needs and is imported by the command palette, which
    lives in the root layout — so it is downloaded on every route. `content.json` holds the parsed
    bodies and is imported only by the help screen. Merged into one file the corpus reached 130 KB
    minified in the layout's chunk. `figure-definitions.json` holds the glossary's `fig:` sentences
    that the panel behind a dashboard figure shows; they rode in `content.json` until #1378, so
    seven dashboard cards imported every article to read eighteen definitions. Import from
    `@/lib/help/catalogue` when you only need names, and from `@/lib/help/figure-definitions` for
    what a figure means. `frontend/src/app/the-dashboard-carries-no-help-articles.test.ts` follows
    every static import of the root layout and the dashboard page, and fails when `content.json` is
    among them.
  - **A doc from elsewhere in `docs/` can be READ INTO the corpus** rather than copied: add it to
    `INGESTED` in the generator with the metadata a help page would carry itself.
    `docs/self-hosting/configuration.md` is ingested that way — it is generated from
    `backend/app/core/config.py`, so a copy would be a third spelling of the same table and the
    one that drifts. A link from an ingested page to a sibling that is NOT a help page renders as
    the path in code, not as a dead link and not as an external URL: an install may have no way
    out to the internet.
  - **A page can be read in the reader's language** (#496, the owner's decision of 25 September
    2026). `docs/help/<locale>/<page>.md` is that page translated by hand, and a reader whose app
    runs in that language is shown it in place of the English page — PER PAGE: every page without
    a translation stays English, with the English-only note under it as before, and the note is
    not drawn under a translated page. The generator writes the translated pages and nothing else
    into one overlay per language (`frontend/src/lib/help/content.de.json`), which the help screen
    loads on demand the way a locale dictionary loads: an English reader downloads none of it and
    `content.json` does not grow. A translation is the same page: its group and order are the
    English page's, and a file with no English page is refused; its title, summary, keywords and
    body are its own. It keeps every heading id of its English page, written as `{#id}` on the
    translated heading, because a link into the help names an anchor and not a language
    (`check_help_links.py` fails on an id missing or extra). It quotes what its own reader sees:
    `check_help_citations.py` holds `docs/help/<locale>/` against that language's messages, and a
    path there starts at that language's name for Settings. Every such path, bold or not, is read
    step by step against the menu in that language (#1905): the settings register's group and
    topic titles (`components/settings/registry.ts`), or, in a section or paragraph about a phone,
    the phone's own settings tree (`mobile-settings.tsx`). A phone row that opens a topic carries
    the topic's title, so one page has one name on both menus; only the rows with no topic (Bank
    connections, Manual accounts, Envelopes) are names of the phone's own. A bold path ends where
    the bold does, so each of its steps must be a title in full. A link out of it is written to the
    English file (`../balances.md`), which the offline link check can always resolve. Only German
    is wired; the help's chrome (`help-ui.ts`), the command palette's titles and the wiki stay
    English. The seven day-one pages exist in German since 25 September 2026, read once by a second
    reader for tone and accuracy; `check_help_de_subset.py` (a preflight stage) holds that each is
    present and is a translation, not a copy or a stub, and cannot read whether the German is good.
  - **A hosted Balance's help leaves out what is about a server** (#2874). `lib/help/catalogue.ts`
    names the self-hosting pages (`configuration`, `giving-balance-a-name`, `trust-on-your-phone`)
    and `lib/help/index.ts` the sections (by heading id; a section runs to the next heading of its
    level or above). Where the system config says `deployment: "cloud"`, the help screen's index,
    groups, search and pages and the command palette's help group leave them out, and a link into
    one keeps its words without the link; a self-hosted Balance, and one whose config has not
    answered, shows every word. A list in code, not a marker in the markdown, because a marker is
    words against the page's cap; what a hosted reader has instead stands in a section of its own
    (`backups#in-balance-cloud`). `index-self-host.test.ts` holds each id to the English page and its
    translations, and holds every settings topic a hosted Balance offers to a help section it is
    shown. A passage a hosted reader IS shown that names the server's `backend/.env` or
    `backend/data` reads in hosted words instead (#2903): `lib/help/hosted-wording.ts` lists, per
    language and page, the plain text the page says and what replaces exactly that stretch, the
    words around it keeping their formatting; `index-hosted-wording.test.ts` holds each passage to
    one run of its page, every hosted page in English and German to naming no server file, and no
    hosted page to more words than its self-hosted one.
  - **The same corpus is the repository's wiki** (13 September 2026): `scripts/gen-help-wiki.mjs`
    (`npm run help:wiki <dir>`) writes a wiki-shaped copy — callouts as GitHub alerts, the explicit
    anchors dropped for GitHub's own heading anchors with every link rewritten to them, the figures
    rendered to SVG through Vite's compiler and `react-dom/server` from the very components the app
    draws (their `rgb(var(--c-…, r g b))` fallbacks make them stand alone), pages named after their
    titles, a `Home`, a `_Sidebar` and a `_Footer` that says where the source is. A link to a heading
    no page carries fails the build. `.github/workflows/help-wiki.yml` runs it on every merge to
    `main` and pushes the output to the wiki's own repository, replacing everything, unless the
    record the last publish left in the Actions cache names the same pages in the same ISO week
    (#2297: a billed minute per merge that changed no page); the wiki must exist once (Settings → Features → Wikis, any first page) before a
    token can push to it. `gen-help-wiki.test.mjs` pins the transform on a fixture and runs the
    generator over the real corpus as a process — Vite will not start inside the Vite that runs the
    test.
  - **A page is linked FROM the screen it is about**, with `<HelpLink page="<id>" />`
    (`components/help/help-link.tsx`). The help index, the in-help search and the command palette
    are the browsing entrances; they all ask a reader to already know an answer exists. Six
    day-one pages are placed this way (#489) and `src/lib/help/day-one-links.test.tsx` renders each
    screen and asserts the anchor — the pairs are listed in the test, deliberately not imported.
    The seventh, `what-balance-does`, has no screen of its own: it answers what the app is for at
    all, so it sat in the onboarding head beside `getting-started` and — the label being a
    translated generic — printed "Help" twice. It is reached from the first sentence of
    `getting-started` instead, and the same test measures that hop.
    The link label is a translated generic ("Help"), never the catalogue title: those come from the
    English corpus and would print English inside a Dutch or German UI.
    **Three more entrances (#490, owner 20 September 2026: A)**, each in a slot a screen already
    reserves for a mark: `reports` beside the report builder's way back to Insights on
    `/insights/builder` (her brief keeps the reports help under the builder until Insights has a
    page of its own; it stood in the Reports page head beside the period picker until Insights
    replaced that page); `the-transaction-list` as the first box of the
    list's tool row; `duplicates` riding the duplicates dialog's title as the board's rides its
    `<h2>`. `scripts/check_help_links.py` measures that each lands. The other nine pages without
    a static entrance stay so — and since her answer of 21 September 2026 that is a rule, not a
    gap: **the help mark belongs to the title of a surface — one per route or dialog, never per
    card; a page whose subject is a card keeps its entrance in the explain foot of the panel that
    card belongs to.** The three built above are exactly that (titles of their surface). By the
    rule: `what-balance-does`, `money-in-and-out`, `forecast-and-subscriptions` and `glossary` are
    reached through a figure's explain foot (the glossary's `fig:` entries point at them:
    Cashflow, Total spending, Reliability, Income/Expenses); `what-you-are-worth` sits behind the
    net-worth foot's pointer to `property-and-debt` (her pointer, kept); `balances` has no figure
    definition and `moving-money` and `figure-not-right` have no route, so all three stay on
    index, search, palette and foot — "geen verlies: vier wegen". The dashboard head is the one
    route whose title she and the owner drew as a group (notices · rule · capsule), and her
    answer of 21 September 2026 (evening) makes that the rule's named exception, not a gap: **the
    dashboard route's head is a group and not a title, and it gets no mark.** A mark there would
    hang either on a word that is no head or on the edge of a group, and would put a button in
    the calmest row of the busiest screen; every panel on the board has its own explain foot, so
    the board has one way in more than most surfaces, not one fewer (#490).

- **A confirmation may not outrun the write.** `localStorage` refuses in a private window, on an
  exhausted quota, and in a browser set to block site data — and every writer in
  `use-dashboard-config.ts` caught that refusal into a bare `// ignore`, so hiding a card raised an
  Undo bar reading "{card} hidden" for a change the next load erased. That is worse than silence:
  the reader is told it worked. The four setters now **return whether the write landed** and the
  three surfaces that speak append `dashboard.customize.notRemembered` when it did not. The change
  still happens on screen — refusing it because storage is full is a second, worse surprise — and
  the Undo still works.
  - The writes moved OUT of the `setConfig` updaters to make that possible. A state updater must be
    pure (React may call it twice) and cannot hand anything back, which is exactly why the outcome
    was being discarded; a ref mirroring the state keeps the reads fresh without either problem.
  - **Reset is the largest of these actions and had the least to say.** Hiding one card got a bar
    with an Undo, under a comment calling a silent disappearance unacceptable; putting the whole
    board back got no bar, no Undo, and did not even close the modal. It now uses `restore` — the
    whole-config setter — because reset replaces three things in one tick and the per-card setters
    cannot express its Undo.
  - There was **no test anywhere in the frontend that made `setItem` throw**. The block named
    "storage that cannot be read" exercised an empty store and a corrupt blob and nothing else, so
    all four swallowing catches were unreached. `use-dashboard-config.test.ts` now covers the write
    side, including the case that must stay `true` (an `ALWAYS_FULL` card refusing to go compact
    wrote nothing, but there is no unsaved change on screen to warn about).
  - What is still silent, deliberately: changing a card's SIZE has no toast at all, so there is no
    false confirmation to correct. Adding one is a design decision, not a repair.

- **A CHOICE BELONGS TO THE READER, NOT TO THE BROWSER** — the line nobody had drawn, drawn on
  30 August 2026. Measured first: this install held **thirty** server-side rows saying "I dismissed
  that" (dashboard alerts 13, recurring-tab overrides 8, rule suggestions 7, app settings 2) and
  **zero bytes** saying "this is my board". Every dismissal already travelled between devices and
  no choice did — a split that fell out of where each feature happened to be built, not one anybody
  chose. `recurring_tab_override.py` had even written the principle down ("stored here so it
  survives page reloads and device changes") without it ever reaching the layout.
  - **The server is the truth; `localStorage` is a mirror.** The theme and the locale are read while
    the first frame is painted, so waiting for a request there would trade a board that resets for
    a board that flashes. Paint from the mirror, ask the server, reconcile — `lib/reader-prefs.ts`,
    `GET/PUT/DELETE /api/v1/preferences`.
  - **Ten keys travel**: the board's layout (the ground's curve with it, off by default since
    config v8), Zen (absent reads as Zen since 13 September 2026; only `"0"` is the full board),
    the locale, the theme, the recent categories, two dismissed notices, the welcome card's route
    or close (`welcome-card`, #1276), the Insights row of six (`insights.row`), and the saved
    transaction filters. The last is not a
    preference but **work the reader made and named**, which is heavier to lose than a layout.
  - **Two deliberately stay on the device**, both about meaning rather than size: the four WebAuthn
    app-lock keys (a credential registered here is not one there) and
    `balance.offline.last-live-read-at` (its whole content is "when did THIS browser last reach the
    API" — shared, it would tell a phone that has been dark for a day that its data is two minutes
    old). Neither outlives a sign-out where the browser honours `Clear-Site-Data` (#1763):
    `POST /auth/logout` and `POST /auth/logout-all` answer with `"cache", "storage"` (#1778), so
    in a secure context the whole mirror goes as well, and the server's copy repaints it at the
    next sign-in (`security.md`, Login / sessions).
  - **The migration lives in the browser**, because the backend cannot see `localStorage`: the first
    load after the upgrade finds the server has no answer for a key this browser does, and pushes
    it up. An existing reader keeps their board; nobody starts again at the default. A
    config-VERSION migration, by contrast, stays in the mirror (`rewriteMirror`): it re-encodes
    what this browser already held, and sent to the server it would land over what the reader
    chose since on another device — v8 (13 September 2026) was the first bump after the server
    existed and did exactly that until it was caught in review. Only a choice travels.
  - **A write survives if EITHER side took it**, so a blocked `localStorage` now costs a slower
    first paint and nothing else. The "not saved on this device" sentence added the day before is
    therefore reserved for the case where BOTH refused — a rule that changed the moment the server
    existed, and the tests say which side they are measuring.
  - **An allowlist, not a free key/value store.** It caps what a bug can write and it is the one
    place a reader of the code can see where the line runs
    (`backend/app/models/reader_preference.py`).

### i18n

- Lightweight custom provider (no next-intl). **EN is the source language** (`messages/en.json`).
  Fallback chain: active → `en`. All 22 language files are under `frontend/src/lib/i18n/messages/`.
- **`en` is American English, for every English reader** (#1822, the owner's decision of
  30 September 2026): *categorized*, *color*, *canceled*, *checking* where British English says a
  current account, *cash flow* in two words, *two weeks* for a fortnight, *checked* for a ticked
  box. The `lang` field of `en` in the locale registry is `en-US` and is what `<html lang>` says (`languageTag()` in
  `locales.ts`); `bcp47` stays `en-GB`, because it is the FORMATTING tag, and date, number,
  currency and the first weekday follow the installation's country (#1799), not the language.
  English copy never assumes the reader's currency is the euro: a converted figure is "in the base
  currency", an example amount carries no sign, and the English help's examples are in dollars.
  `src/lib/i18n/en-us-spelling.test.ts` holds `en.json` and the English help (the pages, each
  drawing's label set, `help-ui.ts`) to that. Code spans, link targets, anchors, placeholders and
  dotted or underscored identifiers are not read, and neither is a help page's `keywords:` line:
  a British reader searches with the British spelling, so a page may list both.
- **A spelling-only change to `en.json` is cosmetic for the translations.** It must not make the
  twenty machine-filled locales look stale or send them to the translator: in the same commit,
  re-record the moved keys' hashes (`sha256(english)[:12]`) in `source-hashes.json` (where the
  key is on the trail) and in `en-source-snapshot.json`, key by key, so
  `check_locale_source_drift.py` and `check_en_source_moved.py` stay green. A change of MEANING is
  not cosmetic: null those keys in the target locales and run `i18n:translate` instead.
- **An English text that stops naming the euro takes the euro out of every translation** (#1928).
  #1850 rewrote 25 texts from "euros" to "the base currency" and re-took the snapshot as if the
  change were cosmetic; every other language, Dutch included, went on saying euro over a dollar
  total. `scripts/check-i18n-base-currency.mjs`, the second half of `npm run i18n:check`, fails on
  any translation that names the euro (€, EUR, or its language's word, from a short list per
  locale in the script that tells Europe apart) where the English does not, and names the keys. The refill: `node scripts/check-i18n-base-currency.mjs --null` nulls those values in the
  twenty machine-filled locales, then `npm run i18n:translate -- --locales=<xx>` per locale (the
  workflow below); Dutch is never nulled, it is rewritten by hand.
- **Notation follows the installation's country, the language chooses the words** (#1799, the
  owner's decision of 30 September 2026). `getActiveBcp47()` — the tag every number and date
  formatter uses — is the reader's language written in the installation's country
  (`lib/installation-region.ts`, `intlTagFor`: `<lang>-<COUNTRY>` where CLDR knows the pair, else
  the country's own locale): en in the US writes 9/30/2026 and 1,842.50 and starts its week on
  Sunday, en in the UK writes 30/09/2026 and starts on Monday, nl in the Netherlands writes what it
  always did. `getActiveLanguageTag()` is for the words the platform writes (a country's name,
  "yesterday", the language a report or a digest is asked for in) and keeps the language. The week's
  first day is `getWeekStartDay()` (`Intl.Locale#getWeekInfo()`, else the backend's CLDR day). An
  installation that never chose a country writes as before the setting (the language's own tag). "Today" is
  the installation's day (`lib/dates.todayIso`, `installationToday`, `instantIsoDate`) and a server
  stamp is written on its clock (`formatDateTime`, `formatTimeOfDay`), not the browser's; `toIsoDate`
  is for a calendar `Date` only. A server stamp's DAY is `instantIsoDate(new Date(utcStamp(stamp)))`,
  never its first ten characters: the stamp is naive UTC, and a receipt's generated name, a hidden
  duplicate's date, an import's head and a hand-kept balance change named the day before after
  midnight (#1973). `<InstallationRegionSync />` fetches the region once signed in; a
  zone this browser does not know is refused alone, the country and the base taken all the same
  (#2004).
- **Dictionaries are code-split** (the 22-locale set was ~680 KB gzip of First Load JS):
  `messages/index.ts` statically imports only `en` (source + fallback, needed for first paint);
  the other 21 locales are lazy `import()`s in `LOADERS`, loaded on demand by `loadLocaleMessages()`
  and cached into `MESSAGES`. The provider is already en-first (starts on `en`, switches post-mount),
  so the async load adds no new flash. The translate script's `regenerateIndex` emits this shape —
  **never re-add static `import xx from './xx.json'` for all locales** (it re-bloats every page).
- **Dutch (`nl`) is HAND-MAINTAINED native Dutch — NEVER machine-translated.** It's one of
  Balance's biggest markets, so its copy must read like real Dutch, not a literal DeepL render.
  `nl` is in `HAND_MAINTAINED_LOCALES` in `scripts/i18n-translate.mjs`, so the translate run skips
  it (it never overwrites `nl.json`) and instead PRINTS which `nl` keys still need a manual
  translation. `--check` (in preflight) still requires `nl` complete, so a new key can't ship
  without proper Dutch. **When you add a key: write the Dutch yourself in natural, idiomatic NL
  (use `je/jij`, conventional finance terms — saldo, uitgaven, vaste lasten, overboeking, vermogen,
  abonnement; never false-friend literals like "Voorraad"/Stock, "Haven"/Port, "Catwalk"/runway).**
- **One concept, one word — the designer's NL/DE word list is `messages/../terms.json`**
  (`frontend/src/lib/i18n/terms.json`, from her `ANTWOORD-woordenlijst-NL-DE-4-september.md`, #826).
  Per concept it names the word that stands (*rekening*, *begroting*, *kasstroom*, *sync*; *Umsatz*,
  *Umbuchung*, *Abgleich*, *Abo*, *Vermögen* …), the words retired for it, and the exceptions where
  a retired word is a different concept (*account* for the login account, *Tagesgeld* in the
  owner's own landing sentence). `scripts/check_i18n_terms.py` (preflight + CI) fails on a retired
  word anywhere in `nl.json`, `de.json` or the landing copy; `de-concept-consistency.test.ts` reads
  the same file for its German headwords. **Change the word in terms.json first, then the
  strings** — and when a retired word turns out to mean something else in one string, add that key
  or phrase to `except` rather than rewriting the sentence around the gate. An exception reaches no
  further than that (#1995): a phrase exempts the word inside it, not the rest of the value, and a
  key exempts that key (an entry ending in `.` every key under it), not a longer one. Two rules decided most
  of her list: the word the bank itself uses wins, and no English word where an established own
  word exists (Dashboard and Backup stay). A third, from 28 September 2026: *uitgegeven* for
  spending, *besteed* only where a sentence is about an envelope — so `spent` lists as exceptions
  the Insights keys and the assistant's, the merchant pill's and the empty spend pattern's sentences,
  and the steps of the Expenses figure's trace (#1981).
- **One REGISTER per language, where one has been decided — German `du`, Dutch `je` (#829, #505).**
  The word list above settles which word; this settles how the app addresses the reader, and it is
  the same defect one level up. `de.json` said `Sie` in 213 values and `du` in 90, split along no
  screen and no namespace: `Verbinden Sie Ihr Konto` on one screen, `Verbinde dein Konto` on the
  next. Both decisions are the owner's own words — the German landing says `du`, the hand-written
  `nl.json` says `je` 245 times. The rule lives in `scripts/lib/i18n-spelling.mjs`
  (`ADDRESS_FORMS`), so it is asked at BOTH moments: `i18n-translate.mjs` instructs the translator
  and then REFUSES a value that comes back formal, and
  `i18n-address-form.test.ts` holds every file afterwards. **A locale is listed only where the
  owner has decided** — the other twenty have no register decision, so the rule says nothing about
  them rather than guessing. It refuses the ambiguous case too: sentence-initial `Ihre`/`Sie`
  meaning *their*/*it* reads to a German eye as formal address, so those three values were
  rewritten, not exempted, and the rule carries no allowlist. Scope is the message files only —
  the landing has its own copy (measured: 95 informal, 0 formal) and the backend's
  `report_export_i18n.json` holds labels, not sentences (measured: 0).
- **The core sentences live in `about` (#1821): `benefit`, `whatItIs`, `forWhom`, and `tagline`
  (#1858).** What Balance is, for whom, and its main benefit are said on the landing, in its three
  heads, in the README, the PWA manifest, the three package descriptions, the help's map
  (`what-balance-does.md`) and the GitHub description; each place is that key word for word. The
  tagline (what kind of app, and where its bank sync reaches) is the founding subline after the
  benefit, and opens the founding page's meta, og and twitter descriptions; only the German
  subline may drop its hosting clause, and only when it cannot stay within two lines (the
  designer, 1 October 2026). English and Dutch take two lines at 1440 and 1024; the German short
  form takes three, which the owner accepted on 2 October 2026 (#1858), and the Dutch fits two
  only because the founding head column's right margin is 58px, not her 72. That column keeps its
  640px at 1024 as well: below 1185px the letter beside it would have under 280px of text, so it
  stands under the head at the section's full width instead (the designer, #2129). The app's own `<meta
  name="description">` reads `about.whatItIs` (`layout.tsx`); every other place is held to it by
  `scripts/check_core_sentences.py` (preflight + CI; `--github` runs in `public-smoke.yml`). `nl` is
  hand-written here too and is the Dutch landing's own hero; for German the landing's hero is the
  source, because `de.json` is machine-filled. **Change the key and the places together** — the gate
  prints each place that still says the old sentence.
- **Changing what a key MEANS? Rename the key.** `i18n:translate` fills what is *missing*, so it
  cannot see a changed value: the key exists, therefore it is done. Editing an English string in
  place leaves the twenty other languages holding a translation of the sentence you just replaced —
  silently, in the files nobody reads. Renaming makes it missing everywhere, so it flows through
  translation once. This is for a change of MEANING; a typo fix in place is fine.
- **An ambiguous English word must arrive in the sense this app means.** A `bill` is a charge
  that falls due, never a draft law; a `stock` is a share in a company, never inventory or a
  percentage; a `balance date` is an account balance, never a balance sheet. Measured before
  anything said so: `Upcoming bills` was a draft law in de, fr, es AND sv (#756). The translator's
  prompt now says it (`scripts/i18n-translate.mjs`), and `ambiguous-sense.test.ts` holds it
  afterwards — per key and per locale, anchored on the English so a new key is covered the day it
  is added. It rejects the words that carry the OTHER sense; it cannot tell whether the chosen
  word is the best one.
- `{count}` is formatted with the locale's thousands separator; so is every other numeric
  placeholder except `year`, `version`, `day` and `month`, where a separator would be a defect
  (`lib/i18n/context.tsx`). Money is NOT covered by that — a bare number needs more than grouping,
  so amounts go through `formatEur` at the call site.
- **Cover the amounts (#1090, F4)** — `lib/amount-mask.ts` holds the moment as a module flag
  (nothing stored: it survives the tab and not the reload, her rule), `coverFigure` applies hers
  to one formatted string (the first digit run becomes `••••` — four dots since her build letter
  of 21 September 2026, four blocks before; symbol, unit, code, sign and a
  `/100` stay), and `formatEur`, `formatWholeCurrency`, `formatMoney`, `formatDecimal` and
  `formatAxisLabel` call `coverIfAmountsCovered` on their way out — so every figure through them
  is covered at once and no call site changes. `formatCount` is not covered: a count of rows is
  not an amount. The redraw rides the I18n provider: it subscribes to the flag and mints `t`
  anew, so every reader of `t` rewrites its figures; `useAmountsCovered()`
  (`lib/amount-mask-context.tsx`) is for the switch alone. `CoverAmountsSwitch` is the eye in
  the chrome row beside the theme (design-system.md has the measure); the palette's
  `action-cover-amounts` is the same switch. `amount-mask.test.ts`, `cover-amounts-switch.test.tsx`.
- **A running sync says what it is doing** (#1187): `lib/sync-progress.ts` turns `/sync/status`
  into one line — phase word from `header.syncPhase.*`, the account it is on, the count so far —
  and both sync rows render it: the desktop menu row in its meta slot (compact: account over
  phase word, bounded to 120px), the phone's sheet row on its second line (full). The backend's
  `progress_message` is English and is never shown.
- **The desktop menu row carries her two states and her groove** (#1195, the owner's (b) of
  21 September 2026 — the menu row, not a sixth glyph: the 11-September chrome rule stands). At
  rest `header.updatedWhen` with the elapsed-time ladder ("updated just now"); while it runs
  `header.syncing` with `header.accountsOfTotal` ("3 of 7") beside it, the counter being the
  server's `current_account_index` — 1-based, set in the transactions phase, cleared by the next,
  never served outside a run — and a 2px track along the row's bottom edge (`data-menu-progress`,
  `bg-accent` fill, absolute so the row keeps its 32px) at that fraction, full through the short
  phases after the accounts and empty before them. The full sentence stays in the row's title.
- **The sync row is the activity row** (#1454, her A4 of 25 September 2026: "de syncknop wordt de
  activiteitknop: dezelfde plek, dezelfde groef"). `SyncMenuRow` and the phone sheet's sync row
  both draw `useActivity()` from `layout/activity-row.tsx`, in the same place and with the same
  track: rest as above; one job its word (`header.syncing` for a sync — `mobile.syncing` on the
  phone — `activity.running.<kind>` otherwise) with its counter (an import's in rows, and its
  list line names the file it is on); more jobs `activity.manyRunning`, the track at the smallest fraction;
  done, a tick and `activity.done.<kind>` with its count for the strip's 8 s (the undo toast's duration), only
  for an outcome that arrived while the page was open — an import's files added up and said once,
  when no import runs any more (#1541); failed, a danger dot on the glyph
  (`data-menu-dot` / `data-row-dot`) and `activity.failed.<kind>` until the list is opened (how far
  this browser has read is `balance.activity.seen` in localStorage). A click opens her list under
  the row, inside the menu or the sheet, which stays open; its "Sync now" does what the row's click
  did. Its lines wrap and are never cut (#1660): when a word and its time do not fit side by side, the
  time goes to the line below. The list is `GET /activity/recent` (backend-architecture.md) — the import
  too since #1541, when it became a task on the server: the dialog sends every file in one
  `POST /transactions/import/bank/start`, follows the task through `useTask("import")` while it is
  open, and may be closed at any time (the tab hold and the dialog lock of #1454 are gone). The
  query is fresh on every mount (`staleTime: 0`, the persisted cache would otherwise stand for a
  reload), and it asks the ledger's screens again when an imported file arrives in the list, so
  that happens with the dialog closed. A sync's running state still comes from `/sync/status`.
  `sync-menu-row.test.tsx` and `mobile-header.test.tsx` pin the states.
  **With the menu shut, a failure is on the avatar** (her answer of 25 September 2026, evening):
  `UserMenu` holds `useActivity()` too, and draws `data-avatar-dot` (8px `bg-danger`, a 2px ring of
  `--c-bg-base`, top right on the circle's edge) only for a failure, never for "done"; the button's
  name gains `header.tasksFailed`. The seen mark is one store for every holder of the hook, so
  opening the list clears the row and the avatar together; opening the menu alone does not. The
  phone gets nothing until its own design (`SPEC/telefoon.md`).
- Component pattern: `const t = useT()` at the top of every component; strings via
  `t("namespace.key", {vars})`. Interpolation `{var}`; plural via `_plural` key
  (triggered when `vars.count !== 1`). Lists via `useI18n().tList(key)`.
- Dates/numbers: use `formatEur`/`formatDate` from `lib/utils.ts` (follow the active
  locale via `getActiveBcp47()` in `lib/i18n/runtime.ts`); no hardcoded locale tags in `Intl.*`.
- **An amount without a currency is in the installation's base** (#1851). `formatEur`,
  `formatMoney`, `formatWholeCurrency`, `currencyAffix` and `splitCurrencySymbol` write the base
  `/region` names when they are given no currency (`getBaseCurrency()` in
  `lib/installation-region.ts`, the euro until the backend answers); a sum over several currencies
  is the server's, in it (above). Pass a currency only for an amount in its own (an account's, a
  row's); never write `"EUR"` for a total. #2004 passed it where it was missing: the phone's
  transaction rows and manual accounts, a transfer candidate, the duplicates dialog, the balance
  after a booking, an account's balance history, restatements and moves by transfer, and a
  settlement payment. A savings goal is in the base, so the phone's goal line is the server's
  (`/dashboard/savings-goals`), never a native balance divided by it.
- **An amount the server withheld is not € 0** (#1349). A currency with no rate comes back as null
  (a NaN on the wire): `formatEur(null)` prints the dash, and a sum over rows is unknown the moment
  one row is — never `?? 0` or `|| 0` into a total. The types say so where the server does
  (`CalcStep.result`, `FigureTrace.result`, `SavingsGoal.current_balance`/`progress`, the trend's
  `months`). The five places that read it as zero now show the dash: the net-worth legs, the
  savings goals (ring, remainder and total), the phone's next payments, the lowest point under
  safe to spend (the warning still stands on the balance alone, since bills only lower it), and
  the trend ribbon, whose unmeasured month draws the track the unobserved months use.
  **Her F13 line goes with the dash** (her answer B3 of 24 September 2026, `formatters.md` § F13 —
  not the F13 of `dashboard-and-features.md`): Vermogen, Spaardoelen, Veilig om uit te geven and
  the trend card each carry `CardDashLegend` (`card-states.tsx`) once at their foot while they
  print a dash, with the report builder's own key `reports.builderUi.paper.dashLegend` (the same
  line as `import-and-reports.md`'s F13 paragraph). Each card passes where its dashes are, read
  off the values that print them: `answer` stays at rest, `detail` leaves with R17's detail.
  No emphasis, and the size of the notes where it stands: 11.5 on a card, 10.5 in the report
  builder. A drawer is a surface of its own: Veilig om uit te geven's carries the line once at its
  foot while it prints a dash (her answer of 25 September 2026). An empty track, such as the
  trend's month not measured, is not a dash and brings no line. The phone has none, because she
  decides nothing for it.
  **A withheld figure has no direction either** (#1458): where a figure's ink follows its sign,
  its dash takes F13's muted ink through `measuredInk` (`lib/utils.ts`), never the expense or the
  income ink, and it states no shortfall and carries no hand-written minus ("−—"). A net-worth
  trace withheld whole (`result` null, one refusal step) has no component steps, so the three
  legs print the dash rather than € 0.
  **One withheld part makes the whole unknown (#1581).** A comparison needs both ends, the figure
  itself included: the KPI band's income and expense pills compared a withheld figure as 0 and
  read "100%" beside its dash, and cashflow's pill set the dash in the expense ink; all three stay
  away now. The budget list's foot and group headings add a withheld row as unknown (`?? NaN`),
  never as 0: spent and available print the dash, and a withheld need leaves the "needed" line
  out rather than understating it. On the phone a goal whose balance was withheld reads
  "— / € 2.000" and its ring gets null, the net-worth change takes F13's ink and no sign, and the
  reports screen's three Cash flow tiles are the dash when no whole month was measured, or when
  one was withheld (#2011): a month left out moved the count and the average with no mark, where
  the desktop's Income versus expenses card withholds. On Insights a withheld
  month (a null income, spending or difference) sets no part of In and out's scale, breaks both
  lines and has no area (`splitAtCrossings` skips a step with a null end), so no ochre; the note
  counts it (`insightsPage.ribbon.withheld`) and names the ochre area only for a measured month
  that fell short. The masthead has no sentence about a month whose difference was withheld
  (`null < 0` is false, and it read as kept); its three figures print what was measured.
  **Every money field the server may withhold is typed `| null` (#1850, the owner's D8)**: the
  category breakdown's items and totals, an envelope's opening, spent, available, need and own
  spend, a hidden envelope's balance, the forecast's month figures and daily actuals, the annual
  and trend totals, a currency row's native balance, a holding's or an asset's value, a category's
  monthly budget and the default low-balance threshold. Each draws the dash, and what is derived
  from it follows. The money flow, desktop and phone, takes its empty state when a post or the
  spending outside any category is withheld, never the sum of the rest; the phone's report list
  keeps a withheld category with the dash and no bar, and its donut is withheld whole. An envelope
  row with a withheld spend or carry-in draws no meter and no warn ink, and its target column
  prints the dash, never "0% reached" or the silence that reads as met; the phone's Budgets row
  draws no bar. The investments card gives a withheld class, or a class of a withheld total, the
  dash for its share and no segment, never "0%"; the phone's income sources keep a withheld source,
  last, with the dash (#2004). The forecast draws no line through a withheld day and no sign on a
  withheld amount. A withheld figure sorts last, and a sum over it (`sumAmounts`) is withheld. The account's balance check is reconciled only at a difference of exactly zero: the
  server sends it on the currency's grid, so a dinar account three fils off is not reconciled.
  `cashflow-waterfall-withheld.test.tsx`, `mobile-reports-withheld-category.test.tsx`,
  `budgets-list.test.tsx`, `forecast-card.test.tsx`, `balance-check-panel.test.tsx`.
  **Nor is a withheld figure a number or a judgement anywhere else (#1954)**: no `?? 0` on an
  amount. The Budgets card's bar puts no `?? 0` behind `sumAmounts`, so a withheld spend leaves
  "inside the ceilings" at the dash and the gold without width, and a withheld Available draws no
  part over; the ready-to-assign card gives a withheld pool no chip, where it said "in balance"
  beside the sentence saying the figure is withheld; a figure panel's withheld step prints the
  dash and no sign, never 0.00; and the net-worth card judges no closed month whose change was
  withheld above or below its average month (`budget-overview.test.tsx`,
  `budgets-pool-card.test.tsx`, `figure-explain.test.tsx`, `kpi-month-pace-withheld.test.tsx`).
- **Elapsed time is one function on her F7 ladder** (`formatRelativeTime`, the owner's decision of
  21 September 2026: one way to say time, the header included): under an hour *just now* (the one
  word `Intl.RelativeTimeFormat` lacks — `time.justNow`, read outside React through
  `messageOf()` in `lib/i18n/runtime.ts`), then whole hours, *yesterday*, whole days, and from
  seven days the absolute date; the future is always absolute (R13) with an hour of grace for a
  server clock ahead. No screen composes its own "n minutes ago"; `formatSmartDate` stays the
  ladder for bare DATES (today · yesterday · N days ago · date). A stamp handed to it is dated on
  the installation's clock, naive read as UTC, as `daysUntil` dates one: it read the browser's
  day, so a New York evening was "today 22:00" in a UTC browser the next morning (#2169,
  `smart-date-installation-day.test.ts`).
- **Workflow for new strings:**
  1. Add the English string to `frontend/src/lib/i18n/messages/en.json`
  2. Run `cd frontend && npm run i18n:translate` — fills all 21 target languages. It needs no
     key on the command line: it reads the app's own assistant key from `backend/.env`. Only
     missing keys are translated; existing translations are preserved.
  3. Run `npm run i18n:check` to verify all languages are complete — keys, script ranges and
     the `{placeholder}` set of every translation against its English (#1029), and no euro where
     the English names none (#1928).
  3b. **Read what the run says about spelling.** The pipeline hands the translator one English
     sentence and a language name while the target file sits beside it unread — that is how two
     Bulgarian strings came back in Russian orthography, in a batch of one key, with every gate
     green (#566). Since #683 the script checks what came back against the file it is joining,
     in two strengths, and both print:
     - a letter the language does not have (Bulgarian `ы`/`э`/`ё`/a bare `ь`; Romanian's Turkish
       cedilla `ş`/`ţ`) is **refused** — one retry, then the key stays empty and the run says so;
     - a word one character from a word the file already uses several times is **written with a
       warning**, because the same rule fires on Dutch `uitgeven` beside `uitgaven` (59×) and
       refusing that would be worse than the defect. Read those lines; the gate behind them
       (`i18n-cyrillic-spelling.test.ts`) is where they are decided.

     Passing the whole file as context instead was measured and costs almost nothing, but its
     effect could not be measured: the defect's base rate is ~0.2%, so a twenty-trial experiment
     distinguishes nothing (#683). A brake that depends on how a model behaves today is not a brake.
  4. Prefer `en.json` + translate over hand-editing target files. A full run over twenty locales
     takes about ten minutes sequentially, so parallelise it — and give each process ONE locale,
     because `--locales` without a value translates them all and five processes then each did the
     whole set:

     ```bash
     cd frontend
     echo "de fr es it pt pl sv da nb fi cs sk sl et lv lt hu ro bg el" | tr ' ' '\n' | \
       xargs -P 5 -I {} sh -c 'npm run i18n:translate -- --locales={}'
     ```

     **`--locales=xx`, with the equals sign.** `parseArgs` only matches `--locales=`; the space
     form is not parsed at all, so `args.locales` stays null and every process translates the whole
     set instead of its one language. Five processes then each did all twenty, and the only sign was
     a duplicated line in the log.

     `nl` is never in that list — it is hand-written native Dutch. The key comes from
     `backend/.env`; it is `ASSISTANT_API_KEY_ANTHROPIC`, not `ASSISTANT_API_KEY` (that one is a
     gateway token and 401s).
- Translation script: `frontend/scripts/i18n-translate.mjs` — `SOURCE_LOCALE = "en"`, one engine.
  **DeepL was removed entirely on 8 September 2026** (owner: its quota is gone and it is not coming
  back), and with it the provider chain and the class of defect it kept producing on placeholders.
  The translator, its key and the HTTP calls live in `scripts/lib/llm-translate.mjs`, shared with
  `gen-assistant-lexicon.mjs` — which had no other engine and would otherwise have become
  unrunnable while `services/assistant.py` still reads the file it writes.
- Tests that render translated components must go through `@/test/render`
  (`renderWithI18n`); `src/test/setup.ts` forces `navigator.language=en`.

---
