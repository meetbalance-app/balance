import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/dashboard/summary": NO_ANSWER,
    "/api/v1/preferences/investments.first-value-notice": NO_ANSWER,
  }),
);

/**
 * TEN EQUAL CHOICES OF WHICH FOUR SUBTRACT — the picker now says so.
 *
 * `LIABILITY_KINDS` is the backend's single source of asset-vs-liability truth, and it never
 * reached the reader: the kind dropdown listed property through other_liability in one flat run,
 * so choosing "Mortgage" silently turned the number negative. The groups' headings named the
 * CONSEQUENCE until her A12 of 5 October 2026; with the holdings as a third group between them,
 * each heading now names what its group holds — Assets, Investments, Debts.
 *
 * Asserted through the GROUPS (Radix renders role="group" per SelectGroup), not through option
 * order: order can drift and still read grouped; a mortgage rendered under the heading that says
 * it adds would pass an order test and be exactly the bug.
 */

vi.mock("@/hooks/use-api", () => ({
  useManualAssets: vi.fn(),
  // The holdings stand in the same list since #1820, so the page reads them too.
  useInvestments: vi.fn(() => ({ data: [], isLoading: false })),
  // The totals are the server's since #1850; this file asks nothing of them.
  useManualAssetSummary: vi.fn(() => ({ data: undefined })),
  useInvestmentSummary: vi.fn(() => ({ data: undefined })),
  useCreateInvestment: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useCreateManualAsset: vi.fn(),
  useUpdateManualAsset: vi.fn(),
  useDeleteManualAsset: vi.fn(),
  useAssetValuations: vi.fn(),
  useAddAssetValuation: vi.fn(),
}));

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: vi.fn(() => ({ rates: { EUR: 1 }, missing: [] })),
}));

describe("Assets & liabilities — the kind picker names its groups", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useApi.useManualAssets).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useManualAssets>);
    const mutation = { mutate: vi.fn(), isPending: false };
    vi.mocked(useApi.useCreateManualAsset).mockReturnValue(
      mutation as unknown as ReturnType<typeof useApi.useCreateManualAsset>,
    );
    vi.mocked(useApi.useUpdateManualAsset).mockReturnValue(
      mutation as unknown as ReturnType<typeof useApi.useUpdateManualAsset>,
    );
    vi.mocked(useApi.useDeleteManualAsset).mockReturnValue(
      mutation as unknown as ReturnType<typeof useApi.useDeleteManualAsset>,
    );
    vi.mocked(useApi.useAddAssetValuation).mockReturnValue(
      mutation as unknown as ReturnType<typeof useApi.useAddAssetValuation>,
    );
    vi.mocked(useApi.useAssetValuations).mockReturnValue({
      data: [],
      isLoading: false,
    } as unknown as ReturnType<typeof useApi.useAssetValuations>);
  });

  it("groups the kinds under a heading that names what each group holds", async () => {
    const user = userEvent.setup();
    render(<AssetsTopicSection />);

    // Her answer 9: an empty topic renders with the form open, so there is no Add left to click.
    await user.click(screen.getByRole("combobox", { name: /^Type$/i }));

    const adds = screen.getByRole("group", { name: "Assets" });
    const subtracts = screen.getByRole("group", { name: "Debts" });

    expect(within(adds).getByRole("option", { name: /^Property$/i })).toBeInTheDocument();
    expect(within(adds).queryByRole("option", { name: /^Mortgage$/i })).not.toBeInTheDocument();
    expect(within(subtracts).getByRole("option", { name: /^Mortgage$/i })).toBeInTheDocument();
    expect(within(subtracts).getByRole("option", { name: /^Loan$/i })).toBeInTheDocument();
    // All ten survive the split — a regrouping that loses an option is a different bug. The five
    // holding kinds stand between the two groups since #1820, under their own heading.
    expect(within(adds).getAllByRole("option")).toHaveLength(6);
    expect(within(subtracts).getAllByRole("option")).toHaveLength(4);
    expect(screen.getAllByRole("option")).toHaveLength(15);
  });
});
