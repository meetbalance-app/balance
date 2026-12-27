import type { Page, Route } from "@playwright/test";

/**
 * THE ANSWERS A PHONE'S MONEY SCREENS DRAW, PUT IN AT THE BROWSER (#2655).
 *
 * The isolated stack cannot hold these figures: it seeds hand-kept accounts only, and the cashflow,
 * the forecast and the reports read linked ones (`insights-figures.spec.ts` says the same). What a
 * width check measures is the drawing, so the reads are answered here and nothing is written: the
 * suite's one database stays as it was, whatever runs beside this. No figure here is worked out;
 * the server's arithmetic stays with the backend's tests.
 *
 * `large` is a household with a paid-off house: seven figures of net worth, six of savings and of a
 * year's income, five of a month's budget. `typical` is the same screens at ordinary sizes.
 * `extreme` is the widest a figure gets in the words the app prints: every exact figure in the
 * sevens, negative where the screen allows it.
 */
export type Scale = "typical" | "large" | "extreme";

const AS_OF = "2026-11-03";
const MONTH = "2026-11";

const FIGURES = {
  typical: {
    safe: 1234.56,
    buffer: 2345.67,
    bills: 987.65,
    cards: 123.46,
    perDay: 45.72,
    netWorth: 48250.4,
    savings: 18400.25,
    invested: 12300.5,
    income: 3450.75,
    spent: 2180.4,
    yearIncome: 38400.12,
    yearSpent: 27650.34,
    budgeted: 1850.5,
    envelope: 450.25,
  },
  large: {
    safe: 123456.78,
    buffer: 234567.89,
    bills: 98765.43,
    cards: 12345.68,
    perDay: 4572.47,
    netWorth: 1234567.89,
    savings: 345678.9,
    invested: 456789.01,
    income: 23456.78,
    spent: 18765.43,
    yearIncome: 281481.36,
    yearSpent: 225185.16,
    budgeted: 12345.67,
    envelope: 4567.89,
  },
  extreme: {
    safe: -1234567.89,
    buffer: 2345678.9,
    bills: 3456789.01,
    cards: 123456.78,
    perDay: -45724.74,
    netWorth: -12345678.9,
    savings: 3456789.01,
    invested: 4567890.12,
    income: 98765.43,
    spent: 987654.32,
    yearIncome: 1185185.16,
    yearSpent: 11851851.84,
    budgeted: 1234567.89,
    envelope: 99999.99,
  },
} as const;

const LONG_NAME = "Household and groceries, shared with the neighbours";
// One word: a name with no space to break at must not run over the figure beside it (#2655).
const UNBROKEN_NAME = "Arbeidsongeschiktheidsverzekering";

function answers(scale: Scale): [RegExp, unknown][] {
  const f = FIGURES[scale];
  const base = { base_currency: "EUR" };
  const envelope = (id: number, name: string) => ({
    ...base,
    envelope_id: `e${id}`,
    month_key: MONTH,
    category_id: `c${id}`,
    category_name: name,
    category_color: "#4d7c5f",
    category_icon: null,
    parent_id: null,
    parent_name: null,
    rollover_enabled: false,
    status: "open",
    opening_balance: 0,
    budgeted_amount: f.envelope,
    spent_amount: f.envelope * 0.75,
    available_amount: f.envelope * 0.25,
    target_amount: null,
  });
  const category = (id: number, name: string, share: number) => ({
    category_id: `c${id}`,
    category_name: name,
    color: "#4d7c5f",
    icon: null,
    total: f.spent * share,
    percentage: share * 100,
    budget: f.envelope,
    budget_used_pct: 75,
  });
  const bill = (id: number, label: string) => ({
    ...base,
    key_kind: "name",
    key_value: `k${id}`,
    label,
    amount: f.bills / 3,
    expected_date: "2026-11-12",
    next_expected_date: "2026-11-12",
  });
  const recurring = (id: number, label: string) => ({
    ...base,
    key_kind: "name",
    key_value: `r${id}`,
    label,
    counterparty_iban: null,
    category_id: null,
    category_name: null,
    cadence: "monthly",
    average_amount: f.envelope,
    last_amount: f.envelope,
    monthly_equivalent: f.envelope,
    annual_cost: f.envelope * 12,
    occurrences: 12,
    first_date: "2025-11-12",
    last_date: "2026-10-12",
    next_expected_date: "2026-11-12",
    is_active: true,
    amount_trend: 0,
    monthly_equivalent_year_ago: f.envelope,
    confidence: 0.9,
    website_url: null,
    tab_override: null,
    is_subscription: true,
  });
  const months = Array.from({ length: 12 }, (_, i) => ({
    month: i + 1,
    income: f.yearIncome / 12,
    expenses: f.yearSpent / 12,
    net: (f.yearIncome - f.yearSpent) / 12,
  }));
  const bills = [
    bill(1, "Mortgage and building insurance"),
    bill(2, UNBROKEN_NAME),
    bill(3, LONG_NAME),
  ];
  return [
    [
      /\/api\/v1\/accounts$/,
      [
        {
          iban: "NL02ABNA0123456789",
          name: "Everyday",
          currency: "EUR",
          balance: f.buffer,
          id: "a1",
          is_active: true,
          hidden_by_user: false,
          counts_in: true,
          closed_on: null,
          is_manual: true,
          is_own_account: true,
          manual_account_kind: "checking",
          balance_as_of: AS_OF,
          last_synced: null,
        },
      ],
    ],
    [
      /\/api\/v1\/dashboard\/first-whole-month$/,
      {
        cashflow: "2025-01",
        spend: "2025-01",
        cashflow_first_day: "2025-01-01",
        cashflow_first_spend_day: "2025-01-01",
      },
    ],
    [
      /\/api\/v1\/dashboard\/safe-to-spend$/,
      {
        ...base,
        as_of: AS_OF,
        currency: "EUR",
        buffer: f.buffer,
        upcoming_bills: f.bills,
        card_balances_due: f.cards,
        safe_to_spend: f.safe,
        remaining_days: 27,
        per_day: f.perDay,
        monthly_burn: f.spent,
        runway_months: 107.6,
        bills,
        cards: [{ account_id: "a2", name: "Credit card", balance_due: f.cards }],
      },
    ],
    [
      /\/api\/v1\/dashboard\/summary(\?|$)/,
      {
        ...base,
        net_worth: f.netWorth,
        net_worth_delta_month: f.income - f.spent,
        net_worth_delta_pct: 0.41,
        entry_in_period: false,
        total_income_month: f.income,
        total_expenses_month: f.spent,
        cashflow_month: f.income - f.spent,
        investments_total: f.invested,
        accounts_balance_savings: f.savings,
        accounts_balance_non_savings: f.buffer,
        accounts_balance_total: f.savings + f.buffer,
        exclude_internal: true,
        left_out_bookings: 0,
        yoy_income: 4.2,
        yoy_expenses: -1.3,
        yoy_cashflow: 12.5,
        yoy_net_worth_delta: 8.1,
        net_worth_as_of: AS_OF,
        net_worth_computed: false,
        net_worth_unknown_legs: [],
        net_worth_late_entry: false,
        net_worth_less_hidden: false,
        net_worth_delta_since: "2026-10-31",
        cashflow_trace: { steps: [{ count: 40 }] },
        fx_estimate_currencies: [],
      },
    ],
    [
      /\/api\/v1\/dashboard\/forecast$/,
      {
        ...base,
        month: MONTH,
        days_total: 30,
        days_elapsed: 3,
        actual_income: f.income,
        actual_expenses: f.spent / 10,
        actual_net: f.income - f.spent / 10,
        baseline_income: f.income,
        baseline_expenses: f.spent,
        based_on_months: 12,
        projected_income: f.income,
        projected_expenses: f.spent,
        projected_net: f.income - f.spent,
        current_net_worth: f.netWorth - 1000,
        current_net_worth_as_of: AS_OF,
        projected_net_worth: f.netWorth,
        current_balance: f.buffer,
        projected_balance: f.buffer + f.income - f.spent,
        remaining_days: 27,
        remaining_fraction: 0.9,
        expected_income_remaining: 0,
        expected_expenses_remaining: f.spent,
        expected_net_remaining: -f.spent,
        confidence_score: 0.82,
        confidence_level: "high",
        confidence_factors: [],
        upcoming_recurring: bills,
      },
    ],
    [
      /\/api\/v1\/budgets\/envelopes(\?|$)/,
      {
        ...base,
        month_key: MONTH,
        items: [
          // Over its ceiling, so the row carries the pill beside one long word and its amount.
          {
            ...envelope(5, UNBROKEN_NAME),
            spent_amount: f.envelope * 1.25,
            available_amount: f.envelope * -0.25,
          },
          envelope(1, "Groceries"),
          envelope(2, LONG_NAME),
          envelope(3, "Car"),
          envelope(4, "Holidays"),
        ],
        hidden: [],
        total_budgeted: f.budgeted,
        total_spent: f.budgeted * 0.75,
        total_available: f.budgeted * 0.25,
        ready_to_assign: f.buffer - f.budgeted,
        accounts_total: f.buffer,
        as_of: AS_OF,
        total_to_target: 0,
        total_overspent: 0,
      },
    ],
    [
      /\/api\/v1\/dashboard\/categories(\?|$)/,
      {
        ...base,
        items: [
          category(1, "Groceries", 0.4),
          category(2, LONG_NAME, 0.3),
          category(3, "Car", 0.2),
          category(4, "Holidays", 0.1),
        ],
        grand_total: f.spent,
        uncategorized_total: 0,
        total_spend: f.spent,
      },
    ],
    [
      /\/api\/v1\/dashboard\/annual(\?|$)/,
      {
        ...base,
        year: 2026,
        total_income: f.yearIncome,
        total_expenses: f.yearSpent,
        total_net: f.yearIncome - f.yearSpent,
        months,
        categories: [
          { category_id: "c1", name: "Groceries", total: f.yearSpent * 0.5 },
          { category_id: "c2", name: LONG_NAME, total: f.yearSpent * 0.5 },
        ],
        prev_year_income: f.yearIncome * 0.9,
        prev_year_expenses: f.yearSpent * 0.9,
        prev_year_net: (f.yearIncome - f.yearSpent) * 0.9,
        unconvertible_currencies: [],
      },
    ],
    [
      /\/api\/v1\/dashboard\/cashflow(\?|$)/,
      months.map((m) => ({
        ...base,
        month: `2026-${String(m.month).padStart(2, "0")}`,
        income: m.income,
        expenses: m.expenses,
        net: m.net,
      })),
    ],
    [
      /\/api\/v1\/dashboard\/income-sources(\?|$)/,
      [
        { ...base, name: "Salary", total: f.income * 0.8, count: 1 },
        { ...base, name: LONG_NAME, total: f.income * 0.2, count: 2 },
      ],
    ],
    [/\/api\/v1\/dashboard\/recurring$/, [recurring(1, "Streaming"), recurring(2, LONG_NAME)]],
    [
      /\/api\/v1\/dashboard\/net-worth-history(\?|$)/,
      Array.from({ length: 12 }, (_, i) => ({
        ...base,
        date: `2026-${String(i + 1).padStart(2, "0")}-01`,
        balance: f.netWorth * (0.9 + i / 110),
      })),
    ],
    [
      /\/api\/v1\/dashboard\/multi-category-trend(\?|$)/,
      [
        {
          ...base,
          category_id: "c1",
          category_name: "Groceries",
          color: "#4d7c5f",
          months: months.map((m) => m.expenses * 0.4),
          observed_from_month: 1,
        },
      ],
    ],
    [
      /\/api\/v1\/dashboard\/savings-goals$/,
      [
        {
          ...base,
          account_id: "a3",
          name: LONG_NAME,
          current_balance: f.savings,
          goal: f.savings * 2,
          progress: 50,
          target_date: "2028-01-01",
          months_remaining: 14,
          required_monthly: f.envelope,
          recent_monthly_rate: f.envelope,
          projected_completion: "2028-01-01",
          on_track: true,
        },
      ],
    ],
  ];
}

/** Every read named above answers from the scale's figures; every other read goes to the stack. */
export async function answerMoneyReads(page: Page, scale: Scale): Promise<void> {
  // The first load's one read (#2696) is answered as an older backend answers it, 404, so every
  // read goes out on its own and meets the answer named here; that is the page's fallback too.
  await page.route("**/api/v1/first-screen?**", (route: Route) =>
    route.fulfill({ status: 404, json: { detail: "Not Found" } }),
  );
  for (const [path, body] of answers(scale)) {
    await page.route(path, (route: Route) =>
      route.request().method() === "GET" ? route.fulfill({ json: body }) : route.fallback(),
    );
  }
}
