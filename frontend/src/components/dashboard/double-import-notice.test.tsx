import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import type { DoubleImportStatus } from "@/lib/types";

import { DoubleImportNotice } from "./double-import-notice";

const repair = vi.fn((): Promise<unknown> =>
  Promise.resolve({ hidden: 1519, renamed: 1515, backup: "copy.bak" }),
);
const undo = vi.fn((): Promise<unknown> =>
  Promise.resolve({ restored: 1519, hidden_by_run: 1519, names_back: 1515 }),
);

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  api: {
    duplicateImport: {
      repair: (...a: unknown[]) => repair(...(a as [])),
      undo: (...a: unknown[]) => undo(...(a as [])),
    },
  },
}));

let status: DoubleImportStatus;
vi.mock("@/hooks/use-api", () => ({
  useDoubleImportStatus: () => ({ data: status }),
}));

function measured(over: Partial<DoubleImportStatus> = {}): DoubleImportStatus {
  return {
    measured: true,
    hidden_rows: 1519,
    pairs: 1520,
    measured_at: "2026-09-19T21:04:11+02:00",
    undo_available: false,
    ...over,
  };
}

/**
 * THE BAND SAYS ROWS A REPAIR WOULD HIDE, from the backend's stored count — never a scan on the
 * request and never the screen's own bounded list, which said 493 where there were 1,520 (#847).
 */
describe("DoubleImportNotice", () => {
  beforeEach(() => vi.clearAllMocks());

  it("says nothing while the count has not been measured", () => {
    status = {
      measured: false,
      hidden_rows: 0,
      pairs: 0,
      measured_at: null,
      undo_available: false,
    };
    const { container } = renderWithI18n(
      <DoubleImportNotice onChanged={() => Promise.resolve()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("says nothing on a clean ledger", () => {
    status = measured({ hidden_rows: 0, pairs: 0 });
    const { container } = renderWithI18n(
      <DoubleImportNotice onChanged={() => Promise.resolve()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("prints the uncapped count and repairs in one press, with Undo in the shared bar", async () => {
    status = measured();
    const onChanged = vi.fn(() => Promise.resolve());
    renderWithI18n(<DoubleImportNotice onChanged={onChanged} />);

    expect(screen.getByText("1,519 transactions")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Hide the second copies" }));

    await waitFor(() => expect(repair).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(onChanged).toHaveBeenCalled());
    expect(await screen.findByText("1,519 second copies hidden.")).toBeInTheDocument();

    fireEvent.click(screen.getByText("Undo"));
    await waitFor(() => expect(undo).toHaveBeenCalledTimes(1));
  });

  it("keeps the way back after the bar has gone, off the record the repair wrote", async () => {
    status = measured({ hidden_rows: 0, pairs: 0, undo_available: true });
    renderWithI18n(<DoubleImportNotice onChanged={() => Promise.resolve()} />);

    expect(screen.queryByRole("button", { name: "Hide the second copies" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Put the last repair back" }));
    await waitFor(() => expect(undo).toHaveBeenCalledTimes(1));
    expect(await screen.findByText(/1,519 transactions visible again/)).toBeInTheDocument();
  });

  /* A REFUSED REPAIR OR UNDO SAYS SO (#2120, item 2). Both used to swallow every error, so a press
     the server refused left the button doing nothing. A hand-kept loan the move would take above
     zero gets its own sentence; any other refusal the generic one. */
  const LOAN = () => new ApiError(422, "A loan cannot go above zero.", "loan.in_credit");
  const BROKEN = () => new ApiError(500, "Internal Server Error");

  it.each([
    ["a loan refusal", LOAN, "Not hidden: a loan can't go above zero."],
    ["any other refusal", BROKEN, "Something went wrong. Please try again."],
  ])("says why a repair was refused: %s", async (_name, error, said) => {
    status = measured();
    repair.mockImplementationOnce(() => Promise.reject(error()));
    const onChanged = vi.fn(() => Promise.resolve());
    renderWithI18n(<DoubleImportNotice onChanged={onChanged} />);

    fireEvent.click(screen.getByRole("button", { name: "Hide the second copies" }));
    expect(await screen.findByText(said)).toBeInTheDocument();
    expect(onChanged).not.toHaveBeenCalled();
    // The button is pressable again for a second try.
    expect(screen.getByRole("button", { name: "Hide the second copies" })).toBeEnabled();
  });

  it.each([
    ["a loan refusal", LOAN, "Not put back: a loan can't go above zero."],
    ["any other refusal", BROKEN, "Something went wrong. Please try again."],
  ])("says why an undo was refused: %s", async (_name, error, said) => {
    status = measured({ hidden_rows: 0, pairs: 0, undo_available: true });
    undo.mockImplementationOnce(() => Promise.reject(error()));
    renderWithI18n(<DoubleImportNotice onChanged={() => Promise.resolve()} />);

    fireEvent.click(screen.getByRole("button", { name: "Put the last repair back" }));
    expect(await screen.findByText(said)).toBeInTheDocument();
  });
});
