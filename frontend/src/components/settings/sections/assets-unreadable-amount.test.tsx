/**
 * AN AMOUNT THAT CANNOT BE READ IS REFUSED OUT LOUD — her answer B1 of 24 September 2026:
 * *"Overal de weigerzin. Een bedrag dat stil wordt genegeerd, leest als opgeslagen, en dat is
 * erger dan een fout."* On this topic that was three silences: the add form's button did nothing,
 * an open row dropped the figure and closed as if saved, and the dated value did nothing either.
 * Each now keeps what was typed, sends nothing and says so under the field.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ManualAsset } from "@/lib/types";

const REFUSAL = "I can't read that amount.";

const HOUSE = {
  id: "House",
  name: "House",
  kind: "property",
  current_value: 385000,
  currency: "EUR",
  is_liability: false,
  latest_as_of: null,
} as ManualAsset;

const items = { current: [] as ManualAsset[] };
const { create, update, addValuation } = vi.hoisted(() => ({
  create: vi.fn(),
  update: vi.fn(),
  addValuation: vi.fn(),
}));

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

vi.mock("@/hooks/queries/dashboard", () => ({
  useDashboardSummary: () => ({ data: undefined }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useManualAssets: () => ({ data: items.current, isLoading: false, isError: false }),
    // The holdings share the list since #1820; an empty page opens its form once both have come.
    useInvestments: () => ({ data: [], isLoading: false, isError: false }),
    useAssetValuations: () => ({ data: [], isLoading: false }),
    useCreateManualAsset: () => ({ mutate: create, isPending: false }),
    useUpdateManualAsset: () => ({ mutate: update, isPending: false }),
    useAddAssetValuation: () => ({ mutate: addValuation, isPending: false }),
  };
});

import { AssetsTopicSection } from "./assets-and-investments";

beforeEach(() => {
  vi.clearAllMocks();
  items.current = [];
});

describe("an amount on Assets that cannot be read", () => {
  it("is refused on the add form, and nothing is created", () => {
    render(<AssetsTopicSection />);
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Boat" } });
    const value = screen.getByLabelText("Value");
    fireEvent.change(value, { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    const refusal = screen.getByText(REFUSAL);
    expect(refusal).toHaveAttribute("role", "alert");
    expect(value).toHaveAttribute("aria-invalid", "true");
    expect(value).toHaveAttribute("aria-describedby", refusal.id);
    expect(value).toHaveValue("twaalf");
    expect(create).not.toHaveBeenCalled();

    fireEvent.change(value, { target: { value: "twaalf1" } });
    expect(screen.queryByText(REFUSAL)).toBeNull();
  });

  it("keeps an open row open instead of closing it as if saved", () => {
    items.current = [HOUSE];
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /House/ }));
    const value = screen.getByLabelText("Value");
    fireEvent.change(value, { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));

    const refusal = screen.getByText(REFUSAL);
    expect(value).toHaveAttribute("aria-invalid", "true");
    expect(value).toHaveAttribute("aria-describedby", refusal.id);
    expect(update).not.toHaveBeenCalled();
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
  });

  it("refuses a dated value it cannot read, and adds nothing", () => {
    items.current = [HOUSE];
    render(<AssetsTopicSection />);
    fireEvent.click(screen.getByRole("button", { name: /House/ }));
    fireEvent.click(screen.getByRole("button", { name: "Value history" }));
    /* Scoped to the panel's own row: the open row above carries a field labelled "Value" too. */
    const form = screen.getByRole("button", { name: "Add value" }).closest("div")!;
    const value = within(form).getByRole("textbox");
    fireEvent.change(value, { target: { value: "twaalf" } });
    fireEvent.click(screen.getByRole("button", { name: "Add value" }));

    expect(value).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByText(REFUSAL)).toBeInTheDocument();
    expect(addValuation).not.toHaveBeenCalled();
  });
});
