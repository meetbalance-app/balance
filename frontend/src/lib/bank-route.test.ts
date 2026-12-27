/**
 * THE BANK ROUTE READS ONLY A WHOLE ANSWER (#1799). `GET /region` answered `{}` through a proxy in
 * the bad-answers suite, and the dashboard said "Balance cannot link a bank in undefined yet": the
 * hook took a missing route for "not Enable Banking" and a missing country for a name.
 */
import { renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { InstallationRegion } from "@/lib/types";

let answer: unknown;
vi.mock("@/hooks/queries/region", () => ({
  useInstallationRegion: () => ({ data: answer }),
}));

import { bankLinkHref, useBankRoute } from "./bank-route";

const AMERICAN: InstallationRegion = {
  country: "US",
  timezone: "America/New_York",
  currency: "USD",
  bank_route: "simplefin",
  first_weekday: "sun",
  price_index: true,
  chosen: true,
  base_currency: "USD",
  base_currency_fixed: false,
};

describe("useBankRoute", () => {
  beforeEach(() => {
    answer = undefined;
  });

  it("follows the installation's answer", () => {
    answer = AMERICAN;
    expect(renderHook(() => useBankRoute()).result.current).toEqual({
      route: "simplefin",
      country: "US",
    });
  });

  it("keeps Enable Banking in the Netherlands until the answer arrives", () => {
    expect(renderHook(() => useBankRoute()).result.current).toEqual({
      route: "enable_banking",
      country: "NL",
    });
  });

  it.each([
    ["an empty body", {}],
    ["an unknown route", { ...AMERICAN, bank_route: "carrier_pigeon" }],
    ["no country", { ...AMERICAN, country: undefined }],
    ["a list", [AMERICAN]],
  ])("treats %s as no answer", (_label, body) => {
    answer = body;
    expect(renderHook(() => useBankRoute()).result.current).toEqual({
      route: "enable_banking",
      country: "NL",
    });
  });
});

describe("bankLinkHref (#1832)", () => {
  it.each([
    ["enable_banking", "/settings/enable-banking"],
    ["simplefin", "/settings/simplefin"],
    ["import", "/transactions?import=1"],
  ] as const)("sends %s to %s", (route, href) => {
    expect(bankLinkHref(route)).toBe(href);
  });
});
