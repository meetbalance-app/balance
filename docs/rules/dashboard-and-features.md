# Dashboard, budgets, alerts & feature modules

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

### Dashboard

- **One answer per window on the first load (#2696)**: `useDashboardSummary()` with no dates asks
  the month to date BY ITS DATES (`todayIso`, the installation's day the server counts in), so the
  cards anchored to the calendar month (safe to spend, the orb, savings goals) share the band's
  entry instead of a second request for the same answer; `useDashboardSummaryYoy(period, yoyMode)`
  asks the year-earlier figures only once the band's comparison is switched to them; and the list's
  foot asks its three figures in one `/transactions/summary?sides=true` (below). Measured on the
  seeded household, Chromium, cold profile, n=10: 45 reads to 41 on every load (the budget in
  `e2e/dashboard.spec.ts`). The two `multi-category-trend` years stay two reads.
- **The first screen in one read, the rest when it comes near (#2696, the owner's GO of 11 November
  2026)**: on the first load of `/` the first screen's reads (preferences, region, system config,
  accounts, the ledger's date range, activity, sync status, the questions strip, alerts, insights,
  safe to spend, assets, both summaries, the first whole month, net-worth history and entries, the
  rates, categories, financial health, the category breakdown and the daily spend) travel as ONE
  `GET /api/v1/first-screen?part=…`. Nothing about a widget changes: each keeps its key, its query
  function and its `get()`, and `lib/first-screen.ts` collects the `get()`s of one task on a path of
  its list and answers each from its own part; each task of the first load sends a bundle of its own
  until the first screen settles (on a production build three: the shell's preferences and region
  straight after the auth answer, its next four, then the dashboard's; one send only left the
  dashboard's reads to go out on their own, 40 requests a first load, #2696). The backend (`endpoints/first_screen.py`) dispatches
  every part in-process through the whole application, as a request of its own with the same
  headers, three at a time (the constant in `first_screen.py`, #2827 F6: one at a time left a long ledger's
  SQLite time unoverlapped and was slower than the fan-out; three keep a short ledger's gain), so a part is the route's own bytes (`test_first_screen_bundle.py` holds the two equal,
  byte for byte, over the Dutch and the American household, a missing and a stale rate, the salary
  month, the 1st of a month, December into January, an empty installation, and a ledger in three currencies
  with an empty month and a transfer; the page's three bundles each and together, too). Only the first load
  is bundled: every refetch and every invalidation after the first screen settles reads its own route. A bundle that fails
  (404 from an older backend, 401, a network error, a wrong shape) or a part that is not a 200 is
  read on its own, and so is its retry on that load; a bundle is waited for as long as a read's own 15 s deadline (it was 8 s, after which
  its reads asked the backend a second time while it still answered the first: a slow box's first load became 56-61 requests), and the sign-out drops
  every one on its way. The service worker stores each answered part under its own address, as the part's own read
  would have been stored, so the offline copies stay as fresh as before; the bundle itself is never
  stored. auth status and `me` stay in front: the bundle needs the session they establish.
  **The board's first reads travel as a bundle too** (#2696): for 5 s after the first screen
  settles, the reads of the cards below the fold (the board's list in `lib/first-screen.ts` and in
  `first_screen.py`: the accounts summary, the transactions card's page and summary, recurring,
  forecast, income sources, savings goals, currency exposure, the category trend's years, cashflow,
  investments and budgets) go out the same way, the reads of two frames, at most 300 ms (a hidden tab draws
  no frame), as one bundle (the cards come near over the frames after the settle; per task, a slow box sent three or four bundles), each address
  once; its refetch and every read after the window reads its own route. The update check is not on
  it, since it waits on GitHub. The board's parts run two at a time (the constant in `first_screen.py`, a gate of
  their own): all at once they ran past the connection pool and the bundle took twice its fan-out.
  A first load of the seeded household went from 19-20 requests to 7-8, the board's last answer
  as soon as before.
  **Below the fold** (`components/dashboard/defer-until-near.tsx`): the transactions card and every
  card of the board mount once they come within a viewport's height of the screen and the
  first screen has painted its figures, so their reads never queue in front of the figures on screen
  and a reader who scrolls meets loaded cards; the accounts panel mounted shut reads its summary once
  it opens or the first screen is in. "The figures" are the first load's `/api/v1/dashboard/` reads on
  the first screen's list, bundled or not: the first screen settles when each has been answered (or
  at 5 s at the latest), not when the bundle is, because the shell's own reads (preferences, region)
  are made before the dashboard has rendered and are, on a production build, a bundle of their own. A placeholder of the card's height holds its place (the
  transactions card's carries its id, so a drill-down still scrolls there).
- **F18 in the Expenses pill, month mode only (#1080, her answer of 21 September 2026)**: on the
  current month the KPI band's Expenses cell compares the 1st–today against the 1st–same day of the
  previous month (`kpi-hero.tsx` `monthToDate`, a second `useDashboardSummary` over that window —
  outside the mode the hook asks the period's own window and dedupes on the query key), as an
  amount with direction and no cents (`kpi.moreThanToDate` / `lessThanToDate`, the day in the short
  month), the badge's title and the figure's provenance panel carrying the full sentence
  (`kpi.toDateSentence`, `data-figure-comparison`, one quiet line above the reservations — a line,
  not a second door). Her shadow stripe on "the meters" was withdrawn: the band's figures have no
  bar and the band stays one line high. A month that has ended carries the percentage pill (#1540). The previous
  window counts only when its month is on or after the first whole month the server names for the
  cashflow filter (`useFirstWholeMonth`, #1744), the observed-month rule: before that the server sums an empty window to
  € 0 and every euro read as "more", so there is no pill and no sentence (#1538).
  `kpi-month-to-date.test.tsx` pins both windows on the mock, the past-month pill and the ledger's
  boundary.
- **The dashboard endpoints add and subtract exactly (#1849, ADR-0045)**: `/dashboard/cashflow`
  is the period's currency totals converted once and spread over its months (V8, so they add up to
  the KPIs with a foreign currency too, #2826 APP-2) and each net their difference; the summary's
  change in net worth and its year-earlier income, expenses, net and change
  are read back exactly and added or subtracted in minor units (a float difference reached the
  wire as 1000.2199999999998); the category breakdown's merged rows, budgets and projections are
  exact sums and one division rounded once (`services/exact_figures.py`,
  `test_dashboard_endpoints_exact.py`).
- **The month-on-month pills follow the chosen month (#1540)**: the band asked
  `/dashboard/cashflow` with no dates, which the server answers with the running month alone
  (`_resolve_period_bounds`), so Income, Expenses and Cashflow never showed a month-on-month pill —
  and six months asked would have compared against today, not against the month on screen. A
  calendar month that has ended (its 1st to its last day, before today) now asks for the month
  before it alone (`kpi-hero.tsx` `previousMonth`; asked beside the month on screen it was a share
  of the two months' total since the chart's months are spread, #2826 APP-2), and each pill sets
  the month on screen against that month, found by its label. The month before counts only when the ledger reaches its 1st
  (#1538), and a withheld Income or Expenses on either side draws no pill rather than a fall to
  zero. Any other period asks nothing (`useCashflow` takes an `enabled` flag): a salary cycle or a
  custom range has no previous calendar month in that series, and the running month, its last day
  included, keeps the F18 pill alone. The endpoint's default stays as it is.
  `kpi-month-over-month.test.tsx` pins the window asked, the three pills, the turn of the year, the
  ledger's boundary, a withheld figure and the periods that ask nothing.
- **The "above average" pill** (`avg_deviation`, `dashboard_trends.get_insights`) sets a category's
  month so far against its mean over the three whole calendar months before the running one,
  counting only a month the ledger reaches from its 1st and only a month with spending in the
  category, two at least (#1568). The window used to open 90 days before the 1st, so a single day
  of a fourth month, or the first days of a ledger begun mid-month, entered the mean as a month.
  `test_the_pill_average_is_three_whole_months.py`.
- **An average of months divides by the months the ledger saw whole (#1622).**
  `observed_months.first_whole_month` is the observed-month rule of #763 and #1538 as one helper:
  the 1st of the first month whose first day the ledger reaches, read on the caller's own filters.
  The Safe-to-spend burn opens its six-month window there (on the cashflow filter), so the runway
  and the copilot's typical month no longer average a part-month: a ledger begun on 27 June with
  100, then 1000 in July and in August, read a burn of 700 and 10.0 months where 1000 and 7.0 were
  true, and with no whole month yet the burn is 0 and the runway a dash. The envelope board reads
  it on its own spend filters: *Average spent* averages only the observed months of its twelve (it
  divided by twelve, so three months of 400 proposed 100), the one-click suggestion takes its
  median over the observed months of its three (a month before the ledger entered it as a zero),
  and `expected_income` is null until all three of its months are observed, because its sentence
  names three. The savings goals apply the rule itself (`observed_months.first_whole_month_from`)
  to each goal account's first day, its first booking or the day it was added (#1537). The copilot's
  insights engine starts its subscription creep and spending velocity there too (#1713,
  `docs/rules/copilot.md`). The five older
  inline copies of the rule read it too since #1781, each on its own filters: the pill's average
  and its merchant window, the Insights page, the forecast history and the financial health
  (`test_the_whole_month_rule_is_read_in_one_place.py`). `test_a_young_ledger_averages_what_it_saw.py`.
  **The client reads the rule, it does not apply it (#1744).** `GET /dashboard/first-whole-month`
  names the first whole month per scope (`cashflow`: the dashboard's cashflow filter; `spend`: the
  board's spend filters), and every screen that asked "is this month whole" reads it through
  `useFirstWholeMonth` and `ledger-bounds.isWholeMonth`: the KPI band's two comparisons, the
  income/expense card on both surfaces, the Safe-to-spend pace, the phone's hero and the
  Insights masthead. They set `/transactions/date-range`, which counts every account, against the
  month themselves, so a hand-kept account's older bookings made whole a month the cashflow
  figures had seen only part of. The date range still bounds the period controls. A per-day
  denominator asks for a day, not a month: the route names the cashflow filter's first booking day
  beside its first whole month (`cashflow_first_day`), and the spending pulse on both surfaces and
  the phone's annual chart start there (#1975), where a hand-kept row of May beside a bank link of
  17 June stretched the average over days the figures never saw; the copilot's month on month
  takes the band's floor, the cashflow's first whole month
  (`test_first_whole_month_per_scope.py`, `whole-month-is-the-servers.test.ts`,
  `*-starts-where-the-server-does.test.tsx`). It names the first day with money out on that
  filter too (`cashflow_first_spend_day`, #2150): the category trend card counts the ledger's span
  for its empty year once the ledger holds spending in any year, where it saw only the two years it
  fetches and said "none yet" on years of spending further back
  (`test_first_whole_month_names_the_first_spend.py`, `category-trend-empty-year.test.tsx`).
  **Suggest** in the Set budgets dialog (`budget-settings.tsx`) fills in the board's own suggestion
  (#1977), so the rule is the board's: `GET /budgets/plan-suggestions` (`budgets.py`) serves
  `suggested_allocations` for every top-level category that is not income. A category with a row
  gets its row's figure from the board's own call (the same ids, so a branch stops where the
  board's does; the same openings for a target's top-up); one without a row gets its whole branch
  with nothing carried in. The dialog divided a category's own outflows on synced accounts by its
  whole months, so a parent spending through its subcategories was offered next to nothing. With
  nothing to suggest Suggest stays off and its hint says why.
  `test_set_budgets_suggests_the_boards_figure.py`, `budget-settings-suggest.test.tsx`.
- **Too little data is its own state — it is not the empty state and not the full one (#750).**
  Measured on a fresh install (2026-08-30): a database with one account and six transactions over
  three days reported financial health **grade A, 87/100**, and the same database with nothing in
  it reported **grade F**. Both came of parts that scored full *because* there was nothing yet to
  fall short of. The rules that follow from it:
  - A component that cannot measure anything is `available: false` and scores 0 — it must never
    take the top band by default. `financial_health.py` refuses three such cases explicitly: a
    fixed-cost ratio with `recurring_count == 0` (nothing detected yet ≠ no fixed costs), a
    net-worth delta whose baseline stand is the same stand as the current one (`delta_since ==
    as_of` on a single snapshot — a change over no elapsed time), and a savings goal whose
    `on_track` is null (#2012): one without a target date has no pace to keep, and it leaves the
    goals part instead of counting as on track from 50 % saved. A target date is optional, so a
    reader whose goals have none loses the part, and with two parts left the score is the dash
    (`test_a_goal_without_a_target_date_is_not_on_track.py`).
    A goal in its target month asks the whole remainder as `required_monthly` (as an envelope target
    does), and one past its date with money missing is `on_track: false` (#2825, TIME-6): both read
    null before, so the card, the goal-risk alert and this part went silent at the deadline
    (`test_audit13_time_goal_target_month.py`).
  - **Its money inputs are `Money` in the base (#1849, ADR-0045).** The fixed costs, the income of
    the last whole month, net worth and the net-worth line reach `compute_financial_health` as
    `Money`, each read once from the figure the endpoint has always reused
    (`financial_health.from_unconverted`: exact where that figure comes from a converted path,
    rounded once to the base's minor unit where it does not yet), and a withheld one is `None`,
    never NaN. The fixed-cost ratio and the trend are divided and compared with the bands exactly,
    so a ratio on an edge is inside its band (750.21 of 2,500.70 is 30 % and scores 25, where the
    float quotient scored 20); the score and its `measured` ratios stay floats
    (`test_financial_health_parity.py`).
  - **It works out no whole summary (#2696).** Net worth, its change over the period and the
    income of the last whole month are read through the helpers `get_summary` is built from
    (`_net_worth_change`, `_cashflow_in_period`), at one read of the conversion and of the cashflow
    filters, where it ran the whole summary for the period and again for that month and kept six
    fields: about half of its time on the first screen. The inputs equal the summary's fields
    exactly (`test_financial_health_reads_no_whole_summary.py`).
  - Below `MIN_AVAILABLE_COMPONENTS` (3 of 4) the score is **withheld**: `total` and `grade` come
    back `null`, the trace carries `result: null` and a formula saying why, and the tile draws the
    em-dash it already draws for a failed fetch. Rescaling hands each missing component's 25
    points to the survivors, so two of four means each survivor decides half the grade.
  - Sums are safe on day one; rates, shares, thresholds and attributions are not. **The sum stays,
    the statement waits** — a repair that blanks the card fails the rule as surely as one that
    keeps the false claim.
  - **Every threshold on this path is MEASURED, not chosen**: render the card against a rising
    ledger and read back the first value at which its sentence holds. Two of the four were settled
    that way and both first guesses were wrong. Income sources: at 1, 2 and 3 payments from one
    counterparty the sentence is word for word the same, because with one source the share is 100%
    by construction — so the axis is PAYMENTS (≥ 2, the card's own `income.emptyHint` promise) and
    emphatically not distinct sources, which would silence the single-employer reader the warning
    exists for. Income vs expenses: with 0/1/2/3 completed months the card said "over 1/2/3/4
    months" — always one more than there were, because `/dashboard/cashflow` buckets the running
    month like any other. The denominator now counts completed months only (`MIN_WHOLE_MONTHS`),
    and below one the answer takes the em-dash while the chart keeps every bucket. Completed is not
    whole: a month counts only when the ledger's first booking is on or before its 1st (#1538), and
    the empty state's date follows the same rule — with no ledger it names none.
  - Money flow is the one in this class with no threshold to find: rendered against no savings
    account, a savings account at € 0 and one at € 500, the sentence "the rest came out of savings"
    is identical — it reads the sign of `income − expenses` and never consults
    `accounts_balance_savings`, which the same response already carries. Repairing it needs four
    new sentences, so it is the designer's and is collected as a question rather than guessed.
- **A card's fill must measure the thing its sentence names.** "N% of your month's room used" was
  computed as `monthly_burn / (safe_to_spend + monthly_burn)` — a six-month trimmed mean of past
  expenses over a balance plus that same mean — so it never moved with what was spent. **Measured
  after the deploy, on two running instances**, and the pair is the whole lesson. On a ledger with
  eighteen months of history the old formula printed 11.7% and the new one prints 12.3% — both
  round to **12%**, so the repair is invisible there. On a fresh install the old printed **0%**
  beside "97% of the month gone" with € 157 spent, and the new prints **6%**. **This is not a
  day-one defect, and the "12%" is not the evidence of it** — with history the six-month mean and
  the month's own spending sit close enough that the bar looks right whichever it divides by. That
  is exactly why it survived eight months, and why only an install with no history could expose it.
  What was wrong is not that the number was far out but that it could not move: `monthly_burn`
  excludes the current month by construction (`booking_date < month_start`), so nothing a reader
  spent between the 1st and today reached the bar at all. Three sources already held the
  correct definition and only the card disagreed: `SPEC/orb-maandruimte.md` ("maandruimte =
  veilig_nu + wat er deze maand al is uitgegeven", with a section titled "Waarom niet
  `monthly_burn`"), the orb on the same board, and `docs/help/safe-to-spend.md`. Both surfaces now
  read `month-room.ts`, whose two exports are complements by construction, so the bar and the orb
  cannot drift apart again. `monthly_burn` stays where it belongs: the runway in the card's footer.
  That tile is labelled **`Dekking`** (`safeToSpend.runwayLabel`, her `DEKKING` of 3 September,
  `ANTWOORD-dashboard-3-september.md` §I4): one word that says what it measures — how long the
  buffer lasts — so "buffer" stands once on the card, at the amount that IS the buffer; on day one
  it reads `Dekking —`, not measured because there is no monthly charge to divide by. The phone's
  tile reads the same key.
  **The pace waits for a whole month (#1538).** The bar and both pace sentences draw only when the
  card's month is on or after the first whole month the server names for the cashflow filter
  (`useFirstWholeMonth`, #1744), the observed-month rule `_dashboard_helpers.py` already applies. Measured on a fresh
  install whose ledger began on the 23rd, the fill stood at 6% under a tick at 83%: a pace for
  three days of a month. Below the floor nothing takes their place. The phone carries the same
  floor on its hero pill (neither *On track* nor *Short*; nor while the figure is withheld or
  still loading, #2011, which drew the red *Short*) and on its Savings rate tile, which keeps
  its dash under the same floor — the pill for today's month, the tile for the month the PERIOD
  ends in (#1718): a past month the ledger did not see from its 1st has no rate, and Year to date
  or the last 3 or 12 months keep theirs on a ledger younger than the window, as they did when the
  tile waited for today's month. The period's FIRST month was tried and took those rates away.
  **The phone dashboard follows its period (#1718).** "Net this month" (the Cash flow tile) and
  "vs. last month" (the change in net worth) stand only for the running month; any other period
  gets its own label and `kpi.deltaSince` with `net_worth_delta_since`, the desktop's rule
  (`deltaBaselineIsOlder`) deciding within the running month. A period that ended before today
  drops the hero's Savings and Investments tiles: both are today's (`account_balances_in_base` and the
  holdings carry no date) and no summary field carries them for a past day, so they would stand
  beside a net worth of another day, as the desktop drops its legs for a past headline.
  `mobile-dashboard-past-period.test.tsx`.
- **A per-day figure divides by the days the LEDGER covers, not by the days the calendar does.**
  Every period but "All" is a calendar shape, and `buildWindow` fills each of its days as a
  measured zero — right for a day you had an account and spent nothing on, wrong for a day before
  you had one. Measured on the day-one instance (six transactions, € 156,90 over three days) the
  same total printed as € 52 / 22 / 5 / 2 / 0 per day across the five presets, and at twelve months
  the card said the reader spends nothing per day. `coveredDays` in `spend-pulse-window.ts` clips
  the window at the cashflow filter's first booking day (`cashflow_first_day`, #1975); all five then
  give € 52. **The sum does not move** — the dropped days carry zero — and when the clip bites, the
  label names the window (`spendPulse.perDaySince`, her rule: name the DATE, not the condition)
  instead of leaving the period label to imply it.
- **A day or a month before the ledger is not drawn as a zero either (#1538).** The clip above
  covered the figures while the drawings went on counting the calendar. The spending strip now
  gives a day before that first day its slot and no mark, as it does a day that has not happened
  (the 3px stub means "measured, nothing spent"); the phone's Reports chart starts at its month,
  and with no booking on the cashflow filter it is not drawn and the three annual tiles read `—`.
  The phone's Income vs expenses card waits for one whole observed month, the desktop's
  `MIN_WHOLE_MONTHS`: a month counts once it has ended and the ledger already existed on its 1st,
  the server's rule (`observed_months`, read through `useFirstWholeMonth`); below it the card says
  `mobile.emptyTrend`.
- **The full board on day one, measured (#1687).** The six lines #1538 read off the code were
  measured on 2 October 2026 by `frontend/e2e/day-one-board.spec.ts` (config-and-conventions.md
  says how to run it); five got a floor, and two of those reach every installation, not only a
  young one. **Spending pulse's weekday histogram** waits for the busiest-day sentence's floor,
  every weekday seen twice among the period's covered days (`spend-pulse-cycle.ts`), counted on the
  period and not on the ledger's age: on the running month it is absent from the 1st to the 13th
  on any ledger. **The phone's Reports › Cash flow** counts and averages whole months only (ended,
  and the ledger on its 1st, `useFirstWholeMonth`), so the running month never counts and, the tab
  being a calendar year where the desktop card is a rolling twelve months, all three tiles read `—`
  in muted ink through every January. Both reaches are on record in a test and wait on the owner
  and the designer. The other three: the wide net-worth column's third leg reads *Record them* on
  a recorded count of nought, as the narrow card did; the phone's net-worth change takes the
  desktop's gates (no line at a change of nought, *after something was added* for an entry in the
  running month); the phone's Category trends draws months before `observed_from_month` and after
  the running one as unmeasured outlines. **Money flow got no floor**: with the categoriser run the
  dominant reading never lands on the uncategorised heap of this ledger, and the drawer's sentence
  of nought posts is kept by her v4.8 ruling; the spec records both lines and asserts neither.
- **Uitgavenpatroon counts on the KPI's date, and a withheld day is not a zero (#1708).**
  `GET /dashboard/daily-spend` chose its rows on `booking_date` and grouped them on
  `coalesce(transaction_date, booking_date)`, so a purchase on the 30th booked on the 1st came back
  as a day outside the period it was fetched for and was drawn in no month: September's strip
  summed to 20 where Expenses said 100. Both now use `booking_date`, the date the Expenses KPI's
  window uses, so each row lies inside its period and a month's days sum to that month's Expenses
  (the weekday cycle now reads the booking day); to the cent with a foreign currency too, since the
  days are the period's one fold spread over them (V8, #2826 APP-2). A day holding a currency with no rate is `null`
  (`DailySpendDay.total` is `float | None`, `total: number | null` in `types.ts`), and
  `buildWindow` keeps it: the desktop card gives it no mark, does not count it among the days
  without spending, and withholds every figure over the period with it — the average per day and
  the total print `—`, the peak and the busiest weekday are not named, its weekday gets no bar and
  its week in the drawer no fill (the server's `any_unmeasured`). `perElapsedDay` and
  `periodTotal` return `null` for such a window. The phone card reads the same rows and has not
  been changed with it.
- **A preset that cannot go anywhere is disabled, and its condition is its own.** "Vorige maand"
  clamps its target up to the ledger's first month, so on an install whose oldest transaction is in
  the current month it selected the month already selected: the popover shut and nothing happened,
  while the two arrows making the same journey rendered `disabled`. The condition is
  `earliestMonth !== null && shiftMonthValue(currentMonth, -1) < earliestMonth`, computed inside
  `period-picker-flyout.tsx` so all three call sites get it. **Not `canGoPrevMonth`**, which is
  keyed on `selectedMonth` and would take the button away from a reader sitting in the ledger's
  oldest month with a previous month full of data to jump to.
- **The seeded monthly budgets are cleared on an install that never set one of its own**
  (migration `b3f6d21c8a47`). Migration 001 seeds eight ceilings totalling € 1.200 that no reader
  chose, and the budget card reports them as "€ 113 of € 600 budgeted". The test is at INSTALL
  level — a ceiling that differs from its seeded amount, or one on a never-seeded category, is
  proof of an opinion and then every ceiling stays. Per-row was unanswerable ("still 400" and
  "chose 400" are the same row), and the two obvious per-row signals both measure nothing:
  `updated_at` is already later than `created_at` on 29 of 30 categories in a database created
  seconds ago (later migrations rewrite those rows), and a database with zero transactions carries
  16 envelope postings, every one `source_type` `system` or `month_close`. Measured against four
  databases before it was written; the two real ones clear nothing.
- **The phone and the desktop answer the same question with the same figure.** Two divergences
  were measured and closed on 2026-08-30: `perElapsedDay` in `spend-pulse-window.ts` is now the
  ONE definition of spend-per-day (the phone divided by days that carried a charge and printed
  € 52 where the desktop printed € 5), and `mobile-period-picker.resolvePeriod` caps the current
  month at today the way `dashboard-page.monthValueToRange` always has (on the 3rd the phone asked
  for all 31 days, 28 of them in the future). The phone's hero also reuses the desktop's own gates
  and strings — `safeToSpend.emptyLine` when no account is connected, `kpi.emptyLine` on the
  wealth half, and the cashflow trace's row count for the four stat tiles — instead of printing
  `€ 0,00` nine times over an empty install.
- **Nothing asks for notification permission on its own.** The dashboard used to fire
  `Notification.requestPermission()` 900 ms after first mount and wrote its "already asked" flag
  *before* the request, so dismissing the browser chip silenced that path for good. Removed; the
  deliberate route is Settings → Notifications (`useWebPush().subscribe()`), which asks in
  response to a press. `dashboard-page.test.tsx` gates the absence.
- **A pot the transfer pass moved says so (#1185).** A manual account follows every transfer to
  or from a linked account (`transfer_matcher`, one-sided pass, `balance_source: "transfers"`).
  Its card then reads "verschoven door overboeking · 15 sep" — never "bijgewerkt", which is an
  action of the reader's — and the line under it says what the pass follows and what it cannot
  see: a transfer between two manual accounts, and interest. Measured 15 September 2026: six
  shifted savings balances under "bijgewerkt vandaag" read as a broken sync; beside the bank the
  arithmetic was exact for all six. `moved-by-transfer.test.tsx` pins both labels.
- **A pot lists which transfers moved it since the stand the reader stated (#1196).** The
  one-sided pass writes `transactions.moved_manual_account_id` where it adjusts a hand-kept
  balance; `GET /accounts/{id}/movements` lists those rows since `balance_as_of` (or the
  account's creation), newest first, in the pot's own terms — the amount it gained (the negation
  of the source leg, a sign and no sum; a leg in another currency converted into the pot's
  currency at the rates held now, as the pass converts it, #1574), the account it came from. `MovedByTransfers` stands in
  the drawer beside `WhyItMoved` and mounts only for a hand-kept account with `balance_source:
  "transfers"`. The migration backfills the pass's IBAN tier over history and nothing else — a
  guess written into history would be worse than a null.
  **Taking the row away takes the move back (#1340):** `transfer_matcher.reverse_manual_balance`
  (the transactions endpoint's `_reverse_manual_balance` until #1566) reverses a hand-typed row's
  own move AND the matcher's move on `moved_manual_account_id` — hide, undo import, merge, the
  double-import repair, the sync hiding a pending row the bank dropped (#1606) or marking a booking
  as a statement row's copy, and a force resync that clears the account (for the days it reloads)
  reverse it; unmerge, the repair's undo and the bank listing a dropped row again re-apply it. A
  pending row booked under a new id hands its move to the booking instead, or gives it back when
  the booking moved the pot itself; a booking that took a pending row over and is then marked as a
  statement row's copy hands that move on to the row that stays when its transfer mark goes there
  (`hand_over_move`, #1980), never to a row the reader typed (#1388), and otherwise gives it back. A hidden row was reversed when it was hidden, so deleting it
  reverses nothing more, and re-typing it is refused (409) until it is restored. **Saying the row
  is no transfer takes the move back too (#1609):** the three PATCH paths that lower the flag (the
  field, a real category, "back to automatic") reverse the pass's move once through
  `reverse_pot_move`, the pot half of that step, and clear `moved_manual_account_id`, so the pot
  stops listing the row, an unmerge re-applies nothing and a later pass moves the pot again only
  when it reads a transfer again. Only the column goes on a hidden row, which hiding already
  reversed. **Linking the row to its other leg by hand takes the move back too (#2273):**
  `POST /transactions/{id}/transfer-partner` gives back the move either row carries, the same way
  and with the same loan check (422), when the other leg holds the money itself: a row on an
  account whose balance the bank states, or a row typed on a hand-kept account. A statement row
  imported onto a hand-kept account moves no balance, so its pair keeps the pass's move, the one
  place the money arrived. With no rate to convert the move back the pot keeps it and the row its
  record. **None of these reaches back past the stated balance (#1566):** a move dated before the
  pot's `balance_as_of` (else its creation day), the pass's own anchor (#626,
  `transfer_matcher.moves_count_from`), is inside the figure the reader stated, and nothing takes it
  back or puts it back. Marking the row a transfer again by hand moves nothing, because the pass
  skips a row the reader decided. **A move in another currency comes back converted (#1574):** each
  of these takes it back or puts it back in the pot's currency, as the pass made it: the move the
  pass kept on the row (`moved_manual_minor_units`, #1743), and for a move made before that column
  the row converted again at the rate that made it (`transfer_matcher.moved_by`, a rate typed
  without an ECB quote included, #1849); with no rate left to convert such a move the pot keeps it,
  and un-marking then keeps
  `moved_manual_account_id`, so the pot still lists what it holds.
- **A hand-kept account in a currency with no rate says so under its balance (#2130, her B9c of
  5 October 2026).** A transfer in another currency is marked and moves nothing, so the card of a
  hand-kept account that is not a card, whose currency is in the shared accounts summary's
  `unconvertible_currencies`, carries "No rate for AED: a transfer in another currency does not
  move this balance." in the second ink directly under the figure (`accountsPanel.noRateLine`;
  `account-card.test.tsx`). Only for a currency the ECB never quotes, the transfer pass's own rule
  (#2150): the card reads the base currencies of `GET /region/options` (the ECB's quotes and the
  euro), and a quoted currency whose rate is only not here yet gets no line, since its transfer
  waits and moves the balance once the rate arrives. A hidden account has no card on the panel.
  The pass leaves the pot when EITHER currency is unquoted (#2169), so a pot whose own currency
  has a rate (a dollar pot fed from a dirham account) carries one line per other listed
  unquoted currency, "No rate for AED: a transfer in AED does not move this balance."
  (`accountsPanel.noRateFromLine`); a pot with its own line carries no other, since that line
  already covers every other currency. The summary lists a currency once an account that counts
  is held in it, so the line states the rule for this pot, not that such a transfer happened.
- **A linked account's card names what the last sync could not do for it (#716).** The card
  reads the shared `useSyncStatus` query and, when `account_errors` holds an entry for this id,
  the age line becomes the failure's sentence in the warn ink (`sync-failure.ts` splits
  `<kind>: <diagnostic>` — `session_expired`, `incomplete_sync`, `transactions_missing`,
  `provider_error`, `database_error`, `unexpected_error`, `balance_unavailable`) and the diagnostic
  follows under the head in the muted
  mono every quotation from elsewhere uses; a hand-kept account never reads one. Both branches
  are pinned (`sync-failed-line.test.tsx`), because "show nothing" also passes on a card that
  never reads the field. The card is not on the frontend money list (the generator's scan).
  **The headline says what the next run does (#1776).** `incomplete_sync` ("sync incomplete ·
  retried next run") is written only for an account the run rolled back, a session interrupted
  mid-pagination, which the next run asks for again. A gap the bank's shortened window left, a
  page or buffer cap and rows the bank sent without a readable amount or without an id are
  `transactions_missing` ("some transactions missing", nl "er ontbreken transacties"): the next run
  starts at the latest booking minus the overlap and does not ask for those again, so the old
  headline was untrue there; a gap and the rows share the one note (#1972). A consent the bank
  ended, by the session's status or by a refused page, is `session_expired` ("link the bank
  again"), never `incomplete_sync`, whose retry every next run was refused again (#1972).
- **A balance older than the last sync says its date (#1399).** `balance_unavailable` (the bank
  refused `/balances` and no running balance rescued the figure) reads "balance of
  <balance_as_of>" — her answer C9 of 25 September 2026, nl "saldo van 10 sep." — in place of the
  age line, the only place on the card the age can go. Her reason, "The bank gave no balance
  today.", is that line's tooltip (`title`) while the day of `last_synced` is today; on a later
  day "today" would not be true, so there is none. The note is process memory (a restart or the
  next run clears it), so the card also compares the two dates it keeps: a linked account whose
  `balance_as_of` is earlier than the local day of `last_synced` reads the same line, in the warn
  ink. A rescued figure is stamped today and an unmeasured one has no `balance_as_of`, so neither
  ages; a note on an account with no `balance_as_of` still reads "bank sent no balance". Pinned in
  `sync-failed-line.test.tsx`; the phone shell has no per-account line.
- **A hand-typed row carries its kind, its notes and its tags from the form** (#1074, her F7;
  the owner's decision of 20 September 2026 — A: no hand-typed row on a bank-linked account, that
  400 stays). `ManualTransactionCreate` has `kind` (income · expense · transfer, optional so an
  older client is served as before), `notes` and `tags` (tidied by a validator: trimmed,
  de-duplicated without case); `signed_amount()` is the one number the endpoint stores and moves
  the balance by — income positive and expense negative whatever was typed, a transfer as typed.
  A transfer is stored with `is_internal_transfer=True` under `cat_internal` (the flag is the
  reader's own conclusion about their own row); `cat_internal` typed as a category is refused
  (422), as the PATCH refuses it (#1956). The dialog draws three pressed pills in the
  envelope detail's kind-chip form above the amount, hides the category for a transfer, and
  carries the detail panel's note and tag fields. The endpoint half is on the money-path guard
  and lands by applyscript; `test_a_hand_typed_row_carries_its_kind.py` (strict contract until
  then), `manual-transaction-dialog.test.tsx`.
- **A hand-typed row without a category goes to the engine** (#1388, the owner's answer of 24
  September 2026). The form's empty choice read "— Automatic —" while the endpoint stored it as
  `cat_uncategorized` with `is_manual_override` and `is_locked_by_user` set, so no rule, sync or
  re-sort ever filed the row. Only a picked category or the transfer kind makes the row the
  reader's own now; without either both flags stay False, the category starts empty and the
  endpoint runs `apply_categorization` on the row before the commit (flushed first: the decision
  row points at it) — filed, or waiting in Uncategorized as a question, like a synced row.
  Unlocked, it is also the transfer matcher's at the next sync, import or re-sort: its bank leg
  pairs with it, and the hand-kept balance still moves once. Naming another own account makes it
  a one-sided move between own accounts, but it moves no other hand-kept balance (the owner's
  decision (b); `test_a_hand_typed_row_moves_no_other_balance.py`). The picker's empty row reads
  `categorize.pickerNoCategory` ("No category"); `transactions.manualCategoryAuto` is gone. Rows
  saved before stay locked and are still asked about (`waiting_conditions` in
  `services/questions.py`). The endpoint half is on the money-path guard;
  `test_a_hand_typed_row_without_a_category_goes_to_the_engine.py`,
  `manual-transaction-dialog.test.tsx`.
- **A hand-typed row on an account deleted while the request ran is a 404 (#2167).** The endpoint
  reads the account once and commits the balance it moved; with the row gone the UPDATE matches
  nothing and the `StaleDataError` answered 500. It is caught at the flush and the commit, rolled
  back, and answered "Account not found.", no row written
  (`test_a_hand_typed_row_on_a_deleted_account_is_a_404.py`).
- **The unit is the grip (#893)** — her rule of 20 September 2026, and it has no exceptions: the
  non-digit part of a number is the grip. For an amount that is the currency symbol
  (`ExplainableAmount`); for any other figure its unit; a figure without a unit is given one —
  the well-being score is written `72/100` with `/100` as the grip. Not the whole figure, and no
  small mark beside it; size, ink and hover of the grip unchanged. `ExplainableUnit`
  (`figure-explain.tsx`) takes the digits and the unit as the card writes them and makes the unit
  the button; `FigureExplain` reads a `DerivationTrace` (now exported from `types.ts`) as inputs
  and a result — each input in its own unit (money by code, days counted, months one decimal, a
  0–1 score as a percentage with its weight after it, a score out of 100 as itself), the English
  formula off the screen, input names localised through `figures.input.*` with the English label
  as fallback. Sites: the forecast's reliability `%` (the word beside it keeps its own popover —
  that one explains the projection, not the number), the KPI strip's well-being `/100`
  (`useFinancialHealth` now passes `financial_health_trace` through), and by applyscript the
  Safe-to-spend card's runway `mo` and daily allowance `/day`. `monthly_burn` stays backend-only,
  and the registry says so: `TracedFigure.shown = False`, the one such row, pinned by
  `test_traced_figures_registry.py`. `buffer.v1` on the phone waits for her phone design (her
  own parking). `figure-explain.test.tsx` (the unit as the way in).
  `DerivationTrace.recomputes` rounds a recomputed figure to its `result_precision` by the money
  core's one rule, a half away from zero on the decimal the float reads back as (#1849): with
  `round()` it refused a daily allowance of 5.35 / 2 shipped as 2.68
  (`test_derivation_recomputes_one_rule.py`).
- **A value history can be corrected one observation at a time (#1089, F71)** — the owner's
  decision of 20 September 2026 (A): edit and delete one valuation or snapshot, the existing
  `source` column as the origin, no free note, no migration. Backend: `PATCH`/`DELETE
  /assets/{id}/valuations/{valuation_id}` and `/investments/{id}/snapshots/{snapshot_id}`
  (`ManualAssetValuationUpdate`, `InvestmentSnapshotUpdate`; 404 for a row that is not the
  item's, 409 for a move onto a date another row holds — one observation per date, the rule
  `add_valuation`/`add_snapshot` keep); after either write `_promote_newest_valuation` /
  `_promote_newest_snapshot` puts the item's `current_value`/`last_valued` on the newest row
  that remains (with none left the item's own figure stands, unless it is the deleted row's own
  amount and the row is the figure by date (not older than `last_valued`; an older row of the same
  amount is history, #1341): then it goes with the row, `current_value` 0 and `last_valued` empty, because a figure
  replaced on its own day, an asset's seed row replaced by a value change that day, has no day left
  to stand on, and net worth must never show a deleted amount; #2825, INV-2 follow-up,
  `test_a_deleted_value_never_stays.py`). **A holding's figure becomes a row before
  a row replaces it (#2825, INV-2):** `_keep_the_stated_figure` stores the figure, dated `last_valued`'s
  day, when `add_snapshot`, a `PATCH` of `current_value`, a correction that moves a row past it
  (`update_snapshot`) or the UPO import writes a row dated after it
  and no row stands on that day or later, as an asset's create seeds one; deleting that valuation gave
  the holding nothing (or only older history) to fall back on, so it kept the deleted amount. A
  back-dated row leaves the figure and writes no copy. Investments keep ONE promotion rule
  on all four writing paths — add, correct, delete and the UPO import (`_promote`, #1341, #1565):
  the newest row becomes the figure only when its date is at least the holding's own `last_valued`
  date, because a value set at creation has no snapshot row and a back-dated valuation, a
  correction or deletion of an older one, or an old statement replaced it; `last_valued` is stamped
  with the valuation's own date (the moment itself for today), never the day of the write. When
  the row corrected or deleted carried the figure (`_carries_the_figure`: dated at least
  `last_valued`, or the newest row holding the same amount — its whole-minor-unit twin equal to
  the figure's, exactly, since #1849, where half a cent took a dinar a fils apart for it — because
  a hand valuation was stamped with the day it was typed until #1409, and the import and a
  correction until #1565), the newest remaining row takes its place. `PATCH /investments/{id}` with a
  `current_value` upserts today's snapshot (source `manual`), so the history and the net worth
  read back from it see the edit, and `useUpdateInvestment` reads that holding's history again
  (#1565). Assets need no such rule: their create and PATCH write a valuation row, and one per day
  (#1978): a PATCH's value replaces the row today holds, as `add_valuation` replaces its date's, so
  net worth on that day reads the value typed last. A PATCH added a second row for today, and
  adding or moving a valuation onto that day answered 500; both now replace or refuse every row a
  doubled day holds (`test_assets.py`). Frontend: the
  shared
  `settings/value-history-list.tsx` (date, figure, difference, `source` as a micro-label when it
  is not `manual`; figure and difference in the item's own currency, which each panel passes as
  `currency`, since every observation is stored in it: the list fell back to the base, so a CHF
  asset in a euro installation read "€" in its history, #2144,
  `value-history-own-currency.test.tsx`; pencil → inline date and value fields, Save hands over only what changed, a
  refused write keeps the row open and says so; cross → dialog → delete); the list holds the
  writes itself (`useUpdateAssetValuation`/`useDeleteAssetValuation`,
  `useUpdateInvestmentSnapshot`/`useDeleteInvestmentSnapshot`, picked by `kind`) so the two
  panels, both on the money list, only mount it — by applyscript.
  `test_a_valuation_can_be_corrected.py`, `test_an_older_valuation_keeps_the_figure.py`,
  `value-history-list.test.tsx`, `hooks/queries/investments.test.tsx`.
- **The board's two defaults, both the owner's decisions of 13 September 2026.** Zen is ON: the
  `dashboard.rest` preference being absent reads as Zen and only an explicit `"0"` — what the
  pill's "Everything" half writes — is the full board (`lib/rest.ts` holds the key and the rule;
  `use-rest-mode.tsx` starts at Zen so a fresh install's first frame is right, and the inline
  stamp in `app/layout.tsx` sets `data-rest` before the first paint by the same rule). The
  ground's curve is OFF, for a fresh install and — once — for every existing reader: config
  version 8 reads any `ground: true` stored under an older version as v7's own default rather than
  a choice and writes `false` back (the version constant `lib/ground.ts` exports for it; the stylesheet
  paints the wash alone and adds the curve only under `body[data-grond="on"]`, which the no-flash
  script sets for a `true` stored at v8 or later). Both choices travel with the reader through the
  preference store, not only this browser. Consequence for the design harness: `render.mjs` seeds
  neither key, so an unauthenticated or fresh-account render now measures the Zen board without a
  curve against her FULL, curved still — on the review instance the reader's own stored choice
  wins after the reconcile, exactly as before.
- **All fifteen cards are on for a fresh install, and a card without data starts COMPACT** — her
  form (3) for #764 (20 September 2026): head + the sentence from the drawn empty state + the
  action if there is one, no drawing area. The default config's empty `hidden` list and the
  default compact three are untouched; compact-empty is a STATE, not a preference — nothing is
  saved, and the card grows to its full form by itself the day it has data. Mechanism:
  `CardEmpty` marks its card through `useMarkCardEmpty` (`use-rest-mode.tsx`) while it is
  mounted, and the masonry board stamps the same `data-compact` the preference stamps on the
  wrapper, so the CSS half (`[data-compact="on"] .card`) is one set of declarations; the
  preference wins over the state (a card the reader set compact stays compact). A `CardEmpty`
  that is one SECTION of a card with data — a tab with no rows, a chart slot waiting for its
  second point — says `section` and marks nothing. The band above the board has no compact
  geometry, so its cards are unchanged. `empty-card-starts-compact.test.tsx`.
- **The welcome card** (#1276, her drawing A2 of 25 September 2026, with the three demands of
  #1283): four steps, the same count for both routes. Step 1 is the choice *Link a bank* ·
  *Import a file* and stays after it as a ticked line with *Change*; whoever imports never meets
  Enable Banking. The step to do carries *Continue*: Enable Banking → `/settings/enable-banking`,
  *Choose a file* and *Check the columns and import* → the import dialog, *Link an account and
  sync* → the accounts panel. The board appears after step 3; the card then shrinks to one line
  above it with step 4, *Set your month* (`/settings/salary-cycle`), and ×. Done = an active
  account with transactions AND the salary cycle on, or the close. Every tick is a fact the page
  hands in (Enable Banking = app id AND certificate, never "an account exists"); the one fact no
  server holds, the file just picked, comes from the dialog (`onFilesChosen`, with `keepOnClose`
  so *Continue* resumes the review). Route and close are one reader preference, `welcome-card`.
  Not on the phone shell, which she has not drawn. `onboarding-card.test.tsx`.
- **The shell on day one** (#765 §2–§8, the owner's decision of 20 September 2026; §1, the
  welcome card's form, is hers and split off): the passkey invitation is one component
  (`components/auth/app-lock-invitation.tsx`) rendered by the desktop page AND the phone shell on
  the dashboard route — it stood inline behind a ≤1024px test the phone shell never reached; the
  phone's bell dot counts alerts and insights, what its sheet counts, and the sheet words both as
  the desktop list does (`alertText`, `insightLabel`, #2227, #2239); an empty ledger begins
  today (`lib/ledger-bounds.ts`, one reading for the period hook, the dashboard page and the
  report preview: no *All* window into 2000, date fields start at today, ← does not step into
  empty months); disk-space and backup alerts leave the money line for their own row under the
  head (`BoxNotices` in `insights-pills.tsx`, drawn only while there is one); the board's
  `last_sync_at` is seeded from the last successful sync (`sync_history.last_success_at`, #1296) at start (`main.py`
  `restore_last_sync_at_from_ledger`, never moved backwards) so a restart no longer reads as
  "never synced"; the phone's currency card filters the base out (the euro until #1849) and hides
  at zero foreign rows like the desktop card; Safe to spend waits for the accounts query before
  saying "connect an account", like the KPI beside it (the last two by applyscript — both files are on the frontend
  money list). Tests: `app-lock-invitation.test.tsx`, `ledger-bounds.test.ts`,
  `insights-pills.test.tsx` (the box's own row), `test_sync_first_run.py` (the restart seed).
- Backend default: `exclude_internal=true`. Frontend must **explicitly** send `false`
  to see all transactions.
- All dashboard aggregates use `today_local()` from `app.core.timezone`
  (the installation's timezone, #1799), not `date.today()` (UTC).
- Budget percentages are scaled per month (see `endpoints/dashboard.py`).
- **Envelope budgeting (A2)**: persistent ledger tables
  `budget_envelopes` + `budget_envelope_postings` (migration 040) now back
  month budgets and carry-over. Service: `app/services/budget_envelopes.py`.
  API: `GET /budgets/envelopes`, `POST /budgets/envelopes/allocate`,
  `POST /budgets/envelopes/adjust`,
  `POST /budgets/envelopes/move` (both postings under ONE `source_id`, so a move can never be read
  back as two unrelated adjustments; ready-to-assign does not move). The three answer with the
  row the board draws: read off the board's own walk (`derived_board`), so a subcategory budgeted
  on its own keeps its spend on its own row in the answer too, where walked alone its group folded
  it in (#2012, `test_the_answer_to_a_budget_write_is_the_board_row.py`);
  `GET /budgets/envelopes/close-preview`, `POST /budgets/envelopes/close-month`,
  `GET /budgets/plan-suggestions` (the board's suggestion for the Set budgets dialog, #1977).
  UI: `/budgets` (`components/budgets/`) on a large screen — its own route since the board left
  Settings — and the read-only summary inside phone Settings. `GET /dashboard/categories` uses the
  envelope effective budget for single-month periods. A month key's year lies between 1900 and
  2100 (`normalize_month_key`, #1624): outside it the envelope endpoints answer 422 before anything
  is written. `0000-01` used to be stored and then broke every board read after it, because the
  walk anchors on a category's earliest month and `date(0, 1, 1)` does not exist. The bound is on
  the month a caller names; the arithmetic around it (`shift_month_key`, `month_bounds`) may step
  past it, as the look-backs of January 1900 do. A key that is not a month at all (`abc`,
  `2026-13`) is the same 422 on every envelope route, the movements column included (#1751).
  `GET /dashboard/categories` and `GET /dashboard/financial-health` read the board for the
  period's months, so a `from_date`/`to_date` whose months lie outside those years is a 422 that
  says so there too (#1801).
  **An income category is no envelope (#1955)**: Spent is net, so a salary in an envelope reads as
  a negative Spent and comes off Ready to assign. `POST`/`PATCH /categories` answer 422 to a budget
  or target set on a category whose `kind` will be income, or to a planned category moved under
  Income — only what the request adds, so a budget an older install left there can still be taken
  off; `allocate`, a positive `adjust` and a `move` INTO one answer 422 too; `budgets-add.tsx` does
  not offer one. The copilot refused it already (`_budget_refusal`), the Set budgets dialog never
  listed one. Test: `test_an_income_category_is_no_envelope.py`.
  **A write reaches only the board (#2187)**: `allocate`, `adjust` and `move` (both sides) answer
  422 for a category that is not a key of the month's walk (`derived_board`) — archived, put
  aside, under a budgeted group, or without a budget and without money that month — with the
  reason and what to do in the detail. Before, `apply_manual_change` wrote an open row for it, and
  the money left Ready to assign for a row nobody sees (kind D of #2186). And a change that would
  write a NEW row into a closed month (one holding closed rows only) is refused in
  `apply_manual_change`, auto-assign included: an open row there opened the month again. A row the
  closed month already has still takes a correction and stays closed (her §9). A refused `move`
  rolls back its giving side. Each of these refusals carries a code beside the sentence
  (`budgets.off_board.archived`, `.put_aside`, `.group_budgeted`, `.no_budget`, and
  `budgets.month_closed`, #2227; auto-assign's too since #2240), and the envelope row, the red row
  and the assign bar show its translated reason (`budgets-refusal.ts`), the auto-assign menu its
  own closed-month sentence; a failure without one keeps their own line. The undo of
  a move that left an unbudgeted envelope at zero is refused like any write off the board (the rule
  stays as #2187 set it), and the undo bar says why; so does a refused undo of the row's rename,
  group move, put-aside or delete (#2240). Tests: `test_a_budget_write_reaches_only_the_board.py`,
  `test_a_budget_refusal_carries_a_code.py`.
- **Ready to assign — a STOCK with a peildatum (B2, `ready_to_assign.v3`)**: `accounts_total −
  total_available − total_overspent − kept`, measured on `as_of`, where `kept` is what the
  put-aside envelopes hold above zero (the `hidden` line, #1955 — see *Putting an envelope aside*
  below; its own `put_aside` trace step, only where it is not zero). The third term is the designer's ruling
  of 10 September 2026: an envelope in the red is not money to assign, so the pool reads past
  `sum(max(available, 0))` and what the envelopes are short is published as `total_overspent` —
  R18 became `pool + available + overspent = accounts` (`+ kept` since #1955), and a term that
  is not on the screen is a hole rather than a rule. That term is withheld on the condition that withholds
  `total_available`, and the pool with it (#2011): an envelope whose figure is withheld may be
  short as well, and the board printed the other envelopes' shortfall as the whole beside a pool
  that said it was withheld; the card then draws no "in the red" line
  (`test_board_overspent_withheld_with_a_line.py`). The designer's rule of 9 September 2026: *Nog
  te verdelen is een voorraad, en een voorraad heeft een peildatum. Op de lopende maand is dat nu. Op een
  voorbije of toekomstige maand is dat de laatste dag van die maand.* A negative result is a real
  state and means two things — over-allocated on the current month, and *ordinary* on a future one,
  where next month's income has not landed. Printed, never clamped.
  `accounts_total` is `budget_rollover.budget_money_as_of`, in the installation's base on today's
  day and on a past one alike (the past day's walk was in euros until #1849): every account that counts
  (`Account.counts_in_totals`: active and not hidden, #1621) except the
  tracking kinds of `budget_rollover` — `broker` (value, not money to assign) and `debt` (money owed;
  #1333, a linked mortgage took the whole pool down before it was added). Today's total is less the
  debits the bank has not booked on those accounts (#2005, below under Safe to spend).
  **The monthly flow it replaced** was `income − budgeted + carried_deficit + carried_surplus`
  (#407, four terms since #930). Three of those four were written by the month close, which nothing
  reads after B2, so the sum was replaced rather than trimmed. The owner's fork of 2026-08-17 —
  this month's income, never the whole balance — went with it: it was taken under an engine where
  "the whole balance" had no peildatum and no envelope to sit in.
  **The accounts total is `account_balances_in_base`**, the one walk the dashboard split and the
  net-worth trace already reconcile to (#262); today's tracking accounts come off it in the base
  as well, each currency's total converted once (#1849 — they were converted to euros and taken
  off a total already in the base, which only agreed while the base was the euro). **The pool is
  exact (#1849):** each of its three terms goes onto the base's grid once by the one rule, and the
  pool is their difference in whole minor units, so its trace reconciles with no `Rounding` step
  (`test_budget_envelopes_parity.py`). An earlier date is the net-worth history's walk of
  the same accounts (#1743, `net_worth_history.Holding.walked_on`): each one from the balance the
  bank sent with a booking where it sent one (#1635), over the rows `moved_its_balance` keeps (a
  pending row not among them), each currency's total converted once (#1849), so a past month's pool
  and the net-worth line read one balance for one day. The pool values it at the board's one
  conversion, the one its envelopes are valued at, and the net-worth line at that day's quotes
  (#1688): at the day's quotes (#1728) one subtraction held two rates, and a foreign spend moved the
  pool with the rate alone (#2826, APP-16, `test_a_past_months_pool_values_one_spend_at_one_rate.py`). A day before an account is known, where net worth
  leaves it out, still takes the walk back over the rows on file. `account_balance_snapshots` looks
  like the source and is not — nothing writes a snapshot for a past date, so on the maintainer's
  install 90 of its 173 days carry one and the same figure. **No cashflow filter on the roll-back**:
  an internal transfer is excluded from *spend* and moves a *bank balance*, and this is the one
  place in the codebase that must count it. **A transfer into a hand-kept pot rolls back on both
  sides** (#1573): the one-sided transfer pass moved the pot by minus the bank row's amount
  (`moved_manual_account_id`), and the pot's balance today still holds it, so the roll-back takes
  it off the pot as well — only for a pot the total counts, only while the move stands (hiding the
  bank row reversed it on the pot), and not once the pot's own bank is linked: the limits the
  net-worth walk (`net_worth_history`) applies. With the bank side alone, a past month's Ready to
  assign was too high by every such transfer since.
  **The envelopes term is handed in, not summed again**, which is what makes the designer's R18 —
  *a euro is in exactly one place: in an envelope, or in Ready to assign; never in both, never
  nowhere* — a guarantee rather than an agreement between two sums.
- **Auto-assign and the selection band (designer's §6/§7 menu and §8)**:
  `budget_envelopes.plan_auto_assign()` / `apply_auto_assign()`,
  `GET|POST /budgets/envelopes/auto-assign`, `budgets-auto-assign.tsx`. Eight strategies —
  `toTarget` · `likeLastMonth` · `averageAssigned` · `averageSpent` · `spentLastMonth` ·
  `reduceOverfunding` · `allBack` · `resetAvailable`, held to the service's own list by
  `tests/test_auto_assign_doc_names_every_strategy.py` (#1958) — and **each names a figure an
  envelope should BECOME, not an amount to add**, so an envelope already at last month's figure
  moves by nothing and one above it gives money back. That is what makes the menu's
  own number honest: it is the net effect of pressing.
  **Her one rule is the cap**: *"past alleen wat er nog te verdelen is — nooit meer"*. Positive
  moves are capped by Ready to assign TOGETHER; negative moves always apply, because they hand
  money back. **When they do not all fit they are filled in the board's own order** until the pool
  is gone — that ordering was OURS (her spec says only the cap), chosen over proportional scaling
  because scaling puts invented cents on rows the reader never chose, and she confirmed it on
  5 October 2026 (B6): the order the board draws, group by head, then row (#2130).
  **A move is charged what it costs the pool (#2826, APP-4)**: Ready to assign holds the accounts
  less each envelope's balance above zero, so a red envelope's overspend is already off it. The
  part of a grant that only lifts the red to zero passes the cap free, money taken back below zero
  adds nothing to it, and `applies` and `wanted` count the pool's own drop. Charged in full, 29 of
  red stopped "To their target" short with 29 left in Ready to assign, and an empty pool left the
  red standing (`test_audit_finance_b_auto_assign_red.py`).
  The preview publishes `applies` and `wanted` per line, because a capped line and a line that only
  ever wanted that much look identical from the figure alone. It reads the board, what is still
  coming and Ready to assign once for all eight lines (`plan_every_auto_assign`, #1597), where each
  line read all three anew; every line is still the plan its strategy makes on its own
  (`tests/test_the_auto_assign_menu_reads_the_board_once.py`). A **withheld pool refuses** rather
  than capping against a figure that could not be measured. Every move goes through
  `apply_manual_change`, so the month's ledger reads the same whether a figure was typed or chosen
  from a menu. `averageSpent` is the MEAN of up to twelve months — not the trailing median
  `suggested_allocations` uses, which would be a different figure wearing her word. Her §8 runs the
  same eight over `category_ids`; the row's checkbox stops propagation so ticking never opens the
  detail, which is the whole of her instruction there and is pinned by a test.
  `resetAvailable` empties an envelope, carry-in included: `budgeted` becomes `budgeted − available`
  where `available` is the DERIVED running balance the board shows, never the stored
  `opening_balance` column (#1339 — the column wrote 60 where the board promised 0); an available
  that could not be measured is left alone rather than written as NaN.
- **Putting an envelope aside (designer's V5)**: `Category.is_hidden_from_budgets`, added by its
  own migration. **NOT `is_archived`**, which sits beside it and is a different fact: archiving
  takes a category out of every selection list in the product; hiding takes an envelope out of ONE
  screen. Her case decides it — a wedding envelope is over, its balance is not empty, and a late
  invoice can still land on it; if hiding reached the picker that invoice could not be filed.
  `ensure_month_envelopes` skips a hidden category AND filters the rows it loads, which is the
  trap: a category put aside today already has rows from the months before it, so filtering only
  what is CREATED would leave every one of them in the list and in the total (the same shape as
  the budgeted-descendant filter two lines above it). The board publishes them separately as
  `hidden`, each with the balance it kept on the board's month (`hidden_envelopes(db, month)`):
  the walk from its own rows carried on with no new money, because hiding writes nothing and only
  stops new rows being made — so her late invoice comes off that balance. **The kept balance stays
  out of Ready to assign (#1955)**, her answer of 20 September 2026: hiding lets the envelope exist,
  so it keeps its money and R18 runs over every envelope, *ook de verborgen*; the pool takes off
  what each kept above zero (`compute_ready_to_assign(put_aside=…)`, read once in `_board` for the
  line and the pool, read by the pool itself for auto-assign's cap). Before, the same euros were on
  the line AND in the pool, and *Bring back* then took them out of the pool a second time.
  **One booking, one envelope, where a put-aside envelope shares a branch with a board envelope**:
  every branch stops at a put-aside envelope as at any envelope (`board_subtrees` reads
  `_put_aside_envelope`: hidden, not archived, holding a row, not under a budgeted parent), and
  `hidden_envelopes` walks the put-aside ones in one call with the board's own set
  (`board_categories` plus `holding_candidates`), so neither walk folds the other's bookings. A
  category put aside under a budgeted parent was never an envelope (the parent wins, as on the
  board): it keeps 0 and its bookings stay the parent's. Putting aside, a booking in the branch and
  *Bring back* each leave the pool where it was — `test_a_booking_in_a_branch_counts_once`, for a
  group put aside, a child under a holding group and a child under a budgeted parent.
  Archiving is the opposite fact and hands the balance back (below). An ARCHIVED category is not on
  that line either (hers). The list shows *Show N hidden envelopes* with the sentence that says
  they do not count and keep their balance outside Ready to assign, and *Bring back* on each, which
  returns the envelope with its money — the pool moves only by a plan the month counts for it
  again (#1643); the envelope detail carries
  *Put aside*. Tests: `test_a_put_aside_balance_counts_once.py`, `test_an_envelope_put_aside.py`.
  **The demo seeds two of them** (`_PUT_ASIDE` in `demo_data.py`: a wedding that is over and a
  house move), so her line and its plural are on the public demo and every screenshot. Their rows
  are CLOSED and in past months, like every past month the demo seeds, and a test says so: a close
  takes a put-aside row with the rest of its month (#1659), so a closed month holds no open one,
  and one seeded open would be a past month the automatic close on each boot does not reach back
  to, which refuses every later month.
- **The walk decides the rows (#1257, her rule of 20 September 2026)**. A category is a row on the
  board if and only if `budget_rollover.derived_board` has a figure for it: the four conditions
  (`board_categories`: budgeted, not archived, not hidden, parent not budgeted) PLUS every
  unbudgeted category that is still an envelope this month (`holding_candidates`, kept by
  `is_an_envelope_this_month`: it holds money — `available ≠ 0`, a shortfall or a withheld NaN
  included — or was assigned money this month, or carries a target). Her words: *"Een envelop
  zonder begroting die nog geld houdt, is een envelop. Een envelop zonder begroting en zonder geld
  is deze maand geen envelop."* `month_rows_and_walk` runs the one walk and filters the loaded rows
  on its keys, so an archived category's stored row, or a parent's after its budget moved to the
  child with nothing left, is not on the board — before this, the categories came through four
  conditions and the rows through two, and the archived row *Test* printed `budgeted 1000` from
  its stored row beside zeros from a fallback month (the identity failed on that row; the card said
  "€ 0 / € 1.000"). **A figure the board did not compute is never drawn as 0**: the endpoint's
  zero-month fallback is gone; a row without a walk is left off and logged as an error. **Archiving
  an envelope that holds money gives the balance back to Ready to assign** — by construction (the
  row leaves the walk, the pool is accounts minus envelopes) — and the categories screen says so
  first, and so does the envelope board's *Delete* (#2058): her dialog (*"Vakantie houdt € 120. Dat
  bedrag gaat terug naar Nog te verdelen."*), then the undo pill naming the amount; an empty
  envelope is archived on the spot as before (R14).
  **Moving an envelope that holds money under a budgeted group moves the money with it (#2187,
  the owner's ruling A of 12 October 2026, replacing the refusal of 9 October)**: under a group on
  the board with a budget it is no envelope (`holding_candidates` skips it, the group's branch takes
  its bookings), so without more its balance would go back to Ready to assign. `PATCH
  /categories/{id}` with such a `parent_id` (not archived in the same request) measures the walk
  before the move and posts through `budget_envelopes.move_between_envelopes` after it: in the
  running month what brings the group to its balance plus the category's (the group's walk folds
  the category's spend of EVERY month, a closed one's too, so the posting is measured by re-walking
  rather than taken as the category's balance), and in every later month the category has a row
  in, what was assigned to it there (#2222), provided the group has a row in that month (a row the
  move wrote would be seeded with the group's whole plan, and every month after it would lose that
  plan from the pool). A later month without the category's row counts its standing plan (#2748,
  `from_plan`) but had nothing assigned, so nothing moves there: the plan stops with the move, as
  after its last row, and `ready_to_assign` says what that frees. A put-aside balance (`hidden_envelopes`) moves the same way. A category that
  holds nothing and has no later plan moves nothing and reads nothing of the group (so a currency
  without a rate in the group's branch does not refuse it). Ready to assign stays where it was
  while neither side is below zero; a closed month is never written (every closed month lies before
  the running one). **Two cases where Ready to assign RISES, kept by the owner's decision OA-24 of
  31 October 2026 (allowed with a group below zero too, no extra confirmation; the €30 and €100
  cases are regression tests)**: (a) a shortfall moves too — the group carries it, and
  the pool rises by the part of the shortfall the group covers (a category 30 short in a group
  holding 50: +30; in a group holding 10: +10), as when an overspend is covered by hand; (b) a
  category holding money joins an overspent group — the money covers the group's deficit first,
  and the pool rises by the part covered, the smaller of the deficit and the money (group at −100,
  category holding 120: the group ends at 20, the pool +100; group at −200: +120). The answer carries `money_moved`
  (`direction`, `group_id`, `group_name`, `running_month`, `months[{month_key, amount}]`; only the
  running month's amount below zero is a shortfall; `ready_to_assign[{month_key, amount}]`, what
  Ready to assign did, measured with `_figures` on the board before ANY column of the request is set
  and again after the move — so it covers the whole request, a budget cleared beside it included —
  from the running month to the month after the last budget row, empty when no month moved, an
  amount null where one side could not be read; also on `out_of_group`, where it stays empty;
  beside it `ready_to_assign_each_month_after`, how much more each month after the list moves: a
  month ahead without its row counts the standing plan (#2748), so a plan the request changed counts
  its difference once more in every further month, measured on one more month past the list, null
  when unknown), and the **Group** field in Settings → Categories shows one
  line worded from the running month alone — what it held (`settings.categories.moneyMoved`) or
  its shortfall (`shortfallMoved`), a later month's plan never added to it but named in a sentence
  of its own per nonzero month (`plannedMoved`, signed) — followed by
  what Ready to assign does in the first month it moves (`readyToAssignRisesCovering` for money
  covering an overspent group, `readyToAssignRisesAbsorbing` for a shortfall the group covers,
  `readyToAssignRises`/`Falls` otherwise, `…From` with the month when that is not the running
  one), and in every later month that moves by another amount than the month before
  (`readyToAssignRisesFrom`, `FallsFrom`, `AsBeforeFrom` when it is back at nothing); a figure one
  side could not read (null) is named with its month (`readyToAssignUnmeasuredFrom`) and ends the
  reading, so no later month is worded past it; otherwise a step is said once after the last listed
  month (`readyToAssignRisesEachMonthAfter`, `FallsEachMonthAfter`). **Every other change of group keeps every envelope and the pool**
  (`_keep_every_envelope`): leaving a budgeted group for the top or an unbudgeted parent (a put-aside
  or hidden category included, and hiding in the same request), a move between two budgeted groups,
  and joining a budgeted group with nothing to bring. A budgeted group folds its children's spend
  over every month since its first row, so such a move shifts that spend between walks. The route
  measures every envelope's balance and every put-aside balance in the running month, every later
  month any envelope has a row in, and the month after the last of those; after the move it posts,
  month by month from the running one, an `adjust` (the two of a month share one `mv_` source id,
  so each names the other as its counterpart; any other count gets one id each) that brings each
  balance back to its figure before — a category out on its own again back to 0 — and measures the
  month again. A month that cannot be brought back exactly (still off after one adjustment, a
  balance that left the board while it held money, or any difference in the month after the last
  row, where nothing is written) is refused: 422 `{"code": "categories.move_changes_balances",
  "name", "month_key", "message"}`, shown as `settings.categories.moveChangesBalances`, with the
  whole request rolled back; a new row a closed month would need answers `budgets.month_closed`. A
  balance the walk cannot count (a currency without a rate) is neither read nor written; when it is
  the walk of the category or of any group above it, on the side it leaves and the side it joins,
  the move is refused with `categories.move_changes_balances`, because what it shifts cannot be
  measured — unless it shifts nothing: no booking or split names the category or anything under
  it, or, in that month, the board walks the category on its own both before and after the move,
  so every booking under it stays in the same walk. Months before the running one are not written, so what they show after a change of group (their derived
  balances and Ready to assign) is the walk's, as for any change to a group. When the category left
  a budgeted group it was folded into, the answer is `direction: "out_of_group"` with `months` what
  that group gave up, and the field shows `settings.categories.leftGroupKeepsBalances`; otherwise
  `money_moved` is null. The money is withheld on a move in — 422 `{"code":
  "categories.move_holds_money", "name", "group", "message"}`, shown as
  `settings.categories.moveHoldsMoney` — when it cannot move by an amount: a balance the walk cannot
  count yet (an unconvertible currency), a budgeted group off the board (hidden), or a later month
  the group has no row in. Archiving and moving a category that holds money in one request answers
  a plain 422. A row that still carries a plan meets the one-budget-per-branch refusal first.
  Giving a budget to a group whose unbudgeted child still holds
  money has the same effect and is not handled here (point 3 below). Tests:
  `test_an_envelope_holding_money_moves_under_no_budgeted_group.py`,
  `categories-move-holds-money.test.tsx`.
  **Two transitions the category routes still make, stated (#2187, point 3)**: both leave a row
  the board does not draw, and both are allowed, because a budget is the reader's to change.
  *A child's budget set to 0, then its parent budgeted* (kind B of #2186): at 0 the bridge
  (`resync_default_budget`) takes the month's row with it, so the child holds what it has left or
  is short what it spent (a red envelope budgeted at 0, its unspent balance back in Ready to
  assign); once the parent carries a budget the child is no envelope, its row leaves the board,
  its spend is the group's (the branch fold), and whatever it held goes back to the pool. *A
  budget set to 0 mid-month* (kind C): the row follows the plan to 0; with nothing spent the
  envelope holds nothing, leaves the board and its money is back in Ready to assign; with a spend
  it stays a red envelope budgeted at 0. The close (#2186) closes a row off the board in place,
  carrying nothing, and carries a board row's shortfall as any other. Test:
  `test_the_category_routes_make_kinds_b_and_c.py`.
  Hidden is unchanged: still no row, still the `hidden` line.
  **An archived category can be found again (#1078, F53)**: Settings → Categories lists them under
  a line of their own at the foot of the list — *Show N archived categories*, the sentence, and
  *Bring back* on each (`PATCH is_archived: false`, the undo pill's own write) — read through
  `useArchivedCategories` (`GET /categories?include_archived=true`, under the `categories` query
  key, so every archive and every restore refreshes it). A group with live subcategories cannot be
  archived: the delete route refuses a category that has a LIVE child; one whose children are all archived
  archives too (#2825, TXN-12), while `?hard=true` still counts every child (an archived one keeps
  its `parent_id`). *Bring back* on a subcategory whose group is archived brings the group back
  with it (the merged undo may restore the child first); one plan per branch still holds, since
  `_budget_already_in_this_branch` reads an archived relative's plan too.
  **A row kept under one is still named (#2825, TXN-7)**: the transaction list's category cell
  reads the name from `useArchivedCategories` when the active list does not hold the row's
  category (asked only then), so the row no longer reads "-"; the cell's picker stays active-only.
- **The close left the screen entirely (B3, her §10, 10 September 2026)**. Her §10 is struck —
  *"Niets. De voet vervalt volledig; de sommenrij van de lijst is de onderkant"* — and her §9
  rewrote the row it sat under: *"van de zeven rijen hangt er nu nul aan het afsluiten"*. Gone from
  the frontend: `budgets-close-footer.tsx`, the client for close/reopen/close-preview, their three
  types, and every sentence that spoke of a close — the kicker's `closed on {date}`, the Spent
  gauge's `month closed`, the red row's two closed-month sentences, and the sixteen message keys
  behind them in all 22 locales. `MonthStanding`'s `past` now carries nothing but its state, and
  the kicker says one word: `gone by` / `voorbij`. **The backend keeps its close** — the endpoints,
  the service and `_scheduled_envelope_close` below — because taking those out moves money and is
  its own approval; nothing on a screen calls them any more.
  **A past month is an ordinary month now.** The assign bar stands on it (her §9 point 2), the
  inbox stands on it for transactions out of that month with no envelope (point 3; `planned` does
  not, because `budget_planned.planned_for_month` answers for the current month only), and every
  money action there raises the ordinary undo pill with its reach named in it (point 4,
  `budgets-works-through.ts`) — never a dialog and never a banner. The pill names where the
  recomputation STARTS rather than listing months, because `opening(M) = max(available(M−1), 0)`
  runs to the end of the calendar and a list of two would name the part of an unbounded chain that
  happens to be drawn. Her drawing lists two; that deviation is out to her as a question.
  **`Back to September` moved out of the struck foot into the head**, beside the month picker, in
  the size and ink of the Help link — it was never a closing action, *"het was bladeren"* — and it
  is absent on the running month, where it would say nothing. **And the picker has a floor**:
  `first_month` on the board (`budget_envelopes.first_month_with_data()`) is the earliest month
  with a transaction (on an account the reader has not hidden, #1621) or a budgeted envelope, and
  `‹` goes out there, because a month before the
  data begins is an empty screen with a question in it that has no answer. An envelope ROW is not
  a budget — rows are written by a month's recording as much as by assigning to one — so the floor is
  measured on the amount: an envelope counts when its assignment is not zero in whole minor units
  (its twin, `budgeted_amount_minor`).
- **The oldest open month is one line under the head, and nothing else (#409, her ruling of
  20 September 2026, the owner's of the same day)**. `GET /budgets/envelopes/unclosed-months` hands
  `history_health.unclosed_past_months` to the client — oldest first, each month with no count
  beside it. It counted what a late close cost: the budgets changed since and the budgeted
  categories without a row while the close wrote today's plan into the past (gone with #1655), and
  the categories archived since while it left their rows out (gone with #1659, which closes them).
  **Since #2186 each month also says why it is still open**: `reason` (`no_rate`, `no_backup`,
  `left_open`, `not_recorded`) and `currencies` (codes, never the base), filled for the month the
  last catch-up close stopped at (below) and null for a month it closes itself.
  `budgets-open-month-line.tsx` draws the OLDEST with its year — a backlog from October 2024 read
  *"October is still open"*, which looks like the running month — one clause for the reason, and
  the count of the rest (*"June 2026 is still open · Balance closes it by itself · and 2 more
  months"*); no rate names the codes and says the month closes once a rate exists, no backup says
  Balance tries again at its next start, `left_open` calls it a fault to report. It is mounted on
  the phone's `/budgets` too (`mobile-budgets.tsx`). The year and the clause go to the designer as
  a note in her next batch (the owner, 6 October 2026); they were not drawn by her.
  It renders nothing in the ordinary case, which is why it is a line and not a card — *"een kaart
  die er meestal niet is, is geen kaart maar een toestand"*. Never a picker (#273), and no button
  (the owner's ruling of 20 September stands). Her *Bekijken* is deliberately absent: it opened the
  close preview, which B3 took off the screen, and the owner ruled it does not come back. The
  `month_unclosed` alert is ONE notice since #2186, id `month_unclosed`, `amount` the number of
  open months, so an acknowledgement shows again when the count changes; it says Balance closes
  them itself after a start, or names why the oldest cannot close, and the dashboard pill
  translates it with the count (`insights-pills.tsx`). It no longer says a late close uses today's
  rates: that is no decision of the reader's any more.
- **Two kinds of history that were kept completely and shown nowhere (her question 8, 10 September
  2026)**. Every allocation and every move has written a `BudgetEnvelopePosting` since A2 — type,
  amount, source, note and time, with no limit — and every stated balance has written an
  `AccountBalanceAdjustment` — old, new, difference, reason and date. Neither was on a screen. Two
  comments in `dashboard/accounts/` already described "the correction table" beside `WhyItMoved`:
  the panel had been reasoned about, referred to, and never built.
  **Two places, one shape, and no window.** Her ruling: a spend and a move are both answers to
  *what happened to this envelope*, so they share the §7 left-hand column interleaved by date —
  *"niet in twee stapeltjes"* — with the move in quieter ink, because it is not money that left the
  house but money that changed rooms. `GET /budgets/envelopes/movements` serves it
  (`budget_envelopes.envelope_movements`), and the filter is the whole design: `allocate` and
  `adjust` with `source_type = manual`, never a `spend` (already in that column under its own name)
  and never the engine's `rollover_*`/`close` legs. A move is TWO postings under one `source_id`,
  so the sibling names the other side; `counterpart_category_id` travels with the name because a
  built-in category is named in the reader's language. A restatement is the second place and sits
  in the ACCOUNT's drawer (`balance-restatements.tsx`), under `WhyItMoved`, which says what MOVED
  the balance where this says when someone OVERWROTE it.
  **No date window.** *"Onze kolom staat al per maand."* The envelope column is bounded by the month on screen; the account panel shows the ten
  most recent, which is a length and never a date, so nothing silently expires.
  **And a restatement can never be a transaction**, which was measured before it was ruled: a
  counter-entry was built on 10 September and taken out the same day, because no flag makes a
  forged row neutral to the transfer matcher — with one it is read as the other half of a real
  transfer, with the other it blocks that transfer. Deeper, and hers: where a balance IS the sum
  of its transactions a correction must be one; here a balance is a stated fact anchored to a
  date, and restating it moves no money. There is nothing to post, only something to show.
- **When a month was closed, on the wire and nowhere else**: `budget_envelopes.month_closed_on()`,
  read by `GET /budgets/envelopes` as `closed_on`. It used to be threaded through
  `budgets-screen.tsx` into the head's kicker — *"September 2026 · closed on 1 September · 16
  envelopes"* — and that clause went with the close above.
  **Derived, not stored, and deliberately**: the close writes one `close` posting per envelope and
  `posted_at` is when it wrote them, so a column would need a migration for a fact the ledger
  already carries — and a reopen removes those postings, so the date disappears exactly when the
  envelopes go back to open. It reads `posting_type == "close"` and not merely the source, because
  an envelope in THIS month also carries the `rollover_in` the PREVIOUS month's close wrote onto
  it; reading that would date every month by the close of the one before it. The stamp goes through
  `local_date_of`: the column is naive UTC, and a close at 00:30 on the 1st in Amsterdam is 22:30
  on the last day of the previous month in UTC.
  **It matters because of the close nobody presses.** `_scheduled_envelope_close` (`main.py`) closes
  the month that just ended — a cron at 00:30 on the 1st in the installation's timezone, whatever
  the host's zone (#1648, #1799), plus one catch-up call at startup, because the scheduler keeps no jobstore and a box
  that was off across the 1st would otherwise leave that month
  open for good. That month, and the months its recording just caught up (below); an OLDER month
  still open is the catch-up close's (#2186, below), which closes the backlog and these together.
  So a reader who pressed nothing arrives to find last month closed, and this clause is the only
  thing on the screen that says when.
  **Before it closes, the job records the month's plan, on its own (#1643).**
  `record_the_month_that_ended` writes a row from the standing plan for every board category the
  month that just ended has none for, commits, and moves the `budget.plans_recorded_through` row in
  `app_settings` to that month; only then does the close run. No read writes a row any more, so
  this is what records the plan of a month nobody changed — and because it commits first, a close
  that refuses (an older month still open, a spend it cannot convert) keeps no month's plan out of
  the months after it. It records a month ONCE: a later start finds the marker there and writes
  nothing, or a budget set after the month ended would start there and carry that month's plan
  less its spend into every month after it. Its FIRST run on a database writes nothing and only
  sets the marker to the month that just ended, so a reader's first budgets are never written into
  the month before them. **It catches up (#1655)**: every month after the marker
  up to the one that just ended, never more than a year back, and the marker moves to the last of
  them. It recorded exactly one month before, so a recording that failed on the 1st with no
  restart that month, or a box off for a whole month, left the month between out of the walk's
  window with no row, and a figure the reader had already seen dropped; the walk counts every
  month the recording has not reached, so catching up moves no figure either. **The close then
  takes the months it caught up (#1658)**: oldest first, through the month that just ended, each
  committed on its own. It took the month that just ended alone before, so a month caught up
  stayed open — it held open rows, the open-month line named it, no screen closed it, and the
  close refused every later month behind it. The first month that refuses (a spend it cannot
  convert) stops the sweep there and leaves the months after it open; at the next start that
  month is older than the one that just ended, so the catch-up close takes it (#2186). A second
  start records nothing and closes nothing again
  (`test_the_close_takes_the_months_the_recording_caught_up.py`). The close itself writes no
  plan into the past: it
  closes the rows the month holds — the rows its preview counts and no others, where the preview
  used to carry the plan of a category with no row there while the close skipped it — and it
  writes next month's row only while that month is the one we are in. Closing an old stuck month
  by hand wrote today's plan into the month after it, a past gap, and the walk carried it into
  every month after (`test_a_late_close_and_a_missed_recording.py`).
  **An archived or put-aside category's rows are among them (#1659).** The board shows neither,
  and the close went through the board's rows, so the row such a category had in a month before
  it was archived or put aside stayed open: the month never closed, every later close refused, and
  the open-month line named it with no screen to resolve it. `preview_month_close` adds the
  month's stored rows of archived and put-aside categories to the board's, so the preview and the
  close still count the same rows. Each closes on what it holds, and carries it only into an OPEN
  row the category already has next month, never writing one: **a carry lands in a row or is not
  posted (#2187, point 4)**. Before, such a row posted `rollover_out` and counted it in
  `rolled_over_total` and the preview's total with no row to receive it (the #273 shape: money
  reported as carried that lands nowhere, and a reopen took back less than the close reported).
  Now `preview_month_close` decides it (`receives`): a category with a next-month row carries only
  into an open one, and one without carries only when it may still get one (not archived, not put
  aside — the close, the recording or a change writes it and takes the carry from the closed row).
  That holds for a past next month too, where the close writes no row: the board's walk opens the
  category there at the carry, so not posting it would make the close say "stays behind" while
  the board shows it carried (#2222, item 2,
  `test_a_carry_into_a_past_month_without_its_row_is_the_carry_the_board_shows`). Otherwise the row closes with rollover 0 and its balance in `closing_balance`, no `rollover_out`
  posting, nothing in the totals (`test_a_carry_lands_in_a_row_or_is_not_posted.py`). The reopen
  takes back all a close carried, a row next month or not, so its `rollback_total` is the close's
  `rolled_over_total`; where the recording or a change wrote that row after the close, it drops the
  row's `carry_in` posting with the carry, so closing again posts it once (#2234, item 1,
  `test_a_reopen_gives_back_what_the_close_carried.py`). The rate
  check below does not ask for its spend, which no read folds any more — asking would change the list the
  board folded (`test_an_archived_category_keeps_no_month_open.py`,
  `test_a_category_put_aside_keeps_no_month_open.py`). A put-aside category is taken exactly as an
  archived one, in the same fix (the owner's answer of 27 September 2026).
  **And every other row of the month (#2186).** A month is open while it holds any open row, and
  the close took the board's rows and the archived and put-aside ones only, so any other open row
  stayed open, the close still returned, and every later month refused behind it. On production
  2026-09 stayed open over two budgeted subcategories under a budgeted parent (a seeded pair that
  migration `d7fc455d329a` moved; the API forbids that state, older installs hold it). Other ways
  such a row arises: an unbudgeted child under a budgeted parent, a row the walk calls no envelope
  this month (a carried deficit), a row a manual allocate wrote for a category the board does not
  show, and a row `reopen_month` opened again. `preview_month_close` now takes every stored row of
  the month: the board's close as before, an archived or put-aside row keeps the treatment above,
  and every other OPEN row closes **in place** — closed, one `close` posting, rollover 0, its
  closing balance its stored opening + budgeted − spent in exact `Money`, no rollover posting, no
  next-month row, nothing in the rolled-over total, its spend neither refolded nor converted. A
  carry would be a second claim: a child's budget under a budgeted parent claims money the
  parent's budget covers and its spend sits in the parent's branch (#1255), and for the other
  kinds the walk holds nothing or zero. Such an item is `folded=False` in the preview, and the rate
  check asks only for the folded items, so a code without a rate filed under such a row holds no
  month the board has closed; under a child of an OPEN budgeted parent it still refuses, through
  the parent's own branch. The walk reads none of the close's columns (B2), so the board, the walk
  and Ready to assign of the month and the next, and the dashboard's category breakdown of the
  month and the next, do not move; `test_the_close_moves_no_board_figure.py` pins that for every
  kind and fails if the walk starts reading one (`test_the_close_reaches_every_row_of_its_month.py`,
  fixtures in `tests/month_close_kinds.py`). **The next month's breakdown budget holds too** (item
  1.9, the owner's choice (a) of 9 October 2026): the breakdown budgeted a month without a stored
  row at the typed plan with no carry-in, and a month with one at its assignment plus the walk's
  carry-in (#1020), so the carry of a board row, which writes the next month's row (#1655), moved
  that month's `budget`, `effective_budget` and `budget_used_pct` onto the row's `board_budget`. The
  breakdown now takes the first month's carry-in from the walk for every category the walk figures,
  row or no row (the stored opening only where the walk has none), so its budget is the board's
  capacity before a row exists and after (`test_a_month_without_a_row_carries_in_on_the_dashboard.py`).
  **A close that leaves a row open fails.** `close_month` counts the month's open rows after it
  wrote and raises when any remain, so a half-closed month is never reported as success again:
  the route answers 422 and rolls back, the scheduled close rolls back and logs the failure. Every
  refusal is a `MonthCloseRefused` with its `reason` — `not_ended`, `older_open`, `no_rate`,
  `left_open` — and the blocking month, the currency codes (`month_spend_currencies`) or the count
  of rows, in the words it always had (`test_a_month_close_says_why_it_refuses.py`). **Two closes
  cannot both post**: one lock in the process, the module's month-close lock, is taken around the
  scheduled close and the close and reopen routes, and the close changes a row's status only where it is
  still open, refusing when fewer rows change than its preview holds, so a close that raced the
  command-line script in another process rolls back instead of writing a second set of postings
  (`test_two_closes_cannot_both_post.py`).
  **An update clears a stuck backlog by itself: the catch-up close (#2186, the owner's decision
  of 6 October 2026).** A late close is an update step now, foreign spend included. Every update
  route — the in-app button, `apply_update.sh`, `install.sh`, a pull and a restart — ends in a
  start, and two minutes after every start `_scheduled_close_past_months` (`main.py`, one date
  trigger, `close_past_months`) runs `month_catch_up.close_past_months`. Never in the demo, and not
  while `update_status.json` says an update is in flight: it asks again in five minutes. With no
  past month open it does nothing and keeps nothing. Otherwise it first asks whether the OLDEST
  would close at all: a plan not recorded yet (`not_recorded`), or a code without a rate — the
  month's codes (`month_spend_currencies`) are the cheap first look, and when one has no rate the
  close itself is tried and rolled back, because a code spent outside the envelopes the close
  folds converts nowhere (#1626) and must not hold the month back for good. Then it takes an
  encrypted copy, `database_backup.copy_database_aside("stuckmonths")` in a thread, and closes
  nothing without one (`no_backup`, also when the copy raises). Then, under the month-close lock,
  `close_months_oldest_first` over every recorded past month still open — the backlog, the months
  the recording caught up and the month that just ended, in one sweep — each committed on its own,
  stopping at the first refusal. The run is kept as JSON under `budgets.month_catch_up` in
  `app_settings` (`at`, `closed`, `first`, `last`, `backup`, `stopped_at`, `reason`, `codes`; not a
  setting) and, when it closed a month, as the activity event `update.months_closed` (count, first
  and last month, the copy's file name). The endpoint and the open-month line read the reason
  from it; the dashboard shows an info notice `months_closed` for fourteen days after a run that
  closed months, with an id that carries the run's time; a later run that closes none keeps that
  notice (`at` included) and writes only its own stop, so a restart behind a month still refused
  neither ends the fourteen days nor re-shows a notice already read; the daily digest carries no
  info notice.
  Log lines hold month keys, counts and codes only. **The routine close hands over**: when a
  recorded month older than the first one it would close is still open, it logs one info line
  instead of failing behind it, and on the 1st schedules the catch-up at once
  (`test_an_update_closes_the_stuck_months.py`, `test_the_open_month_notices.py`). **And it keeps
  its own refusal (#2225)**: a month it closes that refuses is kept as the catch-up keeps its stop
  (`month_catch_up.keep_stop`), so the open-month line names the reason from the 1st on, not from
  the next start. **A rate that arrives is acted on**: when a rate refresh stored rates and the kept
  stop is `no_rate` (`month_catch_up.kept_open_for_a_rate`), it runs `_scheduled_close_past_months`
  at once, which closes the month after a copy or keeps the stop it still meets — the daily ECB
  refresh (`test_the_routine_close_keeps_its_refusal.py`), and since #2240 the manual
  `POST /system/fx/refresh` and the four-hourly crypto refresh
  (`test_every_rate_refresh_rejudges_a_month_kept_for_a_rate.py`).
  **`scripts.close_stuck_months` does the same by hand, now** (`backend/scripts/close_stuck_months.py`),
  a thin wrapper around `budget_envelopes.past_open_months` and `close_months_oldest_first`, for a
  box that should not wait for its next start. By default it is a dry run that runs the same
  closes and rolls them back, and prints the open past months oldest first, the rows each close
  takes, and whether it refuses and why — counts and words, never an amount or a name. `--apply`
  backs the database up first (`_repair_backup`), then closes them oldest first through
  `close_month` with the scheduled close's carry, commits each month, and stops at the first that
  does not close, naming the month and the reason the close gave, a half close among them. Neither
  closes the running month, nor a past month whose plan is not recorded yet: the scheduled close
  records that plan and then closes the month, and a close before the recording would have open
  rows written into it afterwards (`test_close_stuck_months.py`). **`close_month` itself refuses a month that has not ended (#1978)**, the running
  one or one to come, with a 422 from `POST /budgets/envelopes/close-month`: its spend is still
  arriving, so the rollover would carry a figure that is not final into the next month. The two
  callers above never asked it to; the route closed such a month on request
  (`test_the_running_month_does_not_close.py`).
  **The automatic close makes the SAME choice the screen shows** (owner, 9 September 2026: follow
  the designer). It passed `carry_deficit=False` while her §10 marks that choice *(aan)* and
  the screen's foot ticked it by default — so the same month ended differently depending on
  whether a reader pressed the button or the clock did, and since the close is automatic the
  machine's answer was the one that almost always applied. It now carries: the close writes a
  `rollover_out` for the shortfall the same way it writes one for a surplus.
  **What the READER sees was settled separately, later the same day, and the other way.** Measured
  while the close was on its way out: Ready to assign is a stock since B2
  (`accounts_total − Σavailable`), so an envelope sitting at −150 makes that sum 150 lower and the
  pool 150 **higher** — the money has already left the account and the pool offers it again. The
  owner chose the opposite: in the new month the envelope shows zero, and what it was short comes off
  Ready to assign instead. So
  `derive_available_series_in_base` floors the CARRY at zero (`_floored`, never a zero for a withheld
  figure, so it still travels): **a surplus rolls, a shortfall does not.** The month it happened keeps its red —
  only `running` is floored, never the row — so nothing is rewritten and no history is lost.
  **The walk is exact since #1849** (`derive_available_series_in_base`): the assigned amounts are
  read from their minor-unit twins, a standing plan goes onto the base's grid by the one rule, the
  spend is `_sum_spending_by_month_in_base` (each currency's month total converted once), and
  opening + assigned − spent = available holds in whole minor units in every month; a withheld
  figure is `None` and withholds every month after it. The board's functions hand on that walk's
  `Money` (`DerivedMonthInBase`) at one conversion (`exact_figures.conversion`), so a rate typed
  without a quote is withheld on the board as in every exact answer.
  `test_budget_rollover_parity.py` holds the walk with EUR and USD as the base, and the identity on
  every envelope and month of both demo households' twelve-month board;
  `test_the_rollover_walks_in_the_base.py` holds every board and the pool to the float code's
  figures on both bases.
  Measured on the maintainer's install before the change: zero opening balances move, because no
  envelope there is red. The two halves are two eras of one number, and B3 removes the close-era
  one; `test_close_month_can_carry_deficit_when_enabled` holds both so neither moves unnoticed.
  **A surplus carries in every category, in the close as on the board (#1774).** #1740 took the
  switch *Roll over unused budget* off the screen, and the field stayed on the model and the API;
  the close still read it. With it off (the default) the surplus stayed behind as a positive
  `closing_balance` and went back to the pool, and a new month's row — the recording's, an
  assignment's, the close's own for the running month — took no carry, so a stored close gave
  another opening than the board. The preview, the close and both row writers no longer read
  `rollover_enabled`: a surplus always carries, a shortfall follows `carry_deficit`, and since
  #1783 no target caps the carry either. In `backend/app/services/` only the export and the demo
  seed touch the field (`test_a_surplus_carries_through_the_close.py`).
  **And it has tests at all now**, which it never had: `_scheduled_envelope_close` is reachable
  only through the lifespan, and `conftest`'s client is a bare ASGITransport with none — so nothing
  in the suite could run it. `test_the_close_nobody_presses.py` pins which month it closes, the
  carry choice, that a refusal is logged rather than raised, that two runs within a minute (the
  cron and the startup catch-up) carry once, and that an install with no envelopes is a quiet
  no-op.
  **A missing rate refuses only the month it touches (#1626).** `close_month` refuses when an open
  envelope's spend in THAT month does not convert — asked again through `_sum_spending_for_month_in_base`
  over the same envelope list, because `ensure_month_envelopes` keeps the old stored spend rather
  than write a NaN. It used to refuse on any held currency without a rate anywhere in the ledger,
  and since months close in order, one booking in a code the ECB never publishes stopped every
  close from then on. Leaving that booking out of the totals, or filing it outside the budgeted
  branches, lifts it (`test_a_currency_the_ecb_never_publishes.py`).
- **Taking a month close back (R14)**: `budget_envelopes.reopen_month()` and
  `POST /budgets/envelopes/reopen-month`. **No screen calls it since B3** — the foot that did was
  `budgets-close-footer.tsx`, and her §10 struck it. What follows describes the endpoint, which
  stays until the close itself is removed.
  Closing had **no confirmation dialog and no undo** — R14's sequencing clause forbids exactly that
  pairing, and the reason given for the missing dialog (it is reversible) was not true. The reopen
  is a TRUE undo, not a compensating entry: the close's postings carry deterministic source ids
  (`{month}:{category}:close`, and for a carry `:rollover_out` with `:rollover_in:{next}`, or the
  next row's `{next}:{category}:carry_in` when that row was written after the close), so the reopen
  removes exactly those and restores the fields they describe — a ledger holding both halves of
  something the reader is saying never happened is a record of something else. It takes back all
  the close carried, a row next month or not (#2234, above), so its `rollback_total` is the close's
  `rolled_over_total`. **One
  condition, the mirror of the close's own ordering rule**: refused while the NEXT month is closed,
  because its opening balance has already been rolled onward. **It reopens every row the close
  closed, the ones the board does not show included (#2187, point 5, reviewed and kept)**: since
  #2186 the close takes every row of its month, so a reopen of the board's rows alone would leave a
  half-closed month and a re-close that skips the rest (`already_closed`) — not the close it undid.
  Close, reopen and close again is one round trip over a board row, a budgeted group's, a child
  closed in place, an archived and a put-aside row (`test_a_reopen_undoes_the_whole_close.py`; a
  reopen filtered to the board fails it, 3 of 5 rows). The foot shows one control per month
  state (past: reopen · current: the choice, the preview and the close · future: back to the
  running month) and its sentence says what the press will do **with the figure in it**, differently
  for each setting of the choice — that was the foot, and the foot is gone. The close's controls left the old board card with it — that card
  was saying the same thing twice, the second time after Ready to assign and the three totals had
  already gone the same way.
- **A legacy envelope figure that is no amount breaks no write (#3017)**: a row written before
  #1624 refused infinite amounts can hold an infinity with no twin, which `_column` refuses
  (`_readable` gives None for it). A category's budget change (`resync_default_budget`) leaves a
  month whose `budgeted_amount` is one as it stands — it equals no old default — instead of a 500.
  The first change in the month after a close whose `rollover_out` is one is refused (422) by name,
  writes no row, and says to reopen the closed month; `reopen_month` opens such a row when no row of
  the next month took the carry (there is nothing to take back, and `rollback_total` holds only the
  carries that are amounts), and refuses before changing anything when one did. None of them reads
  the infinity as a zero (`test_legacy_infinite_envelope_figures.py`). The month's recording
  (`record_month_plan`) still writes such a category's next row with its plan and no carry (the walk
  reads no stored carry, so no board figure moves; skipping the row would drop its plan for good and
  refusing would hold back every other category), and logs a warning by id. Before #3020 the
  reopen read that row as having taken the carry and refused for good. It took nothing (no carry
  posting, a carry-in of zero), and `reopen_month` now passes over it (`_took_a_carry`), so the
  reopen is the repair, for rows written before the fix too: the month opens, and its next close
  carries a real amount into that row.
- **Spent is NET, with the sign (her ruling of 20 September 2026, #1236)**: `_sum_spending_for_month_in_base`
  in `budget_envelopes.py` sums every amount on the envelope's category and negates (exactly since
  #1849: `_sum_spending_for_month_in_base` folds the branch and negates in whole minor units of the
  base, each currency's total converted once; the float function is its view) — a refund
  filed under the shop's category since #1231 lowers Spent and raises Available, instead of leaving
  the envelope and reaching Ready to assign. `available = opening + budgeted − spent` stands as
  written. The same net figure feeds the overrun/pace alert (`_load_budget_spend`), the running
  balance (`derived_board`; its month walk no longer selects on outflow, so a month holding only a
  refund moves the balance) and the FX-withholding detector. `expected_income` leaves an inflow
  under a category whose `kind` is not income (#1042) out of the board's average (an uncategorised inflow
  still counts). The row carries `refunded_amount` — the month's inflows on the envelope, read out
  of the net figure by `refunds_for_month` — and prints it as the LAST segment of the subline,
  `budgets.list.refunded`, only when it is not zero, and as a dash when it is `null` (a refund
  that cannot be converted is withheld, never 0, #1957; the drawer's back line too, and the
  dashboard card's hover panel, where a group with one child's refund withheld says the dash and a
  leaf no longer hides the line, #2107) — the
  segments stand with a muted `·` between
  two that are both there, 5px on each side of it (her §6 and her answer of 20 September; the 8px
  gap was the separator until then, and with three segments the line ran together); a net figure below zero keeps its minus in the
  display ink (never the expense ink, which is pinned to `available < 0`) and the meter stands at
  0; "op" (`available == 0 && spent > 0`) is unchanged, so a refund takes an envelope off "op"
  again. The two spend-derived auto-assign strategies read the same net figure (`spentLastMonth`
  asks `_sum_spending_for_month_in_base` for last month rather than the stored column, which a closed
  month keeps as the close wrote it) and are FLOORED at zero through `floor_money`: a refund-heavy
  month is nothing to assign, never a negative assignment. The row a write answers with carries
  `refunded_amount` too. NOT the dashboard category breakdown and NOT the reports: those still sum outflows
  (`amount < 0`, magnitudes), which the help's table "Why the card can differ from the category
  figures" names as one more place the two figures answer different questions. `test_refund_nets_the_envelope.py` pins the
  six claims, each shown red with its sign filter put back.
- **The envelope is the branch (her ruling of 20 September 2026, #1255)**: `board_subtrees` in
  `budget_envelopes.py` gives every descendant of a board category, and `money_agg.category_totals_in_base`
  with `branches` folds them into the envelope as one figure, each currency's total over the branch
  converted once (#1999) — `_sum_spending_for_month_in_base`, `refunds_for_month`, the alert's
  `_load_budget_spend` and the copilot's `_board_spend` all go through it, so a booking on *Supermarkt* under a budgeted
  *Boodschappen* is in that envelope instead of in none (before, it left the account and came out of
  Ready to assign; measured on the review ledger, half the recent bookings sat on such a child).
  Nothing counts twice: under a budgeted category no descendant has an envelope (the parent wins at
  every depth, `_without_budgeted_descendants`); a budgeted child under an unbudgeted parent keeps
  its own; a category hung under a budgeted parent later counts from the month it is read; a
  calculation, not a stored figure. The alert takes the BOARD's categories (`board_categories`) and
  the board's fold, so a budgeted child under a budgeted parent fires the parent's alert, not two.
  The row publishes the drawer the card needs — `own_spent_gross` and `branch_lines` (per
  subcategory, gross, largest first, `branch_lines_for_month`, the board's own filters so
  own + lines − refunded = spent to the cent where every booking is in the base; a converted one
  can leave a cent per category, each line its own fold) — and the board publishes `total_spent_trace`
  (`budget.total_spent` / `budget_spent.v1`, one `env_<id>` step per envelope, registry floor 19),
  the figure the dashboard's Budgets card prints. `test_the_envelope_is_the_branch.py`.
  The row also names its branch, `branch_category_ids` (every category below it whose bookings its
  Spent folds, spent or not, sorted; not one left out of the totals), and the Budgets page's
  envelope detail asks the list for the envelope's category and those, in the board's scope, so it
  lists every booking its Spent counts. Its "All of" link opens the list on the same categories
  (#2825, TXN-8; `test_audit13_txn_envelope_detail_branch.py`). A branch past the list's cap of a
  hundred category ids (`_MAX_FILTER_IDS`) answered 422, and the detail read "Transactions (0)"
  under a real Spent; it is asked for a hundred ids at a time (`useNewestOnCategories`, #2904),
  which keeps the newest page of the answers in the list's order, a split row in two groups once,
  and fails as a whole when one group fails (`newest-on-categories.test.tsx`). A detail whose list
  failed says it did not load, not "Transactions (0)" (#2924). The list takes as many category ids
  as a category list holds (`_MAX_CATEGORY_ORDER`, 2,000; the other id filters keep a hundred), so
  the "All of" link opens on the whole branch (as long as its address fits the 16 KB a server reads
  of a request line, some 700 ids); the detail still asks a hundred at a time, which
  keeps its request line far under the 16 KB a server reads of it. The groups merge by code point,
  the order the list's date sort and its running-balance walk break a day's tie by on every
  database: the id's bytes (`byte_order`, `COLLATE "C"` on PostgreSQL, whose collation could order
  two same-day ids otherwise; #2924, `test_same_day_ids_order_by_their_bytes.py`).
  **The board's traces have no rounding step (#1720, #1849).** `total_available_trace`,
  `total_spent_trace` and the close's three traces reconcile to the figure, and the figure is summed
  apart from its terms (`_board` sums Σ available). #1720 bounded the `rounding_adjustment` those
  traces ended on, because without a bound it absorbed any difference: a wrong row (#1257) read
  "Rounding adjustment € 800" and the trace still reconciled. Since #1849 every term is exact on
  the base's grid and each total is their sum, so there is nothing left for a rounding step:
  `_refuse_a_difference` compares the steps with the figure in whole minor units and refuses any
  difference, a cent included, where the trace is built — a wrong sum fails on every read that
  builds it (the board answers 500 rather than explain a sum it is not), where `_assert_consistent`
  in the registry sweep would see only the rows its own fixture makes
  (`test_a_rounding_step_is_only_rounding.py`). The steps carry the base's currency. The endpoint's
  own total lines (the board's and the close preview's) are the exact sums of the lines as printed
  (`services/exact_figures.py`), a stored assignment is its minor-unit twin, and a move answers the
  amount the envelopes stored (2.675 moves 2.68, where `round` said 2.67;
  `test_budgets_board_exact.py`). **Every amount of the budgets is `Money` in the base since
  #1849/#1850**: the board, its rows and their drawers and planned charges, the hidden balances, the
  trend, the movements, the close preview, the close, the reopen, the move and the auto-assign menu
  hand on `Money` and send it with `MoneyNumber`; the serializer sends the exact number and refuses
  one a double cannot carry, which fails the whole board, so a category's budget and an envelope's
  allocation, adjustment or move past fifteen digits is refused where it is written
  (`test_amount_within_reach.py`). Each of those answers names `base_currency`, and Ready to
  assign's trace carries it on its steps where the pool is measured; a withheld trace comes from
  `figure_trace.withheld_for_fx`, which still names the euro. A figure a currency without a rate withholds is null,
  never a zero: a row's opening, spent, available, own gross and what it still needs, and a hidden
  balance, may be null (they carried a NaN sent as null before; the owner's D8). An amount the
  reader types is read as its digits (`AmountNumber`) and goes onto the base's grid once where it
  comes in, a half away from zero (`budgets._entered`); the board's spent side is withheld when a
  currency in the month's spend does not convert into the base (`board_spent_fx_fallback`, judged
  on the exact conversion) (`test_budget_envelopes_exact_read.py`,
  `test_money_number_on_assets_and_board.py`).
- **A Budgets row opens its own month (#2825, DRL-4)**: the card reads today's board whatever the
  period, so a row's drill-down writes `txn_month` (the month the card read its board for, handed
  over by `budget-overview.tsx`) beside `txn_cat`, and the transaction list under the board asks
  that month instead of the dashboard's period; a value that is no month is ignored, and every
  drill-down and its clear drop `txn_month` (`dashboard-page.tsx`,
  `audit13-drl-budget-card-drilldown.test.tsx`).
- **The card reads the board (her ruling of 20 September 2026, #1255, second half)**:
  `dashboard/budget-overview.tsx` and the phone's budget block in `mobile/screens/mobile-dashboard.tsx`
  read `useBudgetEnvelopes(monthKeyOf(new Date()))` — TODAY'S board, whatever the dashboard period
  says (owner, 20 September 2026, on the read review; D2 "the month the period ends in" was built
  and withdrawn the same day) — and nothing from the category breakdown any more. The board's GET
  writes no envelope row (#1607, #1643) — a row made for an earlier month moved that category's
  anchor in `derive_available_series_in_base` and with it today's Available and Ready to assign — and
  commits only the spend it refolds onto the month's stored open rows.
  The card asks for one month and no "previous month" line (a second month is a second walk); the
  `period` prop left the card and `monthKeyOfPeriodEnd` left `lib/budget-month.ts`. Per row: Spent is `spent_amount` (net,
  the branch, its minus in the display ink), the ceiling is `opening_balance + budgeted_amount`,
  Remaining is `available_amount` as published, and OVER is the board's own sign through ONE helper
  on both screens, `isOverEnvelope(available)` in `lib/budget-boundary.ts` (`available < -0.005`;
  a percentage cannot carry a ceiling of zero). The foot is `total_spent` / `total_available` as
  the board publishes them, withheld included (never a client sum of the rows), traced through
  `total_spent_trace` (`budget_spent.v1`); "of € X budgeted" is Σ ceilings over the rows WITH THEIR
  SIGN (a take-back past what was assigned leaves a negative `budgeted_amount`; the same terms the
  board's Available is built from, or the line and the bar stop reconciling) — only the bar floors
  its denominator. The bar's red is the same `isOverEnvelope(available)` as the ink and the signal,
  never a percentage of the ceiling (a ceiling of zero with one booking drew an empty green track
  under a red figure). A group's terms are `sumOrNull`: one withheld child (null on the wire)
  withholds the group's Spent/Available/ceiling — the dash, no over decision. Every row shape —
  leaf, branch, group — has the same hover panel (Spent, back, Remaining = Available, carried in,
  %). A group's React key and drawer key carry `group-`, so a parent that kept a row after its
  budget moved down to a child (the board shows both) never shares a key with the group under its
  name. Rows with nothing spent render, as on the board. Two drawer shapes: a
  budgeted category with subcategories that spent opens `BudgetBranchDrawer` (per subcategory
  gross, plus "directly on", plus "back" — adding up to the row, the owner's rule); budgeted children of an
  unbudgeted parent form a group row whose drawer measures each child against its own ceiling.
  Gone with the breakdown: Projected, the 3- and 12-month averages, the scenario overlay and the
  sentence that said the card counted synced accounts only (`budget.spentScopeHint`,
  `projectedLabel`, `avgLabel3m`, `avgLabel12m`, `rolloverNote`, and `prevMonthLabel` with the
  second month — deleted from all 22 locales).
  The breakdown's `budget_total` / `budgeted_spent_total`, their traces (`budget_total.v1`,
  `budgeted_spent.v1`), the builders, the two registry rows (20 at the base of #1255, 21 with the
  board's Spent trace, 19 after; the floor was raised 18 → 19 with that trace and now sits AT the
  count),
  their glossary entries and `figures.def.*` texts left the wire in the same PR — nothing read
  them once the card read the board; `budget_used_pct_rollup` stays (the reports read it) and is the board's own figure since #1335 — spent over the period against the first month's carry-in plus every assignment, via `budget_rollover.boards_with_standing_budgets` — one walk for the whole period (#1532) — whose one-month form `board_with_standing_budgets` the copilot reads too; Welzijn and Reports therefore agree with the board, and the Reports line shows `board_spent` / `board_budget` beside it. A ceiling the board withheld (a carry-in no rate could convert) withholds the percentage too, null on the wire, where it fell back to gross spend over the plan (#1954, `test_welzijn_and_reports_read_the_board.py`); the phone's Reports drilldown prints the dash for it and draws no bar, where it printed the category's own spend over its plan (#2107, `mobile-reports-withheld-rollup.test.tsx`). A row's own `percentage` and `budget_used_pct` are typed nullable as well: either is a NaN where the spend or the whole it divides by is withheld, and goes out as null (#2150, `test_category_percentages_are_nullable.py`). Welzijn's budget part counts every envelope of the period, not only the breakdown's rows (#1578): a category gets a row once it spent on a linked account, so an envelope that spent nothing, or spent only on a hand-kept account, was not counted at all; `_category_breakdown` hands `get_financial_health` the board usage of each envelope with a ceiling and no row, from the same walk (`test_financial_health_trace.py`); one whose ceiling the board withheld is a NaN usage, counted as unmeasured as a row's is, where it left the part (#2107, `test_an_envelope_with_a_withheld_ceiling_is_unmeasured.py`). And it counts only the board's envelopes (#1716): the breakdown gives a row a ceiling from its category's budget whatever the category is, so an archived envelope and one put aside were scored; the part now reads the rows of `board_categories` and the holders beside them (`holding_candidates`), as the board does. Tests: `budget-overview.test.tsx` (board fixtures,
  including one whose rows sum to a different number than the board's foot),
  `budget-overview-ranking.test.tsx`, `mobile-dashboard-budget.test.tsx`.
- **The running balance, and every reader on it (B1 measured it, B2 switched to it)**:
  `app/services/budget_rollover.py`. **The board reads it now — and so do the overrun alert and
  the dashboard budget card** (#1020, owner's decision of 12 September 2026): `_load_budget_spend`
  in `alerts.py` and the carry-in of `/dashboard/categories` take the opening from
  `derived_board()`, never from the stored column, and the alert reads the board's window.
  **In the running month that window ends today** (#1578, the owner's decision (a) of
  27 September 2026), as the category figures' does (the period picker, the trend card,
  Insights): `budget_envelopes._cashflow_spend_filters` carries `booking_date <= today_local()`,
  so a debit the bank booked ahead, or a row typed in advance on a hand-kept account, spends its
  envelope from its own day — in the walk, and so on the board, its foot, the card, Welzijn and
  Reports, and in the refund segment, the drawer, the line under the board, the alert and the
  copilot's board spend, which all read that one definition. A month that has ended counts whole;
  a month still to come spends nothing yet, and the income expected for it averages the running
  month up to today. A recognised bill booked ahead is *planned* until its day (the detector reads
  rows up to today) and spent from it, where it was both. Ready to assign stays a stock on today's
  balances, so a row dated ahead that an account's balance already holds (a hand-kept account
  moves when the row is entered) is out of the pool and in no envelope until its day. From #1020
  until then the board and the alert counted the whole calendar month and the help's table of
  where the card and the category figures part carried a row for it; before #1020 the alert
  clamped its window to today while the board did not, and both read the column, so in a running
  month the app published two "available" figures for one envelope.
  `test_board_alert_and_card_agree.py` pins board = alert = the breakdown's `effective_budget` and
  total on a poisoned column in the running month, with a booking on its last day that none of
  them counts yet — its "card" half reads `/dashboard/categories`, which since #1255 is the
  category breakdown and no longer what the card prints; `test_the_running_month_has_one_bound.py`
  holds the bound: a row later this month, the day it comes, a month that has ended, the month to
  come, the alert and the copilot; `test_demo_mode.py` holds the demo's PayPal purchases in the
  envelopes from their own day. **The alert's ceiling holds on the 1st too
  (#1578)**: a month the board has not written a row for yet is read at the standing budget
  beside the carry-over (`board_with_standing_budgets`), where the alert fell back to
  `monthly_budget` alone until the board's GET wrote the row (`test_alerts.py`).
  **Since #1255 the card reads the board's rows
  outright** (above), so board = card holds by construction and is pinned on the frontend
  (`budget-overview.test.tsx`, a fixture whose rows sum to a different number than the board's
  foot); between #1236 and #1255 the card's `total` was money OUT from the breakdown and differed
  from the board's net Spent by the month's refunds. The local assistant's budget answers (`assistant.py`:
  `budget_status`, `remaining_budget`, the over-budget tips) are a third reading — outflows to
  today against `Category.monthly_budget`, not the derived effective budget — pre-existing, not
  touched here, and named so nobody takes it for the board's figure.
  `derived_board()` gives each
  category's `opening_balance`, `spent_amount` and `available_amount` for a month, and
  `_serialize_item` carries no stored money column at all — `rollover_in`, `rollover_out` and
  `closing_balance` left the wire, because the carry IS the opening balance, nothing rolls out, and
  the closing balance and the available were always one number under two names. `status` stays
  while the close still writes it (B3 removes both), and **nothing acts on it any more**: an
  allocate or an adjust on a closed month is accepted, which is her §9 ruling that a past month may
  be corrected and the correction works through into every month after it. A closed month's spend
  is refolded on every read for the same reason. `test_the_board_reads_the_running_balance.py` is
  the proof and it exists because falsification found it missing: undoing the central change of B2
  left the whole suite green. It computes
  `opening(M) = available(M-1)` and `available(M) = opening + budgeted - spent` beside the stored
  figures, so the size of a move to a continuous rollover is measured before any reader is put on
  it. It reads NONE of `status`, `opening_balance`, `rollover_in`, `rollover_out`,
  `rollover_enabled` or the carry-over cap — a derivation that consulted the stored carry would
  agree with it by construction — and `test_a_balance_that_never_closes.py` proves that by filling
  those columns with figures no correct answer can contain and demanding the same series back.
  `compare_with_stored()` names the rule behind each difference (`previous_month_open`,
  `deficit_not_carried`, `target_cap`, `surplus_not_carried`, `spend_frozen_by_close`,
  `no_stored_row`) and decomposes it exactly: both sides read the same `budgeted_amount`, so
  `available_gap = opening_gap - spend_gap` and there is no third cause. Since #1849 the gaps are
  differences in whole minor units of the base and the identity holds with no tolerance (the
  0.011 stood for float noise); "nothing carried" and "holds money" are a zero or not on the base's
  grid, so three fils of a three-decimal base are money (`test_budget_rollover_parity.py`). **The gaps are attributed
  separately**, because one fallback over the pair let an explained spend gap silence an unexplained
  opening gap. `surplus_not_carried` is a closed row with a surplus and nothing carried out, as a
  close before #1774 left it with the switch off; it replaced `rollover_disabled`, which read the
  switch itself.
  **Two choices in it were choices, not deductions**, and B2 settled them. A series anchors at the
  category's OWN first envelope row (a board-wide anchor gave a category the app had never budgeted
  seven months of accumulated spend). And **a month with no envelope row is worth zero.** Reading it
  as `Category.monthly_budget` — the standing plan, which the board draws there and a change or the
  month's recording writes — was built, passed the whole suite, and died on the
  screenshot database: eleven envelope rows dated **1974-02** put the standing plan on 620 empty
  months and produced about **€ 297.600** for Groceries alone, plus a 500 where a number belonged.
  Zero cannot invent money; that is the property that matters here.
  **The walk only visits months that hold an envelope row or spending**, plus the month asked
  about. With an empty month worth zero that is exact rather than an approximation, and it is what
  turned 620 visited months into six. **One walk answers for a whole period** (#1532): the spend of
  every month it visits is one split-aware sum grouped by booking month
  (`money_agg.category_totals_in_base_by_month`, through
  `budget_envelopes._sum_spending_by_month_in_base`, exact since #1849),
  the same statements for three months or thirty-six, where it asked three a month after a
  `SELECT DISTINCT` of the booking months over the whole table; and `derived_boards` /
  `boards_with_standing_budgets` read every month of a period from that one walk. A month before a
  category's first envelope row is read there on its own, opening at zero, which is the row the
  walk to that month alone gives it. The dashboard's category breakdown asked for the board once
  per month of its period and once more for the carry-in — measured on a copy of the owner's
  ledger, 174 statements for one month and 856 for twelve; the count no longer depends on the
  months (`test_one_walk_per_request.py`). The report builder's envelope dataset reads its range from
  the same walk, and asks as much for twelve months as for one
  (`test_report_envelope_months_one_walk.py`, #1597).
  **A look at a month before a category's first row writes nothing (#1607).** It used to write
  one, which moved the anchor back and raised every later balance for good: a € 400 budget whose
  first row is September, with € 300 spent in August, opened September € 100 higher and left
  Ready to assign € 100 lower after one look at August — and August then held open rows, so the
  close refused every later month. `_ensure_envelopes_for_categories` leaves a PAST month before a
  category's first row unwritten and hands its row back unsaved; `month_rows_and_walk` draws it
  in the board's own order, at 0 assigned where its plan is recorded, as the walk counts it
  (#2260, below).
  An assignment writes the row (`apply_manual_change`); the close goes through the same rows and
  closes nothing for that category in that month. `test_paging_back_changes_nothing.py`.
  **Since #1643 no read writes a row, in any month.** Two reads still wrote after #1607: a
  category's first row wherever it was read first, and a past month AFTER the first row with no
  row of its own — a gap, reached by paging back two months, changing an amount in the oldest and
  paging forward through the month between — which was seeded with the plan and so moved every
  month after it. `_ensure_envelopes_for_categories` now hands every missing row back unsaved on a
  read (the board, the close preview, auto-assign), and the board draws it with the standing plan
  in the month we are in, a month ahead and a past month whose plan is not recorded yet.
  **A recorded past month without its row reads 0 assigned (#2260, the owner's decision of
  9 November 2026: the plan may be shown beside it, never used as its realised value).** The walk
  counts nothing there, and the board drew the plan: with January closed at 200 left over and no
  February row, February read 300 assigned and 500 available while March opened at 200.
  `budget_envelopes.plan_stands_in` says where the plan stands; elsewhere the unwritten row, the
  readers of `board_with_standing_budgets` and a change's new row (`apply_manual_change`) start
  from 0, so the month after opens at the board's own figure. The plan stays beside it on the
  board as the "from the monthly plan" reference under Budgeted
  (`test_a_recorded_past_month_without_its_row_reads_zero.py`).
  **A month ahead without its row counts the plan, in the walk as on the board (#2748).** It has
  not happened yet, so the board draws it at the standing plan; the walk counted 0 there, so with
  March holding 500 the board drew April at 300 assigned and 800 available while May opened at 500.
  `derived_months_for_categories` now counts the plan, marked `from_plan`, in every month ahead up
  to five years past the month we are in (far below the walk's span cap beside a long history), so each
  month opens at the board's figure of the month before. A month further ahead counts 0 in the walk
  and is drawn at the plan on its own board, as every month ahead was before
  (`test_a_month_ahead_counts_its_plan_in_the_walk.py`).
  A month's plan is written by a change there, or, for a month nobody changed, by its recording
  once it has ended (`record_month_plan`, run once by the scheduled close, above). **Until then the
  walk counts it**: `derived_months_for_categories` adds the standing plan of each board category
  without a row in the months `unrecorded_months` names — the month we are in, and every month the
  recording has not reached: the one that just ended until it runs, and any it missed (#1655);
  never more than a year back, so the 1974 rows cannot come back through it — anchors such a
  category there, and marks the month `from_plan`. The board and
  `board_with_standing_budgets` read that mark so they do not add the plan twice, and
  `compare_with_stored` sets such a month beside the row its recording will write, so both sides
  read the same budget; any month without a row opens there at a closed previous month's carry, as
  the recording seeds it, so after a close it compares clean and after the reopen as before
  (#2234, item 1). That is what lets next month's opening, and its Ready to assign, count
  what this month's plan leaves; and the recording then writes exactly what the walk already
  counted, so it moves no figure. A read costs one statement more than it did, the marker
  (`test_ensure_month_envelopes_select_count_is_constant`). The close-era tests that leaned on a
  read writing a row now record the month they close (`record_month_plan`) or write the row they
  need. `test_reading_the_board_writes_no_row.py`.
- **`+ Envelope` and `+ Group` (designer's V4)**: `budgets-add.tsx`, in her §6 header before the
  auto-assign menu. **A picker first and a maker second**, which is her whole reasoning: a picker
  alone strands a reader on a category that does not exist and sends them to Settings; a maker alone
  breeds duplicates, *"want niemand onthoudt wat er al bestaat"*. So the panel is the one category
  picker over the categories carrying NO budget (her answer A1 of 24 September 2026), and a typed
  name that no offered category already has (her answer C7 of 25 September 2026) offers the
  picker's own bottom row *New category "…"*; a choice and a new name both move on
  to the amount.
  **The amount box is ours and she did not draw it.** An envelope IS a category with
  `monthly_budget > 0` (`ensure_month_envelopes`), so "kiezen zet er een begroting op" has to write
  a number, and there is no honest one to invent: `suggested_allocations()` answers only for a
  category that spent in at least two of the last three months, which a category made on the spot
  never has. The box sits beside the search field, pre-filled from the suggestion where one exists,
  and a typed value wins over it. Filed for her.
  `+ Group` makes a parent category with **no budget of its own** — one budget per branch, and a
  group carrying money would refuse every envelope later moved into it through *To another group*.
- **The envelope's five actions (designer's §7 action row)**: `budgets-envelope-actions.tsx`,
  under the detail's two columns — *Move money · Rename · To another group · Put aside · Delete*,
  text buttons with dots between them, and the first three open a panel above the row.
  **A shipped envelope has no *Rename* and no *Delete*** (her A6 of 25 September 2026, #1359): the
  row reads `is_shipped` from the category API, the flag Settings → Categories already hides both
  on. Every screen shows a shipped category under its translated name, so a rename there changed
  nothing the reader could see.
  **Move money is three handlings behind one form**, chosen by which side is Ready to assign:
  pool → envelope is an `allocate`, envelope → pool a negative `adjust`, envelope → envelope the
  `move` that writes both sides under one id. A red envelope opens it **pre-filled** the way she
  drew it — from Ready to assign, for exactly the shortfall, into this envelope — so the commonest
  repair is one press away without being done unasked. Both sides are the one category picker over
  the envelopes, with Ready to assign as a one-row block of its own above them (her answer A1).
  *To another group* is the same picker with only its upper layer (her answer A2).
  **The group picker offers only groups the move can land in**: one budget per branch, so a
  top-level category carrying money of its own is left out rather than offered as a door onto the
  server's 422. Plus *No group*, which is where an ungrouped envelope already stands in her list.
  **Delete is an undo bar, not her dialog**, and the premise is what fails rather than the rule.
  Her line reads *"Verwijderen (gevaar-tekst; dialoog, want de geschiedenis gaat mee — R14)"*; in
  Balance a category delete is a SOFT archive (`is_archived = true`), so every transaction, budget,
  envelope and rollover survives it. R14 then prefers the bar, and `categories-section.tsx` settled
  the same question the same way with the same un-archive as the undo. **The one exception is an
  envelope that holds money** (#1257, the owner's decision of 20 September 2026, adopting her
  answer that names this row; built in #2058): with `available` above half a cent it gets the
  Settings archive dialog with the balance line first (`settings.categories.archiveHolds`, no
  danger tone), and the pill names the amount (`removedWithBalance`); Cancel archives nothing. A
  red envelope is archived at once like an empty one: it gives Ready to assign nothing back,
  because the pool is accounts minus what the envelopes hold minus what they overspent.
  **The strip of three figures above it is still absent** — last month's spend, a three-month
  average and an end-of-month projection. The first is a second month's board, the second is not
  the trailing median the board publishes, and the third does not exist anywhere.
- **The assign bar (designer's §5, *Toewijsbalk*)**: `budgets-assign-bar.tsx` — one card, one
  line: `Envelope ▾ · What ▾ · Amount · Note · Apply`, with a second picker appearing only for a
  move. **The verb carries the sign**, which is the difference from the board it replaced: that
  board offered `Allocate (+)` / `Adjust (+/-)` / `Move (→)` and asked the reader to type the minus
  themselves, so "take €40 back" was an adjustment of minus forty and a mistyped sign did the
  opposite of what was meant. Her three — *Assign* · *Take back* · *Move to* — each name a
  direction, the amount is always positive, and `Take back` is still an `adjust` posting underneath
  that the reader never sees. Every one has an exact inverse, so the R14 pill offers a real undo
  rather than a receipt. **Gone in a closed month**, hers: the endpoint refuses a posting on a
  closed envelope, so a filled-in bar would be a door onto a 422. A month with no envelopes at all
  is not closed, it is empty, and the bar stays.
  **What left with the old card**: its Settings chrome (icon tile, title, description) and the
  one-click *Set all to 3-month median*. That suggestion's proper home was always her §6 menu, and
  the menu's `averageSpent` is the MEAN rather than the trailing median — a different figure.
  The one-click route and its service had no caller left and went in #1560; `suggested_allocations()`
  and the per-row `suggested_allocation` field stay, since `budgets-add.tsx` reads the field.
- **The envelope inbox (designer's §5, *Zonder envelop*) went in #1313**: an uncategorised
  row is asked about on the question screen (#1310) instead, one counterparty at a time. What
  it added that stays: `usePatchTransaction` invalidates `["budgets"]` too, because setting a
  category moves an envelope's Spent, the four gauges and Ready to assign.
- **The envelope list (designer's §6)**: `budgets-list.tsx`, and it REPLACED the old flat table on
  `/budgets`. Columns `20px · envelope 2.2fr · budgeted · spent · available · target 1.2fr (min
  150) · 20px`; group rows on elevated with the group's own count and subtotals; a foot on tint
  with the month's. The foot's Spent and the Spent gauge open `total_spent_trace`
  (`budget_spent.v1`, one line per envelope, #2058); when the board withholds its spent side
  (`total_spent` null) while the rows still add up, the foot prints that sum as plain text.
  **No status column and no opening column** — hers: red is the red figure, spent
  to nothing is €0 in muted ink, and the opening balance is the row's subline (only where there IS
  one; never "from August € 0").
  **The board's order is the reader's since 10 September** (`Category.sort_order`, endpoint
  `POST /categories/reorder`, and two text actions in her §7 row). It is not decoration: auto-assign
  fills in board order until Ready to assign is gone — the order the board DRAWS, group by head,
  then row, the rest bin last (#2130, below) — so this IS the priority when the pot is short
  — and it was `Category.name.asc()`, which funded Boodschappen before Huur because B comes before
  H. Sorted `(sort_order, name)` with **NULLs last**, so a board nobody has reordered reads exactly
  as it did and a half-ordered one keeps what was placed on top. **The whole list is sent, never one
  move**: the endpoint writes position-in-list, so a partial list would renumber from 0 and lift
  those rows above every other group. The two actions move an envelope **within its group only** —
  past a heading it does not belong under is her *To another group*, wearing the wrong word. The
  form is the owner's call of 10 September: a drag handle on every row is a shape she has not drawn,
  two more words in the row she did draw is her own grammar.
  **Settings → Categories writes the same order since #1078 (F54)**: her answer of 20 September
  2026 puts a grip on every row of the Categories panel. `CategoryRead.sort_order` carries the
  position to the screen, and `lib/category-order.ts` sorts `(sort_order, name)` with NULLs last
  as the server does and builds the WHOLE list a move sends — each head followed by its children,
  then the loose ones. A head moves by its icon tile (her A5: the tile is the grip, with the card's
  `tile-ico`/`tile-greep` cross-fade and dnd-kit's keyboard on it); a chip moves within its own row
  by the pointer (a 6px start, the builder's page chips) or `Ctrl`/`⌘` + ←/→. Never across a
  heading: that is the group field's act. Each move offers an undo that sends the order before it.
  **The board's group headings follow their head's place in that order** (#2058): `budgets-list.tsx`
  ranks each group by its head category under `byReaderOrder` over `useCategories()`, the order
  Settings draws its heads in, with the rest bin always last; a head the categories do not hold
  (still loading, archived, which `useCategories()` leaves out, or gone) follows the known ones by
  its stored name (`parent_name`, else the id). Rows inside a group keep the board's
  own order. Not the order of first appearance in `items`: those are sorted by the CHILD's place,
  which on a board nobody has reordered would put Housing (Electricity) above Daily (Fuel).
  **Auto-assign fills in that drawn order** (#2130, her B6 of 5 October 2026: what you see at the
  top is filled first): `_auto_assign_board` orders the rows by their head's `sort_order` (NULLs
  last) and name, the heads read in one query, the rows without a head (the rest bin) last, and
  each group's rows in their own order. It used the rows' flat order, which funded "Aa cinema" under Leisure
  before "Zz rent" under Household on a board nobody had reordered. The cap fill, `funded_count`
  and the dated envelope the pill names all follow it (`test_auto_assign_fills_in_the_board_order.py`).
  A group under an archived head, or under a head no category row holds, comes after every live
  head's group, by the head's name (the id for a gone one), as the board draws it: an archived head
  kept at place 0 was funded first (#2151, `test_auto_assign_funds_an_archived_heads_group_last.py`).
  **The subline's other half is what is still COMING** (`planned_amount`, service
  `budget_planned.py`), and it was missing until 9 September 2026: an envelope holding €90 with a
  €210 direct debit four days out looked like an envelope that was fine. It reads the recurring
  charges the app has detected for months (`recurring_expenses.py`) and takes the ones **still due by
  the end of this month** — expected after today, or expected already with nothing booked since
  (`recurring_expenses.bills_due`, once for each day due, #2006) — each priced by `recurring_expenses.projected_bill`:
  Safe to spend's test and price, so one bill has one figure on the card and on the row (#1611: the
  row took the average and a window of its own; #1608: the row and the card both dropped a charge
  on its expected day, so until the debit booked the envelope looked funded). A charge expected
  late last month and still unbooked is planned this month, dated on its own day. **Over the whole branch, as Spent** (#1611): a charge on a subcategory is planned on the
  envelope of the budgeted category above it (`board_subtrees`), a descendant with an envelope of
  its own keeps its charges, and a charge in no envelope's branch, or on a category excluded from
  totals (`is_excluded_from_cashflow`, whose spend no envelope counts), is on none. Keyed on the
  exact category, a premium on a subcategory counted in the parent's Spent once it booked and was
  never planned before it — on the shipped tree, most bills. **Current month only** — her §9 takes
  `gepland` off a past month (*"een geplande betaling in een maand die geweest is, is geen
  betaling"*) and off a future one, which is also what makes it cheap: no cadence is projected
  forward, only the date the detector already computed. **It is not folded into `available_amount`**:
  the money has not left the account, and subtracting it here and again when it books is the same
  euro twice. Warn ink only when it does not fit — a planned payment an envelope can cover is not
  news. **An unconvertible charge is still coming** (#1581), never a zero: it counts in
  `planned_count` and stands in `planned_charges` with a null amount (a dash in the detail), and
  its date can be `planned_next_date`, while `planned_amount` adds up the charges that have a EUR
  price. *To their target* acts on that sum only when it is all of them: a plan with an unpriced
  charge leaves the envelope where it stands, as a withheld balance does (#1984); the pace alert
  reads `expected_end_of_month_in_base` (#1709), which is unknown when a charge has no price, and
  warns only where the priced ones alone land past its line (below). It used to be skipped, and the
  expected month-end came out higher than the truth by exactly that bill. **A part carries a flag**
  (#1781, named in #1709): `planned_unmeasured` is true when a planned charge has no EUR price, and
  the row's subline then prints the not-measured dash, not the priced part as the whole, also when
  that charge is the only one (`test_a_partial_planned_sum_carries_a_flag.py`,
  `budgets-list.test.tsx`). **Exact, in the installation's base (#1849, ADR-0045):** each price,
  which `recurring_expenses` still computes as a float, is read onto the base's grid once
  (`financial_health.from_unconverted`, a half away from zero) into `PlannedCharges.charges_in_base`;
  `total_in_base` is the exact sum of the charges as listed, so the row's total is the sum of the
  detail's lines (two medians of 9.995 list as 10.00 each and add up to 20.00, where the float total
  said 19.99), and `expected_end_of_month_in_base` subtracts it from the available without
  rounding; the board, the auto-assign and the pace alert read these, and the float views are gone
  (#1850, `test_budget_planned_parity.py`).
  **The envelope detail asks its rows in the board's spend scope (#2825, DRL-1)**: `budget_scope=true`
  applies `budget_envelopes._cashflow_spend_filters` to the list as `kpi_scope` applies the KPI's: no
  row on a hidden account, none left out of the totals, no transfer or own-IBAN counterparty, nothing
  after today (`test_audit13_drl_budget_scope.py`). The detail still lists the envelope's own category
  only, where Spent folds a budgeted parent's subcategories and counts a split per part (TXN-8, TXN-3).
  **The envelope detail does the sum, once** (#1044, her answer of 20 September 2026): one line at
  the head of the detail's right column — *Expected over the end of September €90 / available
  €300 − €210 planned* — from `expected_end_of_month` on the row, computed server-side by
  `budget_planned.expected_end_of_month_in_base(available, planned)` and `None` when nothing is planned (no
  line: a projection is an addition of known charges, never a guess about behaviour), and when a
  planned charge has no EUR price (#1581: where the envelope lands is unknown; `planned_count` tells
  the two apart).
  Not on the row (a fourth figure makes the row a table). The pace alert reads the same
  definition, which is the price she accepted: an envelope without planned charges has no
  projection and no pace alert.
  **And the detail draws the envelope's months** (#1079, F60; her answer of 20 September 2026
  reuses the twelve-month chart rather than drawing a new one): the account card's trend form —
  `ui/sparkline.tsx`, the window on the left, the lowest and highest month on the right — in the
  right column above the target. `GET /budgets/envelopes/trend` serves it from
  `envelope_trend.spent_by_month`: `derive_available_series_in_base` walked over the BOARD's categories
  (`board_categories` + `holding_candidates`, as `derived_board` walks them), so the last point is
  the row's Spent and a branch stops where a child has an envelope of its own; the twelve months up
  to the one on screen, never past this month and never before `first_month_with_data`; a month
  with no booking is 0 and an unconvertible one `null`, which the client turns into NaN so the line
  breaks (left out, one missing month is narrower than the sparkline's gap threshold and would be
  bridged). A pure read: no envelope row is made, so no anchor moves
  (`test_the_envelope_trend.py`, `budgets-envelope-detail.test.tsx`).
  **And one line under the list counts what fell outside** (#1079, F29; her answer of 20 September
  2026: one line under the board, not a block on it, with a route to the list):
  `budgets-outside-line.tsx` prints *4 categories without an envelope · €312 this month* (the month
  named when it is not this one) from the board's `outside_category_ids` and `outside_spent`, and
  links to `/transactions?txn_cats=…&from=…&to=…&txn_scope=budget` — exactly those categories in
  the month on screen, in the board's scope (#2825, DRL-2): `txn_scope=budget` makes the list ask
  `budget_scope=true` for its rows and its foot, so a row on a hidden account or one left out of
  the totals is neither listed nor summed under a line that never counted it. A split row is
  listed whole and summed by its parts in the filtered categories, as the line counts it: under any
  category filter `GET /transactions/summary` adds a split row's parts in those categories, not the
  row (`_filed_categories`; #2825, `test_audit13_drl_split_row_foot.py`). The list shows the
  scope as a chip (*As counted in Envelopes*), which takes it off like any filter, as does Clear
  all; a saved filter set does not record it, and applying one ends it. The server counts (`budget_envelopes.spending_outside_envelopes`): the month's net spend
  per category through the board's own filters and exclusion per part, minus every category a row
  stands for (the rows plus their `board_subtrees`), so a euro of spend is on a row or on the line,
  never both. A category counts when it spent net (a refund nets as on Spent); no category,
  `cat_uncategorized` and `cat_internal` stay out, since they are not categories to budget; a
  category put aside (hidden) counts, because hiding stops the envelope and not the spending. A
  currency without a rate keeps its category on the list and withholds `outside_spent`; the line
  then prints the count alone. Nothing outside, no line. Not on the phone: her answer decides
  nothing there (`test_the_line_under_the_board.py`, `budgets-outside-line.test.tsx`).
  **And auto-assign funds it.** *To their target* used to compute one figure per envelope — the
  distance to its target — so the reader pressed it, the pool emptied, and a red envelope was still
  red: the button did not lie, it omitted. One press has to do three things — fund the targets in
  their order, cover what is still coming, clear what was overspent — and ours did one. `_needed_to_finish_the_month`
  now does all three, **added rather than maxed** and in an order a reader can count back off their
  own row: clear the red, then the target in full (where the two meet, both are paid), then
  whatever of the coming charge the first two did not already cover. They are different claims on
  one envelope — taking the larger would leave the smaller unfunded and still call the month
  finished. The target step reads the balance step 1 leaves, never below zero (#2826, APP-15): a
  kind that tops a balance up (`refill`, `weeklyRefill`, `yearly`, `byDate`) asks `X - available`,
  which on a red envelope already holds the red, so a refill to 100 at -29 was filled to 129 and
  *reduce overfunding* offered the 29 back (`test_audit_finance_d_refill_red.py`). Never negative:
  an envelope past all three lacks nothing, and handing its surplus back
  as room to fund somebody else's gap is a move the reader did not make (*all back to Ready to
  assign* is for that). What is still NOT built is the other half, **ordering** the month by
  those dates — the fill order is still the board's, which is alphabetical. Groups are the category's `parent_id`, one level deep, and the
  board resolves `parent_name` so the client needs no second query. **An envelope with no group
  sits in a rest bin**, *Without a group* — her drawing had no ungrouped case, so it was filed as a
  question, and her answer of 11 September 2026 is the rest bin (`budgets-list.tsx`): an ordinary
  group row, always last, never moved or renamed, gone when empty, and collapsible. Filtering (`All · Red · Below target · With a balance`) hides rows and empties a group
  out of the list, but a group's count and subtotals describe the whole group, so a heading never
  disagrees with the foot. The target column reads through `target_type` and shows a second line
  only when there is news — a met target says nothing at all. Each of the eight kinds has a short
  form of its own (`budgets.target.*`; a weekly top-up reads *up to X / week*, a yearly set-aside
  *X / yr aside*), and only `balance` reads as a balance (#2077).
  **Two things came out with the table.** The duplicated Ready-to-assign figure and the three
  totals tiles, which stood ten pixels under the cards that already say them; their two
  `ExplainableAmount` controls moved onto those cards rather than leaving with the duplicates.
  And the inline target field: setting a target is unreachable between this and her §7 detail,
  which replaces it with the eight kinds. `#envelopes` now wraps the list, because that is what
  `e2e/budgets-overflow.spec.ts` measures; rows carry `data-envelope-row`, groups
  `data-group-row`.
- **Covering a red envelope (designer's §3, lower half)**: `budgets-red-row.tsx`, under a hairline
  inside the Ready-to-assign card. Four sentences on one ladder — closed month, anything still in
  the red, what this session just covered, nothing red — and *red beats covered*, so covering one
  envelope while another is short never reports the month as handled. The button posts the
  shortfall through `POST /budgets/envelopes/allocate` and undo posts it back through
  `/adjust`: no new money path, and raising `budgeted` is exactly what takes it out of the pool.
  Covering MAY leave the pool negative — her "never more than what is left" clause is written
  against auto-assign, not against this button — and the chip above then says over-allocated,
  which is true. Two of her states carry no button yet (`View transfer` is her step 9,
  `Move money` opens the envelope detail, her step 4): a control that cannot do what its label
  says is worse than the sentence alone.
- **Envelope targets (#408)**: `Category.target_amount` is what an envelope should **HOLD** by
  month end, as opposed to `monthly_budget`, which is what gets **PUT IN**. The two only diverge
  where money carries over. With a target set, `suggested_allocations` returns
  `max(0, target − opening_balance)` — top up TO it — instead of the trailing median. It lives on
  `Category`, not on the envelope: a per-month target would
  be a multi-month goal, which belongs with savings goals. Not settable on a subcategory. `NULL`
  means no target and the median decides, so an install that sets none sees no change.
- **One budget per branch, and groups (designer's §6)**: a category and its parent never both
  carry a budget — the dashboard rolls a child's spending into its parent's ceiling, so both
  claiming reads the same euro twice (measured on a live install, 7 September 2026: €450 twice
  over thirty rows). The rule USED to be the narrower "no budget on a subcategory", and that
  refused the arrangement her Budgets screen is built on: a **group** carrying no money of its
  own, holding envelopes that carry theirs. `budget_envelopes._without_budgeted_descendants` had
  said so all along — *"a child budgeted on its own is fine and is kept"* — so the read side agreed
  with the shape while the write side refused to create it. Enforced in
  `categories._budget_already_in_this_branch`, **both directions**: a child may not take a budget
  under a budgeted parent, and a parent may not take one over a budgeted child — and **one
  predicate on both sides** (#1037): a relative "carries" a plan when it has a budget OR a target,
  the same test the routes trigger on, so a target-only parent refuses a budgeted child exactly as
  a budgeted parent refuses a target-only one. A budget is one where the board says so: the stored
  figure above zero, the condition the board picks its envelopes by before it leaves out a budgeted
  child under a budgeted parent (#1849; read on the base's grid instead, a parent of 0.004 took a
  child of 100.00 that the board then dropped from every total). The budgets older installs still
  held on a child under a budgeted parent, which counted nowhere, are cleared once by migration
  `21d88ae1872a` (#2187, point 6), where clearing moves no row of the board. Reparenting no
  longer CLEARS the budget (that silent clear is what ruled `monthly_budget` out as the target
  column, #408) — a move into a group that already carries money is refused outright instead.
  Two read sites moved with it: `dashboard.py`'s rollup (and, until #1255 took it off the wire,
  its `budgeted_spent_entries`) now key on *carries a budget* rather than *is top-level* (the old
  condition dropped a group's envelope from the footer's Spent entirely), and the per-row budget is
  zeroed only for a child whose parent **is budgeted**, not for every child. Both shapes are in the demo seed side by side, and
  `test_demo_tree_obeys_the_api.py` keeps them there.
- **The eight target kinds, and what an envelope still needs**: `Category.target_type` chooses which
  formula reads `target_amount`, and without it the amount cannot be read at all — the same 600
  means assign 600 a month, top the balance up to 600, or build 600 by a date.
  `budget_envelopes.target_needed_in_base()` is the ONE definition, and the row's target column, the
  below-target filter and the board's `total_to_target` all fold from the `target_needed` it puts
  on each row. **Three cadences read twice, then the two balance targets** — set aside X again, or
  top the balance up TO X — and the chip row goes in that order rather than in the order the kinds
  arrived (designer, 10 September 2026: *"niet op volgorde van toevoeging, maar per paar"*):

  | kind | needs |
  |---|---|
  | `monthly` | `X − budgeted` |
  | `refill` | `X − available` |
  | `weekly` | `4.35·X − budgeted` (one constant, so February asks the same as January) |
  | `weeklyRefill` | `4.35·X − available` — the same week, topped up rather than added to |
  | `yearly` | as `byDate`, with the date rolled forward whole years — it is a recurring DAY |
  | `yearlySetAside` | `X/12 − budgeted` — a FLAT twelfth, because a set-aside target has no memory |
  | `byDate` | `(X − available) / months remaining` |

  **Exact since #1849** (`target_needed_in_base`; its float view is gone, #1850). A target's
  month is one figure, rounded once by the one rule: X, or `4.35·X`, or — for `yearlySetAside` —
  this calendar month's part of X spread over the twelve by the money core's `allocate`, so a
  year's twelve asks add up to X exactly (the cents left over go to the earliest months). The dated
  kinds spread what is left over the saving months with `allocate` and ask the first part, which
  takes the cents left over: paid as asked, the target is met to the cent by its date, where a
  quotient rounded every month could leave it a cent short. `_overfunded_by` reads the same month,
  and `month_cost` is the exact sum of the targets' months. Measured on both demo households over
  twelve months (the decision table of #1849): every target, suggestion and auto-assign figure is
  unchanged except a cent on a dated or a `yearlySetAside` target's month, the month cost and the
  `toTarget`/`reduceOverfunding` plans that follow them, and `averageSpent`'s mean, now divided once
  and rounded a half away from zero. Auto-assign plans in whole minor units, and a figure it cannot
  measure (a withheld balance, spend or charge) gives that envelope no target, as `resetAvailable`
  already did.
  | `balance` | `0` — no month is behind; the detail reports a percentage instead |

  **Why `yearlySetAside` divides by twelve and not by the months left.** Reading the balance is what
  the other half of the pair does, so this one has no record of what it already set aside; a
  countdown would ask a twelfth in January and the whole amount in December. `_overfunded_by` scales
  the amount the same way — it is one rule read from two sides, and reading X as the month's figure
  there was that function's own version of the defect below.

  Months remaining counts the current month and NOT the target's own (September to December is
  **three**), never below one. **An unfinished target asks for nothing**: no kind, no amount, or a
  `byDate`/`yearly` with no date each return 0 rather than a guessed formula — the designer's
  ruling for the first of them, and the same answer for all three. Never negative: an envelope past
  its target lacks nothing, and a negative in the fold would quietly cover another envelope's real
  gap. **`total_to_target` got this wrong between #943 and its fix**: it subtracted the target from
  the balance for every envelope, which is `refill`'s question asked of every kind. Every target
  set before the kinds existed carries no kind and therefore needs nothing, so the fourth gauge
  reads 0 on those installs — the gauge's own subline says how many, because "all met" there would
  be a claim about being on course where nothing was asked. `suggested_allocation` still uses its
  own older `max(0, target − opening_balance)` (exact since #1849; its median is the middle month,
  or the mean of the two middle ones rounded once, and a month whose spend is withheld withholds
  the suggestion) and is deliberately NOT folded in here: it drives
  "set all to suggested", and changing what that button does is its own decision.
- **What this month costs, and what is likely to come in (designer, 10 September 2026)**: two board
  figures and ONE sentence under the four gauges — never a fifth gauge, and her reason is the
  question rather than the grid: the four answer *how am I doing* and this answers *what kind of
  month is this*. `month_cost` folds `target_needed` over the same rows with the envelope EMPTIED
  (budgeted 0, available 0), so no second reading of the eight kinds can grow beside it, and a
  snoozed target costs nothing for free. `expected_income` averages money that arrived from outside
  over three months, and the window is one constant in the service, through the board's own spend filters; **null is not
  zero** — three months holding no transaction at all drop the sentence's second half, while three
  months holding transactions and no inflow print a real 0; a window the ledger has not seen whole
  drops it too (#1622), because the sentence names three months and waits for three. The margin is deliberately NOT computed
  while the income covers the month (*"zodra ik hem uitreken wordt hij een derde getal dat om een
  cel gaat vragen"*); the sentence turns round and names the gap only when the income falls short,
  because then it is news. An input field for the income was put to her and refused: it moves the
  work of repairing an estimate onto a reader who cannot check it, and naming the window in the
  sentence is what makes the figure read as an estimate instead of a fact.
- **A due day and a one-month skip (designer, 10 September 2026)**: two columns on `Category`, both
  in her target block and neither of them money. `target_due_day` (1–31, and the kinds that carry one are
  `monthly` and `refill` — one tuple on the model, read by the endpoint and by the pill) changes no figure — it is what lets `_first_dated_envelope_left_empty`
  name an envelope that falls due this month and is still empty, which before it could only ever do
  for `byDate` and `yearly`, the two kinds a household uses least (a `yearly` date in its month
  every year from the one typed on, as `months_to_target` rolls it; #2825 TIME-7,
  `test_audit13_time_yearly_target_due_month.py`). Naming a day is the reader's own
  way of saying "this one is a bill"; the server clears the day when the kind moves out of the
  monthly pair. `target_snoozed_month` holds a MONTH KEY rather than a flag, so the skip is spent
  when the month turns and nobody has to switch it back on: `target_needed` and `_overfunded_by`
  both return 0 for that month, which takes the envelope out of the target column, the fourth
  gauge, the below-target filter and auto-assign **in both directions** — filling it and clawing
  back from it. On screen it is a quiet text action under the target sentence, hers: *"dan staat de
  uitzondering naast de regel waarop ze geldt"*, not a sixth action in the action row.
- **`clear_target` was accepted and dropped for as long as it existed**: it left `CategoryUpdate`,
  survived `model_dump()`, and `setattr(cat, "clear_target", False)` put a plain Python attribute on
  the ORM object. Pressing the chosen kind again and emptying the amount field both sent it, and
  neither removed anything. It now clears all five target columns, and a kind that has no date or no
  day of the month takes those with it — `test_the_target_block_writes_back.py`, where six of the
  eleven cases were measured red against the old endpoint.
- **What a close leaves behind (#408 + #409, #1783)**: a positive `closing_balance` on a closed
  row is a surplus the close kept back, and `carried_surplus` reads it back into the next month's
  pool. No close leaves one any more: #1774 took out the switch and #1783 took out the target cap
  (the owner's decision of 30 September 2026), so every surplus carries whole, as it does on the
  board. The term stays for the rows earlier closes wrote — above a target under #408's cap, or a
  whole surplus with the switch off. No double count — an envelope that carried its whole surplus
  leaves `closing_balance` at exactly 0.0 and travels through `opening_balance` instead.
- **An entry is not growth** (2026-08-18): `DashboardSummary.entry_in_period` is true when any
  net-worth leg — an account, investment, wallet, asset or liability — was **recorded for the
  first time** inside the period. The KPI card then drops its percentage, keeps the amount, and
  says something was added; the reports tab and the phone read the same field. The marker
  (`app/services/net_worth_entries.py`, the day from `net_worth_history.entry_day`) is the first
  point of the series that counts the leg: its first known day (an account's first booking, an
  asset's first valuation) when that comes before the first stored snapshot, otherwise the first
  snapshot that holds it — since #1559 a past day carries a component from its first known value,
  so a backdated valuation moves the entry back with it. `GET /dashboard/net-worth-entries`
  returns the days themselves;
  the Vermogen drawer reads it and withholds its "± value of holdings" remainder when a leg
  entered the drawn span — and also when the series is younger than the twelve months its
  cashflow sum covers, because a four-month change beside a twelve-month inflow is not a split.
  Both drawer conditions live in `netWorthSpan()` (`net-worth-breakdown.ts`), tested.
- **A figure from the past says how it was reached** (#1559, the designer's answer of 26 September
  2026). A calculated Vermogen figure (`net_worth_computed`) carries a caption under the amount,
  above the change line: `kpi.netWorthComputed`, and with a middle dot before the legs not known
  yet `kpi.netWorthComputedWithout` (*Calculated from bookings and valuations · not known yet:
  accounts*); the amount carries no mark. The line in the drawer (`net-worth-trend.tsx`, two
  `Line`s over an `Area` that only fills) and the resting spark (`kpi-hero.tsx`, two paths over the
  fill) is dotted over its calculated points in the same colour and width, and solid from the first
  measured point; the fill is unchanged. On a past day the figure's € panel has no trace and says
  which figure it is: the caption on a calculated day, `figures.recordedWithLateEntry` on a stored
  day a late entry completed (`net_worth_late_entry`), `figures.recordedLessHidden` on one an
  account hidden since was taken off (`net_worth_less_hidden`, #1743) and
  `figures.recordedWithLateEntryLessHidden` on one with both, `figures.recordedNotComputed` on any
  other.
  `kpi-computed-net-worth.test.tsx`, `net-worth-trend-calculated.test.tsx`.
- **The percentage follows the change** (#1623): `net_worth_delta_pct` is the change divided by
  the SIZE of the starting net worth (`abs(prev_nw)` in `get_summary`), so its sign is always the change's: the division the report's statement rows
  (`report_planner._statement_row`) and the health score's trend already made. Divided by a start
  below zero, a recovery from -10,000 to -8,000 came out as -20%: the phone's pill, which takes its
  arrow and tone from that sign, went red, and the health score's month branch, which scores the
  same field, put it in its worst band. The desktop card was right only because its arrow reads
  the amount. Across zero the percentage stays (-1,000 to +1,000 is +200%), as it does at both of
  those sites. `test_net_worth_pct_sign.py`.
- **Alerts**: `GET /dashboard/alerts` (`app/services/alerts.py`) derives read-only
  notifications from existing data — budget overrun (warning ≥90%, critical ≥100% of the
  current month's budget; a row whose spent or budget is not finite — a spend no rate converts,
  an opening that carries one — leaves both budget passes before any threshold comparison,
  `_measured`, #1709: `nan < 90` is False, and the overrun fired "nan% of budget spent" every
  day), **budget pace** (`_budget_pace_alerts`: spent so far PLUS the
  charges still planned this month ≥110% of the budget while actual spend is <90%, so the two
  never fire together; since #1044 the projection is the envelope detail's own — the planned
  charges of `budget_planned.planned_for_month`, not a run-rate, so a category with nothing
  planned raises none and there is no day-of-month floor any more; it reads
  `budget_planned.expected_end_of_month_in_base`, so a planned charge with no price leaves the month-end
  unknown, #1709; such a charge only adds, so where the priced ones alone land past the line it warns
  for certain, `pct` the least the month comes to and `amount` null, and the pill says "at least" and
  why there is no projection — `alerts.budgetPaceAtLeast`, `alerts.budgetPaceUnpriced`, #1984,
  `test_an_unpriced_bill_is_said_or_refused.py`), low balance on payment accounts (threshold `LOW_BALANCE_THRESHOLD`,
  `0` = off; savings **and card** accounts excluded — a card's balance is below zero by design, so
  the `balance < 0` test that makes this alert `critical` would fire on it every day forever
  (#410); every threshold is in the base, so the balance is converted into it before the
  comparison and the alert's `amount` is that figure, and a balance no rate converts raises
  none, #1709 — `test_alerts_compare_measured_euros.py`). **The money decisions are made in whole
  minor units of the base (#1849, ADR-0045):** the spend against 90 %, 100 % and (with what is
  still planned, `expected_end_of_month_in_base`) 110 % of the budget as `spend × 100` against
  `budget × line`, from `money_agg`'s exact category totals folded over the board's branches and the
  budget's `_minor` twin or the rollover's opening and assignment read once; a balance, converted
  once (`fx.to_base`), against its threshold — the account's `low_balance_threshold_minor`, else
  `LOW_BALANCE_THRESHOLD` read as `Money` of the base once, else the suggested one; and the
  large-debit check (`detect_large_debit_transactions`) each debit converted once against
  `LARGE_DEBIT_THRESHOLD` in the base, where it held the debit's own number against the line
  whatever its currency. A figure no quote converts is not compared. The card-sign and loose-leg
  alerts read the twins too (`is_unverified_minor`; the other half's `amount_minor` is the leg's
  negated), where a half-cent tolerance stood for float noise. A money kind's `amount` and `limit`
  are the `Money` it decided on, in the base its `base_currency` names (#1850); the box's kinds
  (disk, backups, history, a double import) carry their percentage, days or rows there, and the
  schema holds each kind to its unit. The JSON is the number it was and the percentage the ratio
  it was, so a stored acknowledgement's fingerprint does not move (only a three-decimal base's
  third decimal now counts in it). A mail or a push writes an amount with its currency's sign
  (`push_notifications.amount_text`, `currency_sign.sign_of`): an alert's is the base's, so a dollar
  installation's says $, and the large-debit push writes the debit in its row's own currency
  (`test_the_phone_gets_what_its_switches_say.py`; `test_alerts_parity.py` and `test_alerts_carry_money_in_the_base.py` name every decision that
  changed; on the two demo households the dashboard's alerts are the same, fingerprints
  included), **card settlement unknown** (`_card_settlement_unknown_alerts`: a card that counts in
  the totals (`counts_in_totals`: active and not hidden, #1621) with transactions and no `settlement_iban`, so its spend and its monthly payment both count as
  expenses — carries no amount, because the overstatement is unstateable until the reader answers),
  **card sign unestablished** (`_card_sign_unestablished_alerts`, #1182: a synced card whose
  balance `card_balance.is_unverified` refuses — positive, no credit/debit indicator — so net
  worth and the daily snapshot are withheld; names the card, says what fixes it, and opens the
  accounts panel through `AccountsPanelDoorProvider`, the dashboard page's context — null off the
  board, where the sentence stands without its door; ranked with the settlement alert, above every
  figure-derived one), **transfer leg loose** (`_transfer_leg_loose_alerts`, #603: the orphans of
  `reconciliation.reconciliation_in_base` — a row flagged internal with no reconciling
  counterpart, which every figure below counts as spending or income — as ONE alert per account, her
  form of 20 September 2026: the largest leg's amount, `count` of legs, `transaction_id`, and
  `counterpart_id` when exactly one unmarked row with the mirrored amount stands on the resolved
  target account within seven days; the pill offers *Mark the other leg as a transfer* on that id and
  *Not a transfer* on the leg itself, both the row's ordinary `PATCH` with `is_internal_transfer`;
  gone at zero orphans; ranked just under the two card alerts),
  **double import** (`_double_import_alerts`, #847: a statement imported twice — reads the
  figure `services/duplicate_import.warm_count` stored, never scans; `amount` = rows a repair
  would hide, `limit` = suspect pairs, uncapped; absent while nothing has been measured, on a
  clean ledger, and after the repair; its door opens the duplicates dialog, where one band above
  the pairs runs the same repair `scripts/undo_duplicate_import.py` runs — ranked with the two
  card alerts, above every figure-derived one, because every figure below counts those rows
  twice), savings-goal risk (pace below required monthly
  trajectory toward `savings_target_date`, the goal card's `savings_goals_in_base` compared in whole
  minor units: critical under 80 % of the required pace or with a month or less to go, so exactly
  80 % is a warning), a subscription charge MORE than 15 % off the median of the charges before it
  (`_subscription_anomaly_alerts`, exact in the base: exactly 15 % is not more, #1850), sync errors
  (token expiry/`last_error`/
  per-account errors from `get_sync_status()`, but not a note that says only a stored listing gap:
  it stays on the account card and out of the list and the daily digest, #1988), **low disk** (`_low_disk_alerts`: warning
  at `DISK_ALERT_THRESHOLD_PCT`, critical ≥95% — full disk breaks DB writes/backups/sync),
  and **backup health** (`_backup_health_alerts`, from `app/services/backup_health.py`):
  `backup_stale` when the newest snapshot is older than `BACKUP_STALE_ALERT_DAYS` (critical
  past `AUTO_BACKUP_RETAIN_DAYS`), `backup_unverified` when the restore drill failed / found
  no snapshot / has not PASSED within `BACKUP_DRILL_STALE_ALERT_DAYS` (the last passing drill, not the last one started: a drill ending in `error` is re-run nightly and used to reset the clock, #1364), and
  `backup_offsite_missing` when no off-host copy completed within
  `BACKUP_OFFSITE_STALE_ALERT_DAYS`, or the last run was refused: a destination that does not
  encrypt (`refused`, #1124) or a copy with no recovery slot to leave with (`no_recovery_key`, #2081),
  each with its own sentence; and `backup_recovery_key_missing` (#2081, `_recovery_key_alerts`)
  while the installation has no recovery key, on a file database only: until one exists a copy
  opens only with the server's `.env`, and the alert says so and points at Settings → System. It
  carries no fingerprint, so it offers no "Mark as seen" and no stored acknowledgement hides it
  (`_UNTIL_RESOLVED`, #2171): its text never changes, so one mark ended the asking for good. All
  three backup-health alerts are raised only by *evidence on disk* — snapshot
  filenames, drill reports, the stamp `backup_offsite.sh` writes — never by configuration, because
  configuration records intent and the failure mode here is a backup that silently stopped.
  Configuration can only stand them down: while `AUTO_BACKUP_ENABLED` is false (the operator's
  explicit choice, or `BALANCE_DEPLOYMENT=cloud`, which turns it off) all three stay silent and the in-process restore drill
  (`_scheduled_restore_drill`) does not run, as the help promises (#2045).
  Off-host copying stays opt-in; its absence does not.
  Critical first. Frontend: `AlertsBar` above insights; threshold configurable at `/settings`.
  The notification popover (`insights-pills.tsx`) merges a THIRD source the alerts endpoint does
  not produce: the upcoming recurring charges from `GET /dashboard/safe-to-spend` (`bills`, five
  at most, name + expected date + estimated amount). Same recurring detection as the
  `upcoming_bill` alert and the same price (`projected_bill`, #1956: the bell and its push read the
  average while the card read the last amount) but to month end instead of three days, so when the
  bills load they replace those alerts in the list — the alert's short window exists because it also fires a push
  notification, which the popover does not. The row stays visible when everything is empty
  (`alerts.emptyLine`) rather than unmounting and shifting the zone.
  **A budget alert names a shipped category in English (#2003).** The shipped tree is stored under
  Dutch names, and a mail or a push is an English sentence around the `label`, so the American demo
  household's said "Huur & Hypotheek" (#1920). `_load_budget_spend` writes a row still under its
  shipped name as `categoryNames.<id>` in `en.json` says it (`shipped_categories.english_name`; a
  test holds the two lists together), and a name the reader gave stays theirs. The app shows the
  category by its id, as before. The label is part of the fingerprint, so a budget alert on a
  shipped row that was acknowledged before the update shows once more.
  Adding a kind means: producer + `detect_alerts` + `_KIND_ORDER` (an unregistered kind
  raises `KeyError` and 500s the endpoint — `test_backup_health_alerts` asserts this) +
  the `AlertKind` Literal + the frontend union, its icon map and `alertText` (a kind missing there
  shows the backend's `label` and `message`, a category still in the reader's names, #2239), then
  the OpenAPI snapshot.
- **System monitor**: `GET /system/health` returns a compact snapshot (disk usage, system
  memory, DB size, systemd service state incl. memory/CPU, OCR, version) — shown on `/settings`
  (`useSystemHealth`). `_alembic_head()` reports the real head REVISION (not the last filename
  alphabetically — those differ).
- **What the installer chose** (#1814): `GET /system/connection` (`endpoints/system_connection.py`,
  its own module beside the guarded `system.py`, same gate: session or machine token, absent from
  the demo) answers how visitors come in (`reach` — `proxy` when `TRUSTED_PROXY_IPS` lists an
  entry outside the box, `services/connection_status.proxies_outside_the_box`, the rule the
  installer uses too), who does HTTPS (`local` when `TLS_CERT_FILE` in `.env` names a certificate —
  read through `frontend_env_values`, its DNS names and expiry from the file, an unreadable file
  reported as such; else `proxy` or `none`), the passkey name (`WEBAUTHN_RP_ID`, or empty when
  derived) beside this visit's host and the passkey count. `passkey_name_mismatch` is true only
  when passkeys exist, a name is configured and the visit's host is not the one a ceremony
  accepts (#2020, `connection_status.name_fits`): the host of `WEBAUTHN_ORIGIN` when that is set
  (the name or one below it), else the name itself — a name below it is no longer a fit, because
  `auth._request_origin` builds the expected origin from the name; `test_system_connection.py`
  holds the flag to what `_request_origin` demands. Without a configured name nothing is claimed,
  because the name a passkey was registered under is not stored. The visit's host is derived
  beside `auth._request_rp_id` (which short-cuts to the configured name) and
  `test_system_connection.py` holds the two equal. `passkey_notice` is what the panel says about
  passkeys on this visit, the table of #2083 decided on the server: `past_the_proxy` (behind a
  proxy, a visit that did not come through it and is not on the name a passkey gets through it,
  the configured one on its origin or else the domain of an operator's certificate,
  `connection_status.visit_bypasses_the_proxy`, #2166; a calm sentence, before the others), `mismatch` (as the flag), `cannot_add` (a configured name that does
  not fit, with no passkeys: none can be added here), else null; one test per row in both test files.
  Shown in Settings → System (`ConnectionFacts`, `useSystemConnection`); a failed or odd-shaped
  answer draws the panel's dash. App lock and the passkey invitation read `past_the_proxy` too
  (`lib/security/passkey-past-the-proxy.ts`) and offer no passkey there; App lock also offers none
  on `cannot_add` or while the answer loads (#2166).
- **Omnichannel notifications (Epic 4)**: table `notification_channels` (migration 041)
  stores encrypted Apprise target URLs (`target_encrypted`) with trigger filters.
  Endpoints: `GET /notifications/presets`, `GET/POST/PATCH/DELETE /notifications/channels`,
  `POST /notifications/channels/{id}/test` and `POST /notifications/channels/{id}/apply-preset`
  (`app/api/v1/endpoints/notifications.py`).
  Service `app/services/notification_channels.py` handles trigger normalization,
  encryption/masking, Apprise dispatch, and daily alert digests. The masked address
  (`target_masked`) shows the scheme, plus the host only for a scheme whose host is a server the
  reader runs (`gotify`, `mailto`, `json`, `xml`, `form`,
  `apprise`, each also with its `s`); every other address is `scheme://***`, so no token, key,
  password or chat id shows (#2066). All 9 triggers dispatch:
  `sync_error`/`token_expiry`/`bank_disconnect` from the sync
  flow; `daily_alerts` from the daily digest; `budget`/`large_debit`/`upcoming_bill` from
  their own daily scheduler checks (`app/main.py`'s `_scheduled_budget_check` /
  `_scheduled_large_debit_check` / `_scheduled_upcoming_bill_check`); `monthly_report` from a
  monthly scheduler job (day 1) separate from the weekly `copilot_digest`, reporting the calendar
  month that ended against the one before it (#1627, #1979). All dispatch calls
  are non-fatal for core sync/runtime behavior. A new channel's form starts with every trigger
  ticked except `copilot_digest`, after a save too, and `dispatch_digest` builds nothing and calls
  no provider unless an active channel lists the trigger it dispatches (#2070). **A send that fails fails its scheduled job
  (#1973):** the daily checks and digests caught every error and logged it at DEBUG, so the
  scheduler read each run as done; now APScheduler logs the job's error, and the daily digest still
  tries the phone when the channels fail (`test_a_failed_notice_fails_its_job.py`). The alert mail
  swallowed its own failure until #2122; now it raises too, after the channels and the phone tried.
  Its SMTP conversation runs in a worker thread (#2156): smtplib blocks, up to fifteen seconds a
  step, and on the event loop a slow mail server held every other request of the backend
  (`test_the_alert_mail_does_not_hold_the_event_loop.py`); so does the report mail's since #2174
  (`report_mailer.send_report_email`, `test_report_mail_leaves_the_loop_free.py`). **The digests
  name the bank connection in words (#1973):** `email_alerts.collect_active_alerts`, the one door
  the channels, the mail, the push digest and the copilot read alerts through, turns the sync's
  message keys (`alert.label.bankConnection`, `alert.msg.tokenExpiringDays:N`) into the screen's
  English; the dashboard keeps the keys (`test_a_digest_names_the_bank_link_in_words.py`). A goal
  alert's `target:<date>` becomes a sentence with its pace and the pace it needs, without the
  figures when one is withheld (#2122, `test_alert_digests_print_no_codes.py`). After the label
  all three write one detail, `push_notifications.alert_detail` (#2156): the message, else for a
  budget overrun "Spent X of Y (P%)." and for a low balance "Balance X below threshold Y.", from
  the alert's amount and limit. Only the mail wrote those; the channels wrote "No details" and the
  push the label alone. A withheld figure is printed by none: the mail then writes "No details
  provided.", the channels "No details", the push the label
  (`test_every_digest_gives_an_alert_s_figures.py`). Since #2174 a budget pace gives "Projected X
  of Y this month (P%).", or with its projection withheld (#1984) "On pace for at least P% of Y"
  and why, and a subscription anomaly "Charged X against a usual Y."
  (`test_pace_and_anomaly_alerts_give_their_figures.py`).
  **A large debit is told once, also late (#1973).** `alerts.large_debits_to_tell` reads the week up
  to yesterday from the first day it ever read (`alerts.large_debits_told` in `app_settings`, with
  the ids it told), so a debit the bank listed after the 08:15 check, one it dated back and the
  debits of a missed morning are still told, and never twice; a booking that replaced a told
  pending row (`duplicate_of_id`) counts as told. So a told row's mark stays until a booking that
  can replace it, dated up to the five days of `same_booking`'s pending window later, has left the
  week too: dropped by the row's own day, it was gone while the booking was still in the week, and
  the booking was told again. Its sentence names the counterparty or no one:
  it fell back on the bank's raw description, IBAN, name and e-mail address included
  (`test_a_large_debit_is_told_once_even_late.py`).
  **A round that fails as a whole says "Sync failed" too (#2026).** The round's own notice goes
  out only when it reaches its end with failed accounts; a round that raised (the provider, the
  database, a SimpleFIN Bridge answering 402 or 500) sends it from its caller,
  `sync_history.announce_failed_round`, in `main._scheduled_sync`, the button's `_run_sync` and
  `simplefin_sync.run_and_record`. A SimpleFIN access the bridge refused is announced as
  `bank_disconnect` and sends no second notice (`test_a_failed_round_says_sync_failed.py`).
  **Each sync notice goes once per event, stored (#1973).** "Sync failed", "Bank connection
  expiring soon" and "Bank connection disconnected" went out after every round (the disconnect once
  per lapse, but its mark was process memory and a restart sent it again). `sync_history.is_news`
  and `remember_notice` keep what each went out for in `app_settings` (`sync.notices_sent`): "Sync
  failed" per provider again only for an account that had not failed (a raised round counts as one
  event, `"round"`), and after a round without failures; the early warning once per end date; the
  disconnect once per lapse date (`test_a_sync_notice_goes_once_per_event.py`).
  **The grid's two bank rows say what fires (#2026):** `token_expiry` ("Bank connection
  expiring") while a consent has three days or fewer left, by push and to the channels;
  `bank_disconnect` ("Bank connection expired") once a consent has lapsed or was ended, to the
  channels alone. The labels said the reverse, and a seven-day window nothing sends;
  `test_bank_link_notices_say_what_fires.py` reads the window from the English row and drives the
  sync with it, and holds the help grid to the same facts. So do the budget row (90% of the monthly
  budget, and again at 100%: `_scheduled_budget_check` sends the overrun pass's 90% warning too,
  titled "Budget") and the upcoming-bill row (due within 3 days, today included: the bill window in
  `alerts.py`); they said "exceeds 100%" and "2 days before".
  `test_budget_and_bill_notices_say_what_fires.py` reads the shares and the days from the English
  rows and drives both daily checks with them.
  **A channel gets every trigger it lists, whatever a push subscription carries (#1628).** The
  active push subscriptions used to be a global filter in `dispatch_apprise_notification`: a
  channel only received a trigger some subscription also held, so a phone on its default five
  took `bank_disconnect`, `upcoming_bill` and `monthly_report` off every channel without a word.
  **Web Push sends six of the grid's eight events**: `sync_error`/`token_expiry` from the sync,
  `daily_alerts` from the digest, and `budget`/`large_debit`/`upcoming_bill` from their daily
  checks, which a channel OR a push subscription therefore arms (`channel_or_push` in `main.py`).
  `bank_disconnect` goes to channels alone and `copilot_digest` is not a push trigger (the server
  answers 422), so the grid draws no push switch for either (`pushDelivers` in
  `notification-triggers.ts`). A push-trigger PATCH that fails is rolled back in the grid and
  says so (`common.actionFailed`); it used to stay drawn, and every later switch re-sent it.
- **One event, two detectors — known and deliberate for now.** "An unusually large expense" is
  found twice, by different methods and on different surfaces: `insights._large_unusual` ranks a
  recent debit against a robust median + MAD of the reader's own transaction sizes and excludes
  known recurring costs, while `dashboard_trends`'s `large_debit` takes the largest debit of the
  last 30 days above a threshold. They can fire on the same transaction and word it differently.
  Recorded here rather than in an issue because the shared-engine refactor that would merge them
  (#131) was closed as never-to-be-built: the two producers work, and whoever next edits either
  one should know the other exists rather than rediscovering it.
- **Goals**: `SavingsGoalsCard` shows progress toward `Account.savings_goal` (migration 013).
  A goal is changed in one `SavingsGoalEditor` popover, opened from its row on the card and from
  the account card's goal entry in the accounts panel (#1394). `IncomeSourcesCard` (phone
  dashboard) is a descriptive top-6 of
  income per counterparty. There is no income GOAL: `monthly_budget` is a spending ceiling, and
  the budget dialog, the categories API and the copilot's `set_category_budget` all refuse it on
  an income category, on a subcategory and on the internal/uncategorised pair.
- **Forecast**: `GET /dashboard/forecast` (`app/services/forecast.py`,
  pure `build_forecast_in_base`) projects the end-of-month balance: remaining expenses from
  a robust baseline over recent complete months (up to 6, with outlier resistance)
  pro-rated for remaining days, income = `max(actual, regular baseline)` (so incidental
  spikes like holiday allowance do not dominate the baseline), plus a net worth projection.
  `based_on_months=0` → fallback to actuals plus what is still due (frontend shows empty state; the
  copilot's `forecast_month` reads it). **Only OBSERVED months
  are averaged (#763, forecast)**: a history month counts when the ledger's earliest booking on the
  cashflow accounts lies at or before its first day (`_dashboard_helpers.build_month_forecast`,
  reading `observed_months.first_whole_month` since #1781), so a ledger that began on the 28th does not print "Based on a 1 month average" over three days —
  conservative on purpose, a first month whose first booking fell on the 2nd is left out too.
  **One projection, two readers (#1398)**: `build_month_forecast` assembles everything the
  projection reads — the cashflow filters, the income filter (`FORECAST_INCOME_CATEGORY_IDS`, else
  `detect_income_categories` when `FORECAST_INCOME_AUTO`), the observed history, the recurring
  bills and the buffer under `projected_balance` — and both the route and the copilot's
  `forecast_month` call it, so the copilot cannot answer a different month end than the card.
  **Income nets as the picker's do (#1849)**: `detect_income_categories` asks
  `exact_figures.net_above_zero` of each income category's minor units per currency, in the base,
  the question `GET /categories/income-active` asks; a float sum added currencies one to one, so
  100 dollars in and 85 euros out a month was income to one and not to the other
  (`test_income_detection_in_the_base.py`).
  **One price per bill (#1578)**: the bills still due that the projection sets aside
  (`upcoming_fixed`) are priced by `recurring_expenses.projected_bill`, the last amount when
  it rose or when the reader keeps a profile for the charge, as the card's `upcoming_recurring` and
  Safe to spend's `bills` are. The projection took the average, so after a rise the card listed
  the new price while the balance under it, and the copilot's `forecast_month`, set the old one
  aside. `monthly_recurring`, which takes the bills out of the history baseline, stays on
  `monthly_equivalent`. `test_forecast_endpoint.py`.
  **A pick whose every category is gone is no pick (#1587).** Only the ids in
  `FORECAST_INCOME_CATEGORY_IDS` that still name a category count; a list with none left falls
  through like an empty one, and `income_basis` on the response says which set counted (`chosen`,
  `detected`, `all_inflows`). A list of deleted ids used to filter income down to nothing, so the
  card and the copilot printed an expected income of 0 without a word; a hard category delete now
  also takes its id out of the list (`category_holders.release_category`).
  **A pay that comes more than once a month is counted payday by payday (#1863).** Paid every two
  weeks, two months a year hold three paydays; the baseline is the usual month and holds two, so the
  projection stopped at two until the third was in. `build_month_forecast` hands `build_forecast_in_base`
  the recurring credits (`recurring_income.detect_recurring_income`, those in the income filter's
  categories when it has a set) as `income_rhythms`, and income is
  `max(actual + paydays still due × amount, baseline)`; `recurring_income.paydays_until` names the
  paydays of a weekly, biweekly, semimonthly or fourweekly credit still to come before month-end (a payday that
  has come without its credit is due for less than one step past it, as `bills_due` holds a
  bill) and none of any other cadence, whose month the baseline already is. A payday whose amount is
  withheld withholds the projected income. With no whole month behind it the projection is the
  actuals plus the bills still due and the paydays still to come, and no discretionary share
  (#2106: it was the actuals alone, so a bill the card lists left the month end;
  `test_a_young_ledger_keeps_what_is_still_due.py`).
  **A salary every four weeks is `fourweekly` (#2826, APP-13)**, 13 a year (the Dutch
  "4-wekelijks" salary): `recurring_expenses._every_four_weeks` asks at least four gaps, averaging
  27.5 to 28.5 days over all of them, every one but an outlier at each end 26 to 30, before the
  monthly band, which a median of 28 falls in (a fixed day of the month averages 30.4; over two
  gaps a pay on the 4th working day can average 28, and the last Friday of a month has 35-day gaps). Its monthly equivalent is 13/12 of
  one payment, its next credit four weeks on, and its paydays still to come count here, the second
  one in the month that holds two; read as monthly, January 2026 expected one pay where two came,
  and the monthly equivalent was 7.7% low. `RecurringIncomeCadence` and `types.ts` name it
  (`test_audit_finance_c_four_weekly_pay.py`).
  **The month's last two days keep what is still due (#2007).** With one day left or none, only the
  discretionary baseline's share of the days left is dropped; the bills still due, the paydays still
  to come and the income baseline stay. Taking the month as it stood dropped them too, so an insurance
  due on the 30th left the month-end balance on the 29th while the card still listed it, and a salary
  due on the last day left the expected income
  (`test_the_months_last_two_days_keep_its_bills_and_pay.py`).
  **Exact, in the installation's base (#1849, ADR-0045).** `build_forecast_in_base` takes the
  month's money as `Money` in the base — `money_agg`'s exact sums and whole months, `net_worth`'s
  total, `buffer`'s figure under `projected_balance`, at one read of the conversion
  (`exact_figures.conversion`) — each bill still due at its price read once (`exact_figures.read`;
  `recurring_expenses` still hands it on as a float) and the prices added exactly, and the recurring
  total the groups' exact monthly figures added, as Safe to spend reads its bills. Adding and subtracting
  never round; a baseline (a mean, or an even count's median) and the part of the discretionary
  baseline the days left still spend (baseline × days left ÷ days in the month, one division) are
  each rounded once, a half away from zero; the paydays still due are the rhythm's exact average
  times their count. The income band (60 % to 140 % of the median) is compared in exact fractions,
  so a month on its edge is in. A withheld input is `None` and withholds what is built on it. The
  card sends the exact figures, null where withheld, and names its base; the copilot reads the
  same exact figures (`build_month_forecast`'s `exact`), the float view is gone (#1849); the remaining
  fraction and the confidence stay floats (decision 7). The figures now add up as printed (projected
  net is projected income minus projected expenses to the cent); against the float forecast they
  part by a cent only where the float meant exactly half a cent and landed below it, or where it
  added parts unrounded that are now each rounded once (`test_forecast_parity.py` names both and
  counts them). Measured on the two demo households: Dutch 1,437 of 1,437 figures equal, American
  1,578 of 1,580 (projected expenses and the expenses still to come, a cent each, the second
  reason).
  Widget `ForecastCard`.
- **Salary cycle** (optional, default off): `app/services/salary_cycle.py` computes
  "financial months" starting from the salary anchor instead of the 1st. With
  `SALARY_DAY_AUTO=true` (default) the target day + detection window are auto-derived from salary
  history (`resolve_anchor`/`detect_salary_profile`: median day of positive `CAT_SALARY` deposits
  over ~14 months, window sized 2-7 from their spread, needs ≥3 distinct months; both read on the
  circle of the month, cut at the widest gap between the days, so a salary on the 29th to 31st in
  some months and the 1st or 2nd in others lands at the month's turn, not the plain median's 16th, #2012,
  `test_a_payday_at_the_month_end_is_read_round_the_circle.py`; a salary that
  lands more than once in the median month — twice a month, every two weeks — is read by each
  month's FIRST deposit, #1863, because the median of every day lies between two paydays: the 22nd
  for the 15th and the last day, whose window reached the last day in February only);
  `SALARY_DAY`/`SALARY_DETECT_WINDOW_DAYS` are only the fallback and the manual pin when auto is
  off. Hybrid detection: positive `CAT_SALARY` transaction within `day ± window` (closest to
  target, then largest amount, then the one in the month itself, then the earlier: two paydays of a
  pay every two weeks can lie a window's width either side, #1863), otherwise falls back to the
  clamped day. One deposit anchors one month (#2904): a window of 14 days or more reaches the next
  month's, so a deposit belongs to the month whose salary day lies closest, then the month it books
  in, then the earlier, and a month leaves its neighbours' deposits; paid on the 1st with a window
  of 15, 15 February started February and March both, and February ended the day it began
  (`test_one_salary_deposit_anchors_one_month.py`). So a salary twice a month starts its month on the month's first payday and holds its
  two, and one every two weeks starts on a payday and holds two or three. A deposit on an account
  the reader hid is evidence for neither, nor for the salary warning's look at this month (#1621).
  That look starts a window before the salary day when the window reaches into the month before
  (#2012): a salary due on the 1st that books on the 31st is this month's, as `effective_anchor`
  reads it, and is not called late. The running period follows that deposit too
  (`current_period`, #2825 TIME-1): once next month's salary has booked early, on the 30th for a
  1st that is a Sunday, the running period is next month's, from that payday to today, and the
  month before it ends the day before (`test_audit13_time_early_salary_period.py`).
  With the cycle on, the forecast's `salary_expected_date` is the first month's anchor after today
  (`effective_anchor` of this month, the next or the one after, #2904): a salary booked early for
  next month makes the month after's the next, where the calendar day alone still expected it on
  the 1st it had already come for; a `CAT_SALARY` credit that comes more than once a month names its next payday
  after today by its rhythm instead (`recurring_income.paydays_until`, #1865), where a month on
  from the salary day named the 15th of the next month on the 20th of a month paid on the 15th and
  the last day (`test_the_next_payday_follows_the_pay_rhythm.py`).
  `GET /dashboard/salary-periods?count=N` returns recent periods (empty if
  `SALARY_CYCLE_ENABLED=false`); frontend sends the selected period as explicit
  from/to to the existing dashboard endpoints (`_resolve_period_bounds` unchanged).
  Config via `/settings`; `get_settings()` is lru_cached, but `_upsert_env()` calls
  `get_settings.cache_clear()` after every `.env` write, so per-request readers (like
  the salary cycle) see changes immediately — no restart needed. Note: module-level
  bindings (CORS/engine/scheduler in `main.py`/`database.py`) still require a restart.

- **The kind picker is HER LIST, one component, every choosing surface (#416)** —
  `KindPicker` (`components/dashboard/accounts/kind-picker.tsx`, from
  `Balance - soortkiezer.dc.html`, reference nr. 20): four radio rows from the shared
  kind constant in `lib/account-kinds.ts` (savings, checking, card, **broker** — new kind last), no
  glyphs, the consequence line **in the chosen row** (two lines reserved, so the field height is
  constant), rendered by the panel create form, the settings section (same form) and the
  statement import. The broker row's line names the Investments feature by name — the
  distinction is read at the moment it can go wrong. Broker cash is excluded from spendable
  (buffer/assistant/low-balance skip), gets its own `Broker cash` statement line, and a manual
  broker stand older than 30 days reads **"value as of {date} · update"** — the line is the
  door to the tile's own balance edit (`lib/freshness.valueAge`, gate =
  `movesWithoutTransaction`, a property so a future self-moving kind inherits it). The
  `manualNoTrend` surface is deliberately untouched — the designer draws it first.
- **A loan account is debt (#1021, owner's decision of 12 September 2026)** — the fifth kind,
  `debt`: the sync seeds it for ISO 20022 `LOAN`/`MGLD`/`ODFT` (`sync_service.
  _seed_account_kind_with_source`; every other non-SVGS/CARD code still becomes `checking`), the
  reader can choose it (the one kind list in `lib/account-kinds.ts`, last; default name "Loan"; icon `HandCoins`),
  `buffer.py` and the Safe-to-spend threshold filter leave it out, the low-balance alert skips it,
  the report statement files it under "Loan accounts" (owed) / "Loan accounts in credit" like the
  cards, and `card_balance.is_unverified` applies the card's sign rule (#410/#411): a positive
  stand on a SYNCED debt account is unestablished and withheld (`NaN`). A HAND-KEPT debt account
  refuses a positive balance (#1332, owner's decision of 23 September 2026 — refuse with a sentence,
  never flip the sign): `ManualAccountCreate` validates it, the PATCH refuses a positive balance on
  a debt account and making a positive account a debt, and the form shows `debtMustBeNegative`. The ways after that answer to the same check, `schemas.account.loan_in_credit` (#1574): a typed credit, a retyped amount and a typed row moved onto or off the account answer 422 with a sentence of their own (the dialog shows its generic save error); the one-sided transfer pass leaves the balance where it stood; and a pending repayment the bank books for more than fits hands no move to its booking, the pending row giving its move back (`transfer_matcher.hand_over_move`). A loan never goes above zero (the owner's decision of 27 September 2026), so a row hidden, merged as a copy, deleted or put back is refused too when the move it gives back or makes again would raise the loan above zero, whether that is a typed row's own amount or a transfer the pass booked against the loan (`transfer_matcher.would_lift_a_loan_into_credit` reads both halves of `reverse_manual_balance` the way that step moves them). Those answer 422 with the same sentence and the code `loan.in_credit`; the row menu (hide and its Undo), the detail panel (delete), the duplicates dialog (merge, its Undo and the Hidden tab's put-back), the import panel's Undo of an undo, the double-import band (repair and its undo) and the row's transfer flag (#2120) say so on the undo bar in the reader's language, and the Undo of a put-back group leaves such a row visible and counts it as `left`. A step that lowers the loan is never refused, not even on a loan already in credit. Undoing an import asks it too (#1725), and since #1952 the ways that did not ask yet: an import bringing back a row an undone import hid (asked once the import's own check has said the row stays, because a row it hides again behind the bank's copy makes no move), the double-import repair and its undo, from the screen and from the command line, and saying a transfer is none (#1609), which gives back only the pot's half and so asks only that half, answer 422 `loan.in_credit` as well. The sync can ask no one, so it leaves the row and its move as they stand, as the pass leaves the balance, and a WARNING names the loan and the row (`transfer_matcher.sync_would_lift_a_loan`): a pending row it would hide on its own or behind its booking stays visible, a row it hid that the bank lists again stays hidden and keeps the sync's note (the upsert carries it into the context it rewrites), a booking stays unmarked beside the statement row it would be the copy of, and the force resync keeps a row it would delete. A pending row and a row the bank lists again are asked again on every run. No new column: the kind column is free text, and the raw
  `cash_account_type` is not stored (the kind with source `bank` records the bank's word).
- **A payment service is the sixth kind, for a linked account only (#1395, the owner's decision of
  24 September 2026)** — `payment_service`, for an account such as PayPal that holds no money and
  pays every purchase from the bank. The reader chooses it on the account card; the sync never
  seeds it (a suggestion from the connection's bank name would live in the guarded sync flow and is
  not built). `KindPicker` takes the set of rows to offer: the create form and the statement import
  keep the five manual kinds, and the card of a linked account adds this one last
  (`lib/account-kinds.ts`). What it does is the matcher's (backend-architecture.md, ADR-0036): the
  service's row stays the spend, and the bank row that funded it becomes a transfer. Everywhere
  else it reads as a payment account — spendable, budget money, cash on the statement — except
  that the low-balance alert skips it, because its balance is zero on an ordinary day. It has no
  icon of its own yet (the neutral bank mark), and its picker row and consequence line are not in
  her picker drawing.
- **Account kind & settlement (#413)** — the Settings picker offers savings/checking/**card**, and
  beside it a quiet 10.5px line says HOW the kind was decided when that matters:
  `account_kind_source` is `bank` (ISO 20022 code), `name` (guessed from the account name) or
  `user`. `bank` is not shown (it needs no checking) and NULL is not shown either (an account typed
  before the column existed cannot have its provenance reconstructed, so it gets no line rather
  than a guessed one). The asymmetry is the reason it exists: a card standing as a payment account
  is counted as spendable money, while the reverse only costs a click.
  A card also gets **"which payment settles this card?"** — a candidate list built from the
  reader's own debits (`GET /accounts/{id}/settlement-candidates`, most-repeated first), because a
  reader recognises a payment and cannot see a typo in an IBAN. An empty list is a real answer (a
  card never paid from this app), and the dialog then opens on the typed field with the reason
  above it. The same dialog is reached from the card's own line, from the
  `card_settlement_unknown` notification and, once an IBAN is recorded, from the line under the kind
  in the card's settings drawer that shows it (#2048); a retype to a card without one opens it once
  the save has succeeded — one dialog.
  The dialog also carries **"I don't know yet"**, shown only when a value is set: a reader who
  pointed at the wrong payment and does not know the right one would otherwise be in the worst of
  three states (no alert, figures quietly too high), which is worse than unanswered because
  unanswered announces itself. It clears the field, so the card speaks for itself again. No
  confirmation — nothing is destroyed, a question goes back to unanswered.
- **Safe to spend sets the open card balance aside, once (#1824, the owner's decision of 30
  September 2026; `safe_to_spend.v2`)**: safe to spend = buffer − bills still due (but those that
  leave savings, a broker or a loan, #2006) − card balances due. The card stays out of the buffer (#126); `buffer.compute_card_balances_due_in_base` reads every card
  the totals count (`counts_in_totals`, so a hidden card is out and its payment stays a bill), takes
  what is open as the negated stored balance (a card is stored negative while owed, #410), floors a
  hand-kept card in credit at zero (no room), converts each card's line once and the total per
  currency total (exact since #1849), and withholds — never
  zero — a card with no rate, a sign nobody established or a balance never measured; the trace step `card_balances_due` is there only when there is a card, and the withheld
  trace names the refusal. **No double count with the card's monthly debit (#1553):** the endpoint
  drops a recurring group keyed on a counted card's settlement IBAN (or a payee a card names, #2507)
  from the bills, because that payment IS the card balance — one part of it per card (#2006 splits a
  group by the day it is paid; a part beyond the cards settles none and stays a bill, and the parts
  left out are those still setting the least aside this month; a group #2006 does not split, as one
  paid weekly, is left out whole, and the #2000 fallback counts it as one payment) — the detector reads it as a monthly bill whenever the card's own
  row of it is missing (a card linked after the payment account, a hand-kept card). On the day a
  linked card is paid the figure does not move: the payment account and the card drop together.
  **Measured limits** (`test_card_balances_due_are_set_aside_once.py`): a card with no settlement
  IBAN whose payment nothing pairs goes off twice (the balance and the bill; the card already says
  "settlement account unknown"); a payment the matcher pairs by the card row's cross-reference is a
  transfer and goes off once; a hand-kept card keeps its stated balance after the payment (#594),
  so the figure drops by the payment until the reader states the new balance; a linked card whose
  own row of the payment books a day or two after the payment account's is lower for those days; a
  card through SimpleFIN, with no IBAN on either leg, goes off once when the matcher's pass without
  an IBAN pairs its payment, and paying it moves nothing (`test_safe_to_spend_simplefin_card_paid_once.py`,
  #1839).
  The drawer lists *Card balances due* under the bills (its total, one row per card, no date) and
  closes on bills plus cards; the phone shows the number only. The floor warning's low point
  takes the cards off too (balance − bills − cards, #2011), and is the dash when either total is
  withheld; the balance is the server's `buffer` since #1850 rather than a sum of the payment
  accounts in the browser. The shortfall line names what the figure is short of as the foot's
  Committed does: the bills, the cards (`safeToSpend.shortCards`), or both
  (`safeToSpend.shortWithCards`). The copilot's `safe_to_spend` answer and its affordability tool read
  this card itself (#1836).
- **A debit the bank has not booked is off the balance at once (#2005, the owner's decision of 4
  October 2026)**: the stored balance is the booked one (#1612), while an envelope and the recurring
  detector count a pending row as paid the day it is listed, so Ready to assign rose by every pending
  debit and a pending rent left the bills with its money still in the buffer. The buffer (so Safe to
  spend, the forecast's balance and the copilot's) and today's budget money behind Ready to assign
  take off every visible synced debit the bank lists pending or on hold (`same_booking.unbooked_debits`,
  `buffer.unbooked_debits_in_base`, each currency's total converted once), a step of its own in the
  buffer's trace (`unbooked_debits`). Once: a row the sync hid behind its booking is gone, and a row
  whose booking is already here, by the pairing the sync settles it with when the bank drops it
  (`same_booking._replacements`), is not taken off, since the booked balance holds that booking. A
  pending credit stays out, and so does a row the sync hid as gone; a pending debit without a rate
  or a readable amount withholds the figure. Only rows within the reach the sync still asks the bank
  about (`same_booking`'s unbooked reach, 89 days): an older pending row, such as one stored before
  the sync hid any, is not confirmed as listed and is not taken off. Counted once on a card too: a
  pending debit to a linked card's settlement IBAN lowers that card's due in
  `compute_card_balances_due_in_base`, floored at zero (its `pending_repaid`), so it holds whichever
  side books first; a hand-kept card is left alone, as the pending row's pot move already moved it.
  Today's budget money adds that `pending_repaid` back and leaves out a pending debit to the IBAN of
  another linked budget account (an own transfer moves nothing; a hand-kept one moved at once); the
  buffer keeps both, so the forecast's balance, with no card term, still drops. Not covered: a
  second payment alike (same party, within a fifth, within five days) booked without a pending row
  before it reads as the pending row's booking, which is then not taken off until it books; a
  pending card purchase is not in Card balances due; a pending move between two linked payment
  accounts lowers the buffer until its credit books; net worth and a past day's walk read the booked
  balance (`test_a_pending_debit_leaves_the_balance_at_once.py`).
- **The dashboard's period travels in the URL (#773 point 2, owner 19 September 2026)**: `dashboard-page.tsx` seeds its five period axes from the address it arrived on — `?month=YYYY-MM` (month), `?from=&to=` (range, ISO dates), `?salary=<key>` (salary month, checked once the periods load) — and writes ONE of the three back after the first change, deleting the other two, starting from the address as it is so `txn_*` and `connected=1` survive. Silent until the first change, like /insights. The salary key counts as an axis only in salary mode, because the default-key effect fills it in on every load. Unparseable values are ignored and the screen opens on today's month.

- **One account's balance line follows the screen's period (#1078, F6, her answer of 20 September
  2026: the app's own period picker, no choice of its own on the card)**: the fixed ninety days are
  gone. The accounts panel is mounted by the header on every screen, so the period cannot reach it
  as a prop; `lib/screen-period.ts` holds the period of the screen underneath. The dashboard and
  /transactions publish what their picker resolves to, and the report builder on /insights/builder
  the year so far that the Reports page published on its builder tab (`usePublishScreenPeriod`,
  taken back on unmount; the list publishes All time while it is on all), and the account card
  reads it (`useScreenPeriod`, `trendWindow`). The balance-trend route counts back from today
  (`?days=`, 2 to 730), so a past period asks from its first day and the card drops the days after
  its last; the caption is the period's own name, and lowest and highest come off the same days. A
  screen without a picker gives this month so far, the board's default. /budgets does not publish
  its month (`budgets-screen.tsx` is on the guarded list).
- **The accounts panel stands in the reader's order (#1078, F40, her answer of 20 September 2026:
  one list per object in the panel that exists, a grip on the left of every row)**:
  `accounts.sort_order` (migration `9b4f1e6a2c37`, nullable, NULL on every existing row) is written
  whole by `POST /accounts/reorder`, the shape of `POST /categories/reorder`: position in the list
  from 0, an id left out keeps its number, and an unknown id writes nothing (404). `GET /accounts`
  sorts `(sort_order, name)` with NULLs last, so an install nobody reordered lists as it did, and a
  screen that draws that list as it comes follows the reader. In the panel,
  `frontend/src/components/dashboard/accounts/accounts-in-order.tsx` hands each card of a group of
  two or more the board's `DragHandleProvider`, so the card's tile is the grip (pointer after 6px;
  Space and the arrows from the keyboard). A card moves within its own group, bank or manual; each
  move sends both groups and offers Undo. `data-grip-row` scopes the tile's cross-fade in
  `globals.css` to the row under the pointer: neither the panel nor the card is a `.card`. Order
  only: no balance or total reads the column. Not in it: the bank-link cards, which keep their
  bank-name order. `backend/tests/test_accounts_in_the_readers_order.py` and
  `accounts-panel-order.test.tsx` pin it.
- **An account is closed or left out on its own card (#1078, F21 and F41, the owner's decision of 4
  October 2026)**: the card's panel holds a **Counts in your figures** switch beside the own-account
  one, and a **Close account** block (the last open day, today or earlier, then a confirmation that
  names the day; **Reopen** when closed). Both stay in `GET /accounts` and so in the panel: the head
  says *Not counted in your figures* or puts *closed {day}* where the sync's age stood (a closed
  account is never behind and shows no sync failure), and the balance goes muted. The panel's
  total line counts only the accounts that count today (`lib/account-counts.ts`, `countsToday`, the
  server's `counts_in_totals`), as do the dashboard's rail, the Safe-to-spend card's floor, and the
  no-accounts state of the hero and the Safe-to-spend card on both screens (#2172); the
  bank card's row menu offers no reload for a closed account, and one no link stands behind leaves
  the bank links and their restore count (#2172). Not drawn by the designer beyond her
  answer of 20 September (her A5 row); the controls sit in the card's panel rather than on the head
  row, whose width her D3 measures. What the server does with both: `backend-architecture.md`.
  `account-card-close-and-count.test.tsx` pins what each control sends.
- **The accounts panel speaks the installation's bank route (#1932)** (`useBankRoute`): its empty
  bank list and its before-the-first-sync line were Enable Banking's on every installation, and
  "Click 'Link account'" pointed at a button only an Enable Banking country draws. Enable Banking
  keeps both lines and **Link account**; SimpleFIN Bridge (US, Canada) gets its own two lines and,
  in that slot, a link named after the topic to its settings page (`bankLinkHref`, closing the
  panel), since its banks are not in `/sync/list-sessions` and are listed on that page — so there
  the bank list's heading counts the bridge's institutions beside the sessions' banks (a dash
  while its status is unread; it read "0 bank" until #2169, `accounts-panel-bank-count.test.tsx`); an
  import-only country draws no empty-list line, only `BankRouteNotice`, and its first-sync line
  says import or add an account by hand. Each line that names a control in quotes names one the
  panel draws, in each route and in en and nl: `accounts-panel-bank-route.test.tsx`. A row a bank
  sync brought (`import_source: "psd2"`, a SimpleFIN `sfin_` row among them) is labelled "Bank
  sync" in its detail and in the list's source filter (`transactions.sourceBankSync`; it was "PSD2
  sync"), `transaction-source-bank-sync.test.ts`.

### Sprint F extensions (F6–F9 + gaps 10/11/13/14)

- **Multi-currency (F7)**: `app/services/fx.py` (`load_rates`/`to_eur`/`refresh_rates`
  via the ECB eurofxref daily XML feed, EUR as base). `record_net_worth_snapshot` converts balances + active
  investments to EUR. Endpoints: `GET /system/fx/rates` (since #1851 in units of the
  installation's base per unit; the browser converts nothing with them since #1850 and only names
  a currency without one beside a dash; `without_a_quote` lists each currency whose rate was typed
  without an ECB quote, which no server figure converts at, #1849, so the browser counts it as one
  without a rate: `missingRateCodes` names it beside the dash and the new-account form does not
  offer it), `POST /system/fx/refresh`,
  `GET /dashboard/currency-exposure`. `ExchangeRate` model (`exchange_rates`, PK=currency).
  Each row keeps the ECB's figure as published beside the float, and `fx.to_base` converts a
  `Money` on it exactly, rounded once (#1848; `backend-architecture.md`, "Exact rates and the
  conversion to the base"); `money_agg` is the first to fold through it (#1849).
  Every publication the refresh reads is kept as well (#1642): `ExchangeRateHistory`
  (`exchange_rate_history`, PK=currency+day), filled from the ECB's ninety-day feed once while it
  holds fewer than thirty days. `fx.rates_on(db, day)` gives each currency's last publication on
  or before `day`, and the current rate for a currency with none. A stored rate that is no finite
  number above zero is none in `load_rates` and `rates_on` (#1867): an infinite one, which the
  refresh before #1848 could store, leaves its currency out, so its conversion is withheld, and a
  day's publication that is none leaves the current rate (`test_fx_an_infinite_rate_is_withheld.py`).
  The transfer matcher converts a
  hand-kept pot's move at the ECB quotes of the row's booking day (`exact_figures.conversion_on`;
  a rate typed without a quote moves no pot, and the row is still a transfer, #1849) and keeps the
  result on the row (#1743), so its take-back, its put-back and the pot's list are that one figure,
  even after the day's own publication replaced the one the move was made at. A move made before
  that column is given back through `fx.rates_on`, at the rate that made it, a typed one included:
  the one place a typed rate is read, and only to undo what it did. Net worth on a past day converts at that day's quotes too (#1688):
  `net_worth_history` reads the history once (`load_quote_history`) and values each computed day,
  and each late entry on a stored one, at `quotes_as_of` — the same rule, held to `quotes_on` by a
  parity test; a stored snapshot is a total of the base and is not converted again. A publication
  that is the quote of no finite rate is none, and the current quote stands on its days as in
  `quotes_on` (#1868; `test_net_worth_history_an_infinite_rate_is_withheld.py`; a past month's
  Ready to assign reads the same walk since #1849). Everything else still converts
  at the latest rate.
- **Subscription intelligence (recurring + contract metadata)**:
  `detect_recurring_expenses` leaves out by default the three kinds the report's `spend` scope
  leaves out (#1714, the owner's decision of 28 September 2026): a category excluded from cash
  flow, a booking with `excluded_from_reports`, and a payment to an own account, also one marked no
  transfer (its counterparty IBAN stays an own one) — through `report_scope`'s own clauses, so
  `/recurring`, the subscriptions card, Safe to spend's bills, the forecast's fixed costs and the
  recurring part of the health score list what the fixed-costs and subscriptions blocks list
  (`test_recurring_costs_follow_the_exclusions.py`).
  `transactions.is_subscription` is refreshed deterministically via
  `app/services/recurring_expenses.py::_refresh_flags` (called by
  `recategorize_all`, and by `PATCH /transactions/{id}` when it carries `is_recurring_override`).
  It keys a payment by its own sign, as the detector carries it, so a debit without its minor-unit
  twin keeps its group's flags; keyed by the twin's sign, it lost both (#2106,
  `test_a_debit_without_its_twin_keeps_its_flags.py`).
  **Not recurring, from the panel (#2059, the owner's decision B of 5 October 2026).** The
  transaction panel offers **Not recurring** on a payment out the detector counts (a type chip
  lit), not on a row out of the totals, a hidden duplicate, or a payment outside the detector's
  window (older than its 400 days, or dated after today), which the detector never reads: the
  stored flags are written on every payment of the key, whatever its date. It
  asks first and PATCHes `is_recurring_override: false` on that one payment, which drops the
  counterparty's whole key from the detection: `/recurring` (the subscriptions card), the
  forecast's `upcoming_recurring` and Safe to spend's bills. The PATCH clears the recurring cache
  and then runs `_refresh_flags`, in that order because the refresh reads the cache, so the list,
  the forecast and the stored flags (the panel's two chips, the list's subscription filter) follow
  at once rather than after the ten-minute cache or the next sync. An undo bar sends the value the
  payment held before; **Recurring again** (`null`) sits on that payment's panel only, and a mark
  on a payment older than the 400-day window no longer counts, so the panel shows none there. The
  panel holds the mark itself, as it holds a leave-out (the phone hands it a copy of the row no
  refetch replaces), and lights neither chip and takes no tab pin while it holds, also for a
  counterparty a tab pin keeps flagged (`test_not_recurring_from_the_panel.py`,
  `transaction-detail-drawer.test.tsx`).
  **Classification (subscription vs fixed cost)** compares a
  subscription score and a fixed-cost score (subscriptions are small + branded;
  fixed costs are large + utility/insurance/housing). It does **not** use the SEPA
  "doorlopende incasso" signal (in NL nearly every recurring charge is a SEPA direct
  debit, so it can't discriminate). It matches both category **names** (not just the
  canonical `cat_*` ids most installs lack) and provider **labels**
  (`_SUBSCRIPTION_LABEL_RE` / `_FIXED_COST_LABEL_RE`). `detect_recurring_expenses(...,
  active_only=True)` drops groups whose last payment is older than 2× cadence
  (cancelled/lapsed) — the copilot's "what do I pay now" totals use it. **A yearly plan stays
  known until its renewal (TIME-4):** a counterparty paid once in the 400-day window also reads
  its latest booking before it when that lies a yearly cadence (330-400 days) earlier
  (`_with_the_year_before`); two yearly payments are 365 days apart, so the window held both for
  only 35 days a year, and the renewal was set aside, announced and offered for cancelling in
  none of the other eleven months. The reader's recurring mark on that earlier booking does not
  count, as no mark outside the window does; a cancelled yearly plan is still read for up to 35
  days past its missed renewal, until the window holds no payment of it.
  **Exact, in the installation's base (#1849, ADR-0045):** the debits are read as their
  `amount_minor` twins and each is taken into the base as an exact fraction at `fx.base_ratio`,
  never rounded, so every decision — recurring or not, a known subscription's five-unit bands, a
  settled new level, the scores' 75/150 and 100/300 lines, the year-ago level, the trend — is made
  before anything is rounded. Each figure (typical, last, monthly at the exact ratio
  `_MONTHLY_RATIO`, annual at twelve times that monthly figure — not 365 over the median interval,
  which put a monthly bill 1-2% off twelve of it, #2270 — the year-ago monthly level) is rounded
  once into a `Money` of the base (`figures`, `ExpenseFigures`), the group's only money, and
  `payments` holds each row's debit in its own currency: the report's month line adds a month's
  payments per currency and converts each total once (`fx.sum_to_base`), so three dollar bills of
  12.39, 12.39 and 12.40 at 1.0816 are 34.38 euros, not the 34.37 their separate conversions add to
  (`test_recurring_groups_keep_only_their_figures.py`). A bill's price is `projected_bill` (`Money`
  of the base).
  `test_recurring_expenses_parity.py` holds every decision of a fifteen-group ledger to the float
  code's recorded table, every figure to it to the cent (the one named difference: a median of
  exactly half a cent, 10.005, rounds up where the float held 10.00499…) and to an oracle in exact
  fractions, with EUR and USD as the base.
  **A one-off beside a plan is not its payment** (#2750, #2759, #2770, #2777, #2784): where a known
  subscription's five-unit bands priced the group from its modal cluster (a name on the brand list,
  or, since #2270 case 7, most of its bookings in a subscription category other than fixed costs,
  where the cluster sets aside only a few debits under half or past double its level, no two at about
  one amount, so an unlisted
  provider's device charge is no longer its bill while a new price or a varying bill reads whole as
  before), the last payment, the next
  date, the label, the category and `amount_trend` come from that cluster too. A debit outside it
  counts as the plan's only at the plan's level (half to double the cluster's median: a new price, a
  missed month collected twice) or at a level of its own (another debit at about its amount about a
  step away: a rise past double); after the cluster's last it becomes the last payment once one
  lands on the plan's step, or once the plan's next payment is a quarter of a step overdue without
  it (a new price on an earlier day; its own day then gives the next date). Overdue, the newest
  debit on the plan's step at any other level is the plan's too (a rise past double, months
  collected at once), but not one under half the plan's price beside a larger debit on the step: a
  fee or a small purchase after a rise past double leaves the rise the last payment, so the new
  price is set aside and the trend shows the rise (#2770). On a fixed price (the plan's own payments
  within a twentieth of it, or, read from its own repeated amounts, in runs of three or more each
  within a twentieth of the one before, with at most one payment off from both neighbours while those
  agree: a price that changed once, 6.99 for three months then 7.99, or one month at 8.49, stays
  fixed at the newest run's price, #2784; a bill that varies with use has no such runs and keeps the
  plain reading), overdue, a debit under the price that follows a rise (past double and
  at most three times the price, on the step, not months collected at once) by less than three
  quarters of a step, or precedes it by at most a quarter, further from the plan's day than the
  rise, is no payment of the plan's either: a purchase at the old level, inside the price's band or
  not, leaves the rise the last payment (#2777; on the plan's day or not, #2784: 5.00 on 1 April
  before a rise to 17.99 on the 5th, or on the 7th after it), and so do two or more such purchases
  after it, each measured from the plan's payment before them all, and a debit under the price
  between the rise and such a purchase (17.99, 6.00 on the 12th, 5.00 on the 19th: the rise paid the
  step, #2784). A debit past three times the price after such a rise, more than a quarter step and
  three days from the plan's day, is a purchase beside it too (17.99, then 50.00 or 30.00 two weeks
  on: 17.99 is set aside, #2784). **Where the bookings cannot tell two readings apart, the higher is
  set aside (#2784):** from two thirds of the price up to a twentieth under it, the debit may be the
  plan at a cut paid late as well as a purchase beside the rise (17.99, then 7.00 two weeks on; 20.00,
  then 6.99 ten days on), and the rise is set aside (under #2777 two thirds was the edge and the cut
  was read: 7.99). It holds for a rise within a third of a step of the plan's day and a debit more than
  a quarter step and three days before the next step's day. Otherwise the cut is read as before: a
  rise further off reads as the next step paid early, and a debit that near the next step's day is
  that step's payment. Read as a purchase there, the plan would look lapsed or skip a month (weekly
  16.10 on a Monday, 5.50 on the Saturday after; 17.99 sixteen days late, 7.00 four days on). A cut
  between the rise and a purchase beside it is held to the same limits, and so is any debit from two
  thirds of the price up there. On a step under four weeks (weekly, fortnightly, or a median just under 28 days) the cut stays the plan's: the next
  payment comes too soon to tell them apart, and the rise read as the last payment made the plan look
  lapsed a week on. **Those limits pick one reading; the plan is read both ways (#2784):** where a
  debit in that band beside a rise was read by its place, the plan is read a second time with every
  such debit the other way (the plan's payment where the limits read a purchase, a purchase where
  they read the plan's), and the two readings are one bill: it stays while either still expects a
  payment, and on each day it is asked it sets aside what the reading that sets more aside then does
  (`bills_due`, a whole beside its one part; the part, and the bill's dates and price, are the reading
  that sets more aside for the rest of the month, and the upcoming-bill alert names a day and amount that reading sets aside, never a day only the
  other reading expects; a pause or cancel the reader saved holds only until the later of the two
  readings' last payments). So 17.99 on the plan's day and 6.00 twelve days on set 17.99 aside for
  May, and the plan is still set aside at 7.99 once the rise's reading has gone two steps unpaid,
  where the rise alone dropped it. Every other plan is read once.
  Where peeling the purchases would leave the plan fewer payments than it needs to
  be read (7.99 twice, the rise, then 5.00), the rise takes their place in the plan, while the amount
  gates still measure the bookings as they were (a plan of three payments and a rise followed by
  5.00 and 6.00, which main did not read, is now read: higher, never lower). A debit within a
  twentieth of the price or above it stays the plan's payment, late or at a new price (50.00 on the plan's day, then
  the plan three days late at 8.99; weekly, two or three days late), and so does any debit beside a
  purchase past three times the price, and any debit of a bill that varies (a phone bill). The
  newest debit is still read as the payment when no debit of half the plan's price or more lands on
  the step (the plan stays owed), after months collected at once (a whole number of the price,
  within a twentieth, nearer that many steps after the plan's last payment than one step fewer: half
  a step early at most, so a weekly 3x two days early, or 2x three days early, is collected, #2777,
  and a rise to about double one step on is a new price), or when it repeats a step apart (a level
  of its own). Months collected at once paid the plan's next steps (#2784): when they land more than
  a quarter step and three days before the step after them (more than half a step past the last of
  them, they paid it late, #2794; nearer the next step they may have paid that one early, and keep the
  plain reading), the plan's price is set aside (its own last payment stands
  for the last payment, so a small rise before the catch-up holds), not the catch-up, and the next
  date is a step after the last step they paid (never before a step after the last booking; on the
  plan's day of the month, or paid more than half a step late, only after the last booking, since a
  catch-up three weeks late lies nearer the next month's day than its own and skipped that month,
  #2794: 15.98 on 25 March after 7.99 on 5 January sets 7.99 aside for 5 April), not a
  step after the catch-up's or a fee's own day; a missed month collected twice inside the plan's
  band, the one debit since its last payment, counts the same (a weekly 7.99 plan, 16.10 or exactly
  15.98 on day 11, on 1 May: 7.99 for 27 April and the four Mondays of May). Bills then step from
  `paid_through`, the group's last day paid, where they step from `last_date` otherwise.
  While the plan's day has not passed, a purchase past double, a refund and one-offs between
  payments stay one-offs, so Safe to spend keeps setting the plan's own next payment aside; a debit
  within half to double that lands on the plan's step still takes its place, as before
  (`test_a_one_off_never_takes_a_plans_place.py`, `test_a_small_debit_never_takes_a_rises_place.py`,
  `test_an_old_price_purchase_never_takes_a_rises_place.py`,
  `test_months_collected_at_once_keep_the_plans_day_and_price.py`,
  `test_a_late_catch_up_keeps_the_next_step.py`,
  `test_a_price_change_keeps_the_plans_price_fixed.py`,
  `test_a_rise_and_a_late_bill_keep_what_is_set_aside.py`).
  **A hidden account's payments are no evidence** (#1621): the query asks
  `Account.booking_counts_in_totals()`, so its bills leave the subscriptions, the fixed costs and
  every total built on them, and a hide or a restore clears the cache (`invalidate_recurring_cache`)
  as a sync does. The cache is keyed on the database and its base as well as the day, the window
  and the scope (#1849), so a process that reads two ledgers answers each from its own, and an
  entry keeps the quotes and coin prices it was priced at: after a rate refresh it is not served,
  so a bill in another currency takes the new rate (#1999). A debit whose whole-minor-unit twin is
  missing is read by its own sign and withholds its group's money, as a currency without a rate
  does, where it was dropped (`test_the_currency_edges_hold.py`). In the test
  suite every test still starts with it empty (an autouse fixture in `conftest.py`): the
  American demo's walk, with a database of its own, read an earlier test's bills for its day and
  went red on that day. A full run showed "No EUR rate for USD"; the order that reproduces it, the
  recurring parity tests first, shows the same withholding for a pound bill. The flags on that
  account's own rows stay the transaction list's, which still shows them: `_refresh_flags` judges
  such a row over every account (`every_account=True`, a cache entry of its own, read only while
  an account is out of the totals), pins included, and a row in view on the accounts that count.
  **The detection window is bounded at BOTH ends** (#911): a booking dated after the caller's
  `reference` is not evidence of a pattern yet. Unbounded it became the group's last payment, and
  two derived fields read it as fact — `is_active` measured a NEGATIVE age and called the group
  freshly paid, and `next_expected_date` jumped a whole cadence past month-end, so the bill left
  the forecast's upcoming list *and* safe-to-spend's `upcoming_bills`, the total subtracted from
  the buffer. A smaller bill total means more room to spend, so the card read high. `reference` is
  the caller's own date, so a report about a finished period still sees every row inside it. The
  one thing this costs: a first direct debit that exists only as a forward-dated row is not
  reported until it books. **A debit dated ahead that the buffer has already lost pays its own
  bill day (#2826, APP-7)**: one the bank lists pending or on hold on a buffer account, as the
  buffer takes it off (`same_booking.unbooked_debit_rows`, not one whose booking is already here,
  #2005). A row typed ahead on a hand-kept account pays none: its entry lowers the balance, but a
  balance the reader restates afterwards no longer holds it and nothing records which came first,
  so its bill stays set aside until it books, the card erring low, never high (review of APP-7:
  read as paid, a restated 3,000 read 1,000 high). `buffer.debits_paid_ahead` lists them and
  `recurring_expenses.without_paid_ahead` takes off, for each, the ONE due day of a bill under its
  key whose price lies within a fifth of its amount (the drift a pending amount may book at), nearest
  its own day (of two as near, the one nearest its amount: a pending 100 between a 115 and a 100 a
  day either side pays the 100) and no more than five days from it, in Safe to spend's bills and
  the forecast's payment-account share; a debit in another currency than the base pays nothing. The
  detector still reads none of them, so the bill's next day, its last payment and its other days
  stay: next month's rent typed today pays no bill of this month, a weekly payment pending weeks
  ahead pays its own week, and a 30 pending to the landlord pays no rent of 1,000. Read up to today only,
  a pending rent dated tomorrow went off as a pending debit AND as a bill. The forecast's expenses,
  its list, an envelope (planned until its day) and every other reader are unchanged
  (`test_audit_finance_pending_bill_dated_ahead.py`, `test_audit_finance_pending_bill_dated_ahead_cases.py`).
  **A bill counts until it books, not until its predicted day (#1608), once for each day it is due
  (#2006).** `recurring_expenses.bills_due(group, today=, until=)` is the one test every place that
  sets a bill aside uses: safe-to-spend's `bills`, the forecast's `upcoming_recurring` and
  `upcoming_fixed`, `budget_planned.planned_for_month` and the copilot's `_projected_bills`. Each
  of them, and the upcoming-bill alert, first drops a bill the reader **paused or canceled** in the
  subscription drawer (`recurring_expenses.stopped_by_reader`, #2825 TIME-3): detection alone took a
  whole missed cadence to notice, a year for a yearly plan. The reader's word holds until the bank
  books the charge after the local day the status was set (a cancellation that did not take, a
  pause that ended); a pending cancellation still charges and stays. That day is the profile's
  `updated_at`, which an edit or the sync's cycle fill-in that keeps a stopped status leaves alone
  (`keep_the_stop_stamp`, in both upsert routes and `sync_subscription_profiles`). The forecast
  keeps such a bill's past months out of its discretionary baseline (`monthly_recurring`), as a
  fixed cost. The recurring list marks it `stopped_by_reader` with no next charge, and the
  subscriptions card leaves it out of its month total, so "charged" and "still to come" read the
  same bills; one charged this month before it was stopped stays in, as that money did leave
  (`test_audit13_time_canceled_subscription.py`). Every figure of what the set costs from now on
  drops it at once (#2904): the year (x12), the month's headline, the year-over-year sentence and
  the rise signal, the open tab's total and the subtitle's count, which tab opens, and the phone's card, its
  head, tabs and rows (a reader who stopped every bill is told the tab is empty, not that nothing
  was found); only the month's bar keeps its money. The desktop row stays listed, where the
  reader can set it running again, marked with the status the reader chose (Paused or Canceled),
  and the tab pills count it no more than the subtitle does (#2924,
  `subscriptions-card-stopped-bill.test.tsx`). It
  gives each payment still to make by `until` with its day, as `recurring_income.paydays_until`
  gives a pay's, and each of them lists and adds one row per day: a bill of 50 every Monday is 200
  in a month with four Mondays to come, where one yes or no per bill set 50 aside. A day after the
  first is a cadence on: by calendar months on the bill's usual day, else by the step to its
  predicted day. Each
  asked `today < next_expected_date`, so from the predicted day until the debit booked the bill was
  in no list while its money was still in the buffer (rent on the 5th, predicted for the 4th: safe
  to spend read the whole rent as free on the 4th and 5th), and the forecast still took it out of
  the discretionary baseline through `monthly_recurring`. A matching booking becomes `last_date`
  and moves `next_expected_date` a cadence on, so a predicted day that has come means nothing has
  booked since: the bill stays due for less than one interval past it, and after that counts as
  stopped (`is_active` drops it a day later at the earliest: since #1639 it is never shorter than
  two of the steps to the predicted day). **The predicted day is the bill's usual day of the month
  (#1639, #2006)**: a monthly, quarterly or yearly bill is due on the day most of its last six
  bookings were paid for (clamped to the month's last day), its last booking read as the payment
  due on the nearest such day (`_usual_day`, `_next_on_the_calendar`). A booking is paid for a day
  when it falls on it, or on the working day next to it that a weekend, New Year's Day or a
  Christmas day moved it to (`_paid_for`; a month's last day also stands for the 31st), so each
  payment moved early or late votes for its own day: counted by the day booked, rent of the 1st
  through 2025 held two exact 1sts of six, so no day held most and the 30th it last went out on
  stood. So rent due on the
  1st and paid early on Friday 30 October is next due on 1 December, and a bill of the 31st booked
  on Monday 2 November is due on 30 November; a month on from the booking day had put them on 30
  November and on 2 December. Where no day holds most of the six, or the last booking was not paid
  for it (a bill moved its day: rent of the 1st paid on the 28th is due on the 28th from that first
  booking, where an anchor on the 1st set nothing aside), or all the bookings lie equally far apart
  (a charge every 30 days drifts through the month), the day of its last booking stands, as
  recurring income's does: rent on the 28th is due on the 28th where `round(median interval)` put
  it on the 27th. **A bill paid late once keeps its day (#2784):** a last booking that paid the day
  nearest it late, by less than half a step and not by a weekend's move, keeps the day most of the
  six bookings before it paid while the step after it is to come. A phone bill of the 25th paid on
  2 May is next due on 25 May, where its own day put it on 2 June and Safe to spend set nothing
  aside for May; once 25 May passed without a booking the day moved, as above. A loan reads its
  instalments forward (#2924), and months collected at once step from the steps they paid
  (`test_a_rise_and_a_late_bill_keep_what_is_set_aside.py`). Three kinds still step one median interval: a
  weekly charge; a four-weekly one (a median of 28 days, such as a gym that bills every four weeks,
  lands on a weekday rather than on a day of the month); and a pinned or mandate-backed group whose
  median fits no cadence band. **Its cadence is `unknown` and its month a twelfth of its year
  (#2164)**: the monthly equivalent and the year-ago level are the amount times 365 / 12 over the
  median interval, the annual cost's twelfth. It was filed as monthly and priced so, and a bill of
  100 every 75 days stood at 100 a month under "monthly"; it is 40.56 now. A group of one booking
  measures no interval: `unknown` too, at one payment a month. The endpoint's `RecurringCadence`
  and `types.ts` carry `unknown`; the drawer names it, the card's count reasons, which need a
  rhythm, pass it by, and Insights' price creep still reads it, its advice naming no cadence
  (`test_a_guessed_cadence_is_priced_by_its_interval.py`).
  **A charge every four weeks is priced as the 13 payments a year it books (#2825, TIME-8)** on the
  evidence a four-weekly salary needs (`_every_four_weeks`: at least four gaps averaging 27.5 to
  28.5 days, none of five weeks): its cadence stays `monthly`, its monthly equivalent and year-ago
  level are 13/12 of one payment and its annual cost thirteen, where one payment a month put a gym
  of 29.99 at 359.88 a year for 389.87 booked. A median of 28 alone is not that evidence, since a
  monthly bill across February over two or three gaps and one on the last Friday of each month have
  it too: those stay at twelve, though the median of 28 still steps their next date 28 days on
  (`test_audit13_time_four_weekly_price.py`).
  The subscriptions card's charged / still-to-come bar takes the forecast's `upcoming_recurring` up to the month's end with
  no lower bound, so a bill past its day and not yet booked is still to come there, not charged.
  **One booking predicts nothing (#2006).** A group of one booking (a debit under a mandate, found
  from its first payment, or a pinned one) has no `next_expected_date` until a second booking gives
  it a cadence: no bill in Safe to spend, the forecast, an envelope or the copilot, and no part of
  the forecast's `monthly_recurring` (`_dashboard_helpers`, a group without a next day). Nor is it
  active unless the reader pinned it (`is_active`), so the subscriptions card's lists and monthly
  totals, the phone's and the copilot's totals, which all read active groups, leave it out too. It
  was filed monthly, so a yearly premium of 600 was set aside a month on and stood on the fixed
  costs at 600 a month. The health score's fixed-cost part already left it out (a confidence of
  0.405, under its 0.5). **Two bills to one counterparty on days of their own are told apart
  (#2006).** 120 on the 20th and 300 on the 28th to one IBAN made one group 8 and 22 days apart by
  turns, which no cadence fits, so neither was found. `_by_day_of_month` cuts a group's days of the
  month where they lie five days or more apart, around the month, and the parts replace the group
  only when the whole has no steady cadence (the detector's own two interval gates, `_cadence_of`)
  and each part a steady monthly, quarterly or yearly one, the days taken as booked: a weekly bill
  and a bill that moved its day stay whole. A monthly reading does not settle two days paid
  in the same months (#2656): the 1st and the 25th step 24, 7, 24 days, a
  median in the monthly band, so such a group read as one bill whenever its history began on a 1st
  and ended on a 25th, one set aside for two, or none when the two amounts failed the amount check.
  **Safe to spend may set a bill aside twice and must not lose one**, so the months decide, counted
  so that the 25th and the 1st after it fall in one month. A bill that pays once in each stays whole,
  on any number of round trips between the two days; where the whole reads monthly and each part has a
  cadence, a month both parts paid cuts it. A cut of
  the days as booked, where the whole has no cadence, stands as it always did. Where the whole has
  no cadence and a moved booking changed the days, one part must keep two thirds of its rows on one
  day for the cut to stand, so wandering days rarely get such a cut; fuel every 12 to 18 days that the
  days as booked do cut is still set aside, as it always was. Any other
  cut keeps what the group read before it beside the parts (`as_one`), and `bills_due` answers the
  one that sets more aside, at the price its reader sees (`has_profile`) and over the bills that
  reader counts (`counts`: Safe to spend leaves out what the buffer never reaches, an envelope all
  but its own categories, weighed per envelope): the cut may add money, never lose it against the
  whole. That is against the whole, not against the truth, which the bills by rank below repair for
  one bill that moved its day to within a weekend's spread of a second bill's.
  **Bills a counterparty books the same number of each month are told apart by their rank (#2664).**
  Two bills on one day, three that step about ten days and so read weekly, and one bill that moved
  its day near a second's each read as one bill or none, below what is owed. `_by_rank_in_month`
  reads a counterparty that books the same number of debits, two or more, in each of at least three
  months in a row as that many bills: each month's first, second and so on, by amount where every
  month's n-th smallest is below every month's next, else, among the amounts that meet, by day. A
  month runs from the day after a wide gap between the days, each tried widest first, so the 28th and
  the 1st after it fall in one; a month before or after that run holds fewer, and each of its debits
  goes to the nearest bill. The reading stands only where every month from the first to the last
  holds a debit, none holds more, and each bill reads monthly and keeps to one day of the month or
  moved once (`_paid_for`): a shop visited about twice a month wanders over the days and a month that
  missed a bill or held an odd payment keeps the reading it had. The days' reading stays beside the
  bills (`beside`), detected as it always was, and becomes their `as_one`: `bills_due` answers the
  larger, passing the reader's price and the bills it counts on to the reading beside, and
  `monthly_as_read_whole` answers what that reading answers, so the forecast's baseline and the
  profiles stay as they were. With nothing kept beside them the bills are no fixed cost to take out
  of what else is spent (`whole_failed`; `test_recurring_bills_by_rank_in_the_month.py`). Safe to
  spend counts a card's payments and takes the cheapest parts as the cards' on the groups as the days
  read them (`as_the_days_read`), and for a group of bills by rank (`ranked`) it takes the cards out of
  both readings and keeps the one that leaves more set aside: by rank a bill that varies can fail
  the amount check and leave fewer parts than the cards it settles. The group keeps the whole's name, category and subscription and fixed-cost flags beside its
  parts, or else those of the parts that passed the amount check (`amount_waived`), since a card's payee
  is matched on them; with no whole that passed and every part waived they are a waived part's, and
  that group makes no profile. A part only the waiver let in still adds to the group's monthly figure
  and keeps it active. A profile changes a bill's price to its last amount, so `sync_subscription_profiles` makes
  one only where a bill read without the waiver and the cut still runs (`monthly_as_read_whole`): the
  whole beside its parts, or else a part that passed the amount check. A stopped part's flags or a
  stopped whole's make none for a part still running. The forecast's `monthly_recurring` takes the
  same bills (`monthly_as_read_whole`), as the parts' sum or a waived amount would lower the
  discretionary baseline and flatter the month; where the whole did not pass (`whole_failed`) it
  takes none, since before the cut no bill left that baseline, so the
  month-end never reads higher for a bill only the cut found. The upcoming-bill alert falls back on the whole's day
  when no part is near. A charge at one steady interval, every 24 days, walks over the
  month and stays whole. Parts that each keep two thirds of their rows on one day pass the amount
  check whatever they cost: a part of three payments trims no odd one, so 40, 100, 100 and 100, 100,
  170 each fail where their whole passes. A shop visited on wandering days gets no such waiver, and
  the whole beside the parts always answers to the check. The upcoming-bill
  alert names each part on its own day with its own amount, not their sum on the sooner one. A bill
  whose next date has passed unpaid is announced on the next day `bills_due` sets aside for it in the
  alert's window (#2991): it read the next date alone, so that day was set aside and never announced.
  This holds where nothing else of the payee is named that day; a part near its date still names only
  itself, so an overdue part beside it waits for its own next date to come near.
  **Bills told apart under one payee are asked about, never merged on a guess (#2991, the owner, 22
  November 2026).** A plan whose day walks over the month is cut into parts too, and each was set
  aside: one plan of 67.48 set 67.48 and 29.99 aside. Dates and amounts cannot tell it from a real
  second bill to the payee (every merge rule tried dropped a real bill somewhere), so a group of two or
  more bills (`bills_told_apart`: its parts' own bills; a bill read two ways is one) carries
  `duplicate`: `suspected` while the reader has not answered, every bill set aside as before, the safe
  side. Safe to spend's first row of the payee carries the question (`duplicate`: key, `streams`,
  state), and the drawer asks under it: "Same bill, merge" or "Different bills, keep both", with Undo,
  and a Change on the row while an answer stands. The answer is the reader preference
  `recurring.duplicate-choices` (`[key_kind, key_value, streams, choice]` entries, written by `PUT
  /dashboard/recurring/duplicates`; null asks again; a value that is no answer is ignored), read by
  the detector on every run. `same` makes `bills_due` answer with the one reading that sets the most
  aside, of each bill alone and of the whole read as one (and the days' reading of a ranked group
  with it), so one bill is set aside once, at the dearest bill's days and price: an answer given by
  mistake about two real bills keeps the dearer set aside, never the cheaper. `separate` changes
  nothing that is set aside. An answer holds for the bills it was given about (`streams`: each
  bill's cadence, day, step, mandate and price in minor units) and the day it was given: a bill that
  comes or goes, a price that moves, a bill whose first payment in the reading is later than the
  answer, or more payments to the payee since the answer than one plan makes (one per step of the
  merged plan's cadence, four weeks for a month, and one more) asks again, with every bill set aside
  meanwhile (review of #2991: a second plan's payments joined a bill the answer was about, and
  neither its shape nor its price moved). The merged plan's cadence is the dearest bill's, the bill
  `same` sets aside; of two as dear, or with a price withheld, the longest (`_merged_plan_step`,
  #3060). It replaced the shortest cadence, under which a weekly bill beside a monthly one let a
  payment a week pass: a longer step lets fewer pass, and an answer that lapses sets every bill aside,
  so it is never the less safe of the two. After `same` the bills are one bill to the other readers
  too (#3060): a card whose payee they are counts one payment against its cards (`bills_set_aside`),
  so one card's balance covers the one bill instead of the dearest part being set aside beside it, and
  the alert names one bill, the first day in its window of the reading Safe to spend sets aside, as
  for a bill read two ways. The monthly figures still name each part. The covered bill keeps one row
  on Safe to spend, on its first day this month and at nothing, since its card's balance is what is
  set aside for it, so the answer on it can still be changed (#3065: the row left with the answer,
  and the reader could not undo it); in a month with nothing left to pay it has no row, as every bill.
  After `separate` the same holds where the cards cover every bill (two cards that name the payee,
  #3071: the row left with that answer too); a payee still asked keeps no row the cards cover.
  The row carries `covered_by_card`, so it counts nowhere as a bill: the notification line lists no
  pill for it and still shows the payee's upcoming-bill alert, Committed and the shortfall name the
  cards alone, and the trace's bill count leaves it out.
  **At month end the alert reads the month its window ends in (decided, #3065).** The window of a
  bill read two ways or called one reaches into the next month in the month's last days, and the
  two months can pick different readings: 7.99 on the 30th and 20.00 on the 1st set the 7.99 aside
  for May, and until 30 June the 20.00 sets more. The alert names the reading `bills_due` picks until
  the end of the month its window ends in, 20.00 on 1 June: that span holds the whole window, where
  the rest of the reference's month ends before it and cannot judge the window's last days; it names
  one bill, as `same` asks; and it is what the alert named before. Safe to spend's figure is not
  touched by it. Its cost: the bill Safe to spend sets aside on the 30th gets no alert.
  **Plans side by side at prices of their own (#3060).** Two plans every four weeks to one IBAN, 67.48
  and 15.00, walk over the month together: once their days filled it, no day cut them, no month held
  the same number of them, and read whole their prices failed the amount check, so neither bill was
  found and nothing was set aside. Where the days and the ranks tell nothing apart, the days did not
  keep the whole to its day (`days_decide`, which waives it through the amount check), and the whole's
  prices spread past the amount check, `_by_price_level` reads the debits by price: levels within a
  fifth of their lowest, each of at least three debits on a calendar cadence a plan, any other debit
  a plan's new price where each is higher and lands on its next step, else one-offs beside them
  (where the plans are read only since #3071, a debit on a plan's step joins it only where that plan's
  price is at least as near its own as any other plan's that may still pay it: 133.45 four days before
  a 5.15 plan's step, beside a plan at 65.50, had been set aside on every step of the 5.15; where the
  plans were read before, as before), and
  two plans that ran side by side are told apart (a rise that ends one price before the next starts
  stays one plan, read by its days). A level of three with no calendar cadence is no plan where each of
  its debits joins one as its new price (#3071: 50.00, then 75.00, 75.00, 61.00 and 75.00 on the plan's
  step, beside 15.00, had left the payee with no reading and no bill); where one does not, the days'
  reading stands, as before (a weekly plan's payments would otherwise join plans as rises they are not).
  **A newest payment in no plan (#3071).** It leaves the plans read where it is a one-off: off every
  plan's step and under two thirds of the price of the plan nearest its own (40.00 or 4.00 four days after the last
  15.00 beside 67.48 had left the payee with nothing set aside until a plan's next payment, where the
  plans set 149.96 aside). On a plan's step it may be that plan's payment at a lower price, and from
  two thirds of the price of the plan nearest its own up it may be that plan's new price, a rise or a
  fall, paid once off its step (round 2 of #3071: 55.00 eighteen days before a 67.48 plan's step was
  read as a one-off, and the 67.48 set aside on a step the plan no longer takes): either way the plan's
  reading would set aside a step nobody owes, so the days' reading stands, as before. The same holds for
  every payment in no plan after a plan's last, not only the newest (40.00 on a lapsed 67.48 plan's
  step before the 15.00's last payment), for two of them a plan's step apart at one level, which may be
  that plan's new price even under two thirds of it (67.90 paid twice four weeks apart after a 106.04
  plan's last had left the 106.04 set aside on a step nobody owes), and where a plan's own last payment may be a one-off
  (`_a_last_payment_in_doubt`): off its step though in its price level (69.22 eleven days after a
  67.48), or a price the plan paid only then (a rise, 107.90 on the 67.48's step, or a fall, which the
  plan's average would keep set aside), as beside a level of three with no cadence.
  **A new price off the plan's step (#3071, #3082).** Payments after a plan's last, a step apart, at a
  new price that lands on no step of the plan. Three at one price make a level and a plan of their own,
  beside which the old price is a stopped part (67.48 rising to 82.00, paid ten days after the last 67.48
  and twice more a step on). Three whose prices span two levels, so that no level reads them (30.00, then
  50.00, 42.00 and 58.00), are the plan's new price (`_new_prices_off_the_step`): each within a fifth of the
  first, the first after the plan's last and before its next step is past, at a price nearer the plan's
  than any other plan's that may still pay it, on the plan's days (near its day of the month on a calendar
  cadence; every four weeks, gaps nearer 28 days than a month, and no monthly plan beside it that may still
  pay it). A debit is in one run only. Where the run holds the newest payment it is the plan's; where
  another plan's payment is newer, the plan is read both ways, with the run and without it, and the higher
  reading is set aside. A card's payment covers such a part as any other, and a part read both ways with
  nothing left to pay this month is no bill for it to cover; after "same", where the reading set aside has
  no day in the alert's window, each bill still alerts on its own next day. A plan with such a run is priced
  at its newest payment, not its average (45.00, 38.00 and 52.00 after 67.48 set aside 52.00, not 67.48).
  Two payments a step apart, or one from two thirds of the nearest plan's price up, leave the days' reading
  standing, as above: two cannot say whether they are a four-weekly plan's or a monthly plan's whose day a
  weekend, a holiday or a drift moved (33.24 on Monday 3 August and 1 September beside two four-weekly plans
  was set aside on 29 September in the review of #3071). The known limit: until the third payment the old
  price stays set aside, as before #3071. A fall on the plan's own steps keeps the plan's average, also
  where it was paid twice (85.00 falling to 72.00 twice beside 15.00 and a newest 4.00 one-off sets aside
  85.00 a step): pricing it at the fall sets aside less than the average does, below what the payments call
  for after the reader called the bills one. The whole stays beside the plans, so a bill the amount check lets through whole at a
  wider spread (energy, a subscription's name) is set aside as before, or the plans where they set more aside. It only adds bills to set aside, and the reader is
  asked whether they are one. **A new price is judged against the plan's lowest price, not its
  newest (decided, #3065):** 50.00 for ten steps, 75.00 for two, then 61.00 on the next step is the
  plan at 61.00, set aside as such. Judged against the newest price, the 61.00 would join no plan,
  the newest payment would then be in no plan, and neither the 61.00 nor the 15.00 beside it would be
  set aside. In some histories the kept rule sets aside less than the newest-price rule would (31
  measurements in a local sweep), but never less than before. A lower price is still no rise (40.00
  on a 67.48 plan's step leaves that step owed at 67.48). The guard and the readings of #3071 and #3082 are pinned by
  `test_price_levels_and_called_one_follow_ups.py`; sweeps of generated histories against the code
  before each found none that sets aside, alerts or leaves to spend less.
  Days closer than that, the 28th and the 1st, are cut at their largest gap only for the months to
  judge: without a month both parts paid, or with a part that has no cadence, it stays what it was. Two rows on one date, 28 February paying the 28th and
  the 30th, are one for each bill. A bill among bills that missed a month keeps its
  cadence with the missed cycle counted out, as 31, 61, 30. `bills_due` keeps a calendar bill owed up
  to its next day however long the month, and a charge at one steady interval on each day it lands
  when that is more often than the calendar reading.
  A booking a weekend moved counts on the most-seen day it paid (`_paid_for`), so a Friday the 30th
  does not close the gap between the 27th and the 1st. The parts are
  detected one by one and come back as the one group the key names: its history all theirs, and
  of the parts still running (all of them when none is) each figure the exact sum, the soonest
  next day, the cadence and the lowest confidence, and `parts` for
  `bills_due` to ask each; no trend. A part that stopped is no monthly cost and no next day: summed
  in, 120 that ended in July kept the group at 420 a month and due on a 20 August long past, so
  the upcoming-bill alert for the 300 still running never came (`_together`,
  `test_fixed_costs_set_aside_what_is_due.py`).
  **Safe to spend sets aside what reaches the buffer (#2006).** A group carries the account its
  last payment left (`account_id`), and the endpoint skips a bill on an account whose money never
  reaches the buffer (`buffer.accounts_the_buffer_never_reaches`: savings, a broker or a loan): a
  bill paid from savings came off a buffer that holds no savings. A card is outside the buffer too,
  but the buffer pays it: its bill is set aside until it books and then counts in the card balances
  due, so it counts once and the figure does not rise on the booking day (#1608). A bill booked on
  no account stays. The forecast, an envelope and the copilot's bills keep the bills of every
  account; the forecast's `projected_balance`, the PAYMENT-ACCOUNT balance at month end, gives a
  bill on such an account back (#2826, APP-3): its projected expenses keep it, but it never leaves
  the payment accounts: a premium of 100 paid from savings put the balance 100 under the buffer
  while nothing moved the payment accounts. The payment accounts' share is read as Safe to spend
  reads it, `bills_due` weighed with `counts=` over their bills only, and the rest of
  `upcoming_fixed` is given back, so a payee split over savings and the payment account cannot
  set less against the buffer here than Safe to spend does
  (`test_audit_finance_forecast_savings_bill.py`).
  **A loan's or a mortgage's instalment is set aside once (#2826, APP-6, the owner's ruling of 14
  November 2026).** A payment to an own account of the loan kind (`debt`) leaves the buffer for
  good, so Safe to spend asks the detector for it as a bill (`detect_recurring_expenses(...,
  loan_payments=True)`) however the matcher marked it: to the loan's IBAN, moved onto a hand-kept
  loan (`moved_manual_account_id`) or paired with the loan's own leg. It is reserved once, on the day
  it is due, at the typical instalment (`pays_a_loan`: an extra repayment that came last is no new
  price), or after a rate reset at the new one (#2859, item 4, `instalment_rose`: a last payment above
  the typical amount and under twice it, at least three quarters of a step after the payment before
  it, or earlier with the next instalment a quarter of a step overdue and no payment since: a reset
  that moved the day earlier, #2904; an extra beside an instalment, a month collected twice or a lump
  sum keeps the typical). An extra repayment off the instalment's day keeps the instalment's day and
  date (#2904): a loan's newest payments off the plan's firm day, more than four days before its
  next instalment, leave the last payment and the usual day to the plan's while that instalment is
  less than a quarter of a step overdue, so the June instalment on the 28th is still due after an
  extra on 3 June (`test_loan_extra_repayment_keeps_the_instalment.py`). A payment off the
  instalment's price (more than 5% from both the plan's median and, on a firm day, its last payment)
  is an extra up to the day before the due day, and on a loan with no firm day too (#2924). The
  plan is read forward, each payment against the plan's payments before it, so an extra never sets
  the day or the price a later payment is read against (#2924): on or after the due day any payment
  is the instalment; before it, one on the plan's day or on the working day a weekend moved it to is
  the instalment only in the second half of the step and at its price or by the plan's mandate (a
  rate reset). Two extras in one step, the first at the price or on the Friday before a Sunday due
  day, keep June's instalment due; the instalment between two extras is read from its own day; a
  newest payment that paid its step less than half a step late keeps a firm plan's day, when the
  due day it paid is the plan's day nearest it (15 days late in February would skip March), and only until
  the step after it is a quarter of a step overdue: then the late payment's own day reads the
  missed instalment, so it stays set aside (February's paid on 1 March, then nothing: 1 April is
  still owed on 16 April). Not at once (#2953): the data cannot tell a day that moved for good from
  a second late instalment, so the old day stays set aside, late or missed (June's paid on 5 July,
  then nothing: 28 July owed on 29 July, 28 July and 28 August on 1 August, 5 August from 6 August). When the plan's step lapses unpaid after extras, a payment at its price
  since, itself less than a quarter of a step overdue, takes its place on the usual day read up
  to it (a weekend's move kept: May's 30th paid on Monday 1 June leaves 30 June due). A newest
  payment that is the plan's, on time, steps on from the plan's own day, read without the extras
  (750 by hand on the 15th twice beside a 30th does not move the day to the 1st), again only
  while that next day is to come. One at its price
  that the plan's own mandate collected in the second half of the step is the instalment paid early
  or on a moved day, never set aside again; at its price without that mandate (an extra paid by
  hand can match the price) it is the instalment only within four days of the due day, or when the
  step's next paying payment is a late one by hand, which is then read against it as an extra or
  the next step's instalment (#2924). A second reading takes such an early instalment beside a
  late one at the price, and a payment more than four days late while three quarters of the
  plan's last six bookings came on its day, on the due day it paid (#2962): the plan's day and
  its next step count from there, and that reading is kept only until its next day is a quarter of
  a step overdue (#2953), after the payment, and no later than the first reading's next day (the safe side where the data
  cannot tell a late payment from a day that moved). So 500 by hand on 3 June and 10 July beside
  a 28th sets 28 July aside; June's paid on 14 July sets 28 July aside, not 14 August; two late
  in a row (6 July, 4 August) keep the 28th; on the 15th, February's paid on 2 March leaves
  15 March owed; and a quarterly July paid 44 days late leaves 15 October due. A late April on
  the 1st and May's on 1 May still read 16 May, the earlier day. A loan read in parts beside the
  whole (an early payment and a late instalment on a day of their own) gives the part on the
  plan's day the whole's next day when the whole read a payment of another part as the plan's
  instalment (#2962). That holds only when the whole's last payment is within 5% of the part's
  instalment, when the whole carries the part's own mandate, and when every other part paid since
  began after the plan's last payment. So 500 by hand on 3 June and June's paid on 2 July beside a
  28th set aside only 28 July, not 28 June too. A second loan at the same lender, by its own
  mandate, at its own price or paid beside the plan before its last payment, leaves a missed
  instalment set aside. A loan without a mandate whose steps fit no cadence is measured on the
  payments made on the day most of them were paid on. So quarterly on the 15th, with payments on 1
  June and 20 July between, stays detected and sets 15 October aside. Near the due day a payment
  is held to the price of the payments that have a figure in the base, so with one of the last six
  in a currency the base cannot price, a 750 by hand on the Friday before a Sunday due day is an
  extra and the instalment stays due, withheld; with no figure at all, none passes at the price
  (#2954). That price rule is a reading too: the plan is read with it and without it (as before),
  each with and without the due days, and the earliest next day wins, so neither rule sets an
  instalment aside later than before. When the reading kept has another last payment than the one
  before, a new price that reading read from its own last payment is still set aside (500 by hand
  on 3 June, then 520 on 10 July: 520 on 28 July). An instalment paid by hand more than 5% below
  the typical leaves a payment of a reset's size (above the typical, under twice it) in the half
  step before the due day it paid open as the new price (#2953): 550 by hand on Friday 26 June
  before a Sunday due day, then 200 by hand on 3 July, sets 28 July aside at 550, not 500. One the
  mandate collected is the price the lender asked, and keeps the typical. Where the data cannot tell
  an instalment from an extra, the instalment stays due, set aside twice for up to a quarter of a
  step rather than not at all: at its price by hand five or more days early, a rate reset the
  mandate collected one to four days early, a reset paid by hand on the working day before a
  weekend due day (#2953), and May's paid on the 1st after April's came on the 16th (#2962). **The
  reader is asked instead of guessed for (#2953, #2962).** Safe to spend's first instalment after
  the newest loan payment read as an extra carries `payment_in_doubt` (its id, day and amount) when
  that payment could be an instalment (at the price, or up to the rise of a reset: under twice it),
  as does the instalment after a payment of a reset's size whose size the next one is set aside at;
  the card's drawer asks under that row, with Undo. The answer is the reader preference
  `loans.payment-marks` (transaction id to `instalment` or `extra`, written by `PUT
  /dashboard/recurring/loan-payments/{id}`, which drops the marks of payments that are gone; a
  value that is no mark is ignored). The detector reads it on a loan's payments only, in the plan's
  forward reading; the groups are formed as before, so a mark never takes a loan out of the
  detection. An extra pays no step and sets no price (nor the size a reset-sized payment sets the
  next instalment aside at), and an instalment pays the plan's next step, read on that step's due
  day, early or late, at the price it paid -- unless a later payment the reader did not call an
  extra paid that step (one the instalment could be: at the price or up to a reset's rise, under
  twice it; by the plan's mandate; or one the reader also called the instalment; from four days
  before its due day to half a step after it): then that payment is the instalment and the mark is overtaken, so two
  answers never pay one step twice. Without an answer the reading is as before: the safe side, never less set aside. Two
  readings stay choices, not defects: monthly payments on a day of their own beside the instalment
  (750 by hand on the 3rd beside a 500 on the 28th) are a bill of their own, also once called
  extras (the reader may keep paying them), and
  a due day collected on the working day before a weekend is listed on its nominal day (the
  contract's day; it is set aside once). The amount check measures a loan's spread on
  its instalments, never above the spread over every payment: a payment further above the median
  than the check allows is an extra, so two extras of 800 beside 500 a month no longer hide the loan (#2952); the burn and the expenses figure still leave every transfer out, so it never
  counts as spending too. A move to savings, a broker or another own account stays out of the bills
  (#1714). The forecast's `projected_balance` and the copilot's bills still to come set it aside the
  same way (#2859, item 3): the forecast leaves it out of `upcoming_fixed` and of the fixed costs it
  takes off the baseline (the cashflow never held it), and counts it in the payment accounts' share,
  so the balance drops by it and the projected expenses and net worth do not. The copilot's digest
  reads the same bills (`copilot_digest`, through `_projected_bills`), so its bills in the next 14
  days hold the instalment too (#2904); the forecast's `upcoming_recurring` list and the other
  readers of the detector do not ask for it (`test_loan_instalment_set_aside_by_every_reader.py`).
  **One fact per sentence on that card (#1818, the owner's decision of 1 October 2026).** The lit
  tile's reason names the item and its OWN two amounts ("Voorbeeldverzekeraar: 40% more expensive
  than last year, € 140 a month instead of € 100"), read from the item's year pair
  (`monthly_equivalent_year_ago` → `monthly_equivalent`, the pair the trend line, the Insights pill
  and the copilot read, #1453), so an item with no charge a year back does not light it; it was
  `amount_trend` (first three charges against the last three) under a sentence that said "than
  last year". The reading line is the reason, then the month (her R18: the first clause behind it),
  then "fixed for the year" as detail (gone at rest, and the first clause shed when narrow); the
  total of the items known for a year stands on its own line under it, never hung on one item
  (`subscriptions-card-one-fact.test.tsx`). Two figures still read other things and can differ
  from the tile's: the row's badge and its "level moved" reason read `amount_trend`, the whole run,
  and the Insights pill keeps floors of its own and gets its percentage from the server rounded to
  one decimal before the screen rounds it again, so it can say one point more.
  The reported
  amount is the **recent stabilized level** (median of the last 3), so a stepped bill
  (e.g. a mortgage that increased) reflects what's actually due, while an oscillating
  series stays on the robust median. **Recurrence is anchored to the bank's own SEPA mandate**
  (`_sepa_recurring_mandate`: structured `bank_transaction_code=SDD-CREDITOR` /
  `reference_number_schema=SDDM` / "doorlopend"), so a mandate-backed charge is detected from
  the **first** payment (`effective_min=1`), not after 2-3 occurrences, and predicted from the
  second (#2006, above). The mandate reference
  ("Machtiging") is persisted as `transactions.sepa_mandate_ref` (extracted at sync via
  `extract_sepa_mandate_ref`, backfilled by migration `d323fc53fa64`) and surfaced as
  `RecurringExpenseGroup.mandate_ref` for contract tracking/dedup. Note: the mandate is the
  RECURRENCE signal only — it does not decide subscription vs fixed cost (in NL both are SEPA
  doorlopende incasso). Persistent contract fields live in `subscription_profiles`
  (`key_kind`,`key_value`,`start_date`,`contract_end_date`,`notice_period_days`,`billing_cycle`,`status`).
  `sync_subscription_profiles` creates the profile of a detected subscription (only where a bill read
  without the amount waiver and the cut still runs, #2656), its `start_date`
  the first booking's day, and fills its empty `billing_cycle`, never one the reader set. **It sets
  the start date only on the row it makes (#2167):** it filled any empty one, so a start date the
  reader emptied came back at the next sync. **Both PUTs keep a `start_date` and a `billing_cycle`
  the body leaves out** (a cycle left out sets no flag), and the panels send them only when the
  reader changed them (the dashboard's never sends the start date, which it does not edit), so a
  panel's older copy cannot empty what the sync filled meanwhile: a save of the status alone emptied
  the cycle and marked it the reader's, and no sync filled it again (#2167). A subscription
  seen once keeps the cycle empty, the drawer's Auto-detection, until a booking on another day
  shows its cadence: the
  detector's cadence for one booking is a default (`unknown` since #2164), and it was stored for
  good as "monthly" (#2107). Bookings
  all on one day show no interval either, so the cycle waits for them too (#2151). The same
  default for a pinned or mandate-backed group whose median fits no band is no cycle either: two
  bookings 75 days apart store `unknown`, not `monthly` (the group's `cadence_guessed`, #2151,
  `test_a_cadence_no_band_fits_is_no_billing_cycle.py`). **An `unknown` the sync stored gives way
  (#2167)** to the cycle later bookings settle on, while no reader set it: the sync filled only an
  empty cycle, so it stayed for good, beside a detected cadence of monthly. A reader's `unknown`
  saved before the flag below existed carries no flag and gives way too. **An empty cycle the
  reader saved stays empty (#2151).** The drawers save "Auto from detection" as an empty cycle, and the next sync
  wrote the detected cycle over it. `billing_cycle_by_reader` (migration `69ed0036918c`, false on
  every older row) turns true when a save of the reader's sets or changes the cycle (both profile
  PUTs, the dashboard's and the transaction's), and the sync fills only an empty cycle no reader
  set; a save that leaves an empty cycle empty sets nothing, so a second booking still fills it
  (`test_a_billing_cycle_the_reader_cleared_stays_cleared.py`). **The undo of a delete gives the
  flag back (#2167).** The reads carry it (`billing_cycle_by_reader`, on the recurring list
  `subscription_billing_cycle_by_reader`) and both PUTs take it: sent, it is set as given, so the
  drawers' undo writes back whose the cycle was, where the create branch had counted a cleared
  cycle as no reader's (`test_a_subscription_profile_keeps_what_the_reader_set.py`).
  `GET /dashboard/recurring` includes enrichment (`is_subscription`, contract fields,
  `notice_warning_days`, filled only for an `active` profile, like the notice alert, #2060: the
  days left to the cancel-by day, contract end minus the notice period, while that is 0 to
  the alerts notice window (45 days) away, the alert's and the desktop card's window; it counted to
  the contract end, so the phone's "Cancel within N days" came only after the deadline, TIME-2),
  and CRUD runs via
  `GET/PUT/DELETE /dashboard/subscriptions/profiles/{key_kind}/{key_value}`.
  Transaction detail convenience CRUD is also available via
  `GET/PUT/DELETE /transactions/{id}/subscription-profile`.
- **Recurring income (#405)**: `services/recurring_income.py` `detect_recurring_income` — the credit-side sibling of the fixed-cost detector, sharing its key, cadence bands, interval/amount gates and money contract (unconvertible → cadence kept, money fields null) through the private helpers of `recurring_expenses.py`, and none of its expense evidence (mandates, subscription labels, hints, pins). Calendar cadences project the next credit by calendar month (the 25th stays the 25th), through the helper the bills use too since #1639; only the bills keep a four-weekly charge on its median step. **They step from the pay's usual day of the month (#2826, APP-12)**, read as a bill's is (`recurring_expenses._usual_day`, #2006: a weekend's move included, 31 for a month's last day); stepped from the booking day, a pay on the last day was next expected on 28 March after February and on 30 May after April, and a pay of the 25th that a weekend moved to Friday 23 October on 23 November (`test_audit_finance_c_monthly_payday.py`). **A credit every two weeks is `biweekly` (#1829)**, a cadence of the income side only (`RecurringIncomeCadence`; the bills' bands and `RecurringCadence` are unchanged): a salary every 14 days, 26 a year and three in some months, fell between the weekly and the monthly band and was not recognised. `_every_two_weeks` asks every gap, one outlier at each end aside, to be 12 to 16 days around a median of at most 14.5, so twice a month on fixed days (24 a year: gaps of 17 on the 1st and the 15th, a median of 15 on the 15th and the last day) is not read as 26; its monthly equivalent is 26/12 of one payment, the year's average, never the count in one month, and its next credit is one median step on (`test_a_salary_every_two_weeks_is_recurring_income.py`). **Twice a month on fixed days is `semimonthly` (#1863)**, the 15th and the last day or the 1st and the 15th, 24 a year: `_twice_a_month` asks the gaps, one outlier at each end aside, to be 12 to 19 days and to average 14.6 to 16 (the year's 365.25 / 24 = 15.2; a pay every two weeks averages 14.0 and is asked for first). Its monthly equivalent is 2 × the payment, its annual amount 24 ×, and its next credit the other turn's payday after the payday the last credit paid. **The turns step from the paydays, not from the booking days (#2826, APP-11)**: `_turn_days` reads each turn's usual day as a bill's is read (`recurring_expenses._usual_day`, a weekend's move included, 31 for a month's last day) into `turn_days`, and `paydays_until` counts those days on; stepped from the booking days, Sunday 1 March paid on Friday 27 February made 27 March a payday, and Saturday 31 October paid on Monday 2 November left 30 November out of the month (`test_audit_finance_c_semimonthly_paydays.py`). A payday counts in the month it books in: `_turn_shift` reads which way the payer moves a closed day (the way most of the last dozen credits moved, each against the nearer turn day and only a move of at most four days off a closed day, so a missed pay turns nothing around), so Saturday 28 February paid on Monday 2 March is March's money, not February's. Two turns on one usual day are no twice a month and keep the old reading. A group built without `turn_days` keeps the old reading (`_a_month_on`: a month's last day stays the last day). `types.ts` names both (`RecurringIncomeCadence`). A credit on an account the reader hid is no evidence (#1621). **Exact, in the installation's base (#1849, ADR-0045):** the credits are read as their `amount_minor` twins and a group's money is `Money` in its own currency — the median (a sum of the one or two middle amounts), the last amount, and the median times an exact ratio a month (`_MONTHLY_RATIO_INCOME`: the bills' factors read back as 52/12, 1/3, 1/12, plus 26/12 and 2) and a year (24, else 365 over the median interval) — each divided and converted into the base in ONE rounding (`fx.to_base` with `per`), never row by row; a payer in two currencies is the one case each row is converted first. `figures` holds the four exact figures, and the endpoint and the forecast read them there: the group has no float money fields since #1849. `test_recurring_income_parity.py` holds every figure to an oracle in exact fractions and to the old float fold, which the test computes itself, with EUR and USD as the base. `GET /dashboard/recurring-income` → `RecurringIncome[]`, `api.dashboard.recurringIncome`. **One forecast coupling (#1863)**: the forecast reads the paydays still to come this month of a weekly, biweekly or semimonthly credit (`paydays_until`, under *Forecast* above), and a salary's next one for `salary_expected_date` (#1865, under *Salary cycle*); `build_forecast_in_base` keeps `upcoming_fixed` + `monthly_recurring` for the bills. No screen reads the list yet (`test_a_salary_twice_a_month_and_every_two_weeks.py`).
- **Tags/notes/attachments/splits (F8)**: `transactions.notes` (str), `tags` (JSON list),
  `splits` (JSON list). PATCH sets these fields without forcing `is_manual_override`.
  A split row filed whole (#2825, TXN-14): the list's category cell sends `splits: []` with the new
  category, and the selection bar `file_whole: true` on `bulk-categorize`; the detail panel and the
  question screen send neither, so the parts stay.
  The list's category filter (`category_id`, `category_ids`; `transactions._filed_under`) reads a
  split row by its parts and any other row by its own category, as every category figure counts it
  (#2825, TXN-3): the drill-down under a figure that counts a part lists that row, and a split row
  whose parts all sit elsewhere is not listed under its own category. An empty `splits` is no split.
  Attachments via `app/api/v1/endpoints/attachments.py` (real `get_db`, not the demo overlay):
  upload/list/download/delete + inbox/link/unlink routes. An upload is known by its first bytes
  (#2030): `upload_content.receipt_type` refuses with 415 what no PNG, JPEG, WebP, HEIC/HEIF or
  PDF signature opens, and a file named or sent as a PDF that is not one; the row stores, and the
  download serves, the type the bytes prove, and the file is stored under that type's suffix, never
  its name's (#2119): the OCR picks its PDF path by the suffix too. Files live under
  `data/attachments/{user_id}/` with tenant filtering by `user_id`. OCR runs locally in
  `app/services/receipt_ocr.py` (pytesseract + pdf2image) and extracts amount/date via
  `app/services/receipt_parser.py`; a date such as 10/09/2026 is read in the installation's order
  (#1904, `region.date_order`, as a CSV's is since #1831), day first where the country writes the
  year first, and a date that does not exist in that order is read day first, as before — never in
  a third way, so a day-first installation reads what it always read. Unlike a CSV's date column a
  receipt is free text, so its other numbers never vote on the order (an article number such as
  05-40-12 once turned a whole receipt month first). A dotted date (25.09.2026) is read too, but
  not a link in a longer dotted chain such as a phone number. The receipt's date is the latest it
  prints that is not after tomorrow: a return or coupon deadline ("Ruilen tot", "Return by") is never
  the day it was paid, and a receipt that prints only such a day names none. Its amount is the total
  line's, and a subtotal line ranks below a total line and above an unnamed figure such as the cash
  handed over: a Dutch receipt includes VAT, so a bonus, coupon or deposit return puts the subtotal
  above what was paid, and the tie between the two went to the larger
  (`test_a_receipt_reads_as_what_was_paid.py`). 10 MB cap, MIME whitelist
  (png/jpeg/webp/heic/heif/pdf); a file sent with no type or as `application/octet-stream`, as most
  browsers send a HEIC photo, is judged by its bytes alone, where it was refused (#2119).
  `TransactionAttachment` includes OCR status + extracted metadata. The automatic link
  (`receipt_ocr._find_auto_match_transaction`) takes a row of money OUT only, since a receipt pays,
  and when the receipt shows one currency (`receipt_parser.detect_currency`: € or EUR, $ or USD)
  a row in that currency only (#1577); a receipt that shows none, or both, is compared as before.
- **A rule from the row, where the row is (#773 point 3)** — the owner's decision of 21 September
  2026, reversing the 19 September "after block #1077" on the precedent of #1072 (build now in the
  form that exists; she corrects afterwards). *Create categorisation rule* in the row menu used to
  be an `<a href>` to `/settings/rules?rule_pattern=…` — a full document load that lost the
  list's scroll, filters and page. `RulesSection` now takes `dialog={{ prefill, onClose }}`:
  the same component and the same state (test preview, the two candidates with their counts,
  the "N rows filed" answer) rendered as the form alone inside a `DialogShell`, no list, no
  strip, no URL reading; Save hands the answer out through `onClose(applied)` and the row menu
  shows it on the undo bar as a receipt (no undo — a rule is edited, not taken back, on the
  settings screen). The settings screen still reads the `rule_*` address for a bookmark or an
  older link. `rules-form-as-a-dialog.test.tsx`, `transaction-context-menu.test.tsx` (the prefill
  the row hands over: escaped pattern, field, a category the form can show, both candidates).
- **One page per counterparty (#1082, F52)**: `GET /counterparties/{name}` (`endpoints/counterparties.py`, `schemas/counterparty.py`) — rows matched on the stored `counterparty_name` case-insensitively, internal transfers and hidden duplicates out, a row on an account the reader hid in no figure (#1621: the page still opens, each figure at zero, when every row is such a row, because the list under it shows them), money exact in the installation's base since #1849, each figure its rows' minor-unit twins with each currency's total converted once (`test_counterparty_overview_exact.py`), sent as `Money` and naming its `base_currency` (#1850), with the withholding contract (a row without a rate nulls the totals of its group and names the currency); paid, received, count, span, the IBAN most rows carry, every category with count and signed amount, the last N calendar months. `/counterparty/[name]` (`counterparty-page.tsx`) draws those figures — it adds nothing; the bars scale to the tallest single figure, a comparison — and mounts `TransactionTable` with `drilldownSearch` on the name, so the rows are the list the reader knows. Reached from the row menu (*Overview of this counterparty*, on the stored name only). Its **Back** steps back through history, and with nothing behind it (a link opened in a fresh window) replaces the page with `/transactions` (#2169, `counterparty-page-back.test.tsx`). `useCounterpartyOverview` reads a 404 as `null` ("no row names it" is a state the page draws, not an error). Her answer of 21 September 2026: no redesign; the four figures and the twelve months are always all-time and say so (`counterparty.allTransactions` above the figures, `lastMonths` above the bars); the list under them keeps its own filters and opens on everything; the fourth figure is a NAME — micro-label above, the category in row ink, no serif and no tabular figures — and without a clear majority (no category above half the rows) it is the top one with its share, `counterparty.topShare` "Groceries · 4 of 11", two counts the server sent.
  **The list under the page is the counterparty's rows (#2825, DRL-3)**: the page mounts
  `<TransactionTable drilldownCounterparty={name} />`, which asks `GET /transactions?counterparty=`, the
  stored name whole in any case with no transfer between own accounts (the page's rule), not the word
  search that listed other shops' rows and every row that only mentioned the name; the banner offers
  nothing to clear (`test_audit13_drl_counterparty_list.py`).
- **Reconciliation (gap 10)**: `GET/POST /accounts/{id}/reconcile` compares stored
  balance with the sum of transactions; POST creates an `AccountBalanceAdjustment` on mismatch.
  **A linked account starts from its first balance snapshot (#2825, FUNC-4)**: a bank link brings
  months, never the account's whole life, so the rows alone showed the opening balance as missing
  transactions on every linked account and POST wrote that partial sum over the bank's balance. The
  sum is the oldest snapshot's balance plus the rows booked after its day; a hand-kept account, or
  one without a snapshot, adds every row (`test_audit13_func_balance_check_partial_history.py`).
  That snapshot is normally a day the first sync reconstructed after it ended (the backfill: the
  bank's balance then, less the rows booked since), which holds every row of its day, so a row a
  refetch writes again is not counted twice. A first day written while it was still running (the
  walk reached no older day: a booking in another currency on the first day ends it, #1559) is the
  balance at that day's last sync, so a row booked that day that a later day's sync brought in is
  added too, read by local day off its `created_at` (so on such a first day a row a later refetch
  writes again, or one imported or typed on a later day with that day's date, counts once more:
  rare, since only a walk the first day ended leaves such an anchor). What the check cannot see, by construction: a
  row the bank had already counted when the first sync's backfill ran but Balance never received is
  inside the reconstructed days and shows as no difference; only rows that go missing after the
  first sync show; and a first sync whose balance arrived but whose transaction fetch failed
  reconstructs flat days without the window's rows, so when they come in on the next sync their net
  shows as a difference (the backfill runs once per account). Not a fixed point either: the prune keeps one snapshot per month past two years
  (the oldest month's last day becomes the anchor, consistent with the rows), a SimpleFIN link of a
  hand-kept account moves that account's own history in, so its oldest day can be the hand-stated
  balance, a snapshot an older walk got wrong (before #1345, #1559, #1743) carries its error into
  the difference, and a currency the account changed to later reads the old figure in the new
  code. POST writes the sum as the check reads it, so after a gap in the link the gap's rows,
  really missing, go into the stored balance with it.
  The sum is taken per currency, the `amount_minor` twins, and each currency's total converted once
  into the account's before it is added (#1727, exact since #1849): a raw SUM counted 400 USD on a
  euro account as EUR 400. A mismatch is any minor unit, where half a cent let a dinar balance three
  fils off stand. A currency with no rate on file is refused (409) by both, and so since #1999 is
  a row whose twin is missing, where its float was summed, so nothing unmeasured is shown or
  written (`test_the_reconcile_sum_converts_each_currency.py`,
  `test_accounts_transactions_exact.py`, `test_the_currency_edges_hold.py`).
- **The accounts panel's totals and an account's three terms come from the server (#1850)**:
  `GET /accounts/summary` totals the accounts `GET /accounts` lists and each panel group (`linked`,
  `manual`), and `GET /accounts/{id}/flows` gives an account's income, expenses, internal transfers
  and their net in a period (the month so far by default, merged duplicates out): each figure the
  twins summed per currency, each currency's total converted once into the base, with
  `base_currency`; a balance nobody established or a currency without a rate nulls its figure and
  the currency is named, and a row whose twin is missing nulls its term (#1999). The accounts panel prints these totals and an account's drawer these
  three terms (#1850); the browser no longer sums them with rates. The two groups are the total
  spread over them, so they add up to it (V8), also when a loan kept by hand stands beside the
  linked accounts: `exact_figures.spread_signed` takes lines of both signs (#1919).
- **Investments (gap 11)**: `Investment` model (`investments`, kind stock/etf/fund/
  real_estate/pension/other). CRUD via `investments.py`. Counted in net worth. No `crypto` kind
  (#1221): coins are a `CryptoWallet`; the read model keeps `kind: str` so an older row still reads.
  **In exact money (#1849, #1850):** each holding is sent from its twins (`current_value` and
  `cost_basis` in its currency, `expected_monthly_payout` in the base) with `value_base`, its value
  converted once into `base_currency` (null without a rate). `GET /investments/summary` gives the
  active holdings' `value`, `priced_value` (the value of those with a cost basis) and `cost`, overall
  and per kind, each currency's total converted once and the kinds spread over the totals so they
  add up (V8); a currency without a rate withholds every figure and is named. A holding whose stored
  figure cannot be read (an infinity from before #1624) withholds them too, with the list empty. A
  column of two signs (a cost stored negative before its bound) is spread too (`spread_signed`,
  #2107), so its total stays each currency's total converted once. The UPO import reads the capital on the holding's grid and the
  payout on the base's, where the holding keeps it, exactly, and refuses a figure off it under codes
  of its own (`upo.amount_off_grid`, `upo.payout_off_grid`). `test_holdings_and_settings_exact.py`.
  A wallet that never synced counts 0 in net worth and adds the `crypto_never_valued` flag (warning
  tone) beside `crypto_value_frozen` (#1346, owner's decision: 0 with a marker, never withheld).
  A switched-off wallet counts in no net worth; the settings list asks for it
  (`GET /crypto/wallets?include_inactive=true`, #2825 INV-3) so its row shows Off and offers Switch
  back on. The page's sum keeps it (her ruling: the coins still exist, and the share sentence says
  so, and divides by net worth plus the off coins, as on both sides); sync-all skips it, an undone
  delete brings it back off, and a switch invalidates the summary.
  A coin's price is read exactly (#1848): CoinGecko's answer is parsed with `parse_float=Decimal`
  and read by `crypto_service._coingecko_prices`, handed on as that `Decimal` (#1849), and stored
  through `money.to_float_for_unconverted` as the float `exchange_rates.rate` holds until the rates
  become exact text. The coins on a chain are a quantity (`_get_btc_quantity`, `_get_eth_quantity`;
  `balance_native` is a `Quantity` on the wire). A NaN, infinite or overflowing price, which was stored as it came, is refused like a
  price that is no number, so the stored rates stay.
  A sync values the wallet in the installation's base (#1849, #1850): the coins times that price in
  euros times the base's ECB quote, exact and rounded once, stored in `balance_eur` (named after the
  euro until #1852), whose twin is a base column. Net worth, the nightly snapshot, the report's
  statement of net worth and the API's `balance_base` read that one figure; it was euros, which a
  dollar or yen installation counted as its own currency. No price or no quote for the base, and the
  sync keeps the last value and says why in `last_error` (`test_a_wallet_is_valued_in_the_base.py`);
  a missing quote is fetched once first (`fx.refresh_rates`), since a new installation's first sync
  comes before its first daily refresh, and an active wallet arms that daily refresh on a base other
  than the euro (`fx_health.foreign_currencies_held`). On a euro base the twin is the one the old
  float gave, but for one cent where the trigger rounded that float twice (a cent fraction in
  [0.4999995, 0.5) went up); the parity test writes that case out.
  The investments card and the phone's read `GET /investments/summary` (#1850): the value, the
  priced value and the cost per asset class and overall, each currency's total converted once and
  the classes adding up to the total, so the class bars are shares of their own sum, not of the
  dashboard's headline (#177), and a return is priced value minus cost, exactly. Without a cost
  there is no return on either card: the phone's printed "+€0" where no holding has a cost, and
  now shows none (a holding whose cost basis is 0 counts as one without a cost, as on the desktop),
  and a return that prints as €0, level or under half a unit, has no sign on both and the plain ink
  on the phone, the sign left to `formatEur` (#559; #2825, INV-4,
  `mobile-investments-return-without-cost.audit13.test.tsx`).
  No settings topic of its own since #1820 (the owner, 30 September 2026), and no section of its
  own since he reopened it on 1 October: the holdings are rows of the ONE list on the assets topic
  (`sections/assets-and-investments.tsx`, on the frontend money guard), beside the assets and the
  debts — one intro band, one Add whose kind picker holds three groups, each heading naming what it
  holds (Assets, Investments, Debts; her A12 of 5 October 2026) and whose form closes after Save
  for every kind, opening again on Property (`investments-entry.test.tsx`), one figure and one
  allocation bar. In the bar the owned kinds keep the allocation ladder and its fold among
  themselves and the debts stand at its right end as ONE clay segment (`--c-expense`, her A12),
  named as the picker names their group (*Debts 35%*; a mortgage and a loan are one segment, the
  list names the kinds): the same clay square in the legend and on each debt group's head, a debt
  row's share filled in clay, its amount still ink with its minus (`allocation-bar.test.tsx`,
  `assets-allocation.test.tsx`). The list follows the bar: largest first, the debts last and by
  size among themselves, in a flat list and in its groups alike; an item whose value is withheld
  (no rate) comes last on its side, not among the zeros (#2150, `assets-withheld-sorts-last.test.tsx`).
  The band's state line (*3 items · 35% owed*) carries `word-spacing: 0.1em`, her answer of 6
  October 2026 to #2128 (#2185): the body face's space is 0.20em, 2.0px at the line's 11.5px, and
  the percentage ran into its word. The register sets it on this topic alone (`stateWordSpacing`),
  without a token; every other topic's line keeps the font's own space
  (`topic-state-word-space.test.tsx`).
  The figure is what net
  worth counts for these items (holdings + assets − debts), from the server's totals in the
  installation's base (`GET /assets/summary`, `GET /investments/summary`) and each row's
  `value_base` for its share (#1850); every row, group head and value-history line prints the
  whole amount without cents, never abbreviated (her A12, `assets-one-list.test.tsx`); a group
  head prints its kind's lines from the two summaries,
  each total spread over its kinds, so the heads add up to the figure (V8, #1919,
  `assets-group-heads.test.tsx`), where the rows' `value_base` could be a cent beside it, a debt's
  head with the minus its rows carry, where it printed the line as stored, positive (#2150), and
  every head's amount drops with the figure, a summary still loading or failed included; a
  currency without a rate leaves its row standing at its own value and drops the figure, the
  shares, the bar and every head's amount, with
  `CardUnconverted` naming the currency (`assets-one-list.test.tsx`). Everything that speaks for
  the whole list — the band's figure and counts, the shares, the bar, the groups, the empty
  sentence and both working blocks — waits for BOTH reads: until then the rows that arrived stand
  over the loading line, and a read that failed before its list ever arrived shows `ErrorState`,
  whose retry re-reads only the list that failed (and shows the loading line while it runs: a
  query with no data goes back to pending on a refetch). A list already read — the persisted query
  cache included — keeps its last answer when a later read fails, with no error shown: the rule
  every settings read follows (`isError && !data`, as in `enable-banking` and `simplefin`), not
  the dashboard cards' stale fallback. The ageing block over both lists answers with a count, so it stays when a rate
  is missing and drops only its share sentence (`assets-one-list-holds-back.test.tsx`). Each row
  keeps its own open form and writes (`ManualAssetRow` in `sections/assets.tsx`, `InvestmentRow`
  in `sections/investments.tsx`); the backend keeps the two resources. `#investments`, `#holdings`
  and the old `/settings/investments` route land on `/settings/assets#investments`, the id the one
  list carries (`placeForLegacyAnchor` in the register). `real_estate` is no longer offered for a
  new holding or as another holding's kind — a house is a manual asset of kind `property`; a
  holding that carries it keeps it and shows it (no migration), counts under Property in the bar
  and the groups, and the API still accepts the value (`investments-under-assets.test.tsx`).
- **Manual assets & liabilities (F7)**: `ManualAsset` + `ManualAssetValuation` models
  (`manual_assets`, `manual_asset_valuations`). Asset/liability kinds; `LIABILITY_KINDS` in the model
  is the single source of truth (`is_liability` derived from `kind`). `record_net_worth_snapshot`
  adds assets and subtracts liabilities (FX-converted). API `assets.py`: CRUD + `GET /assets/summary`
  - `GET/POST /assets/{id}/valuations` (editing the value records a dated valuation). Settings UI at
  `/settings#assets`.
  Each asset and valuation is sent from its twin, an asset with `value_base` and `base_currency`
  (#1850). `GET /assets/summary` is exact in the installation's base (#1849): each value's minor-unit twin,
  each currency's total converted once, as net worth's asset steps do (`test_assets_summary_exact.py`).
  Its `kinds` give each kind's count and value: the assets' total spread over the asset kinds and
  the debts' over the debt kinds, so they add up (V8, #1919); withheld with the totals.
  Its three totals are `Money` on the schema (`MoneyNumber`, #1850), sent as the exact number, and
  the answer names its base (`base_currency`; `test_money_number_on_assets_and_board.py`); an
  asset's value or valuation past fifteen digits is refused where it is written, since a total the
  serializer refuses fails the whole answer (`test_amount_within_reach.py`).
  **The step after saving a debt (#604):** `GET /assets/{id}/incoming-candidates` offers incoming
  bookings within 7 days of the debt's newest valuation date and within 1% of its value (the
  filter the issue measured: 50 of 50 synthetic payouts found, 0 other candidates), in whole minor
  units since #1849, so a payout exactly 1% off is in, where the float band's binary edge left out
  101.00 against 102.01; empty for an asset. `income-step.tsx` draws them in a card that names the saved debt (her drawing of 24
  September: a hairline, one grid of date · counterparty · amount · account, *Yes, this one*
  outlined, *No* / *Neither* as text buttons) and never preselects; *Yes, this one* PATCHes
  `excluded_from_reports` on that booking and leaves one line naming it, with an undo. Her card head
  also names a rate and a term; Balance keeps neither, so it names the amount alone.
- **An excluded category is left out per split part** (#1342, the owner's ruling of 24 September
  2026): the envelope's spend, its refunds, its branch drawer and the budget alert pass
  `excluded_category_ids` to `money_agg.category_totals_in_base` instead of a clause on the parent's
  category, so a split under an excluded parent keeps its other parts and an excluded part counts
  nowhere. The Expenses KPI and the other readers that do not split a row still judge it by its
  parent. **Every reader that splits a row does the same** (#1707, the owner's decision of 28
  September 2026 that #1580 holds): the category card and its three-month averages, both category
  trends, the "above average" pill, the annual report, Insights and its years table, the copilot's
  category answers, its brief and its digest, and the spending-velocity insight. Each passes the ids
  and drops the parent clause — `_dashboard_helpers._categories_per_part` lifts it by its text where
  one filter list serves both kinds of sum, and the copilot's `_category_spend_in_base`, `_branch_spend` and
  `category_spend_variation` lift it whenever they are handed the ids. The report builder's category
  blocks (`_split_part_records`, `_gross_by_category`: P&L, cashflow statement, money flow, top
  categories, cashflow by category, the income/expense trend by category) read a split's parts under
  `report_scope.categories_per_part` and skip a part in an excluded category or one the report
  filter leaves out, as the budget dataset does (`report_planner._split_parts_scope`). The card's
  Uncategorized remainder is taken against the categories' own per-part sum, not against the KPI, so
  an excluded part is no longer drawn as "Uncategorized" on the donut and the waterfall; where a
  split crosses an excluded category `total_spend` therefore differs from the KPI Expenses by that
  part (`test_split_parts_counted_per_part_everywhere.py`).
- **One booking left out of the totals (F13, #604):** `Transaction.excluded_from_reports`, set from
  the row menu (*Exclude from totals* / *Count in totals again*, undo bar, no confirm) and from the
  transaction panel's Actions, which is the phone's route (#1377). Every reader
  that honours `Category.is_excluded_from_cashflow` honours it too — `_external_cashflow_filter`
  (gauges, cashflow, money flow, income sources, the copilot's totals), `/daily-spend`,
  `_excluded_category_scope` (category trends), envelope spending, the report scopes `cashflow` and
  `spend`, and the list's `exclude_excluded_categories` filter. Balances and net worth do not read
  it: the money moved. Setting it is not a categorisation act, so `is_manual_override` stays as it
  was. **It is said wherever an excluded category is said** (her answer of 24 September): a
  *Not in totals* badge on the row (not when the whole category is out — the category says it), a
  second line in the Income eye from `DashboardSummary.left_out_bookings` (the same sieve with only
  the flag turned round), and the report stamp's words from `question.left_out`
  (`report_scope.left_out_in_window`, true only for a booking in that block's window and scope).
- **Data export (F12)**: `GET /system/export/data` (`app/services/data_export.py`,
  `build_export_bundle`) returns a versioned, portable JSON bundle (accounts, categories, rules,
  investments, manual assets, transactions capped at 100k with `transactions_truncated` flagged).
  Distinct from the binary `/system/backup`. "Export data" button in the Settings system section.
  **A subset by design, and it says so (#918, owner 20 September 2026: B).** The SQLite backup is the
  portable copy — every table. The bundle carries `meta.carries`, `meta.omitted` (every collection of
  the owner's data it leaves out, each with its reason) and `meta.portable_copy`. Three lists in
  `data_export.py` — exported, omitted, not personal (the config-docs gate reads every shouting token, so they are not spelled here) — and `test_data_export_registry.py`
  holds every table in `Base.metadata` (every module under `app/models/` imported first) to exactly
  one of them, so a model added later fails the suite until it is placed: that is the gate the
  six-of-fifty-five export never had. It read `app.models.__all__` until #919 found four
  mapped tables missing from that list, and so from the test. Transactions carry
  `excluded_from_reports` since the same issue; the field is additive, so the bundle version stays.
  Since TXN-6 (#2825) they also carry `counterparty_label` (the reader's own name for the other party)
  and `splits` (the reader's split parts, each `category_id`, `amount` as text on the row's grid and
  `note`; a part's amount is null where its stored value reads as no number, #1624; `splits` is null
  on a row that is not split) — the reader's work, additive like the exclusion.
  **Version 2 since #1850 (ADR-0045 decision 3): every amount is text** with exactly its currency's
  decimals (`"-12.50"`, `"1234"`, `"-1.234"`), read from its minor-unit twin
  (`services/export_amounts.amount_text`), and `meta.base_currency` names the currency of the
  amounts that carry none (savings goal, monthly budget, rule bounds); a quantity stays a number.
  The two CSV exports (`/transactions/export`, `/dashboard/export/csv`) write their amount column
  the same way, and both import routes read a file whose header is one of theirs as plain decimals
  (`is_own_csv_export_as_written`) while every amount in it is one, so a dinar amount comes back
  instead of being refused as "1.234". A copy a comma-decimal spreadsheet saved again keeps the
  header and writes "-12,50": it goes to the shared rule, as any other CSV.
  **A text cell is never a formula (#1961).** Both CSVs pass every text cell (description, payee,
  IBAN, note, tags, account name) through `services/spreadsheet_text.as_text`, which puts one
  apostrophe before a cell that begins with `=`, `+`, `-`, `@`, a tab or a carriage return, the
  spreadsheet's own sign for text, and one more before a cell where apostrophes come first and such
  a lead follows. The same mark goes after a `;`, a tab or a line break inside a value where such a
  lead follows, past any apostrophes or quotes: a spreadsheet whose list separator is `;` (a Dutch
  Excel) splits the comma-separated line there, the writer quotes neither `;` nor a tab, and the
  text after one is a cell of its own, so "Refund;=HYPERLINK(…);" in a payment's description was a
  formula there. Both import routes take exactly one off again (`from_text_cell`) on every cell
  of a file whose header is one of the exports' own (`is_own_csv_export`), so an export comes back
  as it left: into an empty ledger with the bank's text, onto the ledger it came from as
  duplicates. The wizard's preview (`POST /transactions/import/preview`) takes it off the same way,
  so its three rows show what the import books (#2115).
  The workbook keeps every string as it is and stores a cell `as_text` would mark as a text cell
  with Excel's own apostrophe flag (`quotePrefix`): in a workbook an apostrophe in the value is a
  character the reader sees, and openpyxl made only a string that begins with `=` a formula. The
  amount column does not pass there, so money out keeps its `-` and stays a number
  (`tests/test_exports_write_formulas_as_text.py`).
- **Bulk actions (gap 13)**: `POST /transactions/bulk` (`categorize`/`mark_internal`/
  `unmark_internal`, cap 5000 IDs).
- **Savings goal deadlines (gap 14)**: `accounts.savings_target_date` (Date).
  `GET /dashboard/savings-goals` returns pace, required monthly amount, forecast, and `on_track`.
  One computation, `dashboard_trends.savings_goals_in_base(db, today)`: the endpoint, the
  `goal_risk` alert and the copilot's `goal_progress` all read it (`Money` of the base, #1849), so a
  foreign
  account is converted into the base before it meets a goal stored in the base everywhere (#1337).
  The account card's goal line reads the endpoint too (#1850), as the Savings goals card does: it
  divided the balance in the account's own currency by the goal in the base, and wrote the goal in
  the account's currency. While the answer is on its way or failed it says so, and draws no bar.
  Exact since #1849: the balance and what arrived are their minor-unit twins, each currency's
  total converted once, the pace one conversion and division rounded once (`fx.to_base(per=...)`),
  the ask one division, and the answer `Money` (`test_dashboard_trends_exact.py`, which also holds
  `/dashboard/income-sources` to the period's income, each currency's total converted once, spread
  over the sources so they add up to it (#1999, `test_lines_add_up_to_one_fold.py`); the copilot reads
  that list as `Money` through `income_sources_in_base`, and the route keeps the operation name
  `get_income_sources`).
  The pace has TWO sources (#457): positive `AccountBalanceAdjustment` deltas (how a manual
  account grows) and positive transactions on the account (how a synced one does), internal
  transfers included — a transfer from the current account IS the saving. A booking is summed in
  its own currency and each currency's sum converted into the account's (`fx.convert`) before it is
  added (#1727): 400 USD arriving on a euro account counted as EUR 400; a currency with no rate
  leaves that month's sum unanswerable, so no pace is measured
  (`test_dashboard_trends_fx.py::TestSavingsGoals`). It is an average of
  the whole months the goal account was seen, the six before the running one at most (#1741):
  what arrived in them (corrections on their local day) over how many there are, and `None` below
  one. It was the growth over 183 days divided by 6.0, so an account saving 500 a month since
  20 July read 250 on 28 September and `on_track` said False
  (`test_a_goal_pace_counts_the_months_seen.py`). The `goal_risk` alert reads the same figure and
  **says nothing where it is `None`** (#1781): before one whole month, and when nothing arrived in
  the months seen. It read the second as a pace of zero and warned beside the card's dash
  (`test_no_pace_no_goal_alert.py`).
  A goal with a target date and a required monthly amount on which nothing arrived in the whole
  months seen is `on_track: false` (#2106): measured, and behind. Its pace stays `None`, so the
  projection names no month and the alert above stays silent; it was `None`, so the card printed
  its dash and the well-being score left the goal out as unmeasured
  (`test_a_dated_goal_that_did_not_grow_is_behind.py`).
  `on_track` is `None` when neither yields anything, and the card renders that as a dash rather
  than as "On track".
  `projected_completion` waits for one whole observed month (#1537), the forecast's first floor: a
  month counts once it has ended and the goal account was already seen on its 1st
  (`observed_months.first_whole_month_from`). An account is seen from its first booking or from
  the day it was added, whichever is earlier, because a hand-kept account may have no booking at
  all. Below the floor the field is `None`; it used to name a month from one deposit on a ledger
  three days old. Since #1741 the pace waits for the same month. Without an estimate the card prints
  the target month in that place when one is set, and it says which of the two it prints (the
  owner's decision of 2 October 2026, not waiting for the designer): "target: Sep 2026" for the
  reader's own month, "expected: Sep 2026" for the estimate (`savingsGoals.targetMonth` /
  `expectedMonth`, `savings-goals-card.test.tsx`).
  `test_a_goal_estimate_waits_for_a_whole_month.py`.
- **Selection in the list (#1069, her ruling of 20 September 2026 on #1077)**: `transaction-table.tsx` keeps `selectedIds` (ids, so a tick survives a turned page); the tick sits INSIDE the identity cell so her four columns keep their track, quiet until hover/focus and shown while any selection exists; the page tick in the Description head is indeterminate for a partial page. While a selection exists the action bar REPLACES the filter row in the sticky head — count left, actions right, *Clear selection* far right (`data-selection-bar`). A changed filter (anything but page and sort) drops the selection. Desktop only: her *"selectie bestaat alleen in de panelen"*.
- **Category on the selection bar (#1070, F12)**: `transaction-selection-actions.tsx` — `CategoryCommandPicker` (internal transfer and uncategorised excluded), and the pick files at once with `remember: false` — no second step and no word "rule" since #1313 (the owner's decision of 24 September 2026: asking about a counterparty is `/questions`' job); `POST /transactions/bulk-categorize` as the question screen; a receipt toast with the count, no undo.
- **Tags on the selection bar (#1071, F49)**: `POST /transactions/bulk-tags` `{transaction_ids, add[], remove[]}` (request model + route beside `bulk-categorize` in `endpoints/transactions.py`; annotations only — no override flag, no feedback; atomic on unknown ids; `updated` counts rows whose tags changed; `None` for an emptied list as the PATCH does). Client `api.transactions.bulkTags`, `useBulkTags`, `SelectionTagsAction`: typed tags go on, the ticked rows' present tags (from the page in view) are chips that come off on ×.
- **The list's foot (#1077, F14, her answer of 20 September 2026)**: `transaction-table.tsx` closes the list on *In / Out / Net* over the WHOLE filter — `activeFilter` with its page, page size and sort taken off, which change what is shown and not what is chosen. One `useTransactionSummary(footFilter, asked, true)` ask (#2696; three until then: credits, debits, the whole): `sides=true` on `/transactions/summary` answers the whole and, under `sides`, each direction exactly as `direction=credit` or `direction=debit` would (`_summarize` over the same params with only the direction set; `test_the_dashboard_first_load_shares_its_answers.py` compares them field for field), and each figure is the server's `net_base` — per currency, converted, own-account transfers always out, as the phone's net line (#795) — so nothing is added up in the file and it stays off the frontend-money guard. A side the direction filter already excludes is not asked (the server answers it null) and prints 0 in the base the summary names (#1849); the foot waits for all three rather than print the not-measured dash, which a `null` (a currency without a rate) still prints. The amount column's notation: In with its plus, Out with its minus, Net signed. Under a KPI drill-down (`drilldownType`) too, since #2774: until #2762 `/transactions/summary` took neither `kpi_scope` nor `exclude_excluded_categories`, and a foot over other rows than the list is worse than none, so the foot was left out there. Since #2762 the summary takes the list's own parameters (`_list_filter_params`, as the CSV export does since #2753), and `footFilter` is the drill-down's `activeFilter` like the list's, so the foot sums the rows the drill-down lists. Not under the corrections kind, which are not bookings. Not drawn while the list is empty. `transaction-table-foot.test.tsx`.
- **The list's kinds, tags, sorts and running balance (#1077: F44, F43, F45, F19; her answer of 20 September 2026 and the owner's decisions of 25 September 2026)**: her four columns stay and there is no column chooser; the filter row gains *Internal transfers*, *Balance corrections* and *Tags* beside Income and Expenses. **Kinds**: `kind` on `GET /transactions`, `/summary` and `/export` — `income`/`spending` are credits/debits that are not own-account transfers, `transfers` only those. Income and Expenses keep `direction` (the `txn_dir` key, the presets and the chip are unchanged) and send the kind with it, so the rows now agree with the foot, which never counted transfers; one kind at a time (`txn_kind` for the other two). **A balance correction is not a booking** (the owner, 25 September): `GET /transactions/balance-corrections` (`endpoints/transaction_list_extras.py`, read-only and outside the guarded file) lists `account_balance_adjustments` on the local day of `created_at` (`local_date_of`), by account and day, by date or by change; the table draws them as `CorrectionRow` (`transaction-correction-row.tsx`) — no tick, panel, menu or category, the change signed in the neutral ink, her restatement sentence as the second line — with no foot and no CSV button (#2825, TXN-13: the button sent the booking filter with no kind, so the file held every booking of the period under a screen that lists none), and a text/tag/category/source/amount/quick filter leaves that list empty rather than ignored. **Tags**: `tags` (comma-separated; any of them; matched whole through `json_each`); `TagFilterButton` (`transaction-tag-filter.tsx`) offers `GET /transactions/tags`, each tag with its row count, asked when it opens; a chip per tag; `txn_tags`. **A sort on every head**: Description and Category start at A, Date and Amount latest or largest first, then the other way, then back to the date. Both text sorts are on the text as shown, over the whole filter: the list reads its narrow columns once and orders on what the Description cell prints (`_shown_description`: the label, else the name from `_counterparty_shown_names` — the one reading the page's own enrichment uses — else the card-terminal shop or the description), case and accents folded, and on the Category in the order the client sends (`category_order`, from `categorySortOrder` in `transaction-sort.ts`: each category's label in the reader's language, `cat_internal` where *Internal transfer* falls, `-` where the dash falls); newest first among equals; `sort_by=category` without an order is a 422. **Running balance** (her rule: exactly one account and the date's order): `TransactionRead.running_balance` and `PaginatedTransactions.running_balance_currency`, set only then, from `account_balances.running_balances_exact` — it starts at `card_balance.measured_money` of that account's `balance_minor` twin, the very term `account_balances_in_base` sums (native currency, before any conversion), so the newest booking reads the dashboard's figure; each older row is the newer one's figure less the newer amount (its `amount_minor` twin, so the walk is exact), over every row `moved_its_balance()` counts (a hidden bank row included, though not listed), in the list's (booking date, id) order; two queries a page. No walk for a hand-kept account (restatements and transfers on other accounts move it) or an inactive one; withheld (the dash) where the balance is, and on every row the walk reaches only across a booking in another currency or one without a twin — the walk stops there, as the sparkline's backfill and the net-worth history do (#1559). The column takes its 9.3% from the description's track and exists only while `running_balance_currency` is set. `test_transaction_list_running_balance.py`, `test_transaction_list_kinds_tags_sorts.py`, `test_transaction_list_balance_corrections.py`, `transaction-table-list-kinds.test.tsx`, `transaction-sort.test.ts`.
- **The palette finds counterparties, goals, assets and rows (#1077, F20, her answer of 20 September 2026: "op tegenpartij en bedrag")**: `usePaletteTransactions(query)` (`hooks/queries/transactions.ts`) sends everything typed to the list's own `search` (all time, `exclude_internal: false`, twenty rows, `sort_by: "amount_first"`). A figure is read there the way the list reads it (#1557) — the amount exactly, to the smallest unit of its currency (#1849), and the start of one — so "45" offers the row of 45,67; the palette's own exact-amount ask (two `min_amount`/`max_amount` windows) is gone. **A figure's amount hits come first, in the palette alone** (her answer 2a of 26 September 2026): when every word typed reads as a figure, the server ranks the rows of that amount, and of the amounts it starts, above the rest, each newest first, so 45,67 stands in the five for "45" instead of behind newer rows with "45" in their text; any other search comes newest first. The list keeps its own order, the date, with best match as a choice. The palette asks once the typing settles (250 ms). No endpoint lists counterparties (`/counterparties/{name}` is one page; `/transactions/suggest` mixes names, descriptions and IBANs), so *Counterparties* are the distinct stored `counterparty_name`s on the found rows that match the words, transfers out → `/counterparty/<name>`. *Savings goals* (`useSavingsGoals`) dispatch a cancelable `kb:openAccounts`, which the header takes and opens its accounts panel on; with no header (the phone shell) the goal goes to `/`. *Assets & liabilities* (`useManualAssets`) → `/settings/assets`. A row opens `TransactionDetailDrawer`, mounted by `CommandPalette` itself so it outlives the palette. The four groups appear only with something typed, five per kind; `CommandItem.figure` sets the amount at the row's right edge in tabular digits. `command-palette-search.test.tsx`, `palette-transactions.test.tsx`, `palette-opens-accounts.test.tsx`.
- **The category explanation (#1313)**: `decision-explain-drawer.tsx`, opened from the detail drawer, names each stage and each reason through `decisionExplain.stage.*` / `decisionExplain.reason.*` (the rule, dictionary, model and bank stages reuse `transactions.catSource.*`; an unknown stage is "another step", an unknown reason says nothing) and the category through `useCategoryName`; no confidence, no bar, no id, and no policy version either (#1590): `v1-default` was the engine's own bookkeeping, and no screen changes the policy. The explain endpoint does not say whether its answer was filed, so `transaction-detail-drawer.tsx` passes `waiting` (no source and not hand-filed: the #1310 hold) and the badge reads *Waiting for you* over the *proposed* category. The list's source mark (`transaction-category-cell.tsx`) carries no percentage either, and a `description` filing gets the automatic mark. Its *Reset to automatic* names no category (#1971): the reset asks the engine again through the cut, so the remembered `default_category_id` it used to name was not what the row got. `decision-explain-drawer.test.tsx`, `transaction-category-cell.test.tsx`.
- **PWA (F6)**: `public/manifest.webmanifest` + `public/sw.js` (network-first navigation,
  cache-first assets + selected read-only API GET caching with offline fallback) + SVG icons;
  `ServiceWorkerRegistrar` only registers in production. Offline state is surfaced in the
  header and global offline banner with stale-data hints. **Sign-out takes the cached figures
  with it** (#1379): the auth context's `logout()` and the app lock's password fallback both run
  `lib/auth/sign-out-purge.ts`, which clears the in-memory query cache first (the persister
  re-writes `balance-rq-cache` from it on every cache event), then removes `balance-rq-cache` and
  deletes every `balance-api-*` and `balance-pages-*` cache. The pages cache holds the documents the
  session navigated to, `/help` included, and the worker deletes it on `balance-signed-out` too, so
  no page outlives the session (`service-worker.test.ts`). `balance-static-*` stays: it holds the
  offline page (`/`) and the static files, which carry no API data, and the login screen needs them
  offline. **Nor does a late
  answer bring them back, or a session that ends without a sign-out keep them** (#1379): every
  `get()` in `lib/api.ts` carries one shared abort signal, which both sign-outs abort first
  (`abortPendingReads` — `cancelQueries` alone only abandoned the fetches, since no query function
  passes the query's signal on); the purge posts `balance-signed-out` to the controlling worker
  before anything else, and from then on the worker stores no answer to a request that started
  before it and deletes its `balance-api-*` caches itself; and a 401 that turns a signed-in status
  into a signed-out one (an expired session, or one signed out from another device) runs the same
  purge from the auth context, after the render that put the login screen up. **Nor does a session
  that ended while the app was closed** (#1763): no 401 and no signed-in → signed-out transition
  reach a start that is signed out from the beginning, so `refresh()` in the auth context runs the
  purge when the FIRST status answer of a load says not signed in, and sets the status only after
  it — the gate is still on its loading screen while both copies go, and nothing restored from
  them is drawn.
  `service-worker.test.ts`, `sign-out-purge.test.ts`, `context.test.tsx`, `api-abort-reads.test.ts`,
  `providers.test.tsx`, `e2e/signed-out-start.spec.ts`.
- **The transactions screen has a period (#1072, owner 20 September 2026)**: `transactions-page.tsx` mounts the reports' `usePeriodPicker` + `PeriodPickerFlyout` in an app `PageHead` and hands the resolved `{from_date, to_date}` to `TransactionTable` as `period`, so the table's Period / All-time switch appears there as on the dashboard — but only once a period is on: **the list opens on All time** (her answer of 21 September 2026, "een lijst is een archief"), the table is handed no period and the control says so until the URL carries one or the reader picks one. `?from=…&to=…` seeds it and is written back silently after the first change, beside the table's `txn_*` keys (both writers start from the URL as it is); a link with one day in it (`from` = `to`) reads as that day written in full, `formatDate(…, "heading")` in the shared picker, so every screen's picker says "20 September" rather than "20 Sep – 20 Sep". The phone's list stays without a period — her decision of 21 September: the phone is its own design, and if its pill ever comes it comes with All time on all three phone screens.
- **A drill-down lists its own period (#2866)**: the table's Period / All time switch is hidden while a drill-down is on, so `transaction-table.tsx` drops the all-time override from the request while one is (`overrideAllTime && !isDrilldown`); the reader's choice is kept and applies again once the drill-down closes. The row menu's *Show all from {name}* inside a drill-down still widens that drill-down to every month, on a flag of its own (`drilldownAllTime`) that the next drill-down, or closing it, resets (`transaction-table-drilldown-all-time.test.tsx`).

### The question screen and the pill in the month row (#1310, #1276, 23 September 2026)

- **What waits is one predicate (#1358):** `questions.waiting_conditions` — not hidden, not an
  internal transfer, no category, and either not the reader's own filing, a hand-typed row nobody
  filed yet, or a row the reader only took the transfer mark off (the override without the lock,
  #1742: the override is the matcher's refusal, the category is not theirs). The question screen
  builds from it. An answer refreshes the budgets and the categories
  too.
- **The pill, the bell and Settings count from one tally (#1586):** `questions.tally` over the open
  questions (`open_tally` for Settings, which has no list of its own). Each surface reads one figure
  and its text names the unit: the pill offers questions ("{n} questions to answer", the first
  twenty of the open questions with impact), the bell's line counts all of those questions, and
  Settings' line counts the transactions behind every open question (a trip adds none). The pill's
  share and Settings' sentence are the same two counts, the rows Balance was asked to file and the
  rows it filed itself. A question closed with "I don't know" leaves the bell's count and Settings'
  waiting line, and its rows stay in the base of the share and the sentence without being counted
  as sorted in either; Settings used to count them as sorted. A leg the reader's own pick had
  linked is a question again once the flag comes off its partner (`backend-architecture.md`, the
  reader names the other leg).
- **A card repayment the matcher could not be sure of is a question of its own (#1843, the
  owner's ruling of 30 September 2026).** Two own accounts without an IBAN pair only when both
  rows carry the bank's payment words (`backend-architecture.md`, #1795). A pair that fits on
  everything else and lands on a card is one question of kind `card_payment`: the owner's sentence
  "Is this a credit card repayment?" ("Is dit een aflossing van je creditcard?") over the card's
  name, both rows under it (`legs`: account, date, the bank's text, amount), and Yes / No in place
  of the chips. **Yes** links the two through the manual link (`POST
  /transactions/{id}/transfer-partner`), so both leave income and spending and Safe to spend keeps
  only the card's balance; **No** closes it (`no_card_payment`), with the "I don't know" undo, and
  the pair stays apart through every later sync. Its rows are on no other question while it is
  open. Two candidates on either side ask nothing. The pill's first question skips it, as it skips
  a trip. Not built: a pair between two other own accounts (checking to savings), which waits for
  the designer's sentence, and money from a card to another account.
- **The next question does not wait for the answer (#1525).** The answered question leaves the
  cached list before the bulk route has answered, counted in the round the way the server counts
  it and back if the answer fails, so the next one is on screen and answerable at once. What is
  read again afterwards is in `frontend.md`.

One system for everything Balance asks about categories; it replaces the rule prompt under a row,
the "Categorise" workbench, the selection bar's two verbs, the envelope inbox and the drawer's
"Waiting for a category" line (the old five went in #1313). The designer's answer of 23 September
2026 is the source (`SPEC/ANTWOORD-vraagscherm-regels-en-lege-kaart-23-september.md`).

- **Route `/questions`** (`components/questions/questions-page.tsx`, service
  `app/services/questions.py`, routes under `/api/v1/questions`). One question per counterparty
  (`category_memory.question_key`), never per row, ranked by rows — the amount is shown and never
  ranks. One open question at a time, "Next" under it (name and count). One column of 720px, her
  option 1a (brief of 25 September 2026): the title with its line and Stop, one 3px bar filling
  with the round; the card shows the name once, one line of facts ("98 transactions · € 313
  together · received, € 1 to € 9 each", `question-text.factsLine`), the last three payments
  (`recent`) and THREE equal chips plus "Something else…" (1/2/3; Enter takes the first when the
  opt-in model is certain). The server offers three (`questions._candidates`): the model's
  proposal, the engine's held guess, then the categories the reader files most for money in the
  same direction and an amount in the same band (`_BANDS`, compared with < only), then the most
  filed in that direction, then the live categories of that kind; never an income category for
  money out. Only when the model or the engine names a category: a party nothing knows gets no
  candidates at all (#1890, the owner's decision A of 1 October 2026 — a reader with 240 rows filed
  in Groceries by hand saw Groceries under the tax office). The engine's fallback step is no
  knowledge: it files money in under Other income by its sign alone, so a guess from that stage
  names nothing here, in either direction. The card then follows the designer's answer of 5
  October 2026 (A1): one line in the second ink above the picker, "Balance doesn't know {party}
  yet." (`questions.unknownParty`; without it the card looks broken); the category picker open in
  the chips' place with no focus on its search field, because the reader may want "I don't know"
  (the picker's `autoFocus` off; a click on "Something else…" asks for it and focuses it); and
  "I don't know" under the picker on the right, as a text link (a series keeps its "Applies to all
  … and the next." line there too, since the picker files it whole). The pill skips such a
  question while its pool holds one with chips, and its number still counts it; only when no
  question in the pool has chips does its card show the first one, with only "Something else"
  (`test_an_unknown_party_is_offered_no_category.py`, `questions-page.test.tsx`,
  `category-command-picker.test.tsx`, `questions-pill.test.tsx`). "I don't know" closes a
  question for good (5 s undo); skipping
  (clicking another row, stopping) does not. A pattern — the same amount to a person in at least
  three months — is its own form with the twelve-month series; a trip — card payments abroad no
  more than three days apart, at least five — is a label (`bulk-tags`), never a category, and
  moves no share. A question's amounts are its rows' twins as `Money` in their own currency (#1850;
  a row without one is in the base): the total, smallest and largest exact, null across currencies
  or when a row's stored amount cannot be read, which also leaves that row out of `recent`
  (`test_questions_carry_money.py`). `direction` is the sign of the rows' total, in the base across
  currencies; where that total is withheld (a currency without a quote, a row that cannot be read)
  it is the sign every row shares, and null when they share none: the facts line then says neither
  "paid" nor "received" (`question-text.test.ts`).
- **An answer files the whole group** through `POST /transactions/bulk-categorize` with
  `remember: true`, so the memory learns it and the next row of that party is filed without asking.
- **The numbers are computed.** Share = rows with a category / rows. A round snapshots the first
  twenty questions whose answer files more than one row and the share they promise; its end says
  the share MEASURED when the last one is resolved, so "I don't know" makes it lower than promised.
  The round, the closed questions and the pill's state live in `reader_preferences`
  (`questions.state`).
- **The single payments (the owner's decision of 25 September 2026, the designer's form the same
  evening).** A question that files one row is in no round and in no promise, and the bulk modal
  stays away with both its entrances. `overview` counts the open ones as `remaining_single`
  (closed ones left out); ranked by rows, then the largest amount, they come after the round's
  questions and after every question with impact. Once no question with impact is left, the end
  card's one link is "{n} single payments left" where "{n} more questions" stood, and it opens
  them one by one in the same card: no bar and no promise, Next under it, and under the head the
  counter `questions.singlesCounter` (what is left besides the one on screen, 11.5 muted, left)
  with the share on the right as in a round. An answer or an "I don't know" moves to the next
  (the optimistic answer lowers the count at once), and with none left the end card is back,
  without the round's bar above it. Stop keeps the place: the question on screen is
  `balance.questions.singleAt` in this browser, and the link opens there again while it is open.
  A new round from the end card leaves the single payments. The link waits for its moment
  because the list stops at 200 and they are ranked last: only then is the list made of them,
  and past 200 the next ones arrive as the first are answered.
- **Worked out once per ledger version (#1527).** `/questions` and `/questions/strip` read the
  ranked questions and the two counts from a memo in the backend process
  (`questions._open_questions`). Each read used to work them out from the whole ledger: 0.3–0.9 s
  on ~26,000 rows (a copy of production, 25 September 2026). A commit that wrote `transactions`,
  `categorization_decisions`, `categories`, `accounts` or `reader_preferences` starts a new
  version. It is counted after the commit and read before the rows, so the strip read straight
  after an answer or an "I don't know" is worked out again. A write from another process (a
  maintenance script) shows within ten minutes. A session with a ledger write it has not committed
  reads the ledger itself. The benchmark is `backend/scripts/measure_questions_strip.py` (a
  remembered read under 50 ms); the tests are in `test_questions.py`. The same version keys two
  more memos (#1597), read through `questions.ledger_version`: the category proposals' preview
  lines (`model_proposals.pending_groups`) and the copilot brief's typical month.
- **The pill** (`components/dashboard/questions-pill.tsx`), in the month row left of the check and
  the counter — the designer's brief of 23 September 2026 (`SPEC/PROMPT-bouwer-bord-indelen-pil.md`,
  6a/6b), which replaced the 52px strip above the board. 36px in the theme's ink, a ring with
  today's share, "{n} questions to answer" (it counts questions and said transactions until #1586); the same in every mode. Hover (after 300 ms) or a click
  opens a 320px card: today's share large and the goal small, "→ 74% after 20 questions" (the
  owner's decision of 2 October 2026, #1892: a tester read the large goal as where he stood). The
  designer's A2 of 5 October 2026 sets the large figure at 52 px (Newsreader through `.num`;
  `check-type-ladder.mjs` allows 52 in this one file) and takes the sentence under it away: it said
  the same again. The bar follows the figure: ink up to today's share, then the muted fill
  (`--c-text-muted`) on to the goal. Then the real first question of the round (a trip, a card
  repayment and a party nothing knows are skipped, see above) whose chips answer it in place, and
  "Do all {n} →" to `/questions`.
  Drawn only in the begin and resume states: not with nothing to ask, not when the promise is less
  than two points above today's share, not during the first sync. There is no "Later" any more, so
  nothing but the questions themselves puts it away; a finished round is marked seen at once and the
  next read offers the next round. One size sits one ladder rung off her drawing (the pill's 13 for
  13.5); it went back to her.
- **Doors:** the pill, the Categorise button on Filing, and the drawer line "{n} questions about
  your spending" — all three to `/questions`. A phone has no pill: the same line opens its bell's
  sheet, and a Categorise button stands in Settings → Categorisation engine (#1377).
- **Two sizes differ from her drawing by one ladder rung** (the type-ladder gate): the reason line is
  13px where she draws 15, the counts under "Next" 11.5px where she draws 12.5. Both went back to her.

### The tester's screen and the anonymised export (#1562, #1563, 25 September 2026)

- **Route `/tester`** (`components/tester/tester-page.tsx`; services `app/services/tester_labels.py`
  and `app/services/tester_anonymise.py`; routes under `/api/v1/tester`, in their own module
  `endpoints/tester.py` because `endpoints/system.py` is a guarded path). Behind the login like
  every route, linked from no menu: a tester is given the address, and the help's "A test round"
  section in How Balance learns names it. The phone shell draws the page as it is.
- **Blind (#1563).** Fifty random transactions, never one the reader filed by hand
  (`is_manual_override`, `is_locked_by_user` or source `manual`) and never a hidden duplicate,
  each with merchant, description, amount, date and direction and one list: "I don't know"
  (`dont_know`, an answer of its own) and the live categories, heads with their children.
  `TesterRow` has no field for Balance's category, source or confidence, and a test holds the
  response to that. The fifty and the choices live in `reader_preferences` (`tester.labels`: the
  ids in drawn order, the choice per id), so a reload or a restart shows the same rows until
  **New sample** draws others and drops the choices. No table, no migration.
- **Two files, written by the tester's browser and sent by nobody but the tester.**
  `GET /tester/labels.csv`: per sampled row the tester's choice beside Balance's
  (`category_id`, `categorization_source`), and since #1914 the measurement of the cut on a second
  ledger (#1319): the engine's own answer from the row's latest decision, also where the cut held it
  (`engine_category_id`, `engine_category`), its stage, why it waits (`held_reason`, empty when the
  row carries a filing: a decision recorded before #1914 kept its reason when only the cut changed,
  so its own reason can be stale until the row is sorted again), whether the reader taught it (`reader_taught`, the one thing the stage cannot say for a
  dictionary answer) and the bank's code (`bank_code`, `automatic_filing.transaction_code`; a generic
  label, not personal data). `GET /tester/export.csv`: the whole ledger as
  `data_export.build_export_bundle` reads it. Both go through ONE `tester_anonymise.Anonymiser`:
  an IBAN (own, counterparty, or written into the text by the bank) becomes `ACCOUNT-NN`, the same
  code for the same number in the file, the reader's own accounts first; a person's name becomes
  `PERSON` through `pseudonymise`, and a surname `pseudonymise.person_names` found anywhere in the
  ledger is replaced wherever else it stands unless that field `is_business` (each word read whole
  in any alphabet's letters, as the surnames are collected: "Müller" was "M" and "ller", #2105;
  a collected surname is lowered only after the split, since "İnce" lowered whole splits at its
  combining dot into "nce"; a surname and a full name are compared casefolded on both sides, so
  "STRAUSS" is a known "Strauß" and a business line loses "Mw A. İnce" too, #2149);
  an amount becomes a
  signed range (the edges are one tuple in `tester_anonymise.py`, U+2212 for the minus, display
  only: nothing computes from it, so neither money rule, ADR-0003 or ADR-0045, is touched); a date becomes month and weekday; an
  amount or a date written into the text becomes `AMOUNT` / `DATE` (the #1468 patterns of
  `model_proposals`, which read thousands grouped by a space or an apostrophe as one amount since
  #2144: "Betaling 1 234,56 kr huur" was "Betaling 1 AMOUNT huur",
  `test_an_amount_grouped_by_a_space_or_an_apostrophe_is_one_amount`; where a digit run right before
  it keeps that grouped form out on purpose, the groups left in front of `AMOUNT` go too, #2171:
  "Factuur 2024001 1 234,56 EUR" was "Factuur 2024001 1 AMOUNT", the reference keeping its digits;
  plus three the owner's DEV ledger showed they miss: an amount glued to the
  next word, a date as eight digits that make a calendar date, and a full name `pseudonymise` read
  as a person's anywhere in the ledger, which is replaced in a business line too). Measured on that
  ledger on 25 September 2026 (12,828 rows, `scripts/measure_tester_export.py`, counts only): no
  account number, exact amount, day of the month or recognised name left; 119 surnames stay inside
  shop names on purpose. A review before the file reached a tester added what other ledgers write:
  an account number in any case, with any spacing or split by the sync's bar, found by
  `tester_anonymise.find_ibans` and confirmed by its check digits and its country's length (a
  spaced IBAN no longer takes the next word); an ungrouped amount ("1250,00"), a timestamp and a
  day and month written together; dates and amounts go before the surname sweep; rows that tie on
  month, weekday and text sort on the whole anonymised row. A description keeps no whole number of
  up to six digits either (#1971, `Anonymiser.text(description=True)`, the rule the proposals'
  description lines follow since #1723): "Huur mei 750" left as it stood; a number glued to its
  word ("2e termijn"), the counterparty's store number and a longer reference keep their digits.
  `pseudonymise` keeps only B.V. or N.V.
  in the initials' place, with no title, as a company, so what leaves for the AI proposals stays
  as careful as before. A sample drawn before there was anything to sample is drawn again. The export is sorted by
  month, weekday and text, never by day, so the order does not give the day back. A cell that a
  spreadsheet would run as a formula gets a leading `'` through the exports' own `as_text` (#2115:
  a copy of its own missed the apostrophes that lead one, so `'=x` read back as `=x`). The top of each file counts what was
  replaced and asks the tester to read it first. Nothing is written to the database.
- **`pseudonymise` read "Coolblue B.V." as a surname and two initials** (the mirror form, whole
  field); a legal form where the initials would stand now keeps the name, as a legal form behind a
  name already did. This also changes what the opt-in proposals send for such a counterparty: the
  name, readable, instead of a code.
- **What it does not catch**, said in the file and in the help: a first name on its own, a name
  that is also a brand, a payment reference. The measurement on a real ledger is
  `backend/scripts/measure_tester_export.py` (counts only; exits 1 when a full IBAN, an exact
  amount or a day of the month is left).

### Insights (the designer's brief of 25 September 2026)

One page without tabs at `/insights` (`?m=YYYY-MM&cmp=prev|yoy|norm`, silent until the first
change) takes the reports page's place; the report builder moved unchanged to `/insights/builder`
(`import-and-reports.md`). The phone keeps its reports screen until its own design exists. Why
it is built this way: ADR-0041.

- **One request per month:** `GET /api/v1/insights/month?m=YYYY-MM`
  (`backend/app/api/v1/endpoints/insights_page.py`; `build_month` in
  `backend/app/services/insights_page.py`; the shape in `backend/app/schemas/insights_page.py`).
  Every sum, mean and percentage is worked out there and the page only formats and positions.
  **Exact since #1849 (ADR-0045):** every amount is `Money` in the installation's base, read from
  money_agg's exact functions; a month's categories are its spend spread over them by the
  largest-remainder method (V8, the owner's decision of 1 October 2026: `spread=True`, so they and
  their shares add up to the month; `test_insights_page_parity.py`, and the Money flow card's
  breakdown the same way, `/dashboard/categories`, `test_lines_add_up_to_their_total.py`); sums
  and differences are exact, a normal (`insights.normal_of`) is
  its mean divided once and rounded once, a half away from zero, and an amount in the prices of
  another year (the thin lines) is the amount times the index ratio, rounded once. A finding's
  difference from its normal is decided in whole minor units (at least one, where it was more than
  half a cent on floats); a ratio — a percentage, the streak's 106 %, a share — is taken against
  the exact mean (`insights.mean_of`), so it is the float rule's percentage without its noise. The
  thresholds: "about the same" below 15 euro-sized units of the base (a difference, scaled as the
  copilot scales its floors, `assistant.base_threshold`: 15 on a euro, dollar or pound base, 1,500
  on a yen base, #1917) and the masthead's −4 % and +8 % (a change). The service hands each figure
  on as `Money` and the answer names its base (`base_currency`) and sends each amount as a number
  with the base's decimals (`MoneyNumber`, #1850); a month a missing rate withholds is null where
  the schema now says so (`figures`, a category's `value` and `values`, a finding's `spark`), never
  zero (`backend/tests/test_insights_answer_in_money.py`, EUR and USD as base; the thresholds on
  EUR, USD and JPY in `test_insights_floors_are_the_same_money_on_every_base.py`).
  Parity: `backend/tests/test_insights_parity.py` (the rules against the frozen float rules over a
  seeded table: 27 of 1,787 normals move by one minor unit, each an exact mean on a half; no
  decision moves), `test_insights_page_parity.py` (the page against the float page, EUR and USD as
  base) and `money_parity.py` on both demo households (the Insights month equal to the cent, every
  finding of every steppable month equal). `m` omitted is the running
  month; a month outside the ledger is clamped to it, from the first month with three OBSERVED
  months before it (the stepper's floor: the fourth month of a ledger begun on a 1st, her answer of
  28 September 2026, §14; brief §10 now reads "fewer than three months before the shown month") to
  the running one; a ledger too young for one stops at the running month. `months` runs from the first month with a counted row;
  with none at all it is empty and `figures` is null (#1538): no month to list, no sum over nothing.
- **Scope = the dashboard's cashflow, verbatim** (`_external_cashflow_filter` over the linked
  accounts: no transfer to an own IBAN, no internal transfer, no duplicate, nothing left out), which
  the report builder counts too: a month's `spent` is the Expenses KPI's figure for the same days,
  and a refund is income, as on the cashflow chart. A category's series is its OWN total (not
  folded into its parent), split-aware and FX-folded, from ONE
  `money_agg.category_totals_in_base_by_month` over the whole history. Listed: the expense categories
  with spending in some month, grouped by family (the parent, or a root itself), never
  Uncategorized or Internal Transfer. **A category with an unconvertible row stays** (#1581), with
  `unmeasured` set: that month's value is null, and so is every normal, band, delta and share it is
  part of (`insights.band_of` reads no band around a month that was not measured), while its other
  months are judged as ever; `default_row` ranks an unmeasured running month after every measured
  one. It used to drop out whole, as in `insights._category_trend`: from the row, the grid, the
  findings and the shares, which still added up to 100 %. A comparison over an unconvertible
  figure is null. A month is a calendar month and the running one counts to today.
- **The running month is set against the same days** (#1568): the 1st to today's day of every
  other month, all of a shorter one, the KPI band's window. That covers its three bases, each
  category's normal, band and deltas, its own cell's normal in the grid, findings 01 and 02 and
  the share of income kept. A past month shown is whole, and so is everything it is set against.
  The note under 01 and 02 says "usually X a month", so it gets the whole-month normal
  (`normal_month`); the difference is still the same days'. 03's streak walks whole months, so its earlier months are judged whole (when the running month
  is shown, its value so far is one of the run's values, so the mean mixes it with whole ones);
  the running month's own step can then miss a streak early in the month and never makes
  one up. **A month is observed only when the ledger reaches its 1st** (the masthead's and the KPI
  band's rule, #1538): a ledger begun later in its first month keeps that month on the page, in
  `months` and the values, and out of every base, normal and band and out of the `history` count.
- **In the running month, a line that names a base month names the bound** (#1568, her answer of
  26 September 2026). The page is told the day (`through_day`, null for a past month) and names it
  only where it cuts a month short, so a base month no longer than that day reads whole
  (`components/insights/same-days.ts`: each language writes its ordinal mark around the bare day
  in its message, English takes its mark from the number). The masthead's sentence reads "than in
  August up to the 15th" against the month before and a year earlier, in the "about the same" form
  too, never against the normal; the three figures under it keep the month's name alone. The line
  over the years chart counts a year earlier to the same day as the value and the normal beside it
  (`year_earlier` on each category: the row's own base, so null for a month the ledger did not see
  from its 1st; whole for a past month, as the chart's line draws it) and says so ("September 2025
  up to the 15th"); the chart's lines stay whole months.
- **The rules are pure functions in `backend/app/services/insights.py`.** The normal is the mean of
  the up-to-twelve months BEFORE the shown one that the ledger covers (a month without spending
  counts as 0, a month before the ledger does not count), from three; the band is the middle half
  of the same months, sorted, index ⌊n/4⌋ to ⌈3n/4⌉ − 1 (the 4th to the 9th of twelve). The
  findings keep their slot as `number`: 1 `category_above_normal` and 2 `category_below_normal`,
  the largest difference in the base either way, of at least one minor unit; 3 `category_streak`, above 106 % of
  its own rolling normal for three months or more up to the shown one and never 01's category (the
  longest, then the larger mean excess), or else `savings_rate`, the share of income kept against
  the normals' share. Under three observed months before the shown one (`history: "none"`) there
  are no findings. The four kinds are the category-level set in `insights.py` (a category and computed totals, never
  a transaction), so the transactions switch does not withhold them; the dashboard's pill feed
  does not carry them.
- **What stood out** shows its findings numbered 01, 02, 03 in the order shown: with fewer than
  three they are renumbered and fill the first columns of a grid of three that stays (§12). The
  masthead's first figure is *Uitgegeven*: *besteed* is the envelope word and belongs to Budgets,
  so the word list excepts `insightsPage.` (§6).
- **The masthead:** per comparison (the month before, the same month a year earlier, the normal;
  null where that base does not exist) the base's figures, the differences, "the same" under 15
  euro-sized units of the base (`assistant.base_threshold`), and the tone: more than 4 % under the
  base frugal, more than 8 % over it expensive, and a shortfall (income under spending) always.
  Without a comparison the page puts the shortfall's tone
  word only on a month the ledger reaches from its 1st (`useFirstWholeMonth`, #1538, #1744); the
  sentence after it still says what came short.
- **Trips** (`backend/app/services/trips.py`): eight or more card payments outside the home
  country within 21 days, per country, read from the "… | CITY, Land: ESP" a bank writes
  (`questions._location` and its home country; the question screen's own, looser trip rule for
  labels is unchanged); windows that share a payment are one trip. Money out, not a duplicate, not
  internal, not on an account the reader hid (#1621); a tagged row still counts. A bank that writes no country gives no trip, and nothing is
  guessed from a currency or a city. The trip that overlaps the shown month is on the page, and on
  a finding whose category is among its payments' categories; the finding's note and the chart
  name its country the same way (`components/insights/trip-place.ts`). The chart names every trip
  that began in one of its three marked years (`chart_trips`, her §3.3 of #1662 v2), at the month it
  began, on a category it paid for.
- **Holiday pay and the year-end bonus** are named by the words on an incoming payment only
  (`insights.income_extra`: vakantiegeld, vakantietoeslag, holiday pay; eindejaarsuitkering,
  dertiende or 13e maand, year-end bonus, 13th month), never by an amount or the calendar.
- **How it shifts** (the slope; titled Where the money goes until #1664) is each category's share
  of all spending in two years (every category's total, Uncategorised included: the trend card's
  denominator, #1578; a row filed under no category is left out of it, as the card and the month
  page leave it, where the slope counted it until #1979), from
  `GET /api/v1/insights/slope?from_year=&to_year=`
  (`insights_years.build_slope`). The reader picks the years at the table's year heads: a click
  moves the nearer end, or the side the year falls outside; by default the first full year in the
  table's latest window and the last full year, or with one full year that year and the running
  one, counted to today. A half first year (below) is never the default while a full year is in
  view, and without one it meets the running year; picked, the subtitle says since when —
  "2023 (vanaf juni)", `previous_from` (her answer of 28 September 2026, §1b). Absent without two years, without spending on either side, or when either
  side holds an amount no rate converts (#1581): a share of a whole nobody measured is no share.
  The page shares ONE lit category (her answer of 28 September 2026, §7): at rest the one chosen
  in Over the years, its row in the table (Other when it is summed there) and its line here;
  pointing lights another for as long as the pointer stays, in either place. The month's own `slope`
  (January through the shown month against a year earlier) is still served and no longer drawn;
  `has_previous_year` still says the year is there. **Income against spending** and
  the sparklines cover the up-to-twelve months ending at the shown one that the ledger covers; a
  month before the ledger is not drawn as a zero. The note under it counts the months that kept
  something, fell short and were withheld (`kept_months`, `short_months`, `withheld_months`,
  #1581): a month with an amount no rate converts has null figures and is neither kept nor short,
  where it counted as a shortfall, and a month without a single row is none of the three, where it
  counted as kept. **Net worth** is each month's last snapshot and the live figure for the running
  month, the history chart's rule; no snapshot, no series.
- **Prices of another year** (#1665, the designer's answer to #1662, §6):
  `backend/app/services/price_index.py` reads the index that ships, never a live one — the
  installation's country's (#1799): the Netherlands keeps CBS StatLine
  (`backend/app/data/price_index_nl.json`), the United States reads the BLS CPI-U
  (`price_index_us.json`, series CUUR0000SA0, October 2025 left out as BLS left it out), the United
  Kingdom the ONS CPI (`price_index_gb.json`, D7BT, 2015=100) and Canada Statistics Canada's
  (`price_index_ca.json`, table 18-10-0004-01, v41690973, 2002=100; both #1833, Eurostat's UK series
  stops in November 2020), and every other country Eurostat publishes a current HICP for reads that
  (`price_index_hicp.json`, `prc_hicp_minr`, 2025=100); all five built by
  `backend/scripts/build_price_index.py`, each file
  naming its source, series and retrieval date. An amount of year Y in the prices of P is the amount
  times the index of P over the average index of Y's months (the running year's months so far); a
  month the index has not reached takes its last value and is never extrapolated, and the table says
  which month that is: `prices.through` on `/insights/years` (`price_index.last_month`, the index's
  last month while today is past it, else null) is the price button's title (#1984) and names the
  month in its label too, *In prices of August 2026* for *In prices of 2026* (#2130); a country with
  no index gets None, and the page shows the amount as it was, without colour. Only the table of
  where the money goes and the thin lines of earlier years read it; net worth never. No screen
  names the source. A ledger's half first year averages the index over the months it has, the
  running year's rule (`year_index(from_month=)`, her answer of 28 September 2026, §1a). The
  correction is cumulative — twenty years of 2% are `1.02 ** 20`, not 1.02 — and a year before the
  index's oldest value gets None, never a factor of 1 (`test_inflation_correction_is_cumulative.py`,
  #1819).
- **Every year in Over the years** (#1666, the designer's answer to #1662, §3.1–3.4): beside the
  three marked years (the shown year and the two before, nominal) every earlier year in which the
  category spent is a thin line (`categories[].earlier`, from `build_month`), converted on the
  server to the prices of the shown year; `earlier_prices.available` is false where the index does
  not reach, and the sentence under the chart then says "as spent". The axis spans the marked
  years' months and the converted thin lines together. At the month under the pointer, the line
  nearest the pointer within 14 viewBox units is lit when it is a thin one (`pointedThinYear`): its
  year joins the end labels and the tooltip. The trip's name stands above the highest marked line
  in its month. Each marked year is drawn January to December, the shown one too (brief §6): only
  the running year stops, at today's month.
  Tests: `backend/tests/test_insights_earlier_years.py`, the chart and geometry tests.
- **All at once over every year** (#1667, §3.5; `components/insights/all-at-once.tsx`): a square of
  24 per month of the whole ledger, shaded against that month's own normal as before, the names
  fixed in a column of 150 and only the squares scrolling; it opens at now, all the way right. A
  timeline of years above (a button per year, as wide as its months; 'NN past fourteen years)
  marks the years in view and jumps to a January. The square pointed at gets a crosshair and a
  tooltip: the month, the amount, its distance from its normal in words (`normal_pcts`, worked
  out by the server; within 3 % "as normal") and the same month a year before. Its rows follow
  `grid_order` (the largest of the last calendar year first, as her drawing ranks them), and a
  category's months before its first spending (`since`) are left empty: no square, no label.
- **Where the money goes, over the years** (#1663, the designer's answer to #1662, §4):
  `GET /api/v1/insights/years?lens=year|income|month&end=YYYY` (`services/insights_years.py`), one
  view per request. Rows are the expense categories, ranked by the last full year: the seven
  largest, then Other summed (`all_rows` holds every one). A window is eight years, stepping by
  seven. The colour always compares in prices of now: a cell against the mean of its own row over
  the window's full years (`year`, `income`), or a month against the same month in the three years
  before (`month`); within 3 % none, two steps each way past it, the second beyond 12 %. The
  running year and the running month are never coloured, an empty cell is a dash outside the base,
  and under two full years nothing is coloured. A full year has ended and the ledger reaches its
  1 January. **The half first year** (her answer of 28 September 2026, §1a) is treated as the
  running year: `partial` cells, muted and never coloured in every lens, their foot muted too, no
  part of a row's mean or the sparkline, and its head says since when (`partial_year`,
  `partial_from`: "vanaf jun"). The running month in the month lens is muted with its foot (§2). A
  month the ledger did not see from its 1st is no base for the same month later (#1622). The table
  is a table to a screen reader (`role="table"`, rows, headers, cells). The page (`components/insights/where-money-goes.tsx`, between the years and the
  slope) picks the figure as spent or in prices of now (the button changes what is shown, never
  what is compared) and formats it; it adds, averages and compares nothing. **Exact since #1849
  (ADR-0045):** every amount is `Money` in the base; a month's cell is the page's own figure for it,
  the month's spend spread over its categories (V8; #1999, so the table and the page say the same,
  `test_a_category_is_one_figure_on_every_surface.py`); a year and Other are exact sums (a month a
  missing rate withholds withholds them), a figure in prices of now is the amount times the index
  ratio rounded once, and a cell's deviation is a ratio of those figures against the exact mean of
  its base, so it moves in the fifth decimal from the float one and no colour step moved on either
  demo household; a share of income is a ratio of whole minor units. The answer names its base
  (`base_currency`) and sends an amount as `MoneyNumber`, a share or a deviation as a number that
  is no money (`Ratio`); the report builder's block holds the table as JSON
  (`exact_figures.json_numbers`) and its answer reads that copy back, so a figure in prices of now
  also takes the copy's number (`AmountNumber`). Tests:
  `backend/tests/test_insights_years.py`, `backend/tests/test_insights_years_parity.py` (against the
  float table, EUR and USD as base), `frontend/src/components/insights/where-money-goes.test.tsx`.
- **The row of six is the reader's** (`reader_preferences`, key `insights.row`, a JSON array of up
  to six category ids, so it travels between devices); without it the six largest of the running
  month (`default_row`).
- Tests: `backend/tests/test_insights_page.py` (the endpoint on a seeded ledger),
  `backend/tests/test_insights_category_level.py` (the pure rules and the trip window) and
  `backend/tests/test_unknown_stays_unknown.py` (one amount no rate converts, #1581).
