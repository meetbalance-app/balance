/**
 * A figure that explains itself, and one that stays quiet.
 *
 * THE MEASUREMENT BEHIND THIS COMPONENT. Twenty figures carry a machine-checkable trace of how they
 * were computed, and before it nothing showed one to a reader: four components touch a `_trace`
 * field and all four use it as data — counts, chart legs — never as an answer to "what is this
 * number". The sentence saying what each figure MEANS lives in the glossary, tied to the trace by
 * the `fig:` marker in its own source comment, and that comment is stripped before a page renders.
 * The join existed in the repository and nowhere a screen could reach it.
 */
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderWithI18n, screen } from "@/test/render";
import type { DerivationTrace, FigureTrace } from "@/lib/types";
import { NOT_MEASURED } from "@/lib/utils";

import { ExplainableAmount, ExplainableUnit, FigureExplain } from "./figure-explain";

function trace(overrides: Partial<FigureTrace> = {}): FigureTrace {
  return {
    figure_id: "dashboard.net_worth",
    spec_version: "net_worth.v1",
    result: 125_000,
    currency: "EUR",
    computed_at: "2026-09-06T00:00:00Z",
    side: "both",
    flags: [],
    steps: [
      { op: "add", label: "Assets", result: 150_000, count: 4, currency: "EUR", detail: null },
      { op: "sub", label: "Liabilities", result: -25_000, count: 1, currency: "EUR", detail: null },
    ],
    ...overrides,
  };
}

describe("a figure that explains itself", () => {
  it("says what the figure is, in the glossary's own words", () => {
    renderWithI18n(<FigureExplain trace={trace()} id="probe" />);

    // Not asserted verbatim: the sentence is the glossary's and may be rewritten there. What must
    // hold is that the panel carries THAT sentence rather than one written beside the card.
    expect(screen.getByText(/assets|bezittingen/i)).toBeInTheDocument();
  });

  it("says so when a wallet that never synced counts as 0 (#1346)", () => {
    renderWithI18n(
      <FigureExplain
        trace={trace({ flags: ["crypto_value_frozen", "crypto_never_valued"] })}
        id="probe"
      />,
    );

    expect(screen.getByText(/never synced counts as 0/i)).toBeInTheDocument();
  });

  it("shows the steps that made it, and what they came to", () => {
    renderWithI18n(<FigureExplain trace={trace()} id="probe" />);

    expect(screen.getByText("Assets")).toBeInTheDocument();
    expect(screen.getByText("Liabilities")).toBeInTheDocument();
  });

  it("stays quiet for a figure the glossary does not name", () => {
    const { container } = renderWithI18n(
      <FigureExplain trace={trace({ spec_version: "nothing.v9" })} id="probe" />,
    );

    expect(container).toBeEmptyDOMElement();
  });

  it("stays quiet when there is no trace at all", () => {
    const { container } = renderWithI18n(<FigureExplain trace={null} id="probe" />);

    expect(container).toBeEmptyDOMElement();
  });
});

describe("the currency symbol as the way in", () => {
  const LABEL = /how net worth is calculated|hoe vermogen is berekend/i;

  it("makes the symbol a real control, so a keyboard and a finger reach it too", async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <ExplainableAmount
        trace={trace()}
        formatted="€ 289.764,93"
        label="How Net worth is calculated"
        panelId="probe"
      />,
    );

    const control = screen.getByRole("button", { name: LABEL });
    expect(control).toHaveTextContent("€");

    await user.click(control);

    expect(await screen.findByText(/assets|bezittingen/i)).toBeInTheDocument();
  });

  it("keeps the amount whole — the three pieces re-join to what the formatter returned", () => {
    renderWithI18n(
      <ExplainableAmount
        trace={trace()}
        formatted="€ 289.764,93"
        label="How Net worth is calculated"
        panelId="probe"
      />,
    );

    // Split across three nodes, so the assertion is on the rendered text rather than one element.
    expect(screen.getByRole("button", { name: LABEL }).parentElement).toHaveTextContent(
      "€ 289.764,93",
    );
  });

  it("stays plain text when there is nothing to explain", () => {
    renderWithI18n(
      <ExplainableAmount trace={null} formatted="€ 12,00" label="x" panelId="probe" />,
    );

    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("€ 12,00")).toBeInTheDocument();
  });
});

describe("a period whose figure was recorded rather than computed", () => {
  /**
   * `_net_worth_at_traced` says it in its own docstring: only the live headline carries a trace. A
   * past date read from a stored reading was RECORDED and has no steps behind it; one before the
   * first reading was calculated (#1559), and its caller says so through `untraced`. Before this
   * the whole affordance vanished the moment a reader picked another period — measured on the
   * review instance, where the symbol's button count went from 1 to 0 on "Previous month". A
   * control that is there for one period and gone for the next reads as the app being broken.
   */
  it("still says what the figure is, and why there are no steps", () => {
    renderWithI18n(<FigureExplain trace={null} figure="net_worth.v1" id="probe" />);

    expect(screen.getByText(/everything you hold/i)).toBeInTheDocument();
    expect(
      screen.getByText(/recorded on that date|op die datum is vastgelegd/i),
    ).toBeInTheDocument();
  });

  it("says a calculated figure was calculated, not recorded (#1559)", () => {
    renderWithI18n(
      <FigureExplain
        trace={null}
        figure="net_worth.v1"
        id="probe"
        untraced="Calculated from bookings and valuations"
      />,
    );

    expect(screen.getByText("Calculated from bookings and valuations")).toBeInTheDocument();
    expect(screen.queryByText(/recorded on that date|op die datum is vastgelegd/i)).toBeNull();
  });

  it("keeps the symbol reachable when only the figure id is known", async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <ExplainableAmount
        trace={null}
        figure="net_worth.v1"
        formatted="€ 35.700,00"
        label="How Net worth is calculated"
        panelId="probe"
      />,
    );

    const control = screen.getByRole("button", { name: /how net worth is calculated/i });
    await user.click(control);

    expect(await screen.findByText(/everything you hold/i)).toBeInTheDocument();
  });
});

/**
 * THE PANEL AGREES WITH THE FIGURE ABOVE IT (#892).
 *
 * A trace records a COMPUTATION, and the expense trace counts a magnitude: `cashflow.py` sums with
 * `absolute=True` so that income minus expenses stays a subtraction. The tile renders the same
 * figure as money leaving, with a minus. Before this, opening that panel put +4.200 directly under
 * a −4.200 — which is why the tile carried no explain control at all rather than one that
 * contradicted it.
 *
 * `polarity` is the whole repair, and it is presentation: the trace keeps its magnitude, the panel
 * adopts the surface's sign, and the steps go with the total so the breakdown still adds up to what
 * it says.
 */
describe("a panel whose surface renders the opposite sign", () => {
  const expenses = () =>
    trace({
      figure_id: "dashboard.expenses",
      spec_version: "expenses.v1",
      result: 4_200,
      steps: [
        {
          op: "expense_eur",
          label: "EUR",
          result: 3_000,
          count: 12,
          currency: "EUR",
          detail: null,
        },
        { op: "expense_usd", label: "USD", result: 1_200, count: 3, currency: "EUR", detail: null },
      ],
    });

  it("shows the total with the tile's sign, not the trace's magnitude", () => {
    const { unmount } = renderWithI18n(
      <FigureExplain trace={expenses()} id="probe-neg" polarity={-1} />,
    );
    expect(screen.getByText("−€4,200.00")).toBeInTheDocument();
    expect(
      screen.queryByText("€4,200.00"),
      "the raw magnitude would contradict the figure the panel was opened from",
    ).toBeNull();
    unmount();
  });

  it("carries the steps with it, so the breakdown still adds up to the total", () => {
    const { unmount } = renderWithI18n(
      <FigureExplain trace={expenses()} id="probe-steps" polarity={-1} />,
    );
    /* HER SIGN COLUMN, and this is where the presentation moved: the operator is a column of its
       own and the amount beside it is a magnitude, so the figures line up on their own edge the way
       a column of numbers is set on paper. The arithmetic is untouched — the sign is read off the
       same signed `result` that used to be printed into the string.

       BOTH ROWS KEEP THEIR MINUS. On this surface every step is a negative contribution, so a
       blank first sign — her "eerste rij leeg" — would make the column read 3,000 − 1,200 = 1,800
       against a figure of −4,200. */
    expect(screen.getAllByText("€3,000.00").length).toBeGreaterThan(0);
    expect(screen.getAllByText("€1,200.00").length).toBeGreaterThan(0);
    expect(screen.queryAllByText("\u2212"), "two negative steps, two minus signs").toHaveLength(2);
    unmount();
  });

  it("leaves every other figure alone — the default is no flip", () => {
    const { unmount } = renderWithI18n(<FigureExplain trace={expenses()} id="probe-plain" />);
    expect(screen.getByText("€4,200.00")).toBeInTheDocument();
    unmount();
  });
});

describe("a step nobody could convert (#1954)", () => {
  it("prints the dash beside it, never € 0.00 and no sign", () => {
    /* The server's withheld trace: one step that says the figure cannot be converted, its result
       null. `step.result ?? 0` printed € 0.00 beside that sentence. */
    const label = "No rate from JPY into EUR — this figure cannot be converted";
    const { container } = renderWithI18n(
      <FigureExplain
        trace={trace({
          result: null,
          steps: [
            { op: "fx_rate_missing", label, result: null, count: 2, currency: "EUR", detail: null },
          ],
        })}
        id="probe-withheld"
      />,
    );
    const body = screen.getByTestId("figure-panel-body");
    expect(body.textContent).not.toMatch(/€\s?0[.,]00/);
    const row = [...container.querySelectorAll("span.num.text-\\[13px\\]")].map((el) =>
      el.textContent?.trim(),
    );
    expect(row).toEqual([NOT_MEASURED]);
    expect(screen.queryByText("−")).toBeNull();
  });
});

/**
 * HER GETALHERKOMST DELIVERY, 12 September 2026 — the measurements, pinned.
 *
 * A delivered form drifts one utility at a time and nothing goes red: the padding changes when
 * somebody tidies a class list, the two rules become one weight, the sign column loses its width
 * and the amounts stop lining up. These assertions read the rendered markup rather than the source,
 * so a refactor that keeps the numbers keeps them.
 *
 * WHAT IS DELIBERATELY NOT HERE: the pixel positions of the panel against the euro sign. Where a
 * popover lands is Radix's collision logic against a real viewport, and a jsdom assertion about it
 * would measure nothing — that one is checked on the review instance.
 */
describe("the panel is the box she drew", () => {
  const panel = () => screen.getByTestId("figure-panel-body");

  it("carries her padding and her gap", () => {
    renderWithI18n(<FigureExplain trace={trace()} id="probe-box" />);
    const box = panel();
    // padding 15 17 13, gap 11 — her anatomy, in that order.
    expect(box.className).toContain("pt-[15px]");
    expect(box.className).toContain("px-[17px]");
    expect(box.className).toContain("pb-[13px]");
    expect(box.className).toContain("gap-[11px]");
  });

  it("draws the arrow as the box's own corner, not as an object", () => {
    renderWithI18n(<FigureExplain trace={trace()} id="probe-arrow" />);
    const arrow = panel().querySelector("[aria-hidden].rotate-45");
    expect(arrow, "no arrow: the panel floats with nothing pointing at the figure").not.toBeNull();
    // 8x8 at top -4 / left 9, on the same ground — a border here would make it an object.
    expect(arrow?.className).toContain("h-[8px]");
    expect(arrow?.className).toContain("w-[8px]");
    expect(arrow?.className).toContain("-top-[4px]");
    expect(arrow?.className).toContain("left-[9px]");
    expect(arrow?.className).toContain("bg-bg-overlay");
    expect(arrow?.className, "the arrow takes no border").not.toContain("border");
  });

  it("sets the sum on three columns, the first of them 13px wide", () => {
    renderWithI18n(<FigureExplain trace={trace()} id="probe-grid" />);
    const grids = [...panel().querySelectorAll("div")].filter((el) =>
      el.className.includes("grid-cols-[13px_1fr_auto]"),
    );
    // The sum and the total, on the same three columns, so the amounts share one edge.
    expect(grids, "the sum and the total must sit on the same grid").toHaveLength(2);
  });

  it("opens the column with the soft rule and closes it with the heavier one", () => {
    renderWithI18n(<FigureExplain trace={trace()} id="probe-rules" />);
    const ruled = [...panel().querySelectorAll("div")].filter((el) =>
      el.className.includes("border-t"),
    );
    expect(ruled.length, "two rules, as on paper").toBe(2);
    expect(ruled[0]?.className, "the sum opens on --c-border-soft").toContain("--c-border-soft");
    expect(ruled[1]?.className, "the total closes on --c-border, the heavier one").toContain(
      "rgb(var(--c-border))",
    );
  });

  /**
   * THE PANEL HAS ONE FOOT, and a known limit is a line rather than a second link.
   *
   * `CardCaveat` sets its sentence and its link in one wrapping paragraph. On a card that is right;
   * inside this panel, where the sentence runs to three lines, it dropped the link hard under the
   * last one with nothing but the leading between them — the owner, 12 September: "de help staat te
   * dicht op de content in de pop-up." In her form a reservation is a dotted line and the foot is
   * the one thing that links.
   */
  it("folds a known limit into the reservations and keeps one link", () => {
    renderWithI18n(
      <FigureExplain trace={trace()} id="probe-caveat" caveat="loanPaymentIsWholeAmount" />,
    );
    expect(screen.getAllByRole("link"), "one panel, one foot").toHaveLength(1);
    // And the foot goes to the caveat's page, which is the more specific of the two — the reason
    // the figure's own foot used to be dropped when a caveat was present.
    expect(screen.getByRole("link").getAttribute("href")).toContain("big-events");
  });

  /**
   * HER §6, 12 September evening: the cents stay, and a gate may hold them.
   *
   * F2 forbids cents on a sum, because there they suggest a precision the addition does not have.
   * In this panel that precision is the reason a reader opened it: a column of rounded terms that
   * does not come out at the total is a bug report from your own product. So every line carries
   * cents — including ,00 — and so does the total. Outside the panel F2 is unchanged: the card's
   * own figure stays rounded, and the panel's total rounded IS that figure.
   */
  it("carries cents on every line, including the total and including .00", () => {
    renderWithI18n(
      <FigureExplain
        trace={trace({
          result: 125_000,
          steps: [
            {
              op: "add",
              label: "Assets",
              result: 150_000,
              count: 4,
              currency: "EUR",
              detail: null,
            },
            {
              op: "sub",
              label: "Liabilities",
              result: -25_000,
              count: 1,
              currency: "EUR",
              detail: null,
            },
          ],
        })}
        id="probe-cents"
      />,
    );
    // A round figure is where a rounding formatter and a cents formatter part company.
    expect(screen.getAllByText("€150,000.00").length, "a term lost its cents").toBeGreaterThan(0);
    expect(screen.getAllByText("€25,000.00").length, "a term lost its cents").toBeGreaterThan(0);
    expect(screen.getAllByText("€125,000.00").length, "the total lost its cents").toBeGreaterThan(
      0,
    );
  });

  it("says what its foot opens, rather than 'Help'", () => {
    renderWithI18n(<FigureExplain trace={trace()} id="probe-foot" />);
    const foot = screen.getByRole("link");
    // Her words, and they retire the older collision too: this panel and a caveat inside it used
    // to be able to show two links both reading "Help", pointing at different pages.
    expect(foot.textContent?.trim()).not.toBe("Help");
    expect(foot.className, "interaction carries weight, not a tint").toContain("font-semibold");
    expect(foot.className).toContain("text-accent-text");
    expect(foot.className).toContain("underline");
    expect(foot.className).toContain("text-[10.5px]");
  });
});

/* THE UNIT IS THE GRIP — #893, her rule of 20 September 2026, and it has no exceptions: the
   non-digit part of a number is the grip. A ratio, a score and a reliability open the same panel
   the money figures do, from their unit; the panel reads a derivation as inputs and a result. */
describe("the unit as the way in", () => {
  const RUNWAY: DerivationTrace = {
    figure_id: "dashboard.runway",
    result: 2.1,
    unit: "months",
    operation: "ratio",
    formula: "buffer ÷ monthly burn",
    computed_at: "2026-09-21T08:00:00",
    spec_version: "runway.v1",
    side: "server",
    result_precision: 1,
    inputs: [
      { name: "buffer", label: "Payment-account balance", value: 3100, unit: "EUR" },
      { name: "monthly_burn", label: "Robust monthly spending", value: 1476.19, unit: "EUR" },
    ],
    flags: [],
  };

  it("makes the unit the control, keeps the digits plain, and opens on inputs and a result", async () => {
    const user = userEvent.setup();
    renderWithI18n(
      <ExplainableUnit
        trace={RUNWAY}
        value="2,1"
        unit="mo"
        label="How Runway is calculated"
        panelId="probe-runway"
      />,
    );
    const control = screen.getByRole("button", { name: /how runway is calculated/i });
    expect(control).toHaveTextContent("mo");
    expect(control).not.toHaveTextContent("2,1");

    await user.click(control);

    const panel = await screen.findByTestId("figure-panel-body");
    expect(panel.textContent).toContain("Balance on payment accounts");
    expect(panel.textContent).toContain("Robust monthly spending");
    expect(panel.textContent).toContain("€3,100");
    expect(panel.textContent).toContain("2.1 mo");
    // The English formula stays off the screen.
    expect(panel.textContent).not.toContain("buffer ÷");
  });

  it("writes a score out of 100 as its own unit, and a 0–1 score as a percentage with its weights", async () => {
    const user = userEvent.setup();
    const confidence: DerivationTrace = {
      ...RUNWAY,
      figure_id: "forecast.confidence_score",
      spec_version: "confidence.v2",
      result: 0.48,
      unit: "score",
      operation: "weighted_sum",
      formula: "Σ (factor score × weight)",
      result_precision: null,
      min_result: 0,
      max_result: 1,
      inputs: [
        {
          name: "history_coverage",
          label: "History coverage",
          value: 0.5,
          unit: "score",
          weight: 0.35,
        },
      ],
    };
    renderWithI18n(
      <ExplainableUnit
        trace={confidence}
        value="48"
        unit="%"
        label="How Reliability is calculated"
        panelId="probe-c"
      />,
    );
    await user.click(screen.getByRole("button", { name: /reliability/i }));
    const panel = await screen.findByTestId("figure-panel-body");
    expect(panel.textContent).toContain("Months of history");
    expect(panel.textContent).toContain("50%");
    expect(panel.textContent).toContain("× 0.35");
    expect(panel.textContent).toContain("48%");
  });

  it("gives a figure without a unit one — the score reads /100 — and a withheld result the dash", async () => {
    const user = userEvent.setup();
    const health: DerivationTrace = {
      ...RUNWAY,
      figure_id: "insights.financial_health_score",
      spec_version: "financial_health.v2",
      result: null,
      unit: "score",
      operation: "composite",
      formula: "withheld",
      result_precision: 0,
      inputs: [{ name: "goals", label: "Goals", value: 18, unit: "score" }],
    };
    renderWithI18n(
      <ExplainableUnit
        trace={health}
        value="72"
        unit="/100"
        label="How well-being is calculated"
        panelId="probe-h"
      />,
    );
    await user.click(screen.getByRole("button", { name: /well-being/i }));
    const panel = await screen.findByTestId("figure-panel-body");
    expect(panel.textContent).toContain("Savings goals");
    expect(panel.textContent).toContain("—");
  });

  it("stays plain text, unit included, when the glossary does not name the figure", () => {
    renderWithI18n(
      <ExplainableUnit trace={null} figure="nobody.v9" value="7" unit="x" label="x" panelId="p" />,
    );
    expect(screen.queryByRole("button")).toBeNull();
    expect(screen.getByText("7")).toBeInTheDocument();
  });
});
