# AI financial copilot (local + cloud)

> Part of the Balance rule set — see [CLAUDE.md](../../CLAUDE.md) for the index.

### AI financial copilot (F1)

Conversational + proactive assistant over the user's own data. **Privacy invariant:**
all numbers are computed locally; the LLM only *narrates* figures it is given, so amounts
can't be hallucinated. Endpoints: `app/api/v1/endpoints/assistant.py`
(`/api/v1/assistant/ask|chat|chat/stream(SSE)|act|status|models|test|suggestions|digest|insight-why|conversations*|memory*`).
`GET /suggestions` is data-driven (`assistant.dynamic_suggestions`): it names the reader's own
figures — this month's spend, the top counterparty, the most variable category, the buffer —
from helpers the module already has, and falls back to the static `SUGGESTIONS` list on a fresh
install. `example` stays a plain English question (it is what gets parsed); the figures ride in
`params` and land in the localized chip label via `assistant.suggestNamed.<intent>`.

- **Two modes, graceful fallback:** a deterministic **local engine**
  (`app/services/assistant.py`) — English-only keyword/lexicon parser (the period read in the
  reader's language) → ~43 structured
  intents executed as SQL aggregations; and an agentic **cloud copilot**
  (`app/services/assistant_agent.py`) — a ReAct `_tool_loop` over read tools (`query`,
  `transactions`, `affordability`, `compare`, `holdings`, `recurring`,
  `explain`, `chart`, `category_variation`, `breakdown`, `insights`) plus 6 confirm-first
  actions + `remember`. Falls back to the local engine when no provider is set, or when the loop
  ends without a final answer: out of steps or wall-clock budget with nothing `_force_final` can
  phrase, or after two unreadable replies. A provider error is no fallback: `_tool_loop` returns
  `provider_error`, and `run_agent` / `run_agent_stream` answer `_provider_error_reply` (the
  provider, the error, Settings → Assistant).
- **Budget and bill answers are the board's and the dashboard's figures (#1334).** `budget_status`,
  `remaining_budget` and `save_tips` read `budget_rollover.boards_with_standing_budgets`
  (`assistant._boards`; a category with no envelope row that month falls back to its
  `monthly_budget`, as the dashboard's budget card does), so the subcategory, refunds, splits and
  the carry-in count exactly as on the envelope board. `remaining_budget` and `save_tips` read the
  current month (`_board_this_month`) whatever period was asked, and their answer is dated the
  running month (`this_month`, its first day to today). The cloud copilot's `query` tool hands
  the model the period and dates the answer carries, not the ones asked, so neither the reader
  nor the cloud copilot reads this month's figures under the asked label (#2108,
  `tests/test_the_copilot_dates_a_running_month_answer_as_the_running_month.py`). Seven more
  answers are today's figure whatever was asked and are dated so (#2147, `assistant._TODAYS_FIGURES`):
  `net_worth` and `account_balance` as `today`, `subscriptions_total`, `biggest_change`,
  `upcoming_bills`, `forecast_month` and `safe_to_spend` as the running month; and eight more
  (#2168, `tests/test_the_copilot_dates_every_figure_of_today_as_today.py`): `account_list`,
  `goal_progress` and `time_to_goal` as `today`, `average_spend`, `biggest_subscription`,
  `recurring_cost`, `recurring_count` and `recurring_expense_count` as the running month. The `compare` tool
  refuses two periods whose answers come back dated the same, where it reported a change of 0
  (`tests/test_the_copilot_compares_no_figure_that_is_only_todays.py`).
  `budget_status` reads every month of the period asked (#2010): one month is that month's
  board, so "over budget last month" no longer gets this month's figure under last month's label; a span of months is read as Welzijn and Reports
  read one, each month's Spent added against the first month's carry-in plus every month's
  assignment. A span past two years (the health score's limit) or in a year the board cannot name
  is refused, understood false (`tests/test_the_copilot_answers_the_month_asked.py`). The board
  still converts at the float rates; it is handed only the currencies `exact_figures.conversion`
  holds, so a row holding a currency the copilot withholds elsewhere is withheld here too, and
  `save_tips` counts such an envelope, as one with a subscription it cannot price, as a tip nobody can size: its total is
  withheld with the currencies named. The three read every row the board draws,
  an envelope living on its carry-over alone included (#1579): `budget_status` divides what was
  spent by carried in plus assigned, the ceiling the board's row meter and the dashboard card's
  "of € X budgeted" run to, `remaining_budget` totals and names every row, and `save_tips` names
  every row in the red. They read only the rows with an assignment and divided by it alone, and
  said 90 % where the board said 56 % (`tests/test_the_copilot_answers_what_the_board_draws.py`).
  `upcoming_bills` prices each bill with
  `recurring_expenses.projected_bill`, the rule the Safe-to-spend card uses, and an
  unconvertible bill withholds the total instead of raising. Its rows are one per bill (its key),
  what the days it is still due cost together, withheld when one is: a weekly bill was a row per
  Monday and pushed the other bills out of the top five (#2116,
  `tests/test_the_copilot_counts_lists_and_acts_on_what_was_asked.py`). A withheld bill keeps its
  row past the top five, so the reader sees which bill withholds the total (#2147,
  `tests/test_the_copilot_shows_the_bill_that_withholds_its_total.py`), and each bill is named
  through the merchant display names (`_resolve_merchant_display_maps`) as the forecast and Safe to
  spend name it, where it said the raw label: "SpotifyAB" beside the card's "Spotify" (#2147,
  `tests/test_the_copilot_names_a_bill_as_the_forecast_does.py`). The subscription answers
  (`subscriptions_total`, `biggest_subscription`, `save_tips`, `recurring_cost`), the agent's
  `recurring` tool and the rising-cost chip name a charge the same way (`assistant._card_names`,
  #2168, `tests/test_the_copilot_names_a_subscription_as_the_card_does.py`); the chip's question
  keeps the stored label, the one the local parser finds the charge by.
- **The rest of the copilot's figures are the app's own too (#1453, part B).** The owner's rule of
  24 September 2026: the copilot calls what Balance already has and keeps no version of its own.
  The subscription answers and the agent's `recurring` tool file a charge by
  `recurring_expenses.effective_tab` and total its tab as the card does (one unconvertible amount
  withholds the total, and a superlative over one is withheld). The subscriptions total keeps a
  withheld subscription's row past its top five, as the upcoming bills do (#2164,
  `tests/test_the_copilot_shows_the_subscription_that_withholds_its_total.py`). "My recurring bills", charges,
  payments, costs or expenses are every recurring expense, fixed costs and subscriptions: the
  local parser sends the lexicon's `recurring_total` phrases to the `recurring_cost` total, where
  they went to the subscriptions total, and the chat says so in
  `assistant.answer.recurring_cost_total` with its rows. `recurring_count` counts the
  Subscriptions tab, as its gloss now says (#2010), and answers "how many subscriptions";
  `recurring_expense_count` counts the active groups that total adds up, both tabs, and answers a
  count asked with "recurring" (the lexicon group of that name, ahead of `transaction_count`, whose
  "how many payments" took "how many recurring payments" until #2116,
  `tests/test_the_copilot_counts_lists_and_acts_on_what_was_asked.py`). Both sentences are a
  singular with a `_plural` sibling, and the chat panel passes a count answer's value as `count`:
  a count of one read "You have 1 active subscriptions" (#2147). So are `transaction_count`,
  `payment_frequency` and `merchant_count`, and the digest's alert line picks "1 thing" or "N
  things" to watch, where they read "1 transactions", "1 times" and "1 thing(s)" (#2168,
  `copilot-count-plural.test.ts`, `tests/test_the_digest_counts_one_thing_in_the_singular.py`). No income in the period,
  or no normal month's income, is no `savings_rate`: null, the cards' dash, never 0 %, and no currency is named beside
  it (#2010). The tool's extremes and totals sit
  at the top level, where `_without_counterparties` reaches their labels. "My balance" with no
  account named is the Safe-to-spend buffer (`_payment_buffer`), and so is the total under
  `account_list`, whose rows are `GET /accounts` less an account the reader hid, closed or left
  out: the accounts that count today (`Account.counts_in_totals`), where a closed one's frozen
  balance stood as a plain row (#2168, `tests/test_the_copilot_lists_only_the_accounts_that_count.py`). A name no
  counted account matches is not understood, where it was a balance of 0 (#2147). The
  `holdings` tool is the balance statement (`report_planner._net_worth_breakdown_in_base`), a card and a
  loan account on its liability side. `time_to_goal` reads `savings_goals_in_base`: the goal in
  the base, the pace the goal account's own `recent_monthly_rate`, and no time when no pace is measured.
  `net_worth_trend` dates its base as the summary does (`as_of` is `net_worth_delta_since` when that
  is not the day asked for). The explanation's one-offs are `_extreme_in_base` three times, and the
  list is withheld when a currency has no rate; price creep compares `monthly_equivalent` with
  `monthly_equivalent_year_ago`, the card's pair. The currencies named beside a withheld figure are
  `assistant._currencies_without_rate`: the held currencies the copilot's one conversion has no ECB
  quote or coin price for, a rate typed by hand included. The `transactions` tool sends each amount
  with its currency. Periods: one table (`assistant.period_for_label`) for both parsers, a model's own
  range ends today, "this month" and "last month" are calendar months — the period the dashboard
  opens on, also with the salary cycle on; they followed the salary periods its selector offers
  until #1579 — and `compare` never clips side B past its own end. `compare_spending` is the KPI
  band's month on month (#1579): the month to date against the same days of the month before, the
  day capped at that month's last; a finished month against the whole month before, as Insights
  sets a past month; any other period against the span just before it; and the previous side
  withheld whenever that window's month comes before the cashflow's first whole month, the band's
  floor (`observed_months`, #1538); a hand-kept row older than the bank link moved it until #1975.
  `biggest_change` (this month against the whole month before) holds to the same floor: before
  it, the answer is withheld with no rows, where it ranked this month's spending as the change
  (#2147, `tests/test_the_biggest_change_needs_a_month_the_ledger_reached.py`); the chat panel
  says so in `assistant.answer.biggest_change_off`, where it drew the list's heading over nothing
  (#2168, `assistant-chat-panel.test.tsx`). The cloud
  copilot's `query` tool hands such a null its reason (`assistant_agent._withheld_reason`:
  `no_history` here, `no_income` for a savings rate, `no_pace` for a goal, `no_rate` where a
  currency is named, else `not_measured`) and the final prompt explains each, where it called every
  null a missing rate (#2168, `tests/test_the_copilot_says_why_a_figure_is_withheld.py`).
  The cloud copilot's `compare` tool reads the same floor for two periods (#2108): when the earlier
  side starts before the cashflow's first whole month, or the cashflow holds no booking, it hands
  the model the refusal a withheld side gets, naming that side, and no delta. Two entities in one
  period are left alone, since both sides cover the same days
  (`tests/test_the_copilot_compares_no_month_the_ledger_does_not_reach.py`).
  `set_category_budget` writes through the category endpoint, so
  `budget_envelopes.resync_default_budget` carries the new amount into the open months. The period
  totals are `money_agg.sum_amount_in_base` (`_sum_over_in_base`) and `cashflow.compute_cashflow_in_base`;
  `average_spend` is the card's `monthly_burn` (`_monthly_burn`). The buffer chip sends "How much
  can I safely spend?", the question its label asks. Pinned by `tests/test_copilot_parity_b.py`.
- **Exact figures (#1849, #1850, ADR-0045).** `assistant`, `assistant_agent` and `copilot_digest`
  compute every sum, difference and average in `Money` from the exact variants (`money_agg.*_in_base`,
  `_sum_over_in_base`, `_category_spend_in_base`, `_board_spend`, `buffer.compute_buffer_in_base`) and
  the cards' own `Money` (Safe to spend, the forecast, the goals, the income sources, the balance
  statement), add without rounding, divide once (`money.divide`, a half away from zero) and read a
  figure an unconverted path still hands on as a float (the budget board, a bill's price) once onto
  the base's grid (`exact_figures.read`); a superlative is decided on whole minor units by
  `fx.base_ratio`. ONE CONVERSION PER ANSWER: every figure converts at `exact_figures.conversion`,
  and the budget board is handed only the currencies it holds, so a currency with only a typed rate
  (no ECB quote, no coin price) is withheld in every line of an answer, never valued in one and
  withheld in the next. An answer's `value`, rows and series are `AnswerFigure`s
  (`schemas/assistant.py`): an amount is `Money` in the answer's `currency` (the base), sent as
  `MoneyNumber` sends it and refused where a double cannot carry it; a bare number only where the
  intent's value or the row's `unit` is a count, a percentage, a score or months (the schema's two
  lists of figures that are no amount), so a float cannot pass for an amount; a stored or
  streamed answer is read back with `AssistantAnswer.from_stored`. A withheld figure is null with
  the currencies named, never 0. A superlative over a withheld amount (the biggest expense, income,
  subscription or change) is withheld; a ranking (`top_categories`, `top_merchants`,
  `income_sources`, `largest_merchant_in_category`) keeps its known rows first and a withheld one
  last, and names the currency whenever a member is withheld, also one its top five leave out.
  A floor counted in units of the base is `assistant.base_threshold`: the figure times the power of
  ten nearest the base's quote, so the chip's yearly rise of 12 and the digest's movers of 10 are
  the same money on a yen or a won base, and as written on a euro, dollar or pound base. Insights
  uses the same rule for every floor of its feed and the page's "about the same" (#1917). An amount
  a model proposes for an action is put on the base's grid with the money core's rounding, as the
  routes it stands in for keep theirs; one that is no number, below zero or past reach is refused
  with that reason. The compare tool puts only amounts on the grid. What leaves as JSON outside a
  schema (a tool result, a chart answer, the digest's facts) goes through
  `exact_figures.json_numbers`. A sentence writes an amount through one formatter,
  `assistant.amount_text` (the currency's sign from `core/currency_sign.py`, whole units in the
  brief and the digest rounded a half away from zero in integers, a withheld one "not measured"),
  so a dollar installation's brief, digest and action messages show no euro. The search tool gives a booking's amount in its own currency from its
  `amount_minor` twin. Pinned by `tests/test_assistant_parity.py` (EUR and USD as the base) and
  `tests/test_the_american_copilot_names_no_euro.py`.
- **Every other figure is the app's own as well (#1453).** The owner's rule of 24 September 2026:
  the copilot uses exactly what Balance already has — the same services, definitions and
  endpoints — and never a version of its own; where nothing exists it says it does not know. A
  normal month's income is the forecast card's `baseline_income` (`assistant._income_baseline`
  reads `get_forecast`: the recurring income categories over the months the ledger saw whole) in
  `savings_rate` over several months, the affordability tool and the brief. Every bill still due is
  chosen by `recurring_expenses.bills_due`, the card's own test, so one on or past its
  predicted day stays in until the bank books it (#1608) and a weekly one is in it once a week
  (#2006), and priced by `projected_bill`
  (`_projected_bills`) in `upcoming_bills` and the digest; an unconvertible one withholds the total
  and the verdict. **Safe to spend is the card's own** (#1836): the `safe_to_spend` answer and the
  affordability tool read `get_safe_to_spend` itself (`_safe_to_spend_card`) — buffer, bills, the
  open credit-card balance (*Card balances due*, a row keyed `card_balances_due` where there is a
  card) and the figure — so a card's balance goes off once, as on the dashboard (#1824), and the
  payment that settles a card is no bill. `tests/test_copilot_reads_safe_to_spend_from_the_card.py`. `forecast_month` reads the forecast
  card's projection (`build_month_forecast`), whose bills are priced the same way since #1578.
  `financial_health` is the board's score (`get_financial_health` for the asked period: the total
  as the value, the grade as the entity, the four parts of 25 as rows keyed `health_*`). Spending
  per category is `money_agg.category_totals_in_base` (`_category_spend_in_base`: split-aware, each
  category its line of the period's spend spread over them, as on the category card, #1999; the
  variability answer reads the same spread) in `top_categories`, `month_summary`,
  `biggest_change`, the `explain` movers, `category_spend_variation` and
  `insights._category_trend`. What a NAMED
  category cost is the envelope board's Spent over the asked days (`_board_spend`: the board's
  spend filters on every account the reader has not hidden (#1621), nothing dated after today
  (#1578), net of refunds, split-aware, the branch one figure as the board folds it (`board_subtrees`,
  each currency's total over it converted once, #1999), and a
  category left out of the totals still counted when the reader names it) in `spend_by_category`
  and the category chart (#1579), and the answer says it in the board's word, *Spent* / *besteed*
  (the owner's decision of 4 October 2026, #1977); `category_share` and the `recurring_cost` fallback keep the
  branch in the dashboard's cashflow scope (`_branch_spend`, the gross outflows on the linked
  accounts, the branch folded as the board folds it), because a share is taken of the Expenses KPI. Merchants are the
  report's top-merchants rows (`_merchant_ranking_in_base`: `_dataset_top_merchants` under its own `spend`
  scope, named by `_resolve_merchant_display_maps`) in `top_merchants`, the breakdown and the
  suggestion chip, so a hand-kept account's payments count and the chip names the shop the answer
  names; two spellings of one party stay two rows, as in the report. `income_sources` is the card's
  `income_sources_in_base`. One counterparty's rows are its page's (`counterparties.counterparty_conditions`:
  the stored name, internal transfers and duplicates out, and since #1621 a row on an account the
  reader hid) in `spend_at_merchant`,
  `payment_frequency`, `last_payment`, `first_payment` and the `recurring_cost` fallback, which now
  converts to the base. `tests/test_copilot_parity_a.py` seeds one ledger and holds a parity test per row.
- **What is left of the copilot's own arithmetic is held by a test (#1453).**
  `tests/test_copilot_calls_the_services.py` reads the copilot files (`assistant*.py`,
  `insights.py`, `insight_why.py`, `copilot_digest.py`, `llm_providers.py`) as syntax trees and fails on a SQL sum
  (`func.sum`), a grouping on the category (`group_by` on `category_id` or `Category`, or a grouped
  fold keyed on either) and a Python total of `fx.to_eur` values or of row amounts; the one
  exception left, the balance of an account named in the question, stands in the test with its
  reason. So every normal month's spending is the Safe-to-spend card's `monthly_burn`
  (`_monthly_burn`), in `savings_rate` over several months, the affordability tool and the brief;
  the chart's months fold through `money_agg.grouped_in_base`; `largest_merchant_in_category` is
  `_merchant_ranking_in_base` over the category's branch, the rows the breakdown draws; and `recurring_cost`
  withholds an amount it cannot convert. "This month" in the brief and in the on-demand monthly
  digest is the calendar month, as in an answer (#1579). With no pace measured, `time_to_goal`
  answers null and the chat says it cannot tell yet (`assistant.answer.time_to_goal_off`).
  `tests/test_copilot_parity_ledger.py` measures rows 1, 6 and 9–20 on the ledger of
  `tests/test_copilot_parity_a.py`, which holds a split, a subcategory, a refund, an internal
  transfer, a hidden account, a linked mortgage, a tab the reader chose and a currency without a
  rate, so every row of the issue's table has its parity test on one ledger.
- **A chart, a variation and the brief read what they need once (#1597).** The category chart's
  months are `_board_spend_by_month`: the board's Spent for every month of the range from one
  `money_agg.category_totals_in_base_by_month`, where it asked `_board_spend` once a month, and
  `category_spend_variation` reads its months the same way, so the reads no longer grow with the
  range. A range the model writes itself (`period:"custom"`) starts no earlier than the month of the
  ledger's first booking in `chart` and `category_variation` (`assistant_agent._from_the_ledger_start`);
  a model's 1970 walked some six hundred empty months. A range wholly before the first booking keeps
  only its last month. A net-worth chart keeps its own start, the first day its history knows.
  Every other series (`assistant.build_monthly_series`, a named period's too) starts at the month of
  the ledger's first booking, where each month before it was drawn as a measured 0, and a ledger
  with nothing booked draws no month (#2147,
  `tests/test_the_copilot_chart_starts_where_the_ledger_does.py`). The
  grounding brief's typical month, the forecast card's income baseline and the Safe-to-spend card's
  burn, two whole cards for one figure each, is worked out once per ledger version
  (`_typical_month`, on `questions.ledger_version`, with today, the rates and the two forecast
  income settings in the key) instead of for every message. Held by
  `tests/test_copilot_months_are_one_read.py` and `tests/test_the_brief_reads_the_cards_once.py`.
- **"How will this month end?" is the forecast card's answer (#1398).** `forecast_month` calls
  `_dashboard_helpers.build_month_forecast`, the same function behind `GET /dashboard/forecast`,
  so its projected income and expenses are the card's: income through the card's income filter
  (`FORECAST_INCOME_CATEGORY_IDS`, else the auto-detected recurring-income categories, so a refund
  or a sale is not income), observed months only, and on the month's last two days the bills and the
  pay still due (#2007). Its headline is the card's answer too: the payment-account balance at month
  end, or projected net worth when the buffer could not be computed. It used to project the month
  itself over every inflow, and could contradict the card on the same day.
- **Insights engine (proactive discovery):** `app/services/insights.py::detect_insights`
  is a deterministic engine that surfaces what the user can't eyeball — silent **price creep**
  on a recurring bill (YoY indexation: the card's `monthly_equivalent` against its
  `monthly_equivalent_year_ago`), per-category
  **spending velocity** (sustained acceleration), **new**/**dormant** recurring charges,
  **subscription creep** (aggregate; none while a new charge has no EUR price, since their total is
  then unknown, #1581), possible **double charges**, and statistically
  **large/unusual** expenses. Subscription creep and spending velocity start at the first month
  the ledger saw whole (`observed_months.first_whole_month` on the cashflow filters, #1713): a
  charge is new only when it first appears after that month, and velocity needs all six of its
  months on or after it. On a young ledger every charge read as new, and a month before the
  ledger read as 0, so a steady amount read as a rise (`test_insights_on_a_young_ledger.py`).
  **New waits a whole turn of the charge's own rhythm (#1781)**, in `_new_recurring` as in the
  creep (`_new_since`): a month, a quarter or a year after that first whole month, the step the
  detector predicts the next payment by (`recurring_expenses._next_on_the_calendar`; a weekly
  charge takes the month). `_new_recurring` had no floor at all, and one month without a
  quarterly charge is a month it was not due (`test_new_waits_a_whole_turn_of_its_rhythm.py`).
  **Exact since #1849 (ADR-0045):** each analyzer decides in the installation's base and in whole
  minor units — a group's figures and the category reading read once into the base, a transaction
  as its minor-unit twin converted once (`fx.to_base`); every floor (2, 5, 8, 12, 15, 25, 50, 60,
  120 and 150) is that many euro-sized units of the base, the same money on every base
  (`assistant.base_threshold`, #1917), every ratio (4 %, 10 %, 125 %, 60 %) a ratio of whole minor
  units, a double charge the same whole number of minor units, and the large-expense median and
  MAD exact fractions of them. The insights carry the same floats; parity in
  `backend/tests/test_insights_parity.py` and, on both demo households, every insight equal.
  Returns typed `schemas.insight_feed.Insight` (severity-ranked,
  English `detail`/`suggested_action` the copilot narrates). Deliberately DISTINCT from
  `alerts.py` (threshold notifications) — no overlap. Wired into the cloud copilot only: the
  `insights` tool answers "anything I should worry about / what stands out / what's getting
  more expensive", and `_recent_brief` injects the top 1-2 into the always-on grounding brief
  so the copilot is proactive. No HTTP route (the `GET /dashboard/insights` in
  `dashboard_trends.py` is the older natural-language `DashboardInsight` widget feed — separate).
- **Answer quality (cloud path):** the system prompt renders an **INTENT MENU** from
  `schemas.assistant.INTENT_GLOSS` (one gloss per intent, kept in lockstep with `INTENTS`
  by a test) plus a tool-selection playbook, so the model picks the right intent/tool instead
  of guessing from bare names. Period labels `today|yesterday|this_week|last_week` resolve via
  `assistant.period_for_label`, the local parser's own table (mirrored in `_PERIOD_LABELS`); `compare` accepts explicit
  ISO ranges per side (`date_from_a/_b` etc.); `transactions` scopes by date range + absolute
  amount bounds, and lists no row on an account the reader hid (#1621). The grounding **brief**
  carries month-to-date flows vs the typical-month
  baseline plus current net worth + available buffer. Conversation history sent to the provider
  is capped (`_MAX_HISTORY_MESSAGES`). On step/budget exhaustion *after* gathering data the loop
  makes one **forced-final** call (`_force_final`) rather than discarding context to the
  English-only local parser. The streamed final prose is **anchored** to the tool loop's
  computed reply (`_final_stream_system(draft=…)`) so figures can't drift on the second pass.
- **Providers:** `app/services/llm_providers.py` — three options for `ASSISTANT_PROVIDER`:
  `anthropic`/`openai` (bring-your-own key; per-provider `ASSISTANT_API_KEY_ANTHROPIC`/`_OPENAI`;
  the legacy single `ASSISTANT_API_KEY` serves only the provider in `ASSISTANT_PROVIDER`, the one it
  was saved for, and an empty provider names none — `llm_providers.provider_key`, #1960, which the
  diagnostics bundle's `assistant_key_present` asks too since #2155 (a key of spaces or another
  provider's counted there) — so loading
  models for another provider without a key of its own answers "No API key configured." and sends
  nothing) or `ollama` (ON-BOX local model, no key, just
  `ASSISTANT_OLLAMA_URL` + `ASSISTANT_MODEL` — most private; not offered on a hosted tenant, whose
  settings texts name no Ollama either, #2328). Live model discovery, 429/5xx retries,
  balanced-scan JSON extraction. A retry waits the provider's Retry-After up to 30 s, the bank
  client's bound (#1735); `inf`, `nan`, a negative number or an HTTP date takes the backoff
  instead (`tests/test_a_model_that_asks_to_wait_a_day.py`). Streaming via SSE; persistence/memory in `app/services/assistant_store.py`;
  weekly proactive digest in `app/services/copilot_digest.py`. A provider's error text reaches the
  screen (model discovery, the connection test, the copilot's answer) through
  `assistant_agent._short_error`: 160 characters at most, through the redaction filter (#2021),
  since an address on the LAN answers with whatever error page its host serves. The log gets less:
  each failed provider call (the connection test, the agent loop, its forced final, the stream,
  the question parser, the digest's prose, the Insights page's explanation and the category
  proposals) logs the error's kind and HTTP status (`llm_providers.error_kind`), never its text,
  which can echo what the request carried (#2105, #2154).
- **Prompt cache (Anthropic, #2207):** the Anthropic `chat_completion` call carries a top-level
  `cache_control` of type `ephemeral`: Anthropic's automatic cache, five minutes,
  its breakpoint following the growing conversation. One question runs up to eight steps of the
  read/act loop, each sending the same system prompt (built once per question in `_prepare`; it
  holds the date but no timestamp, counter or random id) and the turns before it, so the first step
  writes that prefix at 1.25× the input price and every later step within five minutes reads it at
  0.1×, and answers sooner. The streamed final answer (`stream_completion`) has a system prompt of
  its own (the loop's draft is in it), so it asks for no cache: over the minimum below it would
  write one, at 1.25×, that no later call reads (#2243). The operator page,
  `docs/self-hosting/copilot.md`, says so in one paragraph under Guardrails.
  The other callers of `chat_completion` (the connection test, the question parser, the digest's
  prose, the Insights page's explanation) send the field too; their prompts are a few hundred
  tokens and stay uncached. Caching changes price and speed, not what is sent: the request carries
  the same system prompt and turns as before, and the privacy gate below decides them; Anthropic
  holds the prefix for the five minutes it caches it. Each
  Anthropic call logs at INFO the tokens the cache wrote, read and left uncached, counts only
  (`llm_providers._log_cache_usage`; a field the response lacks counts as 0), pinned in
  `tests/test_the_copilot_caches_its_prompt_prefix.py`. OpenAI caches by itself and Ollama runs on
  the box: neither request changed. **The minimum length:** Anthropic caches a prefix only from a
  model's minimum: 4,096 tokens for Haiku 4.5 (the default and the `fast` tier), 1,024 for Sonnet
  4.6 and Opus 4.8 (`balanced`, `powerful`). The agent's system prompt measured about 4,500 tokens
  with 40 categories and 6 accounts (9 October 2026), so a small installation (few categories and
  accounts, no remembered facts, a quiet month) may sit under the Haiku minimum on the first steps:
  the request is then simply not cached, with no error and no cost, and the log reads 0 written,
  0 read.
- **Privacy gate:** only aggregates + category/account *names* are sent; individual transaction
  rows go to the provider **only** when `ASSISTANT_SHARE_TRANSACTIONS=true` (default **false**).
  Every turn also carries the grounding brief (`_recent_brief`, a short snapshot of the month) and
  up to 30 remembered facts of at most 500 characters each (`assistant_store.memory_block`); the
  in-app lists of what a provider receives (`assistant.whatsSentQuestion`/`whatsSentAggregates`,
  `settings.assistant.privacyNoteAsked`) name both (#1723).
  With it off no counterparty NAME leaves either (#1350): the digest names a merchant alert by
  its kind, `recurring` is sent with categories in place of names, and `breakdown` with numbered
  shops (`_without_counterparties`, `_breakdown_for_provider`). `query` follows (#1567): for an
  intent in `_COUNTERPARTY_QUERY_INTENTS` (the two merchant rankings, the biggest expense and
  income, the income sources and the four recurring answers) a row keeps its label only when it is
  a category name or the shop the question named (`query.entity`, any case), and every other row
  goes as "shop 1", "shop 2" (`_query_rows_for_provider`). The numbering is the answer's: one map
  per `_tool_loop` run (`_shop_number`), so a shop keeps its number across every `query` and
  `breakdown` call of that answer and two shops never share one. Nothing maps the number back to a
  name, so the reply says "shop 1" too. `test_egress_registries.py` keeps the three tools in a class of
  their own whose dispatch must read the setting, and splits `query` per intent: every intent
  stands in the code's set or in the test's list of intents whose rows name no counterparty.
  The history is the second door (#1567): the chat panel sends its earlier turns back, and a local
  answer among them is plain text with the shop in it. With the switch off `_prepare` sends no
  earlier assistant turn, only the reader's own questions as one turn, the earlier ones listed as
  already answered and the last as the current question, so the model does not answer them all
  again (`test_prepare_sends_no_earlier_answer_with_sharing_off`).
- **"Why?" on the Insights page (`POST /assistant/insight-why`, `app/services/insight_why.py`).**
  Answers only while a provider is enabled AND `ASSISTANT_INSIGHTS` is on (default **false**,
  DB-managed); otherwise 409. `GET /status` carries the pair as `insights_enabled`, the flag the
  page shows the button on, and the endpoint refuses on that same flag, so hiding the button is
  never the gate. The switch is **Insights with AI** in Settings → Assistant, under the
  transactions switch and drawn on the same condition (a provider chosen); it saves as
  `assistant_insights` through `PUT /system/config` with the section's one Save, and
  `useUpdateSystemConfig` also invalidates `["assistant"]`, so `/status` (and an explanation asked
  under the old sharing choice) follows a save at once. Switched on, the row says what an
  explanation is built from, and that text follows the transactions switch.
  The request is the month, the finding's number and a locale, and nothing else is
  accepted (`extra="forbid"`): the finding is recomputed with `insights_page.build_month`, and a
  month the page would clamp, or a number it does not show, is a 404. One fixed prompt, one call,
  no tools, no agent loop. Sent: the category's name and the finding's own figures (value, normal,
  difference, percentage; a streak's length, mean and starting normal; a savings share, its normal
  and the month's income and spending), each amount in the base the facts name (`currency`, the
  page's `base_currency`, #1850), and a trip as country, days and payments, never its dates.
  With `ASSISTANT_SHARE_TRANSACTIONS` on, also the month's three largest merchants in the category
  (`_merchant_ranking_in_base(cashflow=True)`) and its largest payment (`_extreme_in_base`, its own
  amount converted once into the base, `_paid_in_base`), all at one `exact_figures.conversion`, under the
  cashflow filters the finding is counted under; the shops read every account until #1578, and a
  shop's total could outrun the finding. Both read a row's own category, not a split's parts. Cached per facts and locale like the
  digest's prose, and a cloud call spends the digest's budget (`copilot_digest._check_daily_cap`);
  a spent budget or a provider without an answer is a 503. `test_egress_registries.py` lists every
  module that calls the provider and requires each one that sends ledger data to read the sharing
  setting; `tests/test_insight_why.py` holds the gate, the recompute and both sides of the switch.
- **Conventions/pitfalls:** money aggregations FX-convert (sum per currency → `fx.to_eur`,
  never raw-add); a category, account or merchant name the reader or the model typed is found
  through `assistant._name_is` and `_name_contains`, which fold both sides alike (`unicode_lower`
  in SQL, `sql_functions.unicode_fold` on the typed name, #2173; 'ölwechsel' finds 'Ölwechsel', #2108) and escape `%`/`_` via `assistant._ilike_term`. Lexicon
  collision-safety (`_phrase_hit`): a trigger needs ≥2 long (≥4-char) tokens or one rare token —
  single common tokens cause regressions. Token-poor intents (e.g. `explain_period`) use a
  precise regex instead of the lexicon. A rolling window the reader numbers ("last N days, weeks
  or months", any count up to 9,999, or one to twelve in English or Dutch words) is read before the named
  periods, whose phrases match on their longer words only: "last 2 months" read as "last 3
  months" (#2108), "last two months" and Dutch "de afgelopen 2 maanden" too (#2147), and "de
  afgelopen twee maanden" until #2168. For months in the locale `resolve_period` is given, the
  lexicon's own "last 3 months" phrase is read with any number in place of its 3. The local parser
  passes the reader's locale for the period and matches its intents in English only, so a Dutch
  question is answered through the shop or category it names (#2168,
  `tests/test_the_copilot_reads_the_period_in_the_readers_language.py`); it passed English for
  both, and "de afgelopen 2 maanden" was this month. Three months keeps the named label `last_3_months`.
- **An unconvertible recurring bill is withheld, not a crash (#1349).** The digest counts it and
  sets `upcoming_bills_total` to None (its sentence then names the count and says there is no
  total); the safe-to-spend answer carries NaN, withheld where every intent's figure is. The
  digest's `upcoming_bills_count` counts a bill once by its key, as the bills answer does, however
  often it falls due in the two weeks: a weekly cleaner was two bills (#2147,
  `tests/test_the_digest_counts_a_weekly_bill_once.py`); its total holds every payment.
- **An unmeasured net is said, not printed (#1581).** With the period's totals withheld, the
  headline, which is also the push title, reads "Your week: net not measured" (or the month's
  label), where `abs(nan)` printed "Your week: net −€nan". It follows the facts, as the body does.
- **The monthly report is the month that ended (#1627).** The scheduler sends it on the 1st at
  08:30 (`_scheduled_monthly_report` in `main.py`), and `dispatch_digest` builds a dispatched month
  with `closed=True`: the calendar month before today against the one before it, with the salary
  cycle on too (the owner's decision of 4 October 2026, #1979): the period the copilot's "last
  month" names (`period_for_label`, #1579). It took the last closed salary period until then. The
  headline reads "Last month". It read this month so far
  before, which on the 1st was one morning set against the whole month before, and it sent nothing
  while that morning held no booking. The on-demand digest keeps this month so far and the weekly
  digest is unchanged. `tests/test_the_monthly_report_is_the_month_that_ended.py` holds the three
  cases.
- **A window the ledger does not reach is compared with nothing (#1983).** The digest's previous
  window, a week, a month or a salary period, counts only when the first booking under its cashflow
  filter is on or before that window's first day, the KPI band's rule of #1538. Otherwise its total
  is null and the percentage and the movers are left out: a ledger begun on 23 September sent
  October against eight days of September. `tests/test_copilot_digest.py`.
- **No channel, no prose (#2070).** `dispatch_digest` reads the active channels' triggers first and
  returns 0 when none lists the one it dispatches (`copilot_digest` weekly, `monthly_report` on the
  1st), before `build_digest` runs, so no figure reaches a provider for a digest nobody receives;
  a trigger the channels do not know is refused with their own error. A new channel's form starts
  without `copilot_digest`. `tests/test_the_digest_waits_for_a_channel.py`.
- **Eval gate:** `tests/test_assistant_eval.py` over `tests/fixtures/assistant_eval.json` (374
  cases, 100%, prints accuracy). **Green by construction** — only add a fixture the live parser
  already resolves correctly; never edit the test to pass. Run it after any parser/intent change.
- **Guardrails (config):** `ASSISTANT_RATE_LIMIT_PER_MINUTE` (per network: an IPv4 address or an IPv6 /48; /ask+/chat+/chat/stream),
  `ASSISTANT_DAILY_CALL_CAP` (cloud calls/day, enforced only when a provider is set),
  `ASSISTANT_DIGEST_DAILY_CALL_CAP` (the digest's own cloud-call budget, which the Insights "Why?"
  spends too — deliberately NOT
  charged to the interactive cap, since the digest is passive and would otherwise let polling
  exhaust it; on exhaustion the digest degrades to its deterministic summary),
  `ASSISTANT_AGENT_BUDGET_SECONDS` (agent-loop wall-clock). In-memory; reset between tests in
  `conftest._reset_database`.
- **The one other place ledger text reaches a model: category proposals (#1310).** Not the
  copilot, but its Anthropic key: `app/services/model_proposals.py` sends, per counterparty and
  once, its name and one description line (payment metadata stripped by `strip_payment_metadata`;
  every IBAN, masked card number with the digits it still shows, date, time, amount written with a
  currency (any currency since #1849: a currency sign, a word a bank writes for one such as kr or
  zł, or an ISO 4217 code in capitals, "Starbucks ¥1200", "Uber 4500 KRW"), cents, a thousands dot
  or `,-`, or thousands grouped by a space or an apostrophe ("1 234 567,89 PLN", "CHF 1'234.50",
  "1 200 kr", whole, where only the last group went before #2144; a spaced number beside another
  digit run, such as a phone number, is left whole to the five-digit rule), and run of five or more digits the bank wrote into the
  text itself taken out by `_scrub`, also written tight — "EUR12.50", "12.50EUR", "05mei2026",
  "13h45" (#1723); in the counterparty's name a bare whole number of up to four digits stays,
  because nothing tells it from a store number, and the description line keeps no number, only
  digits with a letter directly behind them ("2e"); a person's name replaced by a salted code by
  `app/services/pseudonymise.py`, decided per name, so a trade word elsewhere in the line no longer
  keeps a name readable and only a legal form directly behind it does — #1468; the mirror form, a
  surname before its initials as the whole field, also with a comma, a tussenvoegsel in front or
  behind and a last initial without a dot — #1723; anywhere in the line when the tussenvoegsel
  stands between surname and initials, "Berg van den J etentje", and when that tussenvoegsel could
  be "from" ("Huur van J. Jansen") and a surname follows the initials, each reading gets a code:
  the name after it the one it has on every other line, the word in front the reversed name's,
  which the tester export does not take for a surname; a name in any alphabet's letters,
  "Ö. Yılmaz" — #1987; read in its composed Unicode form (NFC), so a name written decomposed, a
  "u" and a combining diaeresis, gets the code of "ü" — #2105) with the category tree and the owner's twenty
  rules, in requests of at most 100, from a nightly job — only while `CATEGORY_PROPOSALS_ENABLED`
  is on (default **false**) and `model_proposals.proposals_key` finds a key:
  `ASSISTANT_API_KEY_ANTHROPIC`, or the legacy single `ASSISTANT_API_KEY` only while
  `ASSISTANT_PROVIDER` is `anthropic`. The legacy key holds whichever provider the copilot was set
  up with and this job only ever calls api.anthropic.com; it is the copilot's own rule for Anthropic
  (`llm_providers.provider_key`, one rule since #1960), and the preview, the run button and the external services
  catalogue all ask `proposals_key`, and so does Settings' *key saved* flag for Anthropic; the
  OpenAI flag counts the legacy key only while `ASSISTANT_PROVIDER` is `openai` (#1539) and asks
  `provider_key` itself, so a key of spaces shows as no key, as the copilot reads it (#2114). Never an amount, an account number, a date or a balance. A
  name is recognised by its shape (initials and a surname), so a bare first name leaves as
  written — the limit `pseudonymise.py` states. Answers are matched back to the ids that were
  sent and kept in `model_proposals.json` beside the database; they are proposals on the question
  screen and a veto on the engine's own automatic filing, never a filing of their own. A hard
  category delete takes its id out of them (`model_answers.forget_category`, #1587): an answer that
  named it gets the shape a run gives an id the category tree does not have (no category, `doubt`),
  so it vetoes nothing and the counterparty is not asked again. The
  Filing settings page shows the exact lines before the switch is turned on, and the external
  services catalogue lists the row (`anthropic_proposals`). Those lines (`pending_groups`) are
  worked out once per ledger version, with the stored answers and the salt in the key (#1597): the
  row reads the preview every five seconds for three minutes while a retry runs, and each read
  scrubbed every row of the ledger (`tests/test_the_proposals_preview_is_worked_out_once.py`).
  A run that fails keeps a reason code
  beside the answers (`key_refused`, `unreachable`, `credit_exhausted` only when Anthropic's own
  answer says the credit balance is too low, and `no_answer`, which a reply with no proposal in it
  is too: a refusal, a reply cut off at its length, only ids that were never sent) and never the
  error's text; the log gets its kind and status alone (`llm_providers.error_kind`, #2154: the
  text went there through `redact_sensitive_text` from 24 September 2026, and a refusal can echo
  a shop's name the filter does not know); the reason stands until a proposal succeeds. While it stands, the switch stays on and one line
  under it says it does not work and why, the provider by name (her answer of 25 September 2026),
  with a retry that reads *Working…* while the run is read again (#1383), and the catalogue row
  reads `failing` ("Not working") instead of
  `in_use` — one truth (the owner, 24 September 2026). A `model_proposals.json` that is there and
  cannot be read (not JSON, or without its answers) is a reason of its own, `unreadable` (#1581):
  none of its answers is used, so nothing is vetoed, and the line and the catalogue row say so as
  for a failed run; a retry asks about every counterparty again and writes the file anew. One run
  at a time: `run_if_enabled` holds a process lock, so a retry during the nightly job starts
  nothing.
