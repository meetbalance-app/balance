/**
 * A stamp word wider than its block breaks at ONE place chosen for it (her answer of 24 September).
 *
 * Measured on the review stack: at a block of 110 px, AUSGESCHLOSSEN and ENREGISTREMENTS are each
 * wider than the block, so wrapping between words no longer helps. She chose the break by hand,
 * one U+00AD per word — invisible while the word fits, a hyphen only where it breaks — rather than
 * `hyphens: auto`, which depends on the browser's dictionary and can leave three letters alone on
 * the second line. One per word, not one per syllable: given several, the browser takes the last
 * that fits, and a stray tail ends up on the next line.
 *
 * The character is invisible in the message files, so this is where it is seen: a re-translation
 * that writes the word back without it turns this red.
 *
 * AND THE WORD GOES WHOLE FIRST (her second answer). Left as text, the browser breaks at the
 * U+00AD wherever the line runs out there — AUSGE- / SCHLOSSEN at 420 px, where the word fits
 * whole on the next line. So each word carrying one is rendered in its own inline-block with
 * max-width 100%: it moves to the next line as one, and breaks at its hyphen only when it is wider
 * than the block. Layout is not measured here (jsdom has none; the widths were measured on the
 * review stack); what is pinned is the box, on those words and on no others.
 */
import { afterEach, describe, expect, it } from "vitest";

import de from "@/lib/i18n/messages/de.json";
import fr from "@/lib/i18n/messages/fr.json";
import { renderWithI18n, waitFor } from "@/test/render";

import { ScopeChip } from "./scope-chip";

const SHY = "­";

describe("the stamp's long words carry her soft hyphen", () => {
  it.each([
    ["de", de.reports.builderUi.scopeLeftOut, "ausge", "schlossen"],
    ["fr", fr.reports.builderUi.scopeLeftOut, "enregistre", "ments"],
  ] as const)("%s breaks %s- / %s and nowhere else", (_locale, stamp, head, tail) => {
    const carrying = Object.values(stamp).filter((text) => text.includes(tail));
    expect(carrying.length).toBeGreaterThan(0);
    for (const text of carrying) {
      expect(text).toContain(`${head}${SHY}${tail}`);
      expect(text.split(SHY)).toHaveLength(2);
    }
  });
});

describe("a word with a soft hyphen is its own box", () => {
  afterEach(() => window.localStorage.removeItem("balance.locale"));

  it("boxes AUSGESCHLOSSEN and leaves every other word plain text", async () => {
    window.localStorage.setItem("balance.locale", "de");
    const scope = {
      name: "cashflow",
      excludes_internal_transfers: true,
      excludes_duplicates: true,
      excludes_own_counterparties: true,
      excludes_cashflow_excluded_categories: true,
      restricts_accounts: true,
    };
    const { container } = renderWithI18n(
      <ScopeChip scope={scope} leftOut={{ categories: true, single_bookings: true }} />,
    );
    const chip = () => container.querySelector("[data-scope-chip]");
    await waitFor(() => expect(chip()?.textContent).toContain(SHY));

    expect(chip()?.textContent).toBe(
      `${de.reports.builderUi.scope.cashflow}\u00a0· ${de.reports.builderUi.scopeLeftOut.both}`,
    );
    const boxes = [...(chip()?.querySelectorAll("span") ?? [])];
    expect(boxes.map((b) => b.textContent)).toEqual([`ausge${SHY}schlossen`]);
    expect(boxes[0]?.className).toBe("inline-block max-w-full");
  });
});
