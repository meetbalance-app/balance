import { act, renderHook, waitFor } from "@testing-library/react";

/* The server side of a preference, switched per test. `false` is the ordinary unit-test world —
   no backend — and then the boolean these setters return is the MIRROR's answer, which is what
   the cases below were written against. `true` is the case that only exists since the board
   became a reader-level choice. */
let serverAccepts = false;
/* What the server holds, for the one case that reads it: the reconcile that brings another
   device's board into this browser. Empty in every other test, so the read changes nothing. */
let serverItems: Record<string, string> = {};
/* Every value the hook sent to the server, so a test can say that a write did NOT happen — the
   migration must never reach the server with a mirror that may be older than the board there. */
let serverWrites: string[] = [];
vi.mock("@/lib/api", () => ({
  api: {
    preferences: {
      read: () => Promise.resolve({ items: serverItems }),
      write: (_key: string, value: string) => {
        serverWrites.push(value);
        return serverAccepts
          ? Promise.resolve({ items: {} })
          : Promise.reject(new Error("offline"));
      },
    },
  },
}));
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { syncReaderPrefs } from "@/lib/reader-prefs";
import {
  MASONRY_CARDS,
  MAX_COLUMNS,
  readConfig,
  useDashboardConfig,
  type CardId,
} from "./use-dashboard-config";

/**
 * The dashboard config migration — issue #268, and the reason it was a release blocker rather
 * than a coverage gap.
 *
 * v4 dropped two card ids (`networth_trend` moved inside the KPI band, `upcoming_calendar` was
 * absorbed into two other cards) and reordered the remaining nine into her column-major layout.
 * Every existing install has a v3 blob in `localStorage` naming the dead ids, and the code that
 * decides what happens to it had no test at all — while being code that each reader runs exactly
 * once, on the load right after updating, where a wrong result is permanent and unexplained.
 *
 * These are storage shapes no one can be asked to reproduce by hand: you cannot ask a reader to
 * roll back to v3, arrange a board and update again. That is what makes them worth pinning.
 */

const STORAGE_KEY = "balance.dashboard.config";

/** A v3 blob as it exists on a real install today: the old order, both dead ids, no `keepFull`. */
const V3_STORED = {
  hidden: ["currency", "networth_trend"],
  columns: [
    ["budget", "income_sources", "forecast", "goals"],
    ["currency", "networth_trend", "income_trend", "subscriptions"],
    ["category_trend", "upcoming_calendar", "investments"],
  ],
  version: 3,
};

const store = (value: unknown) => localStorage.setItem(STORAGE_KEY, JSON.stringify(value));
const stored = () => JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "null");

beforeEach(() => {
  localStorage.clear();
  serverItems = {};
  serverWrites = [];
});

describe("migrating a pre-v4 config", () => {
  it("rebuilds the LAYOUT — a v3 arrangement is not carried into her columns", () => {
    store(V3_STORED);
    const { config, migrated } = readConfig();

    expect(migrated).toBe(true);
    // Her three-by-three, not the v3 arrangement with two holes punched in it.
    expect(config.columns.flat()).toEqual(MASONRY_CARDS);
    expect(config.columns).toHaveLength(MAX_COLUMNS);
    // Her three-by-three: sentences, lists, ratios.
    expect(config.columns.every((col) => col.length === 3)).toBe(true);
  });

  it("keeps the CHOICES — hidden survives, minus the ids that no longer exist", () => {
    store(V3_STORED);
    const { config } = readConfig();

    // "I don't want to see Valutarisico" stays true across a redesign.
    expect(config.hidden).toEqual(["currency"]);
    // `networth_trend` is gone from the type as well as the board; it must not linger in storage
    // as a hidden id, or a future card reusing the name would arrive switched off.
    expect(config.hidden).not.toContain("networth_trend");
  });

  it("gives a config written before the resting state the default keepFull, not an empty one", () => {
    store(V3_STORED);
    const { config } = readConfig();

    // R15's per-card exception is gone with R17, so a stored keepFull is read and dropped.
    expect(config).not.toHaveProperty("keepFull");
  });

  /**
   * THE GROUND'S CURVE — a setting that is not a card, and the one way it can go wrong silently.
   *
   * OFF is the default since v8 — the owner's decision of 13 September 2026, for a fresh install
   * and, once, for every existing reader. The trap is the `true` that v7 wrote into every board
   * on its first load: nobody chose it, so reading it as a choice would keep the curve on for
   * exactly the readers who never opened the switch. Only a `true` stored at v8 or later counts.
   */
  it("a stored config from before the setting existed has no curve", () => {
    store({ version: 5, hidden: [], columns: [[], [], []], compact: [] });
    expect(readConfig().config.ground).toBe(false);
  });

  it("v7's own default is switched off, once, on the update — that is what v8 is for", () => {
    store({ version: 7, hidden: [], columns: [[], [], []], compact: [], ground: true });
    const { config, migrated } = readConfig();
    expect(config.ground).toBe(false);
    expect(migrated, "and it is written back, so it runs once rather than on every load").toBe(
      true,
    );
  });

  it("a true stored since v8 survives the read — the whole point of storing it", () => {
    store({ version: 8, hidden: [], columns: [[], [], []], compact: [], ground: true });
    const { config, migrated } = readConfig();
    expect(config.ground).toBe(true);
    expect(migrated, "a v8 board is current: nothing to rewrite").toBe(false);
  });

  it("anything that is not true reads as off, including a corrupt value", () => {
    store({ version: 8, hidden: [], columns: [[], [], []], compact: [], ground: "ja" });
    expect(readConfig().config.ground).toBe(false);
  });

  /**
   * THE SECOND DEVICE, on the day of the update. This browser has nothing stored; the server still
   * holds the v7 board another browser wrote, `ground: true` and all. The reconcile copies that
   * blob into the mirror and announces it, and the hook re-reads it — through `readConfig`, so
   * the same rule applies: a v7 `true` is v7's default and the curve stays off, on the document as
   * well as in state. Without that path going through the migration, the second device would be
   * the one place the curve came back.
   */
  it("a v7 board arriving from the server is switched off the same way", async () => {
    serverItems = {
      "dashboard.config": JSON.stringify({
        hidden: [],
        columns: [[], [], []],
        compact: [],
        ground: true,
        version: 7,
      }),
    };
    const { result } = renderHook(() => useDashboardConfig());
    await act(async () => {
      await syncReaderPrefs();
    });
    expect(stored().version, "the mirror now holds the server's v7 blob").toBe(7);
    expect(result.current.config.ground).toBe(false);
    expect(document.body.dataset.grond).toBe("off");
  });

  /**
   * THE MIGRATION STAYS IN THIS BROWSER. The phone, opened in the evening with last week's v7
   * mirror, used to PUT that mirror — migrated, but otherwise last week's — over the board the
   * laptop had changed that morning: the curve turned back on, a card hidden, a column dragged,
   * all undone by a device nobody touched. v8 was the first version bump after the server
   * existed, and this is the path it opened. A migration re-encodes what is already stored; only
   * a choice travels, and the reader's next choice writes the current version to both sides.
   */
  it("writes the migrated board to the mirror and never to the server", async () => {
    store({ version: 7, hidden: ["goals"], columns: [[], [], []], compact: [], ground: true });
    renderHook(() => useDashboardConfig());
    await waitFor(() => expect(stored().version).toBe(8));
    expect(stored().ground).toBe(false);
    expect(stored().hidden, "the reader's own choices in the blob survive the re-encoding").toEqual(
      ["goals"],
    );
    expect(serverWrites, "a stale mirror must not land over another device's board").toEqual([]);
  });

  it("migrates a config with no version field at all", () => {
    // v1/v2 stored a flat `order` and no version. The old code read that order; the migration
    // does not, because the order it holds is an ordering of a card set that no longer exists.
    store({ order: ["budget", "networth_trend", "forecast"], hidden: [] });
    const { config, migrated } = readConfig();

    expect(migrated).toBe(true);
    expect(config.columns.flat()).toEqual(MASONRY_CARDS);
  });

  it("writes the new version back, so the migration runs once and not on every load", async () => {
    store(V3_STORED);
    renderHook(() => useDashboardConfig());

    await waitFor(() => expect(stored().version).toBe(8));
    expect(stored().columns.flat()).toEqual(MASONRY_CARDS);
    expect(stored().hidden).toEqual(["currency"]);

    // And on the next load it is no longer a migration — which is what stops a reader who
    // rearranges their board from having it reset again the following morning.
    expect(readConfig().migrated).toBe(false);
  });
});

describe("a config already at the current version", () => {
  const v4 = (columns: unknown, rest: Record<string, unknown> = {}) => ({
    hidden: [],
    keepFull: ["transactions"],
    columns,
    version: 4,
    ...rest,
  });
  const v6 = (columns: unknown, rest: Record<string, unknown> = {}) =>
    v4(columns, { ...rest, version: 6 });
  /** 7 added `compact`; a fixture at the current version carries it, or reading one is a
   *  migration by definition. 8 changed nothing about the shape — it switched the curve off once —
   *  so the current fixture is the v7 one at the new number. */
  const v8 = (columns: unknown, rest: Record<string, unknown> = {}) =>
    v4(columns, { compact: [], ...rest, version: 8 });

  it("keeps the reader's arrangement — this is the whole point of the version gate", () => {
    const mine = [
      ["goals", "currency", "income_trend"],
      ["subscriptions", "forecast", "income_sources"],
      ["budget", "investments", "category_trend"],
    ];
    store(v8(mine));
    const { config, migrated } = readConfig();

    expect(migrated).toBe(false);
    expect(config.columns).toEqual(mine);
  });

  it("v4 → v5 splits two switches into four WITHOUT touching the board", () => {
    // The layout reset belongs to 4 and only to 4. Tying it to "any older version" would throw
    // away every reader's arrangement for a change that never reaches the masonry.
    const mine = [
      ["goals", "currency", "income_trend"],
      ["subscriptions", "forecast", "income_sources"],
      ["budget", "investments", "category_trend"],
    ];
    store(v4(mine, { hidden: ["kpi", "budget"], keepFull: ["cashflow"] }));
    const { config, migrated } = readConfig();

    expect(migrated).toBe(true);
    expect(config.columns).toEqual(mine);
    // One switch off used to mean two cards off, so it still does — otherwise a choice the
    // reader made comes back on in silence.
    expect(config.hidden).toEqual(["net_worth", "kpi_bar", "budget"]);
  });

  it("after the split, hiding one half of a former pair leaves the other half alone", () => {
    store(v6(undefined, { hidden: ["cashflow"] }));
    const { config } = readConfig();

    expect(config.hidden).toEqual(["cashflow"]);
    expect(config.hidden).not.toContain("spend_pulse" as CardId);
  });

  it("drops an id that is not a masonry card", () => {
    store(v6([["subscriptions", "net_worth", "forecast"], ["budget"], []]));
    const { config } = readConfig();

    // `net_worth` is a real CardId but not a masonry card — it lives in the band and cannot be
    // dragged.
    expect(config.columns.flat()).not.toContain("net_worth" as CardId);
    expect(config.columns.flat()).not.toContain("networth_trend" as CardId);
  });

  it("drops a duplicate rather than rendering the same card twice", () => {
    store(v6([["forecast", "forecast"], ["budget"], []]));
    const { config } = readConfig();
    const flat = config.columns.flat();

    expect(flat.filter((id) => id === "forecast")).toHaveLength(1);
  });

  it("appends a card the saved config never heard of, to the shortest column", () => {
    // The forward case: a release that ADDS a card must not leave it off the board of anyone who
    // had already saved an arrangement.
    store(v4([["subscriptions", "forecast", "income_sources", "budget"], ["investments"], []]));
    const { config } = readConfig();

    expect(config.columns[2]!.length).toBeGreaterThan(0);
    expect(new Set(config.columns.flat())).toEqual(new Set(MASONRY_CARDS));
  });

  it("NEVER loses a widget, whatever the stored shape", () => {
    // The invariant behind all of the above, stated once against every shape that has ever been
    // written: a card may move, but it may not vanish, and it may not appear twice.
    const shapes: unknown[] = [
      V3_STORED,
      v4([[], [], []]),
      v4([["goals"], ["goals"], ["goals"]]),
      v4("not an array"),
      v4([["forecast"], "not a column", null]),
      v4([["forecast"]]), // too few columns -> falls back to the order path
      { order: [], version: 4 },
      {},
    ];

    for (const shape of shapes) {
      localStorage.clear();
      store(shape);
      const flat = readConfig().config.columns.flat();
      expect(new Set(flat), `lost a card for ${JSON.stringify(shape).slice(0, 60)}`).toEqual(
        new Set(MASONRY_CARDS),
      );
      expect(flat, `duplicated a card for ${JSON.stringify(shape).slice(0, 60)}`).toHaveLength(
        MASONRY_CARDS.length,
      );
    }
  });

  it("drops a stored keepFull rather than carrying R15 forward", () => {
    // The whole field is gone: one resting state for the board, no exception per card. A config
    // that still names one is read and the field simply does not survive into the result.
    store(v4([[], [], []], { keepFull: ["transactions", "cashflow"] }));
    expect(readConfig().config).not.toHaveProperty("keepFull");
  });
});

describe("storage that cannot be read", () => {
  it("takes the default when nothing is stored, and writes nothing", () => {
    const { config, migrated } = readConfig();

    expect(migrated).toBe(false);
    expect(config.columns.flat()).toEqual(MASONRY_CARDS);
    expect(localStorage.getItem(STORAGE_KEY)).toBeNull();
  });

  it("replaces an unparseable blob instead of re-reading it forever", async () => {
    localStorage.setItem(STORAGE_KEY, "{not json");
    expect(readConfig().migrated).toBe(true);

    renderHook(() => useDashboardConfig());
    await waitFor(() => expect(stored()?.version).toBe(8));
  });
});

describe("the card's own size (K1–K3)", () => {
  it("a board saved before 7 takes the three defaults rather than an empty list", () => {
    store({
      hidden: ["goals"],
      columns: [
        ["subscriptions", "forecast", "income_sources"],
        ["budget", "investments", "category_trend"],
        ["goals", "income_trend", "currency"],
      ],
      version: 6,
    });
    const { config, migrated } = readConfig();

    expect(migrated).toBe(true);
    // Reference you do not act on — her K3. An empty list would silently hand every existing
    // reader a full-height board they never chose.
    expect([...config.compact].sort()).toEqual(["income_sources", "income_trend", "investments"]);
    expect(config.hidden).toEqual(["goals"]);
  });

  it("refuses a card that carries the answer, however it got into storage", () => {
    store({
      hidden: [],
      columns: [
        ["subscriptions", "forecast", "income_sources"],
        ["budget", "investments", "category_trend"],
        ["goals", "income_trend", "currency"],
      ],
      compact: ["net_worth", "cashflow", "investments"],
      version: 7,
    });
    const { config } = readConfig();

    // K2: the four that cannot be halved never enter the list, so nothing downstream has to
    // remember the rule a second time.
    expect(config.compact).toEqual(["investments"]);
  });
});

/**
 * STORAGE THAT CANNOT BE **WRITTEN** — the case the whole frontend had no test for.
 *
 * The block above is named "storage that cannot be read", and reading is all it exercised: an
 * empty store and an unparseable blob. Nothing anywhere in the app ever made `setItem` throw, so
 * the four swallowing `catch` blocks in this hook were never entered by a test, and the page
 * above them showed an Undo bar reading "{card} hidden" for a change the next load would erase.
 *
 * A private window, an exhausted quota and a browser set to block site data all land here. The
 * rule these pin is not "the write must succeed" — it cannot — but "the hook must SAY that it
 * did not", so the sentence on screen can be true.
 */
describe("storage that cannot be written", () => {
  let setItem: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    setItem = vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("QuotaExceededError");
    });
    serverAccepts = false;
  });
  afterEach(() => {
    setItem.mockRestore();
    serverAccepts = false;
  });

  it("reports the refusal instead of swallowing it", async () => {
    const { result } = renderHook(() => useDashboardConfig());
    let said: boolean | undefined;
    await act(async () => {
      said = await result.current.setVisible("budget", false);
    });
    expect(said, "a refused write must not read as a saved one").toBe(false);
  });

  it("still makes the change on screen — the reader asked for it", async () => {
    const { result } = renderHook(() => useDashboardConfig());
    await act(async () => {
      await result.current.setVisible("budget", false);
    });
    expect(result.current.config.hidden, "the board follows the click either way").toContain(
      "budget",
    );
  });

  it("reports it on every setter, not only the one with a toast", async () => {
    const { result } = renderHook(() => useDashboardConfig());
    const said: boolean[] = [];
    await act(async () => {
      said.push(await result.current.setCompact("budget", true));
      said.push(await result.current.setColumns([["budget"], [], []]));
      said.push(await result.current.setGround(false));
      said.push(await result.current.reset());
      said.push(
        await result.current.restore({
          hidden: [],
          columns: [[], [], []],
          compact: [],
          ground: true,
        }),
      );
    });
    expect(said, "one honest setter and four silent ones is the same defect").toEqual([
      false,
      false,
      false,
      false,
      false,
    ]);
  });

  /**
   * THE CURVE IS SWITCHED ON THE DOCUMENT, NOT RENDERED, so the only way to see that the switch
   * did anything is to look at `body`. It is painted by a `body` background in globals.css —
   * behind every screen rather than only this one — and a rule reads this attribute.
   *
   * `reset` is in here for the reason the reset itself lists every field by hand: a setting left
   * out of it comes back as "restore the default layout, except this one thing", which is the
   * kind of half-restore nobody reports because it looks like they misremembered.
   */
  it("switching the curve on reaches the document, and reset takes it away again", async () => {
    const { result } = renderHook(() => useDashboardConfig());

    await act(async () => {
      await result.current.setGround(true);
    });
    expect(document.body.dataset.grond).toBe("on");
    expect(result.current.config.ground).toBe(true);
    expect(result.current.isDefault, "a board with the curve on is not the default board").toBe(
      false,
    );

    await act(async () => {
      await result.current.reset();
    });
    expect(document.body.dataset.grond).toBe("off");
    expect(result.current.config.ground).toBe(false);
  });

  it("says true when the write lands", async () => {
    setItem.mockRestore();
    const { result } = renderHook(() => useDashboardConfig());
    let said: boolean | undefined;
    await act(async () => {
      said = await result.current.setVisible("budget", false);
    });
    expect(said, "a test that cannot tell the two apart proves nothing").toBe(true);
    expect(stored().hidden).toContain("budget");
  });

  /**
   * THE ANSWER MOVED WHEN THE BOARD BECAME A READER-LEVEL CHOICE.
   *
   * Before 30 August 2026 a blocked `localStorage` meant the change was gone on the next load, so
   * the bar had to say so. Now the server holds it and the browser keeps only a mirror for the
   * first paint — so the same blocked storage costs a slower paint and nothing else, and telling
   * the reader their change was not saved would be the new false sentence.
   */
  it("survives a blocked localStorage once the server has it", async () => {
    serverAccepts = true;
    const { result } = renderHook(() => useDashboardConfig());
    let said: boolean | undefined;
    await act(async () => {
      said = await result.current.setVisible("budget", false);
    });
    expect(said, "the server took it, so the change survives the reload").toBe(true);
  });
});

describe("a size that was never applied", () => {
  it("is not reported as an unsaved change", async () => {
    const { result } = renderHook(() => useDashboardConfig());
    let said: boolean | undefined;
    await act(async () => {
      said = await result.current.setCompact("transactions", true);
    });
    expect(said).toBe(true);
    expect(result.current.config.compact).not.toContain("transactions");
  });
});
