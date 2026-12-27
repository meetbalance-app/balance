import type { ReactNode } from "react";

import { renderWithI18n as render, screen } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import en from "@/lib/i18n/messages/en.json";
import type { CurrencyExposure } from "@/lib/types";

import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { NOT_MEASURED, formatDate, formatWholeCurrency } from "@/lib/utils";

import { CurrencyExposureCard } from "./currency-exposure-card";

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

vi.mock("@/hooks/use-api", () => ({
  useCurrencyExposure: vi.fn(),
  useFxRates: vi.fn(),
}));

function mockExposure(
  rows: CurrencyExposure[] | undefined,
  updated_at: Record<string, string> = {},
  isError = false,
) {
  vi.mocked(useApi.useCurrencyExposure).mockReturnValue({
    data: rows,
    isLoading: false,
    isError,
    refetch: vi.fn(),
    dataUpdatedAt: rows === undefined ? 0 : Date.now() - 60_000,
  } as unknown as ReturnType<typeof useApi.useCurrencyExposure>);
  vi.mocked(useApi.useFxRates).mockReturnValue({
    data: { rates: {}, updated_at },
  } as unknown as ReturnType<typeof useApi.useFxRates>);
}

function daysAgo(days: number): string {
  return new Date(Date.now() - days * 24 * 60 * 60 * 1000).toISOString();
}

describe("CurrencyExposureCard", () => {
  it("shows a fallback-rate warning for a currency with no loaded exchange rate", () => {
    mockExposure([
      {
        base_currency: "EUR",
        currency: "EUR",
        balance: 100,
        balance_base: 100,
        rate: 1,
        rate_is_fallback: false,
      },
      {
        base_currency: "EUR",
        currency: "GBP",
        balance: 50,
        balance_base: 50,
        rate: 1,
        rate_is_fallback: true,
      },
    ]);

    render(<CurrencyExposureCard />);

    expect(screen.getByText("No exchange rate available")).toBeInTheDocument();
  });

  it("shows no fallback warning when every rate is real", () => {
    mockExposure([
      {
        base_currency: "EUR",
        currency: "EUR",
        balance: 100,
        balance_base: 100,
        rate: 1,
        rate_is_fallback: false,
      },
      {
        base_currency: "EUR",
        currency: "USD",
        balance: 50,
        balance_base: 46,
        rate: 0.92,
        rate_is_fallback: false,
      },
    ]);

    render(<CurrencyExposureCard />);

    expect(screen.queryByText("No exchange rate available")).not.toBeInTheDocument();
  });

  it("draws the dash for a row whose balance could not be read (#1850)", () => {
    mockExposure([
      {
        base_currency: "EUR",
        currency: "USD",
        balance: 50,
        balance_base: 46,
        rate: 0.92,
        rate_is_fallback: false,
      },
      {
        base_currency: "EUR",
        currency: "XTS",
        balance: null,
        balance_base: null,
        rate: 1,
        rate_is_fallback: true,
      },
    ]);

    render(<CurrencyExposureCard />);

    const text = screen.getByText("XTS").parentElement?.textContent ?? "";
    expect(text.split(NOT_MEASURED), "the native amount and the base amount").toHaveLength(3);
    expect(text).not.toContain(formatWholeCurrency(0));
  });

  // the warning and the date name the same rate (#455)
  it("names the rate that triggered the warning, not the freshest one", () => {
    // Staleness is decided by the OLDEST rate on the card; the date beside the warning used to
    // be the NEWEST. So the sentence "rate from {date} — may be out of date" named a rate that
    // was fine, and the one it was actually about went unnamed. Two rates, eight days apart,
    // one of them over the 24-hour line.
    const stale = daysAgo(9);
    const fresh = daysAgo(0);
    mockExposure(
      [
        {
          base_currency: "EUR",
          currency: "USD",
          balance: 50,
          balance_base: 46,
          rate: 0.92,
          rate_is_fallback: false,
        },
        {
          base_currency: "EUR",
          currency: "GBP",
          balance: 20,
          balance_base: 23,
          rate: 1.17,
          rate_is_fallback: false,
        },
      ],
      { USD: stale, GBP: fresh },
    );

    render(<CurrencyExposureCard />);

    const warning = screen.getByText(/may be out of date/);
    const printed = warning.textContent ?? "";
    expect(printed).toContain(formatDate(stale));
    expect(printed).not.toContain(formatDate(fresh));
  });
});

/* A FAILED REFRESH KEEPS WHAT IS SHOWN (#2087): the rows stay, with the line saying when they were
   last brought up to date; the error state only for a card that has nothing to show yet. */
describe("CurrencyExposureCard when a read fails", () => {
  const [before = "", after = ""] = en.common.staleSince.split("{time}");
  const STALE_LINE = (text: string) => text.startsWith(before) && text.endsWith(after);
  const USD = {
    base_currency: "EUR",
    currency: "USD",
    balance: 50,
    balance_base: 46,
    rate: 0.92,
    rate_is_fallback: false,
  } satisfies CurrencyExposure;

  it("keeps the rows it showed, with the line, when a refresh fails", () => {
    mockExposure([USD], {}, true);

    render(<CurrencyExposureCard />);

    expect(screen.getByText("USD")).toBeInTheDocument();
    expect(screen.getByText(STALE_LINE)).toBeInTheDocument();
    expect(screen.queryByText(en.common.loadError)).not.toBeInTheDocument();
  });

  it("draws the error state when the read fails with nothing to show", () => {
    mockExposure(undefined, {}, true);

    render(<CurrencyExposureCard />);

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(STALE_LINE)).not.toBeInTheDocument();
  });
});

/* ON A BASE THAT IS NOT THE EURO (#1849). Both cards called a row foreign when its currency was not
   "EUR": on a dollar installation the dollars were 100% foreign, so a household in one currency got
   a card it should not have, and its euro savings were dropped as not foreign. A row is foreign when
   its currency is not the base its own `base_currency` names. */
describe("CurrencyExposureCard on a dollar base", () => {
  beforeEach(() => {
    setInstallationRegion({
      country: "US",
      timeZone: "America/New_York",
      firstWeekday: "sun",
      chosen: true,
      baseCurrency: "USD",
    });
  });
  afterEach(() => setInstallationRegion(DEFAULT_REGION));

  it("leaves the page for a household that holds only the base", () => {
    mockExposure([
      {
        base_currency: "USD",
        currency: "USD",
        balance: 2500,
        balance_base: 2500,
        rate: 0.8,
        rate_is_fallback: false,
      },
    ]);

    const { container } = render(<CurrencyExposureCard />);

    expect(container).toBeEmptyDOMElement();
  });

  it("counts the euros as the foreign money, and not the dollars", () => {
    mockExposure([
      {
        base_currency: "USD",
        currency: "USD",
        balance: 2500,
        balance_base: 2500,
        rate: 0.8,
        rate_is_fallback: false,
      },
      {
        base_currency: "USD",
        currency: "EUR",
        balance: 1000,
        balance_base: 1250,
        rate: 1,
        rate_is_fallback: false,
      },
    ]);

    render(<CurrencyExposureCard />);

    expect(screen.getByText("EUR")).toBeInTheDocument();
    expect(screen.queryByText("USD")).not.toBeInTheDocument();
    // 1250 of 3750 held: a third, in dollars.
    expect(screen.getAllByText(formatWholeCurrency(1250, "USD")).length).toBeGreaterThan(0);
    expect(screen.getByText("33%")).toBeInTheDocument();
  });

  /* THE BASE'S OWN RATE IS IN EVERY FIGURE. A euro row goes into dollars at the dollar's rate, and
     the card dated and stale-checked only the row's own currency: the euro has no entry of its own
     (the ECB never publishes the pivot), so a dollar rate nine days old drew no date and no
     warning under a figure made with it. */
  it("dates and stale-checks the base's own rate, which converts every row", () => {
    const stale = daysAgo(9);
    mockExposure(
      [
        {
          base_currency: "USD",
          currency: "USD",
          balance: 2500,
          balance_base: 2500,
          rate: 0.8,
          rate_is_fallback: false,
        },
        {
          base_currency: "USD",
          currency: "EUR",
          balance: 1000,
          balance_base: 1250,
          rate: 1,
          rate_is_fallback: false,
        },
      ],
      { USD: stale },
    );

    render(<CurrencyExposureCard />);

    expect(screen.getByText(/may be out of date/).textContent ?? "").toContain(formatDate(stale));
  });

  it("names the base's stale rate beside a fresh one of the row's own", () => {
    const stale = daysAgo(9);
    const fresh = daysAgo(0);
    mockExposure(
      [
        {
          base_currency: "USD",
          currency: "GBP",
          balance: 100,
          balance_base: 150,
          rate: 1.2,
          rate_is_fallback: false,
        },
      ],
      { USD: stale, GBP: fresh },
    );

    render(<CurrencyExposureCard />);

    const printed = screen.getByText(/may be out of date/).textContent ?? "";
    expect(printed).toContain(formatDate(stale));
    expect(printed).not.toContain(formatDate(fresh));
  });
});
