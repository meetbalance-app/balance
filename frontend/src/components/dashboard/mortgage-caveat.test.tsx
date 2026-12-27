/**
 * A debt that does not go down on its own says so beside the net worth (#550, instance 1).
 *
 * No column links a transaction to a `ManualAsset`, so a repayment moves the bank balance by the
 * full amount and leaves the debt where it was: net worth falls by the whole payment when only the
 * interest was spent, and the part that became equity is invisible until the figure is lowered by
 * hand. Interest and principal are separated nowhere — the only mention anywhere in the backend is
 * a stated limitation in a docstring.
 *
 * A STATE, NOT AN AMOUNT. The limitation holds for as long as such a liability exists, so it belongs
 * beside the net-worth figure and not on any one transaction. That is also why there is no
 * threshold: a euro bound would fire on every legitimate large payment.
 *
 * AND THE CLAUSE ASKS RATHER THAN ASSERTS, which is the half these assertions cannot see and the
 * reason the wording is what it is. An interest-only mortgage is a case where this liability exists
 * and the limitation does NOT apply — the whole payment really is interest, so the app's arithmetic
 * is right for that reader. `ManualAsset` carries no field that tells the two apart, so a flat
 * statement would be untrue for some readers, and a clause that is wrong for some is worse than no
 * clause at all.
 *
 * IT MOVED, 6 September 2026, and that is why this file no longer renders the trend. The net-worth
 * drawer was cleared down to its chart, and this clause was the one thing in it that could not
 * simply go: `loanPaymentIsWholeAmount` is carried by NO other surface in the product, so deleting
 * it with the rest would have removed the warning outright. It now sits inside the figure's own
 * explanation, which is the one panel that is only ever open because somebody asked about the
 * figure — and it costs the board nothing, which is what made the move possible.
 *
 * WHAT THIS FILE NO LONGER MEASURES, said plainly rather than left to be discovered: that
 * `kpi-hero` actually PASSES the limit when such a liability exists. There is no test harness for
 * `KpiHero` in this repository and building one to assert a single prop would be a brittle way to
 * measure it. The seam below is the panel; the wiring above it is read, not run.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it } from "vitest";

import type { FigureTrace } from "@/lib/types";

import { FigureExplain } from "./figure-explain";

/** Its English text — the one thing a reader actually sees. */
const CLAUSE = /repays principal/i;

const TRACE: FigureTrace = {
  figure_id: "dashboard.net_worth",
  spec_version: "net_worth.v1",
  result: 125_000,
  currency: "EUR",
  computed_at: "2026-09-06T00:00:00Z",
  side: "both",
  flags: [],
  steps: [{ op: "add", label: "Assets", result: 125_000, count: 2, currency: "EUR", detail: null }],
};

describe("a debt the app cannot see going down", () => {
  it("says nothing when no such liability exists", () => {
    render(<FigureExplain trace={TRACE} id="probe" />);
    expect(screen.queryByText(CLAUSE)).toBeNull();
  });

  it("says so when the figure carries the limitation", () => {
    render(<FigureExplain trace={TRACE} id="probe" caveat="loanPaymentIsWholeAmount" />);
    expect(screen.getByText(CLAUSE)).toBeInTheDocument();
  });

  it("carries the way to the full explanation", () => {
    render(<FigureExplain trace={TRACE} id="probe" caveat="loanPaymentIsWholeAmount" />);
    // Exactly one, and it is the caveat's: two links reading "Help" in one panel give the reader
    // two identical words pointing at different pages. The caveat's is the more specific.
    const links = screen.getAllByRole("link");
    expect(links).toHaveLength(1);
    expect(links[0]).toHaveAttribute("href", expect.stringContaining("/help"));
  });
});
