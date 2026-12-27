import { beforeEach, describe, expect, it, vi } from "vitest";

import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";

import { LoanPaymentQuestion } from "./loan-payment-question";

const markLoanPayment = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...actual,
    api: {
      ...actual.api,
      dashboard: {
        ...actual.api.dashboard,
        markLoanPayment: (...args: unknown[]) => markLoanPayment(...args),
      },
    },
  };
});

const doubt = { transaction_id: "tx_21_june", booking_date: "2026-06-21", amount: 500 };

describe("LoanPaymentQuestion (#2953)", () => {
  beforeEach(() => {
    markLoanPayment.mockReset();
    markLoanPayment.mockResolvedValue({ mark: null });
  });

  it("asks what the payment was, naming its amount", () => {
    render(<LoanPaymentQuestion doubt={doubt} />);
    expect(screen.getByText(/an installment or an extra repayment/)).toHaveTextContent("500");
    expect(screen.getByRole("button", { name: "An installment" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "An extra repayment" })).toBeEnabled();
  });

  it.each([
    ["An installment", "instalment", "Read as the installment"],
    ["An extra repayment", "extra", "Read as an extra repayment"],
  ])("%s marks the payment, and Undo lets Balance read it again", async (button, mark, done) => {
    render(<LoanPaymentQuestion doubt={doubt} />);
    fireEvent.click(screen.getByRole("button", { name: button }));
    await waitFor(() => expect(markLoanPayment).toHaveBeenCalledWith("tx_21_june", mark));
    expect(await screen.findByText(done)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /undo/i }));
    await waitFor(() => expect(markLoanPayment).toHaveBeenLastCalledWith("tx_21_june", null));
  });
});
