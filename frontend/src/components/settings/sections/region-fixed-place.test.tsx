/**
 * A PLACE THE HOSTING SIDE FIXES IS READ-ONLY (#2331).
 *
 * On a cloud tenant the operator may fix the country or the time zone. The row draws it read-only
 * with the operator's line, and Save sends only what the customer may set.
 */
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import en from "@/lib/i18n/messages/en.json";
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
const config: { data: Record<string, unknown> } = { data: {} };

const mutateAsync = vi.fn(async () => ({ ...DUTCH, country: "US", chosen: true }));
vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ data: DUTCH }),
  useRegionOptions: () => ({ data: OPTIONS }),
  useUpdateInstallationRegion: () => ({ mutateAsync, isPending: false }),
}));
vi.mock("@/hooks/use-api", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  useSystemConfig: () => ({ data: config.data, isLoading: false }),
}));

import { RegionSection } from "./region";

const operatorLine = en.settings.trustedProxies.setByOperatorTitle;

beforeEach(() => {
  mutateAsync.mockClear();
  config.data = {};
});

describe("the region topic on a tenant whose time zone is fixed", () => {
  it("draws the zone read-only with the operator's line", () => {
    config.data.fixed_settings = ["installation_timezone"];
    render(<RegionSection />);
    expect(screen.getByRole("combobox", { name: "Time zone" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Country" })).toBeEnabled();
    expect(screen.getAllByText(operatorLine)).toHaveLength(1);
  });

  it("saves only the changed country, leaving the fixed zone out of the save", async () => {
    config.data.fixed_settings = ["installation_timezone"];
    const user = userEvent.setup();
    render(<RegionSection />);
    await user.click(screen.getByRole("combobox", { name: "Country" }));
    await user.click(screen.getByRole("option", { name: "United States" }));
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(mutateAsync).toHaveBeenCalledWith({ country: "US" });
  });
});

describe("the region topic on a tenant whose country is fixed", () => {
  it("draws the country read-only and leaves the zone free", () => {
    config.data.fixed_settings = ["installation_country"];
    render(<RegionSection />);
    expect(screen.getByRole("combobox", { name: "Country" })).toBeDisabled();
    expect(screen.getByRole("combobox", { name: "Time zone" })).toBeEnabled();
    expect(screen.getAllByText(operatorLine)).toHaveLength(1);
  });
});

describe("the region topic when nothing is fixed", () => {
  it("offers both and shows no operator line", () => {
    render(<RegionSection />);
    expect(screen.getByRole("combobox", { name: "Country" })).toBeEnabled();
    expect(screen.getByRole("combobox", { name: "Time zone" })).toBeEnabled();
    expect(screen.queryByText(operatorLine)).toBeNull();
  });
});
