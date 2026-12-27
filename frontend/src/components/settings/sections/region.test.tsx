/**
 * SETTINGS → COUNTRY AND TIME ZONE (#1799): the rows show what the installation has, and Save
 * sends only what changed — a new country without a zone the reader did not touch.
 *
 * THE BASE CURRENCY (#1851): a select of the currencies that can be a base while the ledger is
 * empty, following a new country until one is picked; one read-only line once it is fixed.
 */
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import type { InstallationRegion, RegionOptions } from "@/lib/types";

const DUTCH: InstallationRegion = {
  country: "NL",
  timezone: "Europe/Amsterdam",
  currency: "EUR",
  bank_route: "enable_banking",
  first_weekday: "mon",
  price_index: true,
  chosen: false,
  base_currency: "EUR",
  base_currency_fixed: false,
};
const OPTIONS: RegionOptions = {
  countries: [
    { code: "NL", currency: "EUR", bank_route: "enable_banking", base_currency: "EUR" },
    { code: "US", currency: "USD", bank_route: "simplefin", base_currency: "USD" },
  ],
  timezones: ["America/New_York", "Europe/Amsterdam"],
  base_currencies: ["CHF", "EUR", "USD"],
};
let current: InstallationRegion = DUTCH;

const mutateAsync = vi.fn(async () => ({ ...DUTCH, country: "US", chosen: true }));
vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ data: current }),
  useRegionOptions: () => ({ data: OPTIONS }),
  useUpdateInstallationRegion: () => ({ mutateAsync, isPending: false }),
}));
// The topic reads which place the hosting side fixes (#2331); here none is.
vi.mock("@/hooks/use-api", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useSystemConfig: () => ({ data: {}, isLoading: false }),
}));

import { RegionSection } from "./region";

beforeEach(() => {
  mutateAsync.mockClear();
  current = DUTCH;
});

describe("the region topic", () => {
  it("shows the installation's country and time zone, and nothing to save", () => {
    render(<RegionSection />);
    expect(screen.getByRole("combobox", { name: "Country" })).toHaveTextContent("Netherlands");
    expect(screen.getByRole("combobox", { name: "Time zone" })).toHaveTextContent(
      "Europe/Amsterdam",
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
  });

  it("sends the new country alone and says it is saved", async () => {
    const user = userEvent.setup();
    render(<RegionSection />);
    await user.click(screen.getByRole("combobox", { name: "Country" }));
    await user.click(screen.getByRole("option", { name: "United States" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(mutateAsync).toHaveBeenCalledWith({ country: "US" });
    expect(
      await screen.findByText("Saved. Every screen now counts in the new country and time zone."),
    ).toBeInTheDocument();
  });

  it("lets an empty ledger's base follow a new country, and sends the country alone", async () => {
    const user = userEvent.setup();
    render(<RegionSection />);
    const base = screen.getByRole("combobox", { name: "Base currency" });
    expect(base).toHaveTextContent("Euro (EUR)");
    await user.click(screen.getByRole("combobox", { name: "Country" }));
    await user.click(screen.getByRole("option", { name: "United States" }));
    expect(base).toHaveTextContent("US Dollar (USD)");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(mutateAsync).toHaveBeenCalledWith({ country: "US" });
  });

  it("sends a base picked outright", async () => {
    const user = userEvent.setup();
    render(<RegionSection />);
    await user.click(screen.getByRole("combobox", { name: "Base currency" }));
    await user.click(screen.getByRole("option", { name: "Swiss Franc (CHF)" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(mutateAsync).toHaveBeenCalledWith({ base_currency: "CHF" });
  });

  it("shows a fixed base as one line that cannot be changed", () => {
    current = { ...DUTCH, base_currency_fixed: true };
    render(<RegionSection />);
    expect(screen.queryByRole("combobox", { name: "Base currency" })).not.toBeInTheDocument();
    expect(screen.getByText("Euro (EUR)")).toBeInTheDocument();
    expect(screen.getByText(/It is fixed now that the ledger holds data/)).toBeInTheDocument();
  });
});
