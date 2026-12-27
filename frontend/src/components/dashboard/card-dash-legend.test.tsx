/**
 * Her F13 line on a dashboard card — her answer B3 of 24 September 2026.
 *
 * One line at the foot of a card that prints a dash, saying what the dash means and spelling the
 * zero it is not, and nothing when the card prints none. A card whose only dashes are detail loses
 * the line at rest with them; a dash in the answer keeps it.
 */
import { afterEach, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import { RestModeProvider } from "@/hooks/use-rest-mode";
import { formatEur } from "@/lib/utils";
import { CardDashLegend } from "./card-states";

function mount(answer: boolean, detail: boolean) {
  // The board rests by default; "1" says so explicitly, so the test does not lean on the default.
  window.localStorage.setItem("balance.dashboard.rest", "1");
  return renderWithI18n(
    <RestModeProvider>
      <CardDashLegend answer={answer} detail={detail} />
    </RestModeProvider>,
  );
}

afterEach(() => window.localStorage.clear());

describe("CardDashLegend", () => {
  it("says what the dash means and spells the zero it is not", () => {
    const { container } = mount(true, false);
    const lines = container.querySelectorAll("[data-dash-legend]");
    expect(lines).toHaveLength(1);
    expect(lines[0]!.textContent).toContain(formatEur(0, "exact"));
  });

  it("renders nothing when the card prints no dash", () => {
    const { container } = mount(false, false);
    expect(container.querySelector("[data-dash-legend]")).toBeNull();
  });

  it("stays at rest when a dash is in the answer", () => {
    const { container } = mount(true, true);
    const line = container.querySelector("[data-dash-legend]");
    expect(line).not.toBeNull();
    expect(line!.closest("[inert]")).toBeNull();
  });

  it("leaves with the detail at rest when every dash is detail", () => {
    const { container } = mount(false, true);
    const line = container.querySelector("[data-dash-legend]");
    expect(line).not.toBeNull();
    expect(line!.closest("[inert]")).not.toBeNull();
  });
});
