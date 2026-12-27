import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { useState } from "react";

import {
  ACCOUNT_KINDS,
  MANUAL_ACCOUNT_KINDS,
  type AccountKind,
  type ManualAccountKind,
} from "@/lib/account-kinds";

import { KindPicker } from "./kind-picker";

/**
 * Her picker's own contract — `Balance - soortkiezer.dc.html` (ref nr. 20).
 *
 * The consequence line lives IN the chosen row and only there: a qualification against its
 * object, and four consequence lines at once would be a legend, which is exactly what she
 * refused ("vier definities zou de lezer niets vertellen"). The rows come from the shared
 * constant in its own order — the drawing's TYPE_ORDER with the new kind last — so this file is
 * also the alarm if someone reorders the constant and quietly moves every reader's known row.
 */

function Harness({ initial = "savings" as ManualAccountKind }) {
  const [kind, setKind] = useState<ManualAccountKind>(initial);
  return <KindPicker value={kind} onChange={setKind} idPrefix="test" />;
}

/** A linked account's card: the full set, the payment service last (#1395). */
function LinkedHarness() {
  const [kind, setKind] = useState<AccountKind>("checking");
  return <KindPicker value={kind} onChange={setKind} idPrefix="linked" kinds={ACCOUNT_KINDS} />;
}

describe("KindPicker", () => {
  it("renders the constant's rows in the constant's order", () => {
    render(<Harness />);
    const rows = screen.getAllByRole("radio");
    expect(rows).toHaveLength(MANUAL_ACCOUNT_KINDS.length);
    expect(rows.map((r) => r.id)).toEqual(MANUAL_ACCOUNT_KINDS.map((k) => `test-kind-${k}`));
  });

  it("shows the consequence in the chosen row, and only there", async () => {
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByText(/transfers into it are not an expense/i)).toBeInTheDocument();
    expect(screen.queryByText(/standing ready at your broker/i)).not.toBeInTheDocument();

    await user.click(screen.getByRole("radio", { name: /broker account/i }));

    expect(screen.getByText(/standing ready at your broker/i)).toBeInTheDocument();
    expect(screen.queryByText(/transfers into it are not an expense/i)).not.toBeInTheDocument();
    // The line names where the investments are kept — the distinction is read at the moment it
    // can go wrong. That is Assets & liabilities since Investments left the menu (#1820).
    expect(screen.getByText(/stay under Assets & liabilities/i)).toBeInTheDocument();
  });

  it("moves the mark, not the meaning: choosing flips aria-checked", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    await user.click(screen.getByRole("radio", { name: /credit card/i }));
    expect(screen.getByRole("radio", { name: /credit card/i })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(screen.getByRole("radio", { name: /savings account/i })).toHaveAttribute(
      "aria-checked",
      "false",
    );
  });
});

describe("KindPicker — the fifth kind (#1021)", () => {
  it("offers a loan or mortgage last, and says its balance is money owed", async () => {
    const user = userEvent.setup();
    render(<Harness />);
    const rows = screen.getAllByRole("radio");
    expect(rows[rows.length - 1]!.id).toBe("test-kind-debt");
    await user.click(screen.getByRole("radio", { name: /loan or mortgage/i }));
    expect(screen.getByText(/money owed/i)).toBeInTheDocument();
    expect(screen.getByText(/never counted as spendable/i)).toBeInTheDocument();
  });
});

describe("KindPicker — a payment service, on a linked account only (#1395)", () => {
  it("is not among the rows when no set is passed, as on the create form and the import", () => {
    render(<Harness />);
    expect(screen.queryByRole("radio", { name: /payment service/i })).not.toBeInTheDocument();
  });

  it("comes last in the linked set, and says a payment counts once", async () => {
    const user = userEvent.setup();
    render(<LinkedHarness />);
    const rows = screen.getAllByRole("radio");
    expect(rows.map((r) => r.id)).toEqual(ACCOUNT_KINDS.map((k) => `linked-kind-${k}`));
    expect(rows[rows.length - 1]!.id).toBe("linked-kind-payment_service");

    await user.click(screen.getByRole("radio", { name: /payment service/i }));

    expect(screen.getByRole("radio", { name: /payment service/i })).toHaveAttribute(
      "aria-checked",
      "true",
    );
    expect(screen.getByText(/counts once/i)).toBeInTheDocument();
  });
});
