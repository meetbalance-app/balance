"""Every test of a module mutmut mutates is in its selection, or says why it is not (#1369).

The mutation run executes only the files listed in `backend/pyproject.toml`
`[tool.mutmut] pytest_add_cli_args_test_selection`. A test that is not on that list kills nothing.
The lines it pins report "survived" or "no tests", or are killed by accident by a test that was
never about them. The list was kept by memory, and memory lost it twice. The second time six
matcher tests were missing after ~150 new lines in `match_internal_transfers`. Within a day of adding those six, two more matcher tests had landed
without being added: one currency per pair, and hiding a row reverses the matcher's move.

So the list is checked: every `test_*.py` under `tests/` that imports a module the run mutates
(`[tool.mutmut] only_mutate`: `fx`, `money_agg`, `transfer_matcher`, since #1789 `forecast`, and
since #1846 the money core `core/money`)
is in the selection or in `NOT_SELECTED` below, with a reason a reviewer can argue with.
"""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

import pytest
from hypothesis import Phase, settings

# Static reading of scripts and the tree, no line of `app` runs in a test body: under coverage the
# tracer only slowed it (4 to 5 times its time without; #2259). pytest-cov's marker pauses it there.
pytestmark = pytest.mark.no_cover

BACKEND = Path(__file__).resolve().parents[1]

_READS_RATES = (
    "uses fx (the rate table, or one of its helpers) to build or judge another module's figure; "
    "fx's own rules are pinned by test_fx.py, test_stale_fx_rate.py, test_perf_be_fx.py, "
    "test_autodetect.py, test_fx_refresh_rates_conditions.py and test_fx_easter_sunday.py, "
    "which are selected"
)
_HEALTH_INPUTS = (
    "builds the financial-health score's money inputs as `Money` (#1849) only to hand them over as "
    "the endpoint does; its subject is the score's bands and refusals, and the money core's rules "
    "are pinned by test_money_core.py, which is selected"
)
_PLANNED_CHARGES = (
    "builds the planned charges as `Money` (#1849) only to hand them to budget_planned or the pace "
    "alert as the board does; its subject is that module, and the money core's rules are pinned by "
    "test_money_core.py, which is selected"
)
_INSIGHTS = (
    "builds amounts as `Money` (#1849) only to hand them to the Insights page's rules, its month or "
    "its years table as the page does, or reads fx's float rates to hold them to the float page; "
    "its subject is insights, insights_page or insights_years, which the run does not mutate, and "
    "the money core's rules are pinned by test_money_core.py, which is selected"
)
_PRICES = (
    "builds `Money` (#1849) only to hand it to price_index.in_prices_of and state what an amount in "
    "another year's prices must be; its subject is price_index, which the run does not mutate, and "
    "the money core's rules are pinned by test_money_core.py, which is selected"
)
_COPILOT_FIGURES = (
    "builds amounts as `Money` (#1849) only to hand them to the copilot or to read its answers back "
    "in minor units; its subject is assistant.py and copilot_digest.py, which the run does not "
    "mutate, and the money core's rules are pinned by test_money_core.py, which is selected"
)
_ALERT_DECISIONS = (
    "builds amounts as `Money` (#1849) only to hand them to the alerts' decisions as the loader "
    "does; its subject is alerts.py, which the run does not mutate, and the money core's rules are "
    "pinned by test_money_core.py, which is selected"
)
_ENVELOPE_FIGURES = (
    "builds `Money` (#1849, #1850) only to hand budget_envelopes its exact figures and to state "
    "what they must equal; its subject is that module, which the monthly envelopes run mutates with "
    "every test that imports it, and the money core's rules are pinned by test_money_core.py, which "
    "is selected"
)
_REPORT_CELLS = (
    "builds `Money` and `Unrounded` (#1849) only to hand them to report_planner's cells, totals and "
    "statements; its subject is report_planner, which the run does not mutate, and the money core's "
    "rules are pinned by test_money_core.py, which is selected"
)
_WALKED_DAYS = (
    "reads a figure's minor units or builds `Money` (#1849) only to state what a walked day or a "
    "trend month must equal; its subject is net_worth_history or the trend endpoints, which the run "
    "does not mutate, and fx's rules are pinned by test_fx.py, which is selected"
)
NOT_SELECTED: dict[str, str] = {
    "tests/test_budget_money_as_of_values_every_part.py": (
        "builds `Money` from the money core only to state the figures `budget_money_as_of` must give "
        "(#3036); its subject is `budget_rollover`, which the weekly run on net_worth_history and "
        "budget_rollover selects it for, and `Money` itself is pinned by test_money_core.py, which is selected"
    ),
    "tests/test_compare_with_stored_reports_every_field.py": (
        "builds `Money` from the money core only to state the divergences `compare_with_stored` must "
        "report (#3036); its subject is `budget_rollover`, which the weekly run on net_worth_history and "
        "budget_rollover selects it for, and `Money` itself is pinned by test_money_core.py, which is selected"
    ),
    "tests/test_bills_called_one_follow_ups.py": (
        "builds `Money` from the money core only to give a stand-in bill its price (#3060); its subject "
        "is the recurring detector, its cards' count and its alerts, which the run does not mutate, and "
        "`Money` itself is pinned by test_money_core.py, which is selected"
    ),
    "tests/test_large_unusual_reads_the_same_middle.py": (
        "calls `fx.to_base` and the money core's `from_minor` only to state what the unusual-expense "
        "insight's row reader must give (#2696); its subject is `services/insights`, which the run "
        "does not mutate, and `to_base` itself is pinned by test_fx_quotes_and_to_base.py, which is selected"
    ),
    "tests/test_import_readers_hand_exact_amounts.py": (
        "calls the money core's `to_float_for_unconverted` only to state the float an import "
        "reader's exact amount is stored as (#1852); its subject is the import readers, which the run "
        "does not mutate, and the conversion itself is pinned by test_money_core.py, which is selected"
    ),
    "tests/test_readers_read_amounts_exactly.py": (
        "calls the money core's `to_float_for_unconverted` only to state the float an import "
        "reader's exact amount is stored as (#1852); its subject is the import readers, which the run "
        "does not mutate, and the conversion itself is pinned by test_money_core.py, which is selected"
    ),
    "tests/test_six_statement_shapes_are_read_right.py": (
        "calls the money core's `to_float_for_unconverted` only to state the float an import "
        "reader's exact amount is stored as (#1852); its subject is the import readers, which the run "
        "does not mutate, and the conversion itself is pinned by test_money_core.py, which is selected"
    ),
    "tests/test_exact_figures_helpers.py": (
        "the shared helpers of the exact-money slices (#1849): it reads fx's quotes and converts "
        "with `fx.to_base` only as the reference `exact_figures.conversion` is held to; its subject "
        "is exact_figures, which the run does not mutate, and fx's own rules are pinned by "
        "test_fx.py and test_fx_quotes_and_to_base.py, which are selected"
    ),
    "tests/test_a_legacy_pot_move_is_given_back_as_it_was_made.py": (
        "drives the take-back of a move made before the kept-move column through the four paths "
        "that take a row away (#1849); the step itself, `transfer_matcher.moved_by` at a typed "
        "rate, is pinned by test_a_pot_gets_back_what_it_was_moved.py, which is selected"
    ),
    "tests/test_amount_number_and_twins.py": (
        "builds `Money` and reads `decimal_from_json` (#1850) only to state what the schemas' "
        "AmountNumber and MoneyTwins hold; its subject is schemas/money.py, which the run does not "
        "mutate, and the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_budgets_board_exact.py": (
        "builds `Money` (#1849) only to state what the budgets board's total lines must equal; its "
        "subject is the budgets endpoint and `exact_figures`, which the run does not mutate, and the "
        "money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_money_number_on_assets_and_board.py": (
        "builds `Money` (#1850) only to hand it to the assets summary's and the board's schemas and "
        "to state the totals they send; its subject is those endpoints and `MoneyNumber`, and the "
        "money core's rules and its two wire forms are pinned by test_money_core.py and "
        "test_money_serializers.py, which are selected"
    ),
    "tests/test_schema_examples_validate.py": (
        "reads an example's number into the `Money` a `MoneyNumber` field holds (#1850), so the "
        "example validates as the answer it stands for; its subject is the schemas' examples, and "
        "the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_dashboard_endpoints_exact.py": (
        "reads money_agg's float boundary and fx's rates as the reference the dashboard endpoints "
        "are held to (#1849); its subject is those endpoints, and money_agg's and fx's own rules "
        "are pinned by test_money_agg.py and test_fx.py, which are selected"
    ),
    "tests/test_a_counted_balance_reaches_the_budget.py": _READS_RATES,
    "tests/test_a_transfer_into_a_pot_is_rolled_back_on_both_sides.py": (
        "runs the matcher once so the pot move a past month's Ready to assign rolls back is the "
        "pass's own (#1573); its subject is budget_rollover, and the pass's move of a pot is pinned "
        "by test_pot_lists_what_moved_it.py and test_balance_as_of_anchor.py, which are selected"
    ),
    "tests/test_base_currency_per_installation.py": (
        "reads the base the way a money path does (`fx.get_base_currency`) to judge the region "
        "endpoint and `services/base_currency.py` (#1851), which the run does not mutate; fx's own "
        "rules are pinned by the fx tests, which are selected"
    ),
    "tests/test_one_tab_rule_for_every_reader.py": (
        "builds a recurring group's exact figures (#1849) only to hand a stub group to the copilot "
        "and the tab rule; its subject is recurring_tabs and the copilot, which the run does not "
        "mutate, and the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_simplefin_link_manual_account.py": (
        "the link of a hand-imported account to its SimpleFIN account (#1838, #2001): it runs the "
        "matcher once so a statement row carries the pass's mark before the link hides a copy "
        "behind it; its subject is simplefin_sync's link, which the run does not mutate, and the "
        "matcher's own rules are pinned by the transfer_matcher tests, which are selected"
    ),
    "tests/test_a_card_repayment_without_the_words_is_asked.py": (
        "the card-repayment question of #1843 end to end (a SimpleFIN sync, the question screen, one "
        "click that links): it runs the matcher once to see a pair it does not link; the matcher's "
        "own rules are pinned by the transfer_matcher tests, which are selected"
    ),
    "tests/test_shipped_rules.py": (
        "the shipped rules through a reset and the first start after #1889, on an Alembic-built "
        "database: it runs the matcher once inside the old reset it imitates, and seconds per case; "
        "its subject is shipped_rules and the reset, which the run does not mutate"
    ),
    "tests/test_a_transfer_between_two_own_accounts_without_the_words_is_asked.py": (
        "the question the questions screen asks for a pair between two own accounts (#1873): it runs "
        "the matcher once to see a pair it does not link; its subject is the questions service, "
        "which the run does not mutate, and the matcher's own rules are pinned by its selected tests"
    ),
    "tests/test_currency_entry.py": (
        "the write routes that refuse an unknown currency code (#1886), through the API: it reaches "
        "`money.currency_code` only behind a request; the code list and the check are pinned by "
        "test_money_core.py, which is selected and kills every mutant of them"
    ),
    "tests/test_money_parity.py": (
        "the parity instrument's own test (#1849): it seeds whole demo households and compares "
        "dumps, which is minutes per mutant, and it asserts no money rule of its own; the money "
        "core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_an_automatic_step_keeps_the_readers_filing.py": (
        "runs the matcher once to show that a row the reader refused stays unpaired (#1742); its "
        "subject is the reader's filing across automatic steps, not the matcher's rules"
    ),
    "tests/test_same_booking.py": (
        "runs the matcher after a sync to show that the reader's work on a hidden row reaches the "
        "row that stays (#1980); its subject is same_booking, which the run does not mutate, and "
        "the move it hands over, `transfer_matcher.hand_over_move`, is pinned by "
        "test_one_payment_moves_a_pot_once.py, which is selected"
    ),
    "tests/test_a_partner_marked_by_hand_keeps_its_mark.py": (
        "runs the matcher to pair a row the reader marked by hand, as a sync does (#1982); its "
        "subject is what freeing the other leg leaves on that row, not the matcher's rules"
    ),
    "tests/test_a_hidden_account_counts_in_no_total.py": _READS_RATES,
    "tests/test_planned_charges_fold_the_branch.py": _READS_RATES,
    "tests/test_account_balances_parity.py": _READS_RATES,
    "tests/test_buffer_parity.py": _READS_RATES,
    "tests/test_budget_envelopes_parity.py": (
        "builds Money with the money core and seeds rates to hold budget_envelopes' exact spend, "
        "its one rule for a stored figure and the close's identities to the float arithmetic "
        "(#1849); its subject is that module, which the monthly envelopes run mutates with every "
        "test that imports it, and the core's rules are pinned by test_money_core.py, which is "
        "selected"
    ),
    "tests/test_budget_rollover_parity.py": (
        "builds Money with the money core and seeds rates to hold budget_rollover's exact walk "
        "and the pool's tracking sum in the base, read at the conversion the database holds "
        "(#1849); its subject is that "
        "module, and the core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_a_balance_that_never_closes.py": (
        "imports fx only to drop the rates its session already read (`fx._RATE_ROWS_KEY`) before "
        "each of two walks whose queries it counts, as a new transaction would (#2696); its subject "
        "is budget_rollover's derived series, which the rollover's run mutates with every test that "
        "imports it, and the one read of the rates per transaction is pinned by "
        "test_the_first_load_reads_less.py, which is selected"
    ),
    "tests/test_card_balance_sign.py": _READS_RATES,
    "tests/test_card_balance_parity.py": (
        "builds amounts with the money core only to hold card_balance's exact verdicts to its float "
        "ones (#1849); it converts nothing, and the core's rules are pinned by test_money_core.py, "
        "which is selected"
    ),
    "tests/test_card_balances_due_are_set_aside_once.py": (
        "runs the matcher to pair a card's payment the way a sync does (#1824); its subject is safe "
        "to spend's card step, and the settlement pairing (#1553) is pinned by "
        "test_transfer_matcher_card_settlement.py, which is selected"
    ),
    "tests/test_cashflow_parity.py": _READS_RATES,
    "tests/test_demo_mode.py": (
        "runs the matcher once over the demo's seeded ledger to check the seed links what the matcher "
        "would (#1535); its subject is the demo data, and the matcher's rules are pinned by the "
        "test_transfer_matcher_*.py files, which are selected"
    ),
    "tests/test_fix_external_iban_transfers.py": (
        "runs the matcher once after the repair to show that a row whose mark came off stays "
        "spending (#1654); its subject is the repair script, and the rule it relies on (#1625) is "
        "pinned by test_transfer_matcher_external_iban_beats_name.py, which is selected"
    ),
    "tests/test_manual_transaction_currency.py": _READS_RATES,
    "tests/test_money_minor_triggers.py": (
        "runs the whole migration chain in a child process to reach #1847's triggers, and the "
        "mutation run's sandbox (a copy of app/ and tests/) holds no migrations; the quote a refresh "
        "writes (#1848) is pinned without them by test_fx_quotes_and_to_base.py, which is selected"
    ),
    "tests/test_writers_write_their_twins.py": (
        "reads the money core's exponent table only to scale its expected twins (#1852); its "
        "subject is models/money_minor_writer.py and the sync's and erase's own twin writes, which "
        "the run does not mutate, and its erase test builds from the migrations, which the mutation "
        "run's sandbox does not hold; the exponents are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_writer_twin_equals_trigger_twin.py": (
        "runs the pot move and the sync's rescue twice, once on the writer and once on the triggers, "
        "to hold the two twins equal (#1852); its subject is that parity, not the move's arithmetic, "
        "which test_core_writers_write_their_twins.py pins and is selected"
    ),
    "tests/test_the_journal_carries_no_amount_or_wallet_address.py": (
        "stubs money_agg's sums and runs the matcher once only to catch the log lines they write "
        "(#1722); its subject is the journal, not their figures"
    ),
    "tests/test_net_worth_at_its_days_rate.py": _READS_RATES,
    "tests/test_net_worth_history_an_infinite_rate_is_withheld.py": _READS_RATES,
    "tests/test_net_worth_history_parity.py": _READS_RATES,
    "tests/test_net_worth_parity.py": _READS_RATES,
    "tests/test_recurring_expenses_parity.py": _READS_RATES,
    "tests/test_recurring_income_parity.py": _READS_RATES,
    "tests/test_ready_to_assign.py": _READS_RATES,
    "tests/test_reconciliation_parity.py": _READS_RATES,
    "tests/test_safe_to_spend_parity.py": (
        "builds Money with the money core to hold safe_to_spend's exact chain to its float "
        "arithmetic (#1849); its subject is that module, and the core's rules (divide, the one "
        "rounding) are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_stated_order.py": (
        "imports money_agg only to replace category_totals_in_base and "
        "category_totals_in_base_by_month with stubs, and the money core only to build what they "
        "hand in; its subject is the order a tie prints in, and it runs none of money_agg"
    ),
    "tests/test_the_american_demo_household.py": (
        "seeds the American demo household (#1822) and reads its screens to show each story is "
        "there; its subject is the seed, and the arithmetic of the modules it reaches is pinned by "
        "their own selected tests"
    ),
    "tests/test_the_dutch_demo_rates_and_memories.py": _READS_RATES,
    "tests/test_a_goal_without_a_target_date_is_not_on_track.py": _HEALTH_INPUTS,
    "tests/test_financial_health_early_days.py": _HEALTH_INPUTS,
    "tests/test_financial_health_parity.py": _HEALTH_INPUTS,
    "tests/test_financial_health_trace.py": _HEALTH_INPUTS,
    "tests/test_financial_health_withheld.py": _HEALTH_INPUTS,
    "tests/test_fx_read_path_refusals.py": _HEALTH_INPUTS,
    "tests/test_the_whole_month_rule_is_read_in_one_place.py": _HEALTH_INPUTS,
    "tests/test_investments_total_trace.py": (
        "builds `Money` and converts it with `fx.to_base` (#1852) only to state the figure the "
        "investments-total trace must carry; its subject is investments_trace, which the run does "
        "not mutate, and the money core's and fx's rules are pinned by test_money_core.py and "
        "test_fx.py, which are selected"
    ),
    "tests/test_budget_planned_parity.py": _PLANNED_CHARGES,
    "tests/test_recurring_groups_keep_only_their_figures.py": (
        "builds Money with the money core only to state what a recurring group's figures, its bill's "
        "price and its payments must be in the base (#1849); its subject is recurring_expenses, "
        "which the run does not mutate, and the core's rules are pinned by test_money_core.py, "
        "which is selected"
    ),
    "tests/test_the_rollover_walks_in_the_base.py": (
        "builds Money with the money core only to state what the running balance, the boards and "
        "the pool must be in the base, held to the float code's figures (#1849); its subject is "
        "budget_rollover, which the run does not mutate, and the core's rules are pinned by "
        "test_money_core.py, which is selected"
    ),
    "tests/test_alerts.py": _ALERT_DECISIONS,
    "tests/test_alert_digests_print_no_codes.py": (
        "reads a goal alert's pace and the pace it needs as `Money` (#2122) only to state the "
        "sentence the daily digests print; its subject is email_alerts, which the run does not "
        "mutate, and the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_every_digest_gives_an_alert_s_figures.py": (
        "builds a budget overrun's and a low balance's figures as `Money` (#2156) only to state the "
        "detail every daily digest prints; its subject is push_notifications, notification_channels "
        "and email_alerts, which the run does not mutate, and the money core's rules are pinned by "
        "test_money_core.py, which is selected"
    ),
    "tests/test_pace_and_anomaly_alerts_give_their_figures.py": (
        "builds a budget pace's and a subscription anomaly's figures as `Money` (#2174) only to state "
        "the detail every daily digest prints; its subject is push_notifications, which the run does "
        "not mutate, and the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_alerts_carry_money_in_the_base.py": _ALERT_DECISIONS,
    "tests/test_transfer_leg_loose_alert.py": _ALERT_DECISIONS,
    "tests/test_questions_carry_money.py": (
        "builds `Money` (#1850) only to state what the questions' totals and bands must equal; its "
        "subject is questions.py, which the run does not mutate, and the money core's rules are "
        "pinned by test_money_core.py, which is selected"
    ),
    "tests/test_the_phone_gets_what_its_switches_say.py": (
        "builds `Money` (#1850) only to feed main.py's daily jobs the alert their detector returns; "
        "its subject is main.py's jobs, which the run does not mutate, and the money core's rules "
        "are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_budget_and_bill_notices_say_what_fires.py": (
        "builds `Money` (#2026) only to feed main.py's daily budget job the spend its loader "
        "returns; its subject is whether the notification grid's copy says what those jobs send, "
        "which the run does not mutate, and the money core's rules are pinned by "
        "test_money_core.py, which is selected"
    ),
    "tests/test_a_bill_counts_until_it_books.py": _COPILOT_FIGURES,
    "tests/test_fixed_costs_set_aside_what_is_due.py": (
        "builds `Money` (#2006) only to state what Safe to spend, the forecast, an envelope and the "
        "copilot set aside for the recurring bills; its subject is which bills are due on which "
        "days (recurring_expenses), which the run does not mutate; the forecast's arithmetic on "
        "those totals is pinned by test_forecast.py and test_forecast_conditions.py, and the money "
        "core's rules by test_money_core.py, which are selected"
    ),
    "tests/test_recurring_never_lowers_what_is_set_aside.py": (
        "builds `Money` (#2656) only to state the amount an upcoming-bill alert carries; its subject "
        "is how a payee's days read as bills (recurring_expenses), which the run does not mutate, "
        "and the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_recurring_bills_by_rank_in_the_month.py": (
        "reads `to_minor` (#2664) only to state what a reading of a payee's bills sets aside; its "
        "subject is how one counterparty's debits read as bills (recurring_expenses), which the run "
        "does not mutate, and the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_a_loan_is_not_budget_money.py": _COPILOT_FIGURES,
    "tests/test_account_kind_broker.py": _COPILOT_FIGURES,
    "tests/test_assistant_balance_by_name_counts_like_the_totals.py": _COPILOT_FIGURES,
    "tests/test_card_is_a_liability.py": _COPILOT_FIGURES,
    "tests/test_copilot_months_are_one_read.py": _COPILOT_FIGURES,
    "tests/test_copilot_parity_a.py": _COPILOT_FIGURES,
    "tests/test_copilot_parity_b.py": _COPILOT_FIGURES,
    "tests/test_copilot_parity_ledger.py": _COPILOT_FIGURES,
    "tests/test_copilot_reads_safe_to_spend_from_the_card.py": _COPILOT_FIGURES,
    "tests/test_query_tool_names_with_sharing_off.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_answers_in_money.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_answers_the_month_asked.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_answers_what_the_board_draws.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_finds_a_name_with_a_non_ascii_capital.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_reads_the_board.py": _COPILOT_FIGURES,
    "tests/test_the_biggest_change_needs_a_month_the_ledger_reached.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_finds_no_balance_for_an_account_it_does_not_know.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_chart_starts_where_the_ledger_does.py": _COPILOT_FIGURES,
    "tests/test_the_copilot_names_a_subscription_as_the_card_does.py": _COPILOT_FIGURES,
    "tests/test_excluded_per_split_part_readers.py": (
        "builds `Money` (#1849) only to state what the copilot's split-aware ranking must equal; its "
        "subject is the readers that count a split per part (the board, the dashboard, the copilot), "
        "which this run does not mutate, and the money core's rules are pinned by "
        "test_money_core.py, which is selected"
    ),
    "tests/test_a_rounding_step_is_only_rounding.py": _ENVELOPE_FIGURES,
    "tests/test_a_young_ledger_averages_what_it_saw.py": _ENVELOPE_FIGURES,
    "tests/test_audit13_time_yearly_target_due_month.py": _ENVELOPE_FIGURES,
    "tests/test_budget_available_trace.py": _ENVELOPE_FIGURES,
    "tests/test_budget_envelopes_conditions.py": _ENVELOPE_FIGURES,
    "tests/test_budget_envelopes_exact_read.py": _ENVELOPE_FIGURES,
    "tests/test_audit_finance_d_refill_red.py": _ENVELOPE_FIGURES,
    "tests/test_close_flow_trace.py": _ENVELOPE_FIGURES,
    "tests/test_filling_the_month_finishes_it.py": _ENVELOPE_FIGURES,
    "tests/test_the_envelope_rules_the_hang_left_unchecked.py": _ENVELOPE_FIGURES,
    "tests/test_report_builder_exact.py": _REPORT_CELLS,
    "tests/test_report_metric_totals.py": _REPORT_CELLS,
    "tests/test_report_planner_absent_figures.py": _REPORT_CELLS,
    "tests/test_report_planner_parity.py": _REPORT_CELLS,
    "tests/test_report_says_what_it_did_not_measure.py": _REPORT_CELLS,
    "tests/test_report_statements_exact.py": _REPORT_CELLS,
    "tests/test_rpt6_statement_as_of.py": _REPORT_CELLS,
    "tests/test_report_totals_unrounded.py": _REPORT_CELLS,
    "tests/test_net_worth_history.py": _WALKED_DAYS,
    "tests/test_a_pot_walks_back_the_move_it_kept.py": _WALKED_DAYS,
    "tests/test_a_hand_link_gives_the_pot_back.py": (
        "runs the transfer matcher's one-sided pass only to set up a pot it moved, and its subject "
        "is the link route in endpoints/transactions.py, which the run does not mutate (#2273); the "
        "reversal the route calls is pinned by test_lowering_the_flag_gives_the_pot_back.py, which "
        "is selected"
    ),
    "tests/test_net_worth_history_walks_the_twins.py": _WALKED_DAYS,
    "tests/test_net_worth_is_folded_one_way.py": (
        "builds `Money` (#1999) only to state what a past day, the balance statement and a signed "
        "spread must equal; its subject is net_worth_history, report_planner and exact_figures, "
        "which the run does not mutate, and the money core's rules are pinned by "
        "test_money_core.py, which is selected"
    ),
    "tests/test_dashboard_trends_in_the_base.py": _WALKED_DAYS,
    "tests/test_insights_category_level.py": _INSIGHTS,
    "tests/test_insights_earlier_years.py": _INSIGHTS,
    "tests/test_insights_page_parity.py": _INSIGHTS,
    "tests/test_insights_parity.py": _INSIGHTS,
    "tests/test_insights_years.py": _INSIGHTS,
    "tests/test_insights_years_parity.py": _INSIGHTS,
    "tests/test_insights_answer_in_money.py": _INSIGHTS,
    "tests/test_price_index.py": _PRICES,
    "tests/test_price_index_per_country.py": _PRICES,
    "tests/test_inflation_correction_is_cumulative.py": _PRICES,
    "tests/test_unknown_stays_unknown.py": _INSIGHTS,
    "tests/test_report_metric_unsummed_exact.py": (
        "builds `Money` and `Unrounded` (#1849) only to hand them to report_planner's cells and "
        "count the rows its total refused; its subject is report_planner, which the run does not "
        "mutate, and the money core's rules are pinned by test_money_core.py, which is selected"
    ),
    "tests/test_what_is_still_coming_this_month.py": _PLANNED_CHARGES,
    "tests/test_alerts_compare_measured_euros.py": _PLANNED_CHARGES,
    "tests/test_an_unpriced_bill_is_said_or_refused.py": _PLANNED_CHARGES,
    "tests/test_alerts_parity.py": _ALERT_DECISIONS,
    "tests/test_budget_spend_cashflow_filters.py": _ALERT_DECISIONS,
    "tests/test_perf_be_alerts.py": _ALERT_DECISIONS,
    "tests/test_assistant.py": _COPILOT_FIGURES,
    "tests/test_assistant_parity.py": _COPILOT_FIGURES,
    "tests/test_the_currency_edges_hold.py": (
        "stands in for fx's ECB fetch (`fx.refresh_rates`) to say what a rate refresh does to the "
        "recurring bills (#1999); its subject is recurring_expenses, base_currency and the accounts "
        "endpoints, which the run does not mutate, and fx's own rules are pinned by test_fx.py, "
        "which is selected"
    ),
    "tests/test_a_wallet_is_valued_in_the_base.py": (
        "stands in for fx's ECB fetch (`fx.refresh_rates`) to say what a wallet sync does without the "
        "base's quote; its subject is crypto_service and fx_health, which the run does not mutate, "
        "and fx's own rules are pinned by test_fx.py, which is selected"
    ),
    "tests/test_the_routine_close_keeps_its_refusal.py": (
        "stands in for fx's ECB fetch (`fx.refresh_rates`) to say what a rate refresh does to a month "
        "kept open for want of a rate (#2225); its subject is main's scheduled jobs and month_catch_up, "
        "which the run does not mutate, and fx's own rules are pinned by test_fx.py, which is selected"
    ),
    "tests/test_every_rate_refresh_rejudges_a_month_kept_for_a_rate.py": (
        "stands in for fx's ECB fetch (`fx.refresh_rates`) to say what the manual and the crypto "
        "refresh do to a month kept open for want of a rate (#2240); its subject is the system route, "
        "main's scheduled jobs and month_catch_up, which the run does not mutate, and fx's own rules "
        "are pinned by test_fx.py, which is selected"
    ),
    "tests/test_nine_texts_say_what_the_code_does.py": (
        "reads what `fx.to_eur` answers for a currency with no rate (#2159) only to hold the "
        "docstrings that describe it to that answer; its subject is the text, and fx's own rules "
        "are pinned by test_fx.py, which is selected"
    ),
}


def _imported(source: str) -> set[str]:
    """Every dotted name an import in `source` reaches, with `from a import b` as `a.b`."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _mutated_modules() -> tuple[str, ...]:
    """The modules the run mutates, each path in `only_mutate` read as a dotted module name."""
    with (BACKEND / "pyproject.toml").open("rb") as f:
        paths = tomllib.load(f)["tool"]["mutmut"]["only_mutate"]
    return tuple(p.removesuffix(".py").replace("/", ".") for p in paths)


def _tests_of_the_money_modules() -> set[str]:
    modules = _mutated_modules()
    found: set[str] = set()
    for path in (BACKEND / "tests").rglob("test_*.py"):
        names = _imported(path.read_text(encoding="utf-8"))
        if any(n == m or n.startswith(m + ".") for n in names for m in modules):
            found.add(path.relative_to(BACKEND).as_posix())
    return found


def _selection() -> list[str]:
    with (BACKEND / "pyproject.toml").open("rb") as f:
        return list(tomllib.load(f)["tool"]["mutmut"]["pytest_add_cli_args_test_selection"])


def test_every_test_of_a_money_module_is_selected_or_says_why_not() -> None:
    unaccounted = sorted(_tests_of_the_money_modules() - set(_selection()) - set(NOT_SELECTED))

    assert unaccounted == [], (
        "these import a module mutmut mutates and are neither in its selection "
        "(backend/pyproject.toml [tool.mutmut]) nor in NOT_SELECTED here with a reason. The "
        "mutation run cannot kill a mutant with a test it does not run:\n  "
        + "\n  ".join(unaccounted)
    )


def test_every_listed_file_exists_and_every_reason_is_still_needed() -> None:
    selection = _selection()

    assert [f for f in selection if not (BACKEND / f).is_file()] == []
    assert sorted(set(selection) & set(NOT_SELECTED)) == []
    # A reason kept for a file that imports no mutated module is a stale entry, not a reason.
    assert sorted(set(NOT_SELECTED) - _tests_of_the_money_modules()) == []


def test_the_mutation_run_draws_the_same_hypothesis_examples_every_run() -> None:
    """A mutant that only a lucky Hypothesis example kills is dead one run and alive the next, and
    the survivor ceiling cannot come down on a count that moves by itself (#1645). mutmut's pytest
    arguments load a profile that derandomizes; the normal suite's options load none."""
    with (BACKEND / "pyproject.toml").open("rb") as f:
        tool = tomllib.load(f)["tool"]
    profiles = [
        arg.removeprefix("--hypothesis-profile=")
        for arg in tool["mutmut"].get("pytest_add_cli_args", [])
        if arg.startswith("--hypothesis-profile=")
    ]

    assert len(profiles) == 1, "mutmut's pytest arguments load no Hypothesis profile"
    assert settings.get_profile(profiles[0]).derandomize is True
    assert "--hypothesis-profile" not in tool["pytest"]["ini_options"]["addopts"]


def test_the_mutation_run_does_not_shrink_a_failing_example() -> None:
    """A property that fails under a mutant has killed it. Shrinking the failing example on a
    database took 90 to 300 s, past mutmut's timeout, so the kill was counted as a timeout
    (#1789). The profile mutmut's arguments load has no shrink phase; the gate's has one."""
    with (BACKEND / "pyproject.toml").open("rb") as f:
        args = tomllib.load(f)["tool"]["mutmut"]["pytest_add_cli_args"]
    (name,) = [a.removeprefix("--hypothesis-profile=") for a in args if a.startswith("--hypothesis-profile=")]
    profile = settings.get_profile(name)

    assert Phase.shrink not in profile.phases
    assert Phase.generate in profile.phases
    assert profile.database is None
    assert Phase.shrink in settings.get_profile("default").phases


def test_every_skip_pattern_still_matches_a_line_of_a_mutated_module() -> None:
    """A `do_not_mutate_patterns` entry that matches no line skips nothing, and its comment then
    argues for a mutant that no longer exists: `< MONEY_EPSILON` outlived the tolerance's last
    use in the mutated modules (#1995)."""
    with (BACKEND / "pyproject.toml").open("rb") as f:
        mutmut = tomllib.load(f)["tool"]["mutmut"]
    lines = [
        line
        for path in mutmut["only_mutate"]
        for line in (BACKEND / path).read_text(encoding="utf-8").splitlines()
    ]

    dead = [p for p in mutmut.get("do_not_mutate_patterns", []) if not any(re.search(p, line) for line in lines)]
    assert dead == [], f"these skip patterns match no line of a mutated module: {dead}"


# `Path(__file__)` climbed to the repository root: `parents[2]` or more, or three `.parent`s.
_CLIMBS_ABOVE_BACKEND = re.compile(
    r"__file__\)(?:\.resolve\(\))?(?:\.parents\[(?:[2-9]|\d{2,})\]|(?:\.parent){3,})"
)
# `Path(__file__)` climbed to backend/ and a name joined to it: the name is group 1.
_READS_IN_BACKEND = re.compile(
    r"__file__\)(?:\.resolve\(\))?(?:\.parents\[1\]|\.parent\.parent)\s*/\s*[\"']([^\"'/]+)"
)


# The modules a run of their own mutates, whose selection `scripts/mutmut_scope.py` computes as every
# test that imports one: the envelopes' (#1789), and net worth history with the rollover (#1989).
_SCOPED_MODULES = (
    "app.services.budget_envelopes",
    "app.services.net_worth_history",
    "app.services.budget_rollover",
)


def _both_selections() -> set[str]:
    """The money run's selection, and the scoped runs' ones, which `scripts/mutmut_scope.py`
    computes as every test that imports one of their modules."""
    scoped: set[str] = set()
    for module in _SCOPED_MODULES:
        importers = {
            path.relative_to(BACKEND).as_posix()
            for path in (BACKEND / "tests").rglob("test_*.py")
            if any(
                n == module or n.startswith(f"{module}.")
                for n in _imported(path.read_text(encoding="utf-8"))
            )
        }
        assert importers, f"no test imports {module}: its run's selection is misread"
        scoped |= importers
    return set(_selection()) | scoped


def test_no_test_a_mutation_run_selects_climbs_above_backend_from_its_own_path() -> None:
    """mutmut runs its selection from `backend/mutants/tests/`, one directory deeper than here, so a
    path climbed from `__file__` to the repository root lands on `backend/` there and the file is
    not found: the envelopes' run went red on 11 October 2026 for a doc read that way (#2258). Such
    a test walks up to the first directory that holds what it reads instead."""
    climbing = sorted(
        f
        for f in _both_selections()
        if _CLIMBS_ABOVE_BACKEND.search((BACKEND / f).read_text(encoding="utf-8"))
    )

    assert climbing == [], (
        "these climb above backend/ from their own path, which inside mutmut's sandbox is "
        "backend/, so the mutation run cannot find what they read:\n  " + "\n  ".join(climbing)
    )


def test_the_climb_check_sees_the_shapes_it_names() -> None:
    assert _CLIMBS_ABOVE_BACKEND.search('Path(__file__).resolve().parents[2] / "docs"')
    assert _CLIMBS_ABOVE_BACKEND.search("Path(__file__).parents[3]")
    assert _CLIMBS_ABOVE_BACKEND.search("Path(__file__).resolve().parent.parent.parent")
    assert not _CLIMBS_ABOVE_BACKEND.search("Path(__file__).resolve().parents[1]")
    assert not _CLIMBS_ABOVE_BACKEND.search("Path(__file__).resolve().parent.parent")


def test_what_a_selected_test_reads_in_backend_is_copied_into_the_sandbox() -> None:
    """The sandbox holds only `source_paths` and `also_copy`, so a selected test that reads another
    file beside `tests` finds nothing there: `openapi.snapshot.json` was the second (#2258)."""
    with (BACKEND / "pyproject.toml").open("rb") as f:
        table = tomllib.load(f)["tool"]["mutmut"]
    copied = set(table["source_paths"]) | set(table["also_copy"])
    missing = sorted(
        f"{f}: {name}"
        for f in _both_selections()
        for name in _READS_IN_BACKEND.findall((BACKEND / f).read_text(encoding="utf-8"))
        if name not in copied
    )

    assert missing == [], (
        "these read a file in backend/ that mutmut does not copy into its sandbox; add it to "
        "[tool.mutmut] also_copy:\n  " + "\n  ".join(missing)
    )


def test_the_backend_read_check_sees_the_shapes_it_names() -> None:
    assert _READS_IN_BACKEND.findall(
        'Path(__file__).resolve().parents[1] / "openapi.snapshot.json"'
    ) == ["openapi.snapshot.json"]
    assert _READS_IN_BACKEND.findall("Path(__file__).parent.parent / 'app' / 'x.py'") == ["app"]
    assert _READS_IN_BACKEND.findall('Path(__file__).resolve().parent / "data.json"') == []
