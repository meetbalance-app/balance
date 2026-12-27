/**
 * A CARD WITHOUT DATA STARTS COMPACT — her form (3) for #764, 20 September 2026.
 *
 * All fifteen cards stay on for a fresh install (`DEFAULT_CONFIG.hidden = []` is untouched), and a
 * card that has nothing yet takes the compact geometry: the same `data-compact` the reader's own
 * preference stamps, so the CSS half is one set of declarations. Three things are measured here,
 * each a sentence of her answer: an empty card is compact; a card with data is not; a card the
 * reader set compact stays compact whatever it holds — "de voorkeur wint van de toestand". And
 * the state is a state: it is announced by `CardEmpty` while it is mounted and leaves with it,
 * so nothing is written anywhere.
 */
import { act } from "react";
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import { CardEmpty } from "./card-states";
import { DashboardMasonryBoard } from "./dashboard-masonry-board";
import type { CardId } from "@/hooks/use-dashboard-config";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const COLUMNS: CardId[][] = [["forecast"], ["goals"], ["income_sources"]];
const NOTHING_YET = "nothing yet";
const A_FIGURE = "a figure";
const NO_ROWS = "no rows on this tab";
const ALONE = "alone";

function Card({ id, empty }: { id: CardId; empty: boolean }) {
  return (
    <section className="card" data-test-card={id}>
      {empty ? <CardEmpty>{NOTHING_YET}</CardEmpty> : <p>{A_FIGURE}</p>}
    </section>
  );
}

function stampOf(id: CardId): string | null {
  const wrapper = document.getElementById(`widget-${id}`);
  if (!wrapper) throw new Error(`no wrapper for ${id} — nothing was measured`);
  return wrapper.getAttribute("data-compact");
}

function board(emptyIds: CardId[], compactIds: CardId[], columnCount: number) {
  return (
    <DashboardMasonryBoard
      columns={COLUMNS}
      columnCount={columnCount}
      isVisible={() => true}
      isCompact={(id) => compactIds.includes(id)}
      renderCard={(id) => <Card id={id} empty={emptyIds.includes(id)} />}
      onColumnsChange={() => Promise.resolve(true)}
    />
  );
}

describe.each([
  ["the full board, where cards are dragged", 3],
  ["the narrow board, read-only", 1],
])("an empty card on %s", (_name, columnCount) => {
  it("is stamped compact while it is empty, and not once it has data", async () => {
    const view = renderWithI18n(board(["forecast"], [], columnCount));
    expect(stampOf("forecast"), "empty → compact").toBe("on");
    expect(stampOf("goals"), "data → full").toBeNull();
    expect(stampOf("income_sources"), "data → full").toBeNull();

    // The day the card has data: the empty state unmounts and the stamp leaves with it.
    await act(async () => {
      view.rerender(board([], [], columnCount));
    });
    expect(stampOf("forecast"), "grown to its full form by itself").toBeNull();
    view.unmount();
  });

  it("keeps the reader's own compact whatever the card holds — the preference wins", async () => {
    const view = renderWithI18n(board(["goals"], ["goals", "income_sources"], columnCount));
    expect(stampOf("goals"), "compact by preference AND empty").toBe("on");
    expect(stampOf("income_sources"), "compact by preference, with data").toBe("on");
    await act(async () => {
      view.rerender(board([], ["goals", "income_sources"], columnCount));
    });
    expect(stampOf("goals"), "still compact once it has data — nothing was overwritten").toBe("on");
    view.unmount();
  });
});

describe("what does not count as an empty card", () => {
  it("a section of a card that has data — a tab with no rows — leaves the card full", () => {
    const view = renderWithI18n(
      <DashboardMasonryBoard
        columns={COLUMNS}
        columnCount={1}
        isVisible={() => true}
        renderCard={(id) => (
          <section className="card">
            <p>{A_FIGURE}</p>
            {id === "forecast" && <CardEmpty section>{NO_ROWS}</CardEmpty>}
          </section>
        )}
        onColumnsChange={() => Promise.resolve(true)}
      />,
    );
    expect(stampOf("forecast")).toBeNull();
    view.unmount();
  });

  it("a CardEmpty rendered outside a board marks nothing and renders as before", () => {
    const view = renderWithI18n(<CardEmpty>{ALONE}</CardEmpty>);
    expect(view.container.textContent).toBe(ALONE);
    view.unmount();
  });
});
