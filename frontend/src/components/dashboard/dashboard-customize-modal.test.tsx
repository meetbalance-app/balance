import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import * as investmentQueries from "@/hooks/queries/investments";
import { MASONRY_CARDS, type DashboardConfig } from "@/hooks/use-dashboard-config";
import type { CurrencyExposure } from "@/lib/types";

import { DashboardCustomizeModal } from "./dashboard-customize-modal";

vi.mock("@/hooks/use-api", () => ({ useCurrencyExposure: vi.fn() }));
vi.mock("@/hooks/queries/investments", () => ({ useInvestments: vi.fn() }));

const DORMANT = "appears as soon as you have an account in a foreign currency";

const config: DashboardConfig = {
  hidden: [],
  columns: [MASONRY_CARDS.slice(0, 3), MASONRY_CARDS.slice(3, 6), MASONRY_CARDS.slice(6)],
  compact: [],
  ground: false,
};

function row(base: string, currency: string, balance: number): CurrencyExposure {
  return {
    base_currency: base,
    currency,
    balance,
    balance_base: balance,
    rate: 1,
    rate_is_fallback: false,
  };
}

function renderWith(rows: CurrencyExposure[]) {
  vi.mocked(useApi.useCurrencyExposure).mockReturnValue({
    data: rows,
  } as unknown as ReturnType<typeof useApi.useCurrencyExposure>);
  vi.mocked(investmentQueries.useInvestments).mockReturnValue({
    data: [],
  } as unknown as ReturnType<typeof investmentQueries.useInvestments>);
  render(
    <DashboardCustomizeModal
      open
      config={config}
      onSetVisible={vi.fn()}
      onSetCompact={vi.fn()}
      onSetGround={vi.fn()}
      isDefault
      onReset={vi.fn()}
      onClose={vi.fn()}
    />,
  );
}

/* THE MODAL EXPLAINS THE CARD, so the two must agree on when the card exists (#1849). The
   currency card leaves the board when nothing is held outside the base; this list said "foreign"
   for anything that was not "EUR", so on a dollar installation holding only dollars the card was
   gone while its row here stood as an active switch with no reason beside it. */
describe("DashboardCustomizeModal: the currency row", () => {
  it("is asleep for a dollar household on a dollar base, as the card is absent", () => {
    renderWith([row("USD", "USD", 2500)]);

    expect(screen.getByText(DORMANT)).toBeInTheDocument();
  });

  it("wakes on a dollar base once euros are held, as the card then draws", () => {
    renderWith([row("USD", "USD", 2500), row("USD", "EUR", 1000)]);

    expect(screen.queryByText(DORMANT)).not.toBeInTheDocument();
  });

  it("is asleep for a euro household on a euro base, as it always was", () => {
    renderWith([row("EUR", "EUR", 2500)]);

    expect(screen.getByText(DORMANT)).toBeInTheDocument();
  });
});
