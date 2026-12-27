/**
 * A VALUE HISTORY THAT CAN BE CORRECTED — #1089 (F71), the owner's decision of 20 September 2026.
 *
 * Measured: a row shows its date, its figure and its difference from the one before, and an
 * imported row says where it came from while a hand-typed one says nothing; the pencil turns the
 * row into its two fields and Save hands only what changed to the caller; a write the server
 * refuses keeps the row open and says so; the cross asks, and on yes hands the row to the caller.
 */
import { renderWithI18n, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { ValueHistoryList, type ValueHistoryRow } from "./value-history-list";

vi.mock("@/components/ui/confirm-dialog", () => ({
  useConfirm: () => () => Promise.resolve(true),
}));
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ mutateAsync: vi.fn(), isPending: false });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

const ROWS: ValueHistoryRow[] = [
  { id: "v3", date: "2026-06-01", value: 1500, source: "manual" },
  { id: "v2", date: "2026-03-01", value: 1200, source: "upo_import" },
  { id: "v1", date: "2025-12-01", value: 1000, source: "manual" },
];

let onUpdate: ReturnType<typeof vi.fn>;
let onDelete: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  onUpdate = vi.fn().mockResolvedValue({});
  onDelete = vi.fn().mockResolvedValue({});
  const idle = { mutateAsync: vi.fn(), isPending: false };
  vi.mocked(useApi.useUpdateAssetValuation).mockReturnValue({
    mutateAsync: onUpdate,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useUpdateAssetValuation>);
  vi.mocked(useApi.useDeleteAssetValuation).mockReturnValue({
    mutateAsync: onDelete,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useDeleteAssetValuation>);
  vi.mocked(useApi.useUpdateInvestmentSnapshot).mockReturnValue(
    idle as unknown as ReturnType<typeof useApi.useUpdateInvestmentSnapshot>,
  );
  vi.mocked(useApi.useDeleteInvestmentSnapshot).mockReturnValue(
    idle as unknown as ReturnType<typeof useApi.useDeleteInvestmentSnapshot>,
  );
});

const row = (id: string) => document.querySelector(`[data-value-history-row="${id}"]`)!;
const list = () => <ValueHistoryList kind="asset" itemId="asset_1" rows={ROWS} currency="EUR" />;

describe("the value history", () => {
  it("draws date, figure and difference, and names an imported row's source only", () => {
    renderWithI18n(list());
    expect(row("v3").textContent).toContain("2026-06-01");
    expect(row("v3").textContent).toContain("€1,500");
    expect(row("v3").textContent).toContain("+€300");
    expect(row("v3").querySelector("[data-value-source]")).toBeNull();
    expect(row("v2").querySelector("[data-value-source]")?.textContent).toBe(
      "from a pension overview",
    );
  });

  it("prints each value and difference in the item's own currency, not the installation's", () => {
    /* #2144: a CHF asset in a EUR installation read "€1,500" for 1,500 francs, because the list
       passed no currency and the formatter fell back to the base. */
    renderWithI18n(<ValueHistoryList kind="asset" itemId="asset_1" rows={ROWS} currency="CHF" />);
    expect(row("v3").textContent).toMatch(/CHF\s1,500/);
    expect(row("v3").textContent).toMatch(/\+CHF\s300/);
    expect(row("v1").textContent).toMatch(/CHF\s1,000/);
    expect(document.querySelector("[data-value-history]")!.textContent).not.toContain("€");
  });

  it("draws a value the server cannot read as a dash, with no difference on either side of it", () => {
    const rows: ValueHistoryRow[] = [ROWS[0]!, { ...ROWS[1]!, value: null }, ROWS[2]!];
    renderWithI18n(<ValueHistoryList kind="asset" itemId="asset_1" rows={rows} currency="EUR" />);
    expect(row("v2").textContent).toContain("—");
    expect(row("v2").textContent).not.toMatch(/€0|NaN/);
    expect(row("v3").textContent).not.toMatch(/[+−-]€/);
  });

  it("corrects one row in place and hands over only what changed", async () => {
    const user = userEvent.setup();
    renderWithI18n(list());
    await user.click(row("v2").querySelector('button[aria-label="Correct this value"]')!);
    const value = screen.getByLabelText("Corrected value");
    await user.clear(value);
    await user.type(value, "1250");
    await user.click(row("v2").querySelector('button[aria-label="Save"]')!);
    await waitFor(() => expect(onUpdate).toHaveBeenCalledTimes(1));
    expect(onUpdate.mock.calls[0]![0]).toEqual({
      id: "asset_1",
      valuationId: "v2",
      body: { as_of: undefined, value: 1250 },
    });
  });

  it("keeps the row open and says so when the server refuses", async () => {
    onUpdate.mockRejectedValue(new Error("409"));
    const user = userEvent.setup();
    renderWithI18n(list());
    await user.click(row("v1").querySelector('button[aria-label="Correct this value"]')!);
    const value = screen.getByLabelText("Corrected value");
    await user.clear(value);
    await user.type(value, "900");
    await user.click(row("v1").querySelector('button[aria-label="Save"]')!);
    expect(await screen.findByText(/Not saved/)).toBeInTheDocument();
    expect(screen.getByLabelText("Corrected value")).toBeInTheDocument();
  });

  it("refuses a value it cannot read under the field, keeps the row open and sends nothing", async () => {
    /* Her answer B1 of 24 September 2026. The check used to return without a word, which reads
       as saved. */
    const user = userEvent.setup();
    renderWithI18n(list());
    await user.click(row("v2").querySelector('button[aria-label="Correct this value"]')!);
    const value = screen.getByLabelText("Corrected value");
    await user.clear(value);
    await user.type(value, "twaalf");
    await user.click(row("v2").querySelector('button[aria-label="Save"]')!);

    const refusal = await screen.findByText("I can't read that amount.");
    expect(refusal).toHaveAttribute("role", "alert");
    expect(value).toHaveAttribute("aria-invalid", "true");
    expect(value).toHaveAttribute("aria-describedby", refusal.id);
    expect(value).toHaveValue("twaalf");
    expect(onUpdate).not.toHaveBeenCalled();

    await user.type(value, "x");
    expect(screen.queryByText("I can't read that amount.")).toBeNull();
  });

  it("says a negative value is refused, instead of doing nothing", async () => {
    // The owner, 24 September 2026: never refuse silently — each case says why.
    const user = userEvent.setup();
    renderWithI18n(list());
    await user.click(row("v2").querySelector('button[aria-label="Correct this value"]')!);
    const value = screen.getByLabelText("Corrected value");
    await user.clear(value);
    await user.type(value, "-5");
    await user.click(row("v2").querySelector('button[aria-label="Save"]')!);

    const refusal = await screen.findByText("A value can't be negative.");
    expect(value).toHaveAttribute("aria-describedby", refusal.id);
    expect(onUpdate).not.toHaveBeenCalled();
  });

  it("deletes one row after asking, and leaves the rest to the caller", async () => {
    const user = userEvent.setup();
    renderWithI18n(list());
    await user.click(row("v3").querySelector('button[aria-label="Delete this observation?"]')!);
    await waitFor(() => expect(onDelete).toHaveBeenCalledTimes(1));
    expect(onDelete.mock.calls[0]![0]).toEqual({ id: "asset_1", valuationId: "v3" });
  });
});
