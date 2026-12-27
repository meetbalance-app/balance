/**
 * SETTINGS → COUNTRY AND TIME ZONE, THE HELD BASE PICKED BACK (#1851): a reader changes the
 * country, sees the base follow it, and picks the base the installation holds after all. Save
 * sends that base with the country: left out, the backend gives the installation the new
 * country's base (`follow_country`), the opposite of what the reader picked.
 */
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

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

const mutateAsync = vi.fn(async () => ({ ...DUTCH, country: "US", chosen: true }));
vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ data: DUTCH }),
  useRegionOptions: () => ({ data: OPTIONS }),
  useUpdateInstallationRegion: () => ({ mutateAsync, isPending: false }),
}));
// The topic reads which place the hosting side fixes (#2331); here none is.
vi.mock("@/hooks/use-api", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useSystemConfig: () => ({ data: {}, isLoading: false }),
}));

import { RegionSection } from "./region";

describe("the held base picked back after a new country", () => {
  it("is sent with the country, so the country's base does not replace it", async () => {
    const user = userEvent.setup();
    render(<RegionSection />);
    const base = screen.getByRole("combobox", { name: "Base currency" });
    await user.click(screen.getByRole("combobox", { name: "Country" }));
    await user.click(screen.getByRole("option", { name: "United States" }));
    expect(base).toHaveTextContent("US Dollar (USD)");
    await user.click(base);
    await user.click(screen.getByRole("option", { name: "Euro (EUR)" }));
    expect(base).toHaveTextContent("Euro (EUR)");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(mutateAsync).toHaveBeenCalledWith({ country: "US", base_currency: "EUR" });
  });
});
