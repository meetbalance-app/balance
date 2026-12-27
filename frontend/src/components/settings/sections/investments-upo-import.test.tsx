/**
 * THE PENSION IMPORT SAYS WHY IT REFUSED A FILE, AND COUNTS WHAT IT WROTE (#1641).
 *
 * The import refuses a file it cannot read, with a reason (#1576), and the row answered every
 * reason with the one "Import failed". The server names the reason with a code beside its own
 * English sentence; the row shows a sentence of its own for each code, never the server's, and
 * keeps the general line for a failure that names no reason. The line after a good import added
 * `imported` and `updated`, which the answer never held — it is the list of snapshots the file
 * wrote — and read "NaN snapshots imported".
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { ApiError } from "@/lib/api";
import type { Investment, InvestmentSnapshot } from "@/lib/types";

const PENSION: Investment = {
  id: "inv_pension",
  name: "Pension fund",
  kind: "pension",
  current_value: 38500,
  cost_basis: null,
  currency: "EUR",
  is_active: true,
  quantity: null,
  ticker_symbol: null,
  isin: null,
  last_valued: null,
  expected_monthly_payout: null,
  pension_provider: null,
  pension_type: null,
  retirement_age: null,
} as Investment;

/** The server's own sentence: English, and never what the reader is shown. */
const DIAGNOSTIC = "Invalid row in CSV: the amount can be read two ways";

type Answer = {
  onSuccess: (written: InvestmentSnapshot[]) => void;
  onError: (err: Error) => void;
};

const { upoImport } = vi.hoisted(() => ({ upoImport: vi.fn() }));

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({ data: [PENSION], isLoading: false, isError: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
    useUpoImport: () => ({ mutate: upoImport, isPending: false }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/dashboard/summary": NO_ANSWER }));

/** Open the pension's row and hand its import a file, which the import answers with `answer`. */
function importFile(answer: (handlers: Answer) => void) {
  upoImport.mockImplementation((_vars: unknown, handlers: Answer) => answer(handlers));
  render(<AssetsTopicSection />);
  fireEvent.click(screen.getByRole("button", { name: /Pension fund/ }));
  const input = document.querySelector<HTMLInputElement>('input[type="file"]')!;
  const file = new File(["datum,opgebouwd_kapitaal\n"], "upo.csv", { type: "text/csv" });
  fireEvent.change(input, { target: { files: [file] } });
}

beforeEach(() => {
  upoImport.mockReset();
});

describe("the pension import's answer (#1641)", () => {
  it.each([
    ["upo.too_large", "Not imported — the file is larger than 1 MB."],
    [
      "upo.unreadable",
      "Not imported — the file could not be read as text. Export the statement as a CSV file and try again.",
    ],
    ["upo.empty", "Not imported — the file holds no rows."],
    [
      "upo.columns_missing",
      "Not imported — the file lacks the date column or the accrued-capital column.",
    ],
    [
      "upo.date_invalid",
      "Not imported — a date in the file is not written as year-month-day, like 2025-01-31.",
    ],
    [
      "upo.amount_ambiguous",
      "Not imported — an amount in the file, such as 1.234, can be read two ways. Write it with its cents: 1.234,00 or 1234.00.",
    ],
    [
      "upo.amount_invalid",
      "Not imported — an entry in the accrued-capital column is not an amount.",
    ],
    [
      "upo.payout_invalid",
      "Not imported — an entry in the expected-monthly-payout column is not an amount.",
    ],
    [
      "upo.amount_off_grid",
      "Not imported — an amount in the accrued-capital column has more decimals than the holding's currency has.",
    ],
    [
      "upo.payout_off_grid",
      "Not imported — an amount in the expected-monthly-payout column has more decimals than your base currency has.",
    ],
  ])("answers %s with a sentence of its own", (code, sentence) => {
    importFile(({ onError }) => onError(new ApiError(422, DIAGNOSTIC, code)));

    expect(screen.getByText(sentence)).toBeInTheDocument();
    expect(screen.queryByText("Import failed")).toBeNull();
    expect(screen.queryByText(DIAGNOSTIC)).toBeNull();
  });

  it("keeps the general line for a failure that names no reason", () => {
    importFile(({ onError }) => onError(new ApiError(404, "Investment not found")));

    expect(screen.getByText("Import failed")).toBeInTheDocument();
  });

  it("counts the snapshots the answer holds", () => {
    const written = ["2023-01-01", "2024-01-01", "2025-01-01"].map(
      (date, i): InvestmentSnapshot => ({
        id: `snap_${i}`,
        investment_id: PENSION.id,
        snapshot_date: date,
        value: 30000 + i * 4000,
        source: "upo_import",
      }),
    );
    importFile(({ onSuccess }) => onSuccess(written));

    expect(screen.getByText("3 snapshots imported")).toBeInTheDocument();
  });
});
