"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { onReaderPrefChange, rewriteMirror, writePreference } from "@/lib/reader-prefs";
import { GROUND_OFF_BY_DEFAULT_SINCE, STORAGE_KEY, applyGround } from "@/lib/ground";

export type CardId =
  /* ONE CARD, ONE SWITCH — her v4.28 ruling, and the reason `kpi` is gone.
   *
   * It gated TWO of her cards at once: Vermogen, which has its own head and its own answer, and
   * the Peilingenbalk under it. `cashflow` did the same to Geldstroom and Uitgavenpatroon. A
   * switch that turns off two cards is as wrong as one that turns off none — it promises
   * something other than what it does. And the old names named neither card, so the coupling
   * would have come back the moment a third surface was hung behind one of them. */
  | "net_worth"
  | "kpi_bar"
  | "safe_to_spend"
  | "cashflow"
  | "spend_pulse"
  | "budget"
  | "income_sources"
  | "forecast"
  | "goals"
  | "currency"
  | "income_trend"
  | "subscriptions"
  | "category_trend"
  | "investments"
  | "transactions";

/** The masonry is stored as this many explicit columns (the desktop/xl layout). Smaller viewports
 *  merge these down. The user drags cards between/within these columns on the dashboard. */
export const MAX_COLUMNS = 3;

export interface DashboardConfig {
  /** Cards the user explicitly turned off. Everything else is visible, so any
   *  card added in a future release shows up automatically. */
  hidden: CardId[];
  /** The masonry arrangement: one ordered list per column (length === MAX_COLUMNS). */
  columns: CardId[][];
  /**
   * Cards the reader set to COMPACT — half height, the same treatment the resting board gives
   * every card, applied to one of them.
   *
   * Not R15 coming back. R15 was an exception ON the resting state ("keep this one full while the
   * board rests"); this is the card's own size, and it holds whether the board rests or not. Four
   * cards cannot be compact at all — they carry the dashboard's answer, and half an answer is
   * none — so they never appear in this list.
   */
  compact: CardId[];
  /**
   * Whether the ground's curve is drawn behind the page.
   *
   * NOT A CARD, and it lives here anyway: this is the one dialog that decides what the board
   * looks like, and the reader who wants a plain page is the same reader who turns cards off.
   * Default OFF since v8 — the owner's decision of 13 September 2026, for a fresh install and,
   * once, for every existing reader (see `GROUND_OFF_BY_DEFAULT_SINCE`). Only the CURVE goes: the
   * two washes and the base colour stay, because switching those off as well turns the page flat
   * rather than plain.
   */
  ground: boolean;
}

/** Cards that appear in the masonry grid (drag to arrange). NB the account list is rendered by
 *  the always-on AccountsBar (coupled to the transaction table), not a toggleable masonry widget —
 *  so there is intentionally no "accounts" card here. */
export const MASONRY_CARDS: CardId[] = [
  // HER BOARD, read off the markup: three columns of three, column-major. The order is not
  // arbitrary and it is not by size — the widest column carries the three cards that talk in
  // sentences (Terugkerend, Prognose, Inkomstenbronnen), the middle one the three that talk in
  // lists, the narrowest the three that talk in a single ratio. Splitting the list into
  // contiguous thirds reproduces it exactly, so the list order IS the layout.
  "subscriptions",
  "forecast",
  "income_sources",
  "budget",
  "investments",
  "category_trend",
  "goals",
  "income_trend",
  "currency",
];

/** All card IDs in default top-to-bottom order. Add a new card here once and it
 *  appears in the customize modal automatically (visible by default). */
export const ALL_CARDS: CardId[] = [
  "net_worth",
  "kpi_bar",
  "safe_to_spend",
  "cashflow",
  "spend_pulse",
  ...MASONRY_CARDS,
  "transactions",
];

/**
 * The two ids that became four, for a config saved before it happened.
 *
 * Without this the filter below drops `kpi` as unknown and both halves come back visible — a
 * choice the reader made, undone in silence. Version-gated, because after the split a config
 * that hides only `cashflow` means exactly that, and re-expanding it would switch off a card
 * nobody switched off.
 */
const SPLIT_IN_V5: Record<string, CardId[]> = {
  kpi: ["net_worth", "kpi_bar"],
  cashflow: ["cashflow", "spend_pulse"],
};

const isMasonryCard = (id: unknown): id is CardId => MASONRY_CARDS.includes(id as CardId);

/** Split an ordered list into N columns by a fixed, height-independent rule (contiguous chunks),
 *  preserving the top-to-bottom-then-next-column reading order. */
function splitIntoColumns(items: CardId[], n: number): CardId[][] {
  const cols: CardId[][] = Array.from({ length: n }, () => []);
  if (n <= 1) return [items];
  const per = Math.ceil(items.length / n);
  items.forEach((id, i) => cols[Math.min(n - 1, Math.floor(i / per))]!.push(id));
  return cols;
}

/** Merge the canonical MAX_COLUMNS layout down to `target` columns (for narrower viewports),
 *  keeping reading order: flatten column-major, then re-split. */
export function mergeColumns(columns: CardId[][], target: number): CardId[][] {
  if (target >= columns.length) return columns;
  return splitIntoColumns(columns.flat(), target);
}

/**
 * HER COLUMNS, written out rather than divided.
 *
 * Contiguous thirds of MASONRY_CARDS reproduce this exactly while there are nine, and did until an
 * assistant card briefly made it ten. It is stated rather than derived because the DIVISION is not
 * what carries her meaning — sentences, lists, ratios — and a tenth card of any kind would silently
 * move two of them into a column that means something else.
 */
const DEFAULT_COLUMNS: CardId[][] = [
  ["subscriptions", "forecast", "income_sources"],
  ["budget", "investments", "category_trend"],
  ["goals", "income_trend", "currency"],
];

function defaultColumns(): CardId[][] {
  return DEFAULT_COLUMNS.map((col) => [...col]);
}

/**
 * THE FOUR THAT CANNOT BE HALVED — her K2. Vermogen, Veilig om uit te geven, Geldstroom and
 * Transacties carry the answer the dashboard exists to give; the others are reference you read
 * rather than act on. A row for one of these shows the words "altijd vol" where the others show
 * the size button: the place stays filled, so the column does not look crooked and nobody hunts
 * for a control that was never there.
 */
export const ALWAYS_FULL: CardId[] = ["net_worth", "safe_to_spend", "cashflow", "transactions"];

/**
 * THE TOP BAND — the five cards above Transacties, and the three that never get the ⋯ menu.
 *
 * Her ruling: these carry the board's ANSWER, and they are turned on and off in the cards modal
 * and nowhere else. So they take no card menu, which is what makes the ⋯ mean one thing on every
 * card that has one.
 *
 * DERIVED, NOT LISTED, because she asked for a class rather than five names: a card that later
 * joins this band should be covered without anyone re-reading this rule. The structure already
 * encodes it — `ALL_CARDS` is literally `[the band] + MASONRY_CARDS + [transactions]` — so a new
 * band card is added to the head of that array and is caught, while a new masonry card enters via
 * `MASONRY_CARDS` and is excluded. `BELOW_BAND` names the one exception once instead of naming
 * the five members five times.
 *
 * WHY NOT HER OWN TEST. She proposed `band === "vol"` in `kaarten.json`, plus Vermogen and
 * Veilig. That yields SIX, not five: `band` is documented in her own file as a TYPE SCALE
 * ("vol = 17/20/14 met glyph 14"), not a position, so Transacties is `"vol"` because it is
 * full-width — and Transacties sits BELOW the band in her own ijkpunt. Her rule and her list
 * disagree by exactly that card; the list is the one that matches her drawing.
 *
 * Its one blind spot, stated so it can be found: a future card appended to the TAIL of
 * `ALL_CARDS` beside `transactions` would be neither masonry nor band, and this would claim it.
 * Add it to `BELOW_BAND` at the same time.
 */
const BELOW_BAND: CardId[] = ["transactions"];

const TOP_BAND_CARDS: CardId[] = ALL_CARDS.filter(
  (id) => !MASONRY_CARDS.includes(id) && !BELOW_BAND.includes(id),
);

/** Does this card sit in the top band, and therefore carry no card menu? */
export function isTopBand(id: CardId): boolean {
  return TOP_BAND_CARDS.includes(id);
}

/** Reference you do not act on, so it does not need full height to be useful — her K3. */
const DEFAULT_COMPACT: CardId[] = ["investments", "income_sources", "income_trend"];

const DEFAULT_CONFIG: DashboardConfig = {
  hidden: [],
  columns: defaultColumns(),
  compact: [...DEFAULT_COMPACT],
  ground: false,
};

/* The key lives in `lib/ground.ts`, which carries no `"use client"` directive, because the
   no-flash script in `app/layout.tsx` is rendered by a SERVER component and cannot read a value
   out of this module — it would get a client reference and interpolate `undefined`. Imported
   here, not re-exported: a re-export nothing reads is dead the day it is written. */

/**
 * 4 — the v4 board. Bumping this is not bookkeeping; it is the only thing that can tell a saved
 * arrangement apart from a stale one.
 *
 * v4 did three things at once to the card set: it DROPPED `networth_trend` (the series moved
 * inside the KPI band, kpi-hero.tsx:33) and `upcoming_calendar` (absorbed into Terugkerend and
 * Veilig om uit te geven), and it REORDERED the remaining nine into her column-major layout,
 * where a column now means something — sentences, lists, ratios.
 *
 * Left at 3, every existing install would have kept a v3 arrangement that `sanitizeColumns`
 * merely filters the two dead ids out of: a board of seven or eight cards in the old order, in
 * columns whose meaning no longer holds, indistinguishable from a board the reader arranged. And
 * that filtering path — unknown ids, duplicates, re-appending — had zero test coverage while
 * being the code that every existing user was about to run exactly once (issue #268).
 */
const CONFIG_VERSION = 8;

/**
 * 8 turns the ground's curve OFF, once, for everyone — the owner's decision of 13 September 2026.
 * The field itself is unchanged; what changes is what a stored `true` from before this version
 * means. Nobody chose it: v7 wrote `ground: true` into every board on its first load, so reading
 * it as a choice would keep the curve on for exactly the readers who never opened the switch.
 * The rule sits in `lib/ground.ts` because the no-flash script has to apply it too.
 *
 * 7 adds `compact`, the card's own size. A board saved before it takes the three defaults, which
 * is the same answer a fresh install gets — there is nothing older to carry forward, and leaving
 * the field empty would silently hand every reader a full-height board she did not choose.
 *
 * 6 drops `keepFull` — R15's per-card exception on the resting state, which R17 replaced with one
 * state for the whole board. Nothing to migrate, only a field to stop writing.
 *
 * 5 splits two switches into four (see SPLIT_IN_V5) and touches nothing about the arrangement,
 * so it must NOT take the layout with it. The reset above belongs to 4 and only to 4; tying it
 * to "any older version" would have thrown away every reader's board for a change that never
 * reached the masonry.
 */
const LAYOUT_RESET_BEFORE = 4;

/** Build a valid MAX_COLUMNS layout: keep saved columns (or migrate a flat v2 order), drop unknown
 *  ids and duplicates, then append any masonry card still missing to the shortest column — so a
 *  newly added widget shows up and a removed one never lingers. */
function sanitizeColumns(savedColumns: unknown, savedOrder: unknown): CardId[][] {
  let base: CardId[][];
  if (Array.isArray(savedColumns) && savedColumns.length === MAX_COLUMNS) {
    base = savedColumns.map((c) =>
      Array.isArray(c) ? (c as unknown[]).filter(isMasonryCard) : [],
    );
  } else {
    const order = Array.isArray(savedOrder)
      ? (savedOrder as unknown[]).filter(isMasonryCard)
      : [...MASONRY_CARDS];
    base = splitIntoColumns(order, MAX_COLUMNS);
  }
  const seen = new Set<CardId>();
  const cols = base.map((col) => col.filter((id) => (seen.has(id) ? false : (seen.add(id), true))));
  for (const id of MASONRY_CARDS) {
    if (seen.has(id)) continue;
    let shortest = 0;
    for (let i = 1; i < cols.length; i++)
      if (cols[i]!.length < cols[shortest]!.length) shortest = i;
    cols[shortest]!.push(id);
    seen.add(id);
  }
  return cols;
}

/** The config plus whether it had to be migrated — the caller writes the new version back, so
 *  the migration runs once rather than on every load. Exported for the migration tests: the
 *  storage shapes it has to survive are the ones no user can be asked to reproduce.
 *  @internal Test seam (#1560): the migration tests read it without mounting the hook. */
export function readConfig(): { config: DashboardConfig; migrated: boolean } {
  if (typeof window === "undefined") return { config: DEFAULT_CONFIG, migrated: false };
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    // Nothing stored is not a migration: there is nothing to write back and no reader to surprise.
    if (!raw) return { config: DEFAULT_CONFIG, migrated: false };
    const parsed = JSON.parse(raw) as {
      hidden?: unknown;
      keepFull?: unknown; // read only to be dropped — see below
      columns?: unknown;
      order?: unknown;
      version?: number;
    };
    /**
     * THE MIGRATION, and it is deliberately asymmetric: the LAYOUT is rebuilt, the CHOICES are
     * kept.
     *
     * A pre-v4 arrangement was made against a different card set and against columns that carried
     * no meaning. Carrying it forward hands the reader a board that is neither hers nor theirs —
     * her three-by-three with two holes punched in it — and nothing on screen explains why. So a
     * saved config from before this version takes the default layout.
     *
     * `hidden` survives, because that is a decision about content rather than about
     * arrangement: "I don't want to see Beleggingen" stays true across a redesign, where
     * "Prognose sits in the middle column" does not. The cost is real and stated here rather than
     * hidden: someone who dragged their board before v4 loses that arrangement once. Dragging is
     * two seconds; a board that is silently wrong is forever.
     */
    const savedVersion = typeof parsed.version === "number" ? parsed.version : 0;
    const migrating = savedVersion < CONFIG_VERSION;
    const columns =
      savedVersion < LAYOUT_RESET_BEFORE
        ? defaultColumns()
        : sanitizeColumns(parsed.columns, parsed.order);
    const expand = (list: unknown[]): unknown[] =>
      savedVersion < 5 ? list.flatMap((id) => SPLIT_IN_V5[id as string] ?? [id]) : list;
    const hidden = Array.isArray(parsed.hidden)
      ? expand(parsed.hidden as unknown[]).filter((id): id is CardId =>
          ALL_CARDS.includes(id as CardId),
        )
      : [];
    /* `keepFull` is READ AND DROPPED. It was R15 — an exception per card on the resting state —
       and R15 is gone, replaced by R17: one state for the whole board. A stored list is simply
       not carried forward; there is no field left to carry it into. */
    const compact = Array.isArray((parsed as { compact?: unknown }).compact)
      ? ((parsed as { compact: unknown[] }).compact.filter(
          (id): id is CardId =>
            ALL_CARDS.includes(id as CardId) && !ALWAYS_FULL.includes(id as CardId),
        ) as CardId[])
      : [...DEFAULT_COMPACT];
    /* ONLY A `true` WRITTEN SINCE v8 TURNS IT ON. Absent, `false`, a corrupt value, and — the
       case that matters on the update — a `true` stored under an older version all read as OFF:
       that older `true` is v7's own default, not a choice, and the one-time switch-off is what
       this version is for. */
    const ground =
      savedVersion >= GROUND_OFF_BY_DEFAULT_SINCE &&
      (parsed as { ground?: unknown }).ground === true;
    return { config: { hidden, columns, compact, ground }, migrated: migrating };
  } catch {
    // Unparseable storage takes the default and is REWRITTEN, so a corrupt blob is replaced
    // rather than re-parsed and re-discarded on every single load.
    return { config: DEFAULT_CONFIG, migrated: true };
  }
}

export function useDashboardConfig() {
  const [config, setConfig] = useState<DashboardConfig>(DEFAULT_CONFIG);

  /**
   * THE LATEST CONFIG, SO A WRITE CAN HAPPEN OUTSIDE A STATE UPDATER.
   *
   * The four setters used to compute `next` inside `setConfig((prev) => …)` and write to storage
   * in there. Two things were wrong with that. A `setState` updater must be pure — React may call
   * it twice — so a `localStorage.setItem` in it is a side effect on a function with no promise of
   * running once. And an updater cannot hand anything back to the caller, which is why every
   * write outcome was thrown away: the setter returned `undefined` whether storage took the value
   * or refused it. A ref that mirrors the state keeps the reads fresh without that.
   */
  const latest = useRef(config);
  latest.current = config;

  /* THE RECONCILE HAS TO REACH THE SCREEN. `syncReaderPrefs` rewrites the mirror when the server
     disagrees; without this the board would keep showing what this browser had until the next
     reload — the reader would open their laptop, see the default, and only get their own board
     after refreshing. Re-reads through `readConfig` so the stored shape is migrated the same way
     it is on a cold start. */
  useEffect(
    () =>
      onReaderPrefChange((key) => {
        if (key !== "dashboard.config") return;
        const next = readConfig().config;
        setConfig(next);
        // The curve too, and this is the half the first build missed. `applyGround` lived only in
        // `persist`, so a board that arrived from the SERVER — a second browser, or this one
        // reconciling after the no-flash script had already read a stale mirror — moved every
        // card and left the ground alone. Measured on the review instance: the page painted the
        // curve while React's own config said it was off, so the first press of the switch turned
        // it back ON.
        applyGround(next.ground);
      }),
    [],
  );

  useEffect(() => {
    const { config: stored, migrated } = readConfig();
    setConfig(stored);
    // Same reason as above, for the cold start: the script before the first paint reads the mirror
    // and can only ever be as right as the mirror was. This is the correction, and it is a no-op
    // whenever the two already agree.
    applyGround(stored.ground);
    if (!migrated) return;
    // Idempotent, so a failed write only means it runs again next load rather than the reader
    // seeing something different. THE MIRROR ONLY, and that is the difference between a
    // migration and a choice: this blob is what the mirror held before the reconcile, re-encoded.
    // Sent to the server it would land over whatever the reader chose since on another device —
    // v8 was the first version bump after the server existed, and it did exactly that. Every
    // reader migrates on read, so the server's copy needs no rewriting; the reader's next choice
    // writes the current version to both sides through `persist`.
    rewriteMirror("dashboard.config", JSON.stringify({ ...stored, version: CONFIG_VERSION }));
  }, []);

  /**
   * Move to `next` and SAY whether it will survive a reload.
   *
   * The state advances either way — refusing the change on screen because storage is full would
   * be a second, worse surprise — but the boolean travels, and the caller uses it to say so.
   *
   * IT IS A PROMISE BECAUSE THE ANSWER MOVED. The board is a reader-level choice now, so it goes
   * to the server as well as to this browser's mirror, and it survives if EITHER took it
   * (`writePreference`). A private window used to mean the change was lost and the Undo bar said
   * "{card} hidden" anyway; now it means a slower first paint and nothing else.
   */
  const persist = useCallback((next: DashboardConfig): Promise<boolean> => {
    setConfig(next);
    // The curve is painted by `body`, behind every screen, so it is switched on the document
    // rather than rendered — and here rather than in the dialog, so a reset carries it too.
    applyGround(next.ground);
    return writePreference(
      "dashboard.config",
      JSON.stringify({ ...next, version: CONFIG_VERSION }),
    );
  }, []);

  const setVisible = useCallback(
    (id: CardId, visible: boolean): Promise<boolean> => {
      const prev = latest.current;
      const hidden = visible
        ? prev.hidden.filter((v) => v !== id)
        : prev.hidden.includes(id)
          ? prev.hidden
          : [...prev.hidden, id];
      return persist({ ...prev, hidden });
    },
    [persist],
  );

  /** Her K1: one button per row that shows the current size and swaps it. */
  const setCompact = useCallback(
    (id: CardId, compact: boolean): Promise<boolean> => {
      const prev = latest.current;
      // A card that cannot be halved never enters the list, whatever a caller asks for. Nothing
      // changed, so nothing was written — and `true` is the honest answer: there is no unsaved
      // change sitting on the screen.
      if (compact && ALWAYS_FULL.includes(id)) return Promise.resolve(true);
      const list = compact
        ? prev.compact.includes(id)
          ? prev.compact
          : [...prev.compact, id]
        : prev.compact.filter((v) => v !== id);
      return persist({ ...prev, compact: list });
    },
    [persist],
  );

  /** Persist a new masonry arrangement (after a drag). */
  const setColumns = useCallback(
    (columns: CardId[][]): Promise<boolean> => persist({ ...latest.current, columns }),
    [persist],
  );

  /** Draw the ground's curve, or do not. Applied to the document as well as stored, so the page
   *  behind the open dialog changes under the switch rather than on the next load. */
  const setGround = useCallback(
    (ground: boolean): Promise<boolean> => persist({ ...latest.current, ground }),
    [persist],
  );

  const reset = useCallback((): Promise<boolean> => {
    // Every field is listed rather than spread from a partial: a new one added later would
    // otherwise be silently dropped from state AND from storage in the same tick.
    return persist({
      hidden: [],
      columns: defaultColumns(),
      compact: [...DEFAULT_COMPACT],
      ground: false,
    });
  }, [persist]);

  /**
   * K9 · whether there is anything to restore. A reset button that resets nothing is not a
   * button, so the head only draws it when the board differs from the default in one of the
   * three things this dialog can change.
   */
  const isDefault =
    config.hidden.length === 0 &&
    JSON.stringify(config.columns) === JSON.stringify(defaultColumns()) &&
    [...config.compact].sort().join() === [...DEFAULT_COMPACT].sort().join() &&
    !config.ground;

  const isVisible = useCallback((id: CardId) => !config.hidden.includes(id), [config]);

  /* `restore` is `persist` under the name of its only job: putting a whole config back after a
     reset. Reset replaces three things at once, so its Undo cannot be expressed with the
     per-card setters — and an action that cannot be taken back is exactly the "silent
     disappearance" the toast rule was written against, at the largest size this dialog has. */
  return {
    config,
    setVisible,
    setCompact,
    setColumns,
    setGround,
    reset,
    restore: persist,
    isVisible,
    isDefault,
  };
}
