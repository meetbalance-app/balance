"use client";

/**
 * HER C2 — the category picker, and the surface where the work actually happens.
 *
 * This is where each category decision is made. What it replaced
 * was a forty-row list with no search field, so every choice was a visual scan of the whole list,
 * and subcategories stood as bare words: "Overig" under Wonen and "Overig" under Vrije tijd are
 * two rows that read identically and mean different things.
 *
 * Her ranking, when something has to give (11 August):
 *   1. SEARCH BEFORE EVERYTHING — it is what skips the list, and it is not optional.
 *   2. THE PARENT WITH EVERY SUBCATEGORY — "Wonen › Woninginrichting". It is what tells two
 *      identical-looking rows apart, and it is not optional either.
 *   3. THE KEYS — up/down/enter/escape. This is the one screen where someone makes hundreds of
 *      choices in a row, and there the mouse is the slow path. Also not optional.
 *   4. Counts and "recently used" are worth having and MAY yield if they crowd the row.
 *
 * One picker on every surface is the point: the transaction drawer and the category cell both
 * open this. Two pickers that resemble each other is the thing this repository keeps cleaning up.
 */
import { useEffect, useMemo, useRef, useState } from "react";
import { Plus, Search } from "lucide-react";
import { cn, formatCount } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useCategoryName } from "@/hooks/queries/categories";
import type { CategoryRead } from "@/lib/types";
import { categoryMarkColor } from "@/lib/category-family";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";
import { writePreference } from "@/lib/reader-prefs";

/** A choosable row: a top-level category, or a child that carries its parent's name. */
export interface PickerOption {
  id: string;
  /** What is matched and read: "Wonen" or "Wonen › Woninginrichting". */
  label: string;
  /** The parent's name, for the two-part rendering. Empty for a top-level category. */
  parent: string;
  /** The parent's id, which is what a family is grouped BY. Empty for a top-level category. */
  parentId: string;
  /** The category's own name, without the parent. */
  own: string;
  depth: 0 | 1;
}

/** How many recently-chosen categories the picker keeps. Enough to be a shortcut, few enough
 *  that the list below it is still the answer to anything else. Her number, 3 September: six. */
const RECENT_MAX = 6;
const RECENT_KEY = "balance.categorize.recent";

function readRecent(): string[] {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(RECENT_KEY);
    const ids: unknown = raw ? JSON.parse(raw) : [];
    return Array.isArray(ids) ? ids.filter((x): x is string => typeof x === "string") : [];
  } catch {
    return [];
  }
}

/** Newest first, no duplicates, capped. Called on every choice made anywhere in the app. */
export function rememberRecent(id: string): void {
  if (typeof window === "undefined" || !id) return;
  try {
    const next = [id, ...readRecent().filter((x) => x !== id)].slice(0, RECENT_MAX);
    void writePreference("categorize.recent", JSON.stringify(next));
  } catch {
    /* A private-mode window without storage is not a reason to lose the picker. */
  }
}

/**
 * Flatten the category tree into her rows: a parent, then its children each carrying the parent.
 *
 * The label is what search matches, so a child is findable by its own word AND by its parent's —
 * typing "wonen" reaches Woninginrichting, which is how someone who knows the group but not the
 * leaf gets there.
 */
function buildOptions(
  categories: CategoryRead[],
  name: (id: string, fallback: string) => string,
): PickerOption[] {
  const active = categories.filter((c) => !c.is_archived);
  const byId = new Map(active.map((c) => [c.id, c]));
  const rows: PickerOption[] = [];
  const push = (c: CategoryRead) => {
    const parentRow = c.parent_id ? byId.get(c.parent_id) : undefined;
    const own = name(c.id, c.name);
    const parent = parentRow ? name(parentRow.id, parentRow.name) : "";
    rows.push({
      id: c.id,
      own,
      parent,
      parentId: parentRow ? parentRow.id : "",
      label: parent ? `${parent} › ${own}` : own,
      depth: parent ? 1 : 0,
    });
  };
  for (const c of active) {
    if (c.parent_id) continue;
    push(c);
    for (const child of active) if (child.parent_id === c.id) push(child);
  }
  // Orphans (a parent that is archived or absent) stay choosable rather than disappearing.
  for (const c of active) {
    if (c.parent_id && !byId.has(c.parent_id)) push(c);
  }
  return rows;
}

/** A parent with its children, which is what "Alle categorieen" is a list of. `kop`: the parent is
 *  one this surface may not choose, so it heads the family as a heading and not as a row. */
interface Family {
  head: PickerOption;
  kids: PickerOption[];
  kop: boolean;
}

/**
 * HER "ALLE CATEGORIEEN" (3 September): families on their TOTAL, parent first, children on their
 * own count.
 *
 * A family's place comes from parent and children together, so a parent whose transactions all sit
 * on its children does not sink beneath them — which is what the flat order did to three of the
 * eleven parents on this ledger. Inside a family the children rank on their own count, because
 * there the question is "which one of these", and the parent standing above them is what makes
 * that readable at all.
 *
 * A CHILD WHOSE PARENT THE CALLER LEFT OUT stands under that parent as a KOP — her answer C7 of
 * 25 September 2026. The envelope pickers leave out the groups (a group is where envelopes go, and
 * holds no money), and an envelope under one stood alone as "Groep › Envelop". Without a search
 * term the group now heads its envelopes and chooses nothing, and its family ranks on the
 * envelopes alone; a search still reads "Groep › Envelop", because there no kop stands above it.
 */
function familyOrder(rows: PickerOption[], count: (id: string) => number): Family[] {
  const kids = new Map<string, PickerOption[]>();
  const tops = rows.filter((o) => o.depth === 0);
  const topIds = new Set(tops.map((o) => o.id));
  const kops = new Map<string, PickerOption>();
  for (const o of rows) {
    if (o.depth === 0) continue;
    if (!topIds.has(o.parentId) && !kops.has(o.parentId))
      kops.set(o.parentId, {
        id: o.parentId,
        label: o.parent,
        own: o.parent,
        parent: "",
        parentId: "",
        depth: 0,
      });
    kids.set(o.parentId, [...(kids.get(o.parentId) ?? []), o]);
  }
  const families: Family[] = [
    ...tops.map((head) => ({ head, kids: kids.get(head.id) ?? [], kop: false })),
    ...[...kops.values()].map((head) => ({ head, kids: kids.get(head.id) ?? [], kop: true })),
  ];
  const total = (f: Family) =>
    (f.kop ? 0 : count(f.head.id)) + f.kids.reduce((sum, c) => sum + count(c.id), 0);
  families.sort((a, b) => total(b) - total(a) || a.head.label.localeCompare(b.head.label));
  for (const f of families)
    f.kids.sort((a, b) => count(b.id) - count(a.id) || a.own.localeCompare(b.own));
  return families;
}

/** One row, and how it is drawn — the three blocks do not draw alike. `i` is its place in the one
 *  flat order the arrows walk. */
interface Drawn {
  o: PickerOption;
  i: number;
  /** Her 24px, and ONLY where a parent is visible above it. */
  indent: boolean;
  /** "Wonen > " in front of the name. Falls away exactly where the group carries the parent. */
  path: boolean;
  /** Show the count even when it is 0 — F1, and only on a row that heads a family. */
  zero: boolean;
}

/** A piece of the panel: a heading, a run of flat rows, a family with a sticky parent, or a family
 *  under a kop — a parent that is no row (her answer C7). */
type Piece =
  | { kind: "heading"; key: string; text: string; divided: boolean }
  | { kind: "flat"; key: string; lines: Drawn[] }
  | { kind: "family"; key: string; head: Drawn; kids: Drawn[] }
  | { kind: "kop"; key: string; head: PickerOption; kids: Drawn[] };

/** Case- and accent-insensitive substring match, and it returns WHERE so the row can bold it. */
function matchAt(haystack: string, needle: string): number {
  const fold = (s: string) => s.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  return fold(haystack).indexOf(fold(needle));
}

/** The matched run in bold, the rest plain. Her C2 bolds the letters you typed, nothing else. */
function Marked({ text, term }: { text: string; term: string }) {
  const at = term ? matchAt(text, term) : -1;
  if (at < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, at)}
      <b className="font-bold">{text.slice(at, at + term.length)}</b>
      {text.slice(at + term.length)}
    </>
  );
}

export function CategoryCommandPicker({
  categories,
  onPick,
  onCreate,
  onClose,
  counts,
  suggestedId,
  leading,
  exclude,
  pool,
  levels,
  multiple,
  autoFocus = true,
}: {
  categories: CategoryRead[];
  /** The one choice. A picker with `multiple` reports through that instead. */
  onPick?: (id: string) => void;
  /** Create a category with the typed name, without leaving the dialog. Omit to hide the offer. */
  onCreate?: (name: string) => void;
  onClose: () => void;
  /** Transactions per category, when the caller knows them. Her rung 4: shown when available. */
  counts?: Record<string, number>;
  /** The engine's guess for THIS row: badged, and first at rest. A guess about the counterparty
   *  in front of you beats a global tally about everything. */
  suggestedId?: string;
  /** A row above the list, for what belongs to the caller rather than to the categories —
   *  the transaction cell's "hand this back to the engine". Never a category. */
  leading?: React.ReactNode;
  /** Categories this surface may not choose (the cell excludes the two system ones). */
  exclude?: readonly string[];
  /** HER ONE-ROW BLOCK — answer A1 of 24 September 2026: move money's Ready to assign, "als eigen
   *  blok van één rij bovenaan, boven Recent gebruikt, met een haarlijn eronder". A block and not
   *  a category, so no square and no count; while typing it stays only as long as the word
   *  matches, and it never lands on the recents shelf. */
  pool?: { id: string; label: string };
  /** HER GROUP PICKER — answer A2: "de kiezer, met alleen de bovenste laag". */
  levels?: "top";
  /** HER MULTI-SELECT — answer A2: the same picker with ticks. A click ticks and does not close,
   *  and every tick reaches the caller at once, so Esc and Klaar both close and keep it.
   *  `family: false` makes a parent's tick the parent alone (the owner, 24 September 2026). */
  multiple?: { chosen: readonly string[]; onChange: (ids: string[]) => void; family?: boolean };
  /** Off where the picker opens by itself, on a question nothing knows: the reader may want
   *  "I don't know" there instead (her A1 of 5 October 2026). */
  autoFocus?: boolean;
}) {
  const t = useT();
  const catName = useCategoryName();
  const [term, setTerm] = useState("");
  /* A2 · NOTHING IS ARMED UNTIL THERE IS SOMETHING TO ARM. -1 means no row is highlighted and
     no ↵ is drawn, so Enter on an untouched panel does nothing.

     Her rule: a preselection is an answer to a question, and with nothing typed there is no
     question. The panel used to arm row 0 at rest, and with the list sorted by size that row was
     the uncategorised bucket holding 1.145 transactions — one Enter filed the selection there.

     THE ENGINE'S SUGGESTION IS THE EXCEPTION, and by her own reasoning rather than against it: it
     IS an answer to a question ("what is this counterparty?"), where "the biggest category" is
     merely the top of a sorted list. A previous round deliberately put the suggestion first so
     the drawer's Enter takes it; that ruling stands. If she wants the panel cold even then, this
     is the one line to change. */
  const [active, setActive] = useState(-1);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const options = useMemo(() => {
    const all = buildOptions(categories, catName).filter((o) => !exclude?.includes(o.id));
    if (levels !== "top") return all;
    /* THE UPPER LAYER ONLY, read off the category and not off the row: buildOptions draws a child
       whose parent is archived at depth 0, and that child is still not a group. */
    const children = new Set(categories.filter((c) => c.parent_id).map((c) => c.id));
    return all.filter((o) => o.depth === 0 && !children.has(o.id));
  }, [categories, catName, exclude, levels]);
  /* "HET BLOK ALLE GROEPEN STAAT OP HET TOTAAL VAN DE FAMILIE, zoals de ouders nu staan" — so in
     the group picker a group's count is its own plus its children's, folded here before anything
     ranks on it. Every other picker takes the counts as they come. */
  const tally = useMemo(() => {
    if (levels !== "top" || !counts) return counts;
    const folded: Record<string, number> = { ...counts };
    for (const c of categories)
      if (c.parent_id && !c.is_archived)
        folded[c.parent_id] = (folded[c.parent_id] ?? 0) + (counts[c.id] ?? 0);
    return folded;
  }, [categories, counts, levels]);
  const recentIds = useMemo(() => readRecent(), []);

  /* THE COUNT DISAPPEARS WHEN IT DISTINGUISHES NOTHING — her rule, and the same one the bar's
     empty segments follow. On a fresh install every category holds zero, and sixty-eight zeroes
     beside sixty-eight names is a column of noise standing where a signal is supposed to be. With
     no counts the order falls back to alphabetical, which is at least a rule the reader can feel. */
  const ranked = useMemo(() => {
    /* The engine's guess about THIS counterparty outranks any tally about everything, so it goes
       first whatever the rest of the order is. */
    const first = (a: PickerOption, b: PickerOption) =>
      Number(b.id === suggestedId) - Number(a.id === suggestedId);
    const hasCounts = Boolean(tally && Object.values(tally).some((n) => n > 0));
    if (!hasCounts)
      return { rows: [...options].sort((a, b) => first(a, b) || a.label.localeCompare(b.label)) };
    /* THE COUNT RANKS WITHIN A BLOCK, NOT ACROSS THE LIST — her ruling of 3 September, and the
       sentence is hers because the flat sort has been put back once already on the strength of the
       comment that used to stand here.

       "Recent gebruikt" and "Beste match" are flat and they rank. "Alle categorieen" groups by
       family — families on their total, parent first, children on their own count — and that is
       the only block that draws the two levels.

       THE REASON: an indent promises a parent in view. Measured 3 September 2026, 9 of 21 children
       stood above their own parent, and the family Wonen covered rows 4 through 31 of 32 in a
       window showing nine. What the counts are still FOR is unchanged — of sixty-eight categories
       a person really uses twelve, and without a count the list is alphabetical — but that is a
       claim about a block, never about the list. */
    return {
      rows: [...options].sort(
        (a, b) =>
          first(a, b) ||
          (tally?.[b.id] ?? 0) - (tally?.[a.id] ?? 0) ||
          a.label.localeCompare(b.label),
      ),
      counts: tally,
    };
  }, [options, tally, suggestedId]);

  /* SEARCHING AND RESTING ARE TWO LISTS, not one list filtered. At rest her panel leads with what
     you last used, because the next choice is very often the previous one; while searching there
     is a single ranked list and "recently used" would be a second place to look. */
  const found = useMemo(() => {
    const q = term.trim();
    if (!q) return null;
    const hits = ranked.rows.filter((o) => matchAt(o.label, q) >= 0);
    /* THE HIT FIRST, AND WITHIN THAT THE COUNT — her order for this block, read off her own
       panel C: "woN" gives Wonen 142, then Wonen › Woninginrichting 18, then Vaste kosten › Wonen
       en hypotheek 36. The earlier match wins, which is what keeps "won" landing on Wonen and not
       on "Vaste kosten › Wonen en hypotheek"; the count only settles a tie. It is measured on the
       WHOLE label rather than on the depth, and that is what puts 18 above 36 — sorting on depth
       first ranked the two children by count and turned her order round. */
    return hits.sort(
      (a, b) =>
        matchAt(a.label, q) - matchAt(b.label, q) ||
        (ranked.counts?.[b.id] ?? 0) - (ranked.counts?.[a.id] ?? 0) ||
        a.label.localeCompare(b.label),
    );
  }, [ranked, term]);
  /* "NIEUWE CATEGORIE '…'" ONLY WHILE NO HIT IS THE TYPED NAME — her answer C7 of 25 September
     2026, her rule of 11 September again. It stood as soon as anything was typed, so typing the
     name of a row that was right there offered to make a second one. Exact apart from case, on
     the name the row reads (a child's own, without its parent). */
  const named = Boolean(found?.some((o) => o.own.toLowerCase() === term.trim().toLowerCase()));

  const recent = useMemo(
    () =>
      /* No shelf while ticking: a recent filing would stand twice, as two ticks for one id, and her
         answer A2 draws the ticking picker without it. */
      multiple
        ? []
        : recentIds
            .map((id) => ranked.rows.find((o) => o.id === id))
            .filter((o): o is PickerOption => Boolean(o))
            /* Also on the way IN: a list written before the cap moved holds whatever it held. */
            .slice(0, RECENT_MAX),
    [recentIds, ranked, multiple],
  );

  /* ONE FLAT ORDER for the keyboard, whatever the panel is showing. The arrows walk the rows a
     reader sees, in the order they see them — a separate index per section is how "down" starts
     skipping a heading in one state and not in another.

     THE PROPOSAL LEADS, ABOVE THE RECENTS. `ranked` already put it first, and then the recents
     were concatenated in FRONT of that — so with four recents the proposal rendered fifth while
     `active` starts at 0, and the row the reader's return key would take was their last-used
     category. On the workbench that only cost a click, because the proposal is also a button in
     the column; in the transaction drawer the picker IS the mechanism, so the badge said
     "suggested" four rows below the row enter would choose. A guess about THIS counterparty beats
     a tally about everything — that is the rule already written here, and it holds against the
     recents too.

     AND A RECENT NOW APPEARS TWICE — her ruling of 3 September, not a regression. It used to be
     filtered out of the list below so the arrows would not walk it twice, and that is defensible
     while the list below is flat. It stops being defensible once that list is grouped by family
     and ordered on each family's TOTAL: lifting a child out of its family leaves the family ranked
     on a sum it no longer shows. "Alle categorieen" is the complete list and the two blocks above
     it are shortcuts into it. The duplicate is what that costs, it is one arrow press, and it is
     the smaller of the two prices. */
  const suggested = found ? null : (ranked.rows.find((o) => o.id === suggestedId) ?? null);
  const recentRows = found ? [] : recent.filter((o) => o.id !== suggested?.id);
  const families = found ? [] : familyOrder(options, (id) => ranked.counts?.[id] ?? 0);

  /* `rows` is that one order, and `plan` says how each of those rows is DRAWN — the flat blocks
     carry the path and no indent, the grouped block carries the indent and a sticky parent. */
  const rows: PickerOption[] = [];
  const plan: Piece[] = [];
  const take = (o: PickerOption, indent: boolean, zero: boolean): Drawn => {
    rows.push(o);
    return { o, i: rows.length - 1, indent, path: !indent, zero };
  };
  const heading = (key: string, text: string) =>
    plan.push({ kind: "heading", key, text, divided: plan.length > 0 });
  /* HER ONE-ROW BLOCK (answer A1) leads whatever else the panel shows, and while typing only as
     long as the word matches. The heading after it draws the hairline under it, because every
     heading that is not the first is divided. */
  const poolRow: PickerOption | null =
    pool && (!term.trim() || matchAt(pool.label, term.trim()) >= 0)
      ? { id: pool.id, label: pool.label, own: pool.label, parent: "", parentId: "", depth: 0 }
      : null;
  if (poolRow) plan.push({ kind: "flat", key: "pool", lines: [take(poolRow, false, false)] });
  if (found) {
    /* Under the pool row alone, an empty "best match" would be a heading over nothing. */
    if (found.length || !poolRow) {
      heading("h-found", t("categorize.pickerBestMatch"));
      plan.push({ kind: "flat", key: "found", lines: found.map((o) => take(o, false, false)) });
    }
  } else if (levels === "top") {
    /* HER GROUP PICKER (answer A2): one level, so no indent and no sticky parent, and no "recently
       used" — one block on the family total, the order the parents already stand in. */
    heading("h-groups", t("categorize.pickerAllGroups"));
    plan.push({
      kind: "flat",
      key: "groups",
      lines: families.map((family) => take(family.head, false, true)),
    });
  } else {
    if (suggested) {
      heading("h-suggested", t("categorize.pickerSuggested"));
      plan.push({ kind: "flat", key: "suggested", lines: [take(suggested, false, false)] });
    }
    if (recentRows.length) {
      heading("h-recent", t("categorize.pickerRecent"));
      plan.push({
        kind: "flat",
        key: "recent",
        lines: recentRows.map((o) => take(o, false, false)),
      });
    }
    heading("h-all", t("categorize.pickerAll"));
    for (const family of families) {
      /* A kop is no row, so it is not taken into the one order the arrows walk. */
      if (family.kop) {
        plan.push({
          kind: "kop",
          key: `kop-${family.head.id}`,
          head: family.head,
          kids: family.kids.map((o) => take(o, true, false)),
        });
        continue;
      }
      plan.push({
        kind: "family",
        key: `family-${family.head.id}`,
        /* F1 — a parent shows its own count even at 0. In a grouped list that number reads as
           "how much is in here" and not as a rank, which is the whole reason it may be 0. */
        head: take(family.head, false, true),
        kids: family.kids.map((o) => take(o, true, false)),
      });
    }
  }

  useEffect(() => setActive(term.trim() || suggested ? 0 : -1), [term, suggested]);
  useEffect(() => {
    if (autoFocus) inputRef.current?.focus();
  }, [autoFocus]);
  /* Keep the active row in view. Selecting with the keyboard past the fold is otherwise a list
     that scrolls only when the pointer touches it. */
  useEffect(() => {
    listRef.current?.querySelector('[data-active="true"]')?.scrollIntoView({ block: "nearest" });
  }, [active]);

  /* A PARENT'S TICK IS ITS WHOLE FAMILY — answer A2, point 2 — and a family that is only partly on
     shows the half state on its parent. The family is what this picker draws under the parent, so
     a child the caller left out is never ticked behind the reader's back. A caller that passes
     `family: false` gets the parent alone, and its children are ticked one by one. */
  const familyOf = (id: string): string[] =>
    multiple?.family === false
      ? [id]
      : [id, ...options.filter((o) => o.parentId === id).map((o) => o.id)];
  const stateOf = (id: string): boolean | "mixed" => {
    const family = familyOf(id);
    const on = family.filter((x) => multiple?.chosen.includes(x)).length;
    return on === 0 ? false : on === family.length ? true : "mixed";
  };
  const tick = (id: string) => {
    if (!multiple) return;
    const family = familyOf(id);
    const next = new Set(multiple.chosen);
    const whole = family.every((x) => next.has(x));
    for (const x of family) {
      if (whole) next.delete(x);
      else next.add(x);
    }
    multiple.onChange([...next]);
  };

  const choose = (id: string) => {
    /* A tick is not a filing: a filter chosen here does not move the recents shelf. */
    if (multiple) {
      tick(id);
      return;
    }
    /* The pool row is a block and not a category, so it has no place on the recents shelf. */
    if (id !== pool?.id) rememberRecent(id);
    onPick?.(id);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (!rows.length) return;
      /* From "nothing armed", down goes to the first row and up to the last — arithmetic on -1
         would otherwise land the reader one short of the end. */
      setActive((i) =>
        i < 0
          ? e.key === "ArrowDown"
            ? 0
            : rows.length - 1
          : (i + (e.key === "ArrowDown" ? 1 : rows.length - 1)) % rows.length,
      );
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      const row = rows[active];
      if (row) choose(row.id);
      /* Enter on a search that matched nothing creates the category you typed — the one keystroke
         that used to be a trip to the settings screen. */
      else if (onCreate && term.trim()) onCreate(term.trim());
      return;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      onClose();
    }
  };

  /* A RENDER FUNCTION, not a component declared in the body: a component made anew on every render
     is a new type every render, so hovering a row (which re-renders to move the active mark)
     remounted every row, and a tick clicked on the row it was hovering could land on a node that
     was already gone. */
  const renderRow = ({ o, i, indent, path, zero }: Drawn, key?: string) => (
    <button
      key={key}
      type="button"
      role={multiple ? "checkbox" : undefined}
      aria-checked={multiple ? stateOf(o.id) : undefined}
      data-active={i === active ? "true" : undefined}
      onMouseEnter={() => setActive(i)}
      onClick={() => choose(o.id)}
      className={cn(
        "flex items-center gap-[10px] rounded-pill px-[10px] py-[9px] text-left transition-colors max-sm:min-h-[44px]",
        indent && !multiple && "pl-[24px]",
        i === active ? "bg-bg-elevated text-text-primary" : "text-text-secondary",
      )}
    >
      {/* HER TICK — answer A2, point 1: 16px, left of the square. A child row has no square, so the
        tick stands in a column of its own on every row, and a child's 24px indent is measured
        after the tick (4px plus the row's 10px gap is the 14px the indent adds to the inset). */}
      {multiple && <Tick state={stateOf(o.id)} />}
      {multiple && indent && <span aria-hidden className="w-[4px] flex-none" />}
      {/* THE FAMILY'S SQUARE — her zending of 14 September 2026. It stood on --h5, one tone for
        every head; it carries the head's own family now, with the hairline every categorical
        mark carries (R3b). A head her table does not know — a category you made yourself,
        Geldopname — draws the neutral, which is her rule and a question put to her. */}
      {o.depth === 0 && o.id !== pool?.id && (
        <i
          aria-hidden
          className="block h-[7px] w-[7px] flex-none rounded-[2px]"
          style={{
            background: categoryMarkColor({ id: o.id, parent_id: o.parentId || null }),
            boxShadow: CATEGORY_MARK_HAIRLINE,
          }}
        />
      )}
      <span
        className={cn("min-w-0 flex-1 truncate", o.depth === 0 ? "text-[13px]" : "text-[13px]")}
      >
        {path && o.parent && <span className="text-text-muted">{o.parent} &rsaquo; </span>}
        <Marked text={o.own} term={term.trim()} />
      </span>
      {o.id === suggestedId && (
        <span className="flex-none rounded-[5px] bg-accent-soft px-[6px] py-[1px] text-[10.5px] font-medium text-accent">
          {t("transactions.suggested")}
        </span>
      )}
      {/* F12 — a tally is a figure. The grouped number is what the eye reads in a column;
        the noun goes to the accessible name, where it costs no width. */}
      {/* THE COUNT IS WHAT YIELDS, never the name — her rung 4, read the way round it was meant.
        A badged row carries three things to the right of its label and the label is what you
        choose BY, so on that one row the tally goes: the badge already says why it is first, and
        a truncated "Vrije tijd › O…" is a row nobody can pick with confidence. */}
      {/* AND NOT WHEN IT IS ZERO. `hasCounts` asks whether ANY category has one; with sixty-eight
        categories of which twelve are used, that lit the column and then printed "0" on
        fifty-six rows. The same rule as the bar's empty segments, one level down: a figure that
        distinguishes nothing is not a figure. */}
      {o.id !== suggestedId && ranked.counts && ((ranked.counts[o.id] ?? 0) > 0 || zero) && (
        <span
          className="flex-none text-[10.5px] tabular-nums text-text-muted"
          aria-label={t("categorize.pickerCount", { count: ranked.counts?.[o.id] ?? 0 })}
        >
          {formatCount(ranked.counts?.[o.id] ?? 0)}
        </span>
      )}
      {i === active && (
        <span className="flex-none rounded-[5px] border border-border px-[6px] font-mono text-[10.5px] text-text-muted">
          {t("categorize.pickerKeyEnter")}
        </span>
      )}
    </button>
  );

  return (
    <div
      role="dialog"
      aria-label={t("categorize.pickerTitle")}
      onKeyDown={onKeyDown}
      /* NO CHROME OF ITS OWN. The ground, the hairline, the radius and the shadow of a floating
         panel are `PopoverContent`'s, decided once for every popover in the app (R26 — in dark the
         overlay ground is LIGHTER than a card, and a panel that paints its own would get that
         backwards). This is the content; the box around it is not its business. */
      className="flex flex-col overflow-hidden"
    >
      <div className="flex items-center gap-2 border-b border-border-soft px-[13px] py-[11px]">
        <Search size={13} className="flex-none text-text-muted" />
        <input
          ref={inputRef}
          type="text"
          value={term}
          onChange={(e) => setTerm(e.target.value)}
          placeholder={t("categorize.pickerSearch")}
          className="min-w-0 flex-1 border-0 bg-transparent text-[13px] text-text-primary outline-none placeholder:text-text-muted max-sm:-my-[11px] max-sm:h-[44px]"
        />
        {/* The keycaps are strings too. `esc` and the return glyph are what a reader reads off
          their own keyboard, and a locale whose keys are labelled differently has to be able to
          say so — the same reason the arrows below live in their sentence. */}
        <span className="flex-none rounded-[5px] border border-border px-[6px] font-mono text-[10.5px] text-text-muted">
          {t("categorize.pickerKeyEsc")}
        </span>
      </div>

      <div ref={listRef} className="flex max-h-[330px] flex-col overflow-y-auto p-[6px]">
        {leading && <div className="mb-[5px] border-b border-border-soft pb-[5px]">{leading}</div>}
        {rows.length === 0 ? (
          <span className="px-[10px] py-[12px] text-[11.5px] text-text-muted">
            {/* "Press enter to create it" only where Enter does create it. */}
            {t(onCreate ? "categorize.pickerNoMatch" : "categorize.pickerNoMatchPlain")}
          </span>
        ) : (
          plan.map((piece) =>
            piece.kind === "heading" ? (
              <Label key={piece.key} divided={piece.divided}>
                {piece.text}
              </Label>
            ) : piece.kind === "flat" ? (
              <div key={piece.key} className="flex flex-col">
                {piece.lines.map((line) => renderRow(line, `${line.o.id}-${line.i}`))}
              </div>
            ) : piece.kind === "kop" ? (
              <div key={piece.key} className="flex flex-col">
                {/* HER KOP — answer C7 of 25 September 2026. The group above its envelopes sticks
                  like a parent row and carries its square, but it is no row: not a button, not on
                  the arrows' route, in the muted ink of something you cannot choose. */}
                <div
                  data-kop
                  className="sticky top-0 z-[1] flex items-center gap-[10px] bg-bg-overlay px-[10px] py-[9px] text-[13px] text-text-muted"
                >
                  <i
                    aria-hidden
                    className="block h-[7px] w-[7px] flex-none rounded-[2px]"
                    style={{
                      background: categoryMarkColor({ id: piece.head.id, parent_id: null }),
                      boxShadow: CATEGORY_MARK_HAIRLINE,
                    }}
                  />
                  <span className="min-w-0 flex-1 truncate">{piece.head.own}</span>
                </div>
                {piece.kids.map((line) => renderRow(line, `${line.o.id}-${line.i}`))}
              </div>
            ) : (
              <div key={piece.key} className="flex flex-col">
                {/* THE PARENT ROW STICKS, and she calls it the condition under the indent rather
                  than a nicety: it is what makes a 24px child readable in a family of twenty-eight
                  rows seen through a window of nine. Take the sticking away and the path has to
                  come back, and then the grouping is gone. The ground is the popover's own — both
                  surfaces that mount this picker stand on `PopoverContent`, so rows scrolling
                  underneath disappear into the same colour the panel is already painted. */}
                <div className="sticky top-0 z-[1] bg-bg-overlay">{renderRow(piece.head)}</div>
                {piece.kids.map((line) => renderRow(line, `${line.o.id}-${line.i}`))}
              </div>
            ),
          )
        )}
      </div>

      <div className="flex items-center gap-[9px] border-t border-border-soft bg-bg-tint px-[13px] py-[10px]">
        {multiple ? (
          <>
            {/* HER FIXED LAST LINE — answer A2, point 3: left how many are chosen, right Wissen and
              the button Klaar. Every tick has already reached the caller, so there is nothing to
              apply and nothing to throw away. */}
            <span className="text-[11.5px] text-text-secondary">
              {t("categorize.pickerChosen", { count: multiple.chosen.length })}
            </span>
            <span className="flex-1" />
            <button
              type="button"
              onClick={() => multiple.onChange([])}
              className="text-[11.5px] text-text-secondary transition-colors hover:text-text-primary"
            >
              {t("common.clear")}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="btn-primary h-[28px] px-[12px] text-xs"
            >
              {t("common.done")}
            </button>
          </>
        ) : (
          <>
            {onCreate && term.trim() && !named ? (
              <button
                type="button"
                onClick={() => onCreate(term.trim())}
                className="flex items-center gap-[7px] text-[11.5px] text-text-primary transition-colors hover:text-accent"
              >
                <Plus size={12} />
                {t("categorize.pickerCreate", { name: term.trim() })}
              </button>
            ) : (
              <span className="text-[10.5px] text-text-muted">
                {t("categorize.pickerHintSearch")}
              </span>
            )}
            <span className="flex-1" />
            {/* The arrow glyphs live IN the string: they are part of the sentence a reader reads, and
              a locale that needs them the other way round has to be able to say so. */}
            <span className="flex-none font-mono text-[10.5px] text-text-muted">
              {t("categorize.pickerHintKeys")}
            </span>
          </>
        )}
      </div>
    </div>
  );
}

/** A section heading in the panel. `divided` draws her hairline between two blocks.
 *
 * THE RULE RUNS THE FULL WIDTH, and that is her ruling of 3 September rather than a detail.
 * "Recent gebruikt" is a SHELF, not a selection out of the list below it — the same category
 * appears on the shelf and again in its family, deliberately, because lifting it out of the
 * catalogue would leave that family ranked on a total it no longer shows. A shelf has to read as
 * a separate place, and it gets that from its heading plus one line across the whole picker.
 *
 * NOT FROM A GROUND OF ITS OWN, and she measured why: against `--card2` the two free fills reach
 * only 1.06 (`--overlay`) and 1.12 (`--tint`) where R5 asks 1.28 — measured in dark, where it is
 * tightest. `--card2` is the ACTIVE ROW, in both blocks, because active is one role and takes one
 * ground; a shelf ground would sit under it exactly where the shelf earns its keep, at step 1 of
 * the arrow route. `--tint` is already the sticky parent. A line costs no ground and survives both
 * themes.
 *
 * The negative margin cancels the scroll container's 6px padding so the rule reaches both edges;
 * the padding put back on top of it keeps the text on the same 10px inset as every other row. */
/** Her 16px tick, in the ink of the one tick already drawn (the report filter's): filled when on,
 *  a dash when only part of a family is on, an outline when off. */
function Tick({ state }: { state: boolean | "mixed" }) {
  return (
    <span
      aria-hidden
      className={cn(
        "flex h-[16px] w-[16px] flex-none items-center justify-center rounded-[3px] text-[10.5px] leading-none",
        state ? "bg-text-primary text-bg-surface" : "border border-border-strong",
      )}
    >
      {state === "mixed" ? "–" : state ? "✓" : ""}
    </span>
  );
}

function Label({ children, divided }: { children: React.ReactNode; divided?: boolean }) {
  return (
    <span
      className={cn(
        "label-micro px-[10px] pb-[5px] pt-[8px]",
        divided && "-mx-[6px] mt-[6px] border-t border-border-soft px-[16px] pt-[12px]",
      )}
    >
      {children}
    </span>
  );
}
