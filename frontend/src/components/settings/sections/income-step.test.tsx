/**
 * The step after saving a debt (#604), in her words of 20 September 2026 and her drawing of
 * 24 September: it appears only with a candidate, in the card that says the debt was saved; it
 * proposes and never chooses, and "Ja, deze" leaves that one booking out of the totals with an undo
 * beside a line that names it.
 */
import { fireEvent, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { IncomingCandidate } from "@/lib/types";

const state = vi.hoisted(() => ({
  candidates: [] as IncomingCandidate[],
  mutate: vi.fn(),
}));

vi.mock("@/hooks/use-api", () => ({
  useIncomingCandidates: () => ({ data: state.candidates }),
  useManualAssets: () => ({ data: [{ id: "a_loan", name: "Lening Rabobank" }] }),
  usePatchTransaction: () => ({ mutate: state.mutate }),
}));

import { IncomeStep } from "./income-step";

const payout = (id: string, day: string): IncomingCandidate => ({
  transaction_id: id,
  booking_date: day,
  counterparty_name: "ING BANK N.V.",
  amount: 25000,
  currency: "EUR",
  account_name: "Current account",
  excluded_from_reports: false,
});

function step(onClose = vi.fn()) {
  return renderWithI18n(
    <IncomeStep assetId="a_loan" amount={25000} currency="EUR" onClose={onClose} />,
  );
}

beforeEach(() => {
  state.candidates = [];
  state.mutate = vi.fn((_vars, opts?: { onSuccess?: () => void }) => opts?.onSuccess?.());
});

describe("the step after saving a debt", () => {
  it("is not there at all without a candidate — no empty question", () => {
    const { container } = step();
    expect(container.querySelector("[data-income-step]")).toBeNull();
  });

  it("stands in the card that names the saved debt, with its amount and no rate or term", () => {
    state.candidates = [payout("t1", "2026-09-12")];
    step();
    expect(screen.getByRole("heading", { name: "Lening Rabobank saved" })).toBeInTheDocument();
    expect(screen.queryByText(/%/)).toBeNull();
  });

  it("offers one booking with yes and no", () => {
    state.candidates = [payout("t1", "2026-09-12")];
    step();
    expect(screen.getAllByRole("button", { name: "Yes, this one" })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "No" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Neither" })).toBeNull();
    expect(screen.getByText("ING BANK N.V.")).toBeInTheDocument();
    expect(screen.getByText("Current account")).toBeInTheDocument();
  });

  it("offers two with a yes each and 'neither' under them, and chooses none", () => {
    state.candidates = [payout("t1", "2026-09-12"), payout("t2", "2026-09-14")];
    step();
    expect(screen.getAllByRole("button", { name: "Yes, this one" })).toHaveLength(2);
    expect(screen.getByRole("button", { name: "Neither" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "No" })).toBeNull();
    expect(state.mutate).not.toHaveBeenCalled();
  });

  it("leaves the chosen booking out, names it, and undo counts it again", () => {
    state.candidates = [payout("t1", "2026-09-12")];
    step();
    fireEvent.click(screen.getByRole("button", { name: "Yes, this one" }));
    expect(state.mutate).toHaveBeenLastCalledWith(
      { id: "t1", body: { excluded_from_reports: true } },
      expect.anything(),
    );
    expect(screen.getByText("Not counted as income")).toBeInTheDocument();
    expect(screen.getByText(/ING BANK N\.V\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(state.mutate).toHaveBeenLastCalledWith(
      { id: "t1", body: { excluded_from_reports: false } },
      expect.anything(),
    );
  });

  it("closes on no and does not ask again", () => {
    state.candidates = [payout("t1", "2026-09-12")];
    const onClose = vi.fn();
    step(onClose);
    fireEvent.click(screen.getByRole("button", { name: "No" }));
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(state.mutate).not.toHaveBeenCalled();
  });
});
