import type { ReportTemplateConfig } from "@/lib/types";

/**
 * The sheet, as arithmetic — her `BOUWERSCHERM.md` §4, §5 and §28.
 *
 * Her §1: **what you drag IS the sheet**, at screen scale, with the page breaks visible. That makes
 * pagination a property of the canvas rather than of the exporter, and pagination is arithmetic —
 * so it lives here, pure and measurable.
 *
 * WHY THE GRID SURVIVES. Her blocks have a footprint ("volle rij of half"), not a size the reader
 * chooses, and our layout already stores `{x, y, w, h}` in twelve columns validated on both sides
 * of the wire. Twelve columns express her footprints exactly — full row 12, half 6, quarter 3 — so
 * the persisted shape needs no migration and the reader loses nothing.
 */

export const PAPER = {
  a4: { width: 794, height: 1123, label: "A4", size: "21 × 29,7 cm" },
  letter: { width: 816, height: 1056, label: "Letter", size: "21,6 × 27,9 cm" },
} as const;

export type PaperSize = keyof typeof PAPER;

/** 76px ≈ 2 cm on all four sides (§4). It is also the print margin: consumer printers keep 5–12 mm. */
export const PAPER_MARGIN = 76;

/** The grid the layout is stored in. One row is 58px with a 16px gutter — her gutter, both axes. */
export const ROW_HEIGHT = 58;
export const ROW_GAP = 16;

/**
 * The three reserved bands, in px. These are used BOTH to reserve the space and to size the drawn
 * element, so the sheet cannot promise a budget it then overruns — the defect that makes a printed
 * page break one line later than the screen said it would.
 */
/* 140, MEASURED AGAINST HER OWN HEAD RATHER THAN CHOSEN. Hers adds up to 135: a 10,5px kicker,
   6px, a 27px title on 1.15, 6px, two 12,5px description lines on 1.5, 8px, an 11,5px period line,
   16px, the rule.
   @internal Test seam (#1560): the pagination test derives page 1's room from it. */
export const REPORT_HEAD_HEIGHT = 140;

/**
 * WHAT AN EXTRA LINE IN THE HEAD COSTS, and why the head is no longer one number.
 *
 * The drawn head has no slack, so every line it grows must be reserved too, or the filter line
 * (her §23) pushes the first block ~21px down a sheet budgeted without it.
 *
 * These two numbers are the same arithmetic her 135 was: an 11,5px line on 1.5 plus its 16px of
 * air is 33, less the 12px the period line gives back when a filter line follows it, is 21; the
 * accounts line is a 10,5px label on 1.4, a 6px gap, an 11,5px line on 1.6 and 8px above, is 39.
 *
 * ONE FUNCTION, BOTH USES. `ReportHead` sizes its box from this and `paginate` reserves from it,
 * which is the rule the three bands were given in the first place — "used BOTH to reserve the
 * space and to size the drawn element, so the sheet cannot promise a budget it then overruns".
 */
/* MODULE-PRIVATE: `headHeightOf` is the only intended way in, so a caller cannot add up its own
   head height and drift from the one the pagination reserves — which is the whole point of there
   being one function. */
const HEAD_FILTER_LINE = 21;
const HEAD_ACCOUNTS_LINE = 39;

export function headHeightOf(holds?: { filterLine?: boolean; accounts?: boolean }): number {
  return (
    REPORT_HEAD_HEIGHT +
    (holds?.filterLine ? HEAD_FILTER_LINE : 0) +
    (holds?.accounts ? HEAD_ACCOUNTS_LINE : 0)
  );
}
export const RUNNING_HEAD_HEIGHT = 34;

/**
 * THE AIR BETWEEN THE HEAD AND THE FIRST BLOCK — reserved as well as drawn.
 *
 * Drawn and reserved alike. When it was drawn (`pt-[14px]`) and never reserved, `contentHeightOf`
 * promised the blocks 14px the sheet had already spent: page 1 offered 797px of a 783px band.
 *
 * 22 IS HERS. Her first block carries `margin-top:22px` under the head's rule on every sheet she
 * drew; ours drew 14.
 */
export const HEAD_GAP = 22;

/**
 * THE FOOTER IS NOT IN THE CONTENT BAND. IT STANDS IN THE BOTTOM MARGIN, AND SO DOES HERS.
 *
 * Every sheet she drew (`tekeningen/Balance - sjablonen opgemaakt.dc.html` and `- sjabloon winst
 * en verlies.dc.html`) carries `position:absolute; left:76px; right:76px; bottom:44px`, and none
 * spends content height on it. Spending its 34px here pushed five templates her table files as
 * ONE page onto a second sheet holding a single block.
 *
 * `44` IS HER OFFSET, not a rounding of ours: the rule sits 44px above the sheet's bottom edge,
 * which is 9px below the content box on A4 and leaves the last block its full band.
 */
export const FOOTER_BOTTOM = 44;

export interface LayoutSlot {
  widgetId: string;
  x: number;
  y: number;
  w: number;
  h: number;
  /**
   * WHICH ROWS OF ITS DATASET THIS SLOT DRAWS — her §5 continuation: "alleen tabellen breken,
   * tussen rijen, met herhaalde kolomkoppen, de totaalregel op het vervolg en minimaal drie rijen
   * na de breuk". A table too long for one sheet becomes several slots with the same `widgetId`,
   * one per sheet, each drawing its own window. Absent on a block that is not split.
   */
  rows?: { from: number; to: number };
  /** True on every window after the first: this sheet continues a table that began on an earlier one. */
  continued?: boolean;
  /** True on the last window — the one that closes the table, and the only one that totals it. */
  last?: boolean;
}

interface PaperRow {
  /** The `y` every slot in this row shares — the grid offset, not an index. */
  y: number;
  slots: LayoutSlot[];
  /** How tall the row is on the sheet, in px. */
  height: number;
}

export interface PaperPage {
  /** 1-based, and it is the number the footer prints. */
  number: number;
  rows: PaperRow[];
  /** How much of the sheet this page may fill, in px. */
  contentHeight: number;
  /**
   * < 1 when a single row is taller than a whole page. Her §5: a chart that does not fit moves whole
   * to the next page, and one taller than a page "schaalt mee" — it is never cut.
   */
  scale: number;
}

/** Every slot that shares a `y`, in the order the layout stores them.
 *  @internal Test seam (#1560): the test checks the grouping before any pagination. */
export function rowsOf(layout: LayoutSlot[]): PaperRow[] {
  const byY = new Map<number, LayoutSlot[]>();
  for (const slot of layout) {
    const bucket = byY.get(slot.y);
    if (bucket) bucket.push(slot);
    else byY.set(slot.y, [slot]);
  }
  return [...byY.entries()]
    .sort((a, b) => a[0] - b[0])
    .map(([y, slots]) => {
      const tallest = slots.reduce((max, slot) => Math.max(max, slot.h), 0);
      return { y, slots, height: tallest * ROW_HEIGHT + (tallest - 1) * ROW_GAP };
    });
}

/** How much room a page of this sheet has for blocks.
 *  @internal Test seam (#1560): the test pins page 1's room against a later page's. */
export function contentHeightOf(
  paper: PaperSize,
  pageNumber: number,
  /** What page 1's head actually reserves — see `headHeightOf`. Only page 1 has a full head. */
  headHeight: number = REPORT_HEAD_HEIGHT,
): number {
  const head = pageNumber === 1 ? headHeight : RUNNING_HEAD_HEIGHT;
  /* NO FOOTER TERM — it stands in the margin (see `FOOTER_BOTTOM`), as every sheet she drew
     does. Subtracting it here is what made five of her one-page reports two pages long. */
  return PAPER[paper].height - 2 * PAPER_MARGIN - head - HEAD_GAP;
}

/**
 * Which blocks land on which sheet.
 *
 * A row is never split: her §5 lets only TABLES break, between rows and with repeated column
 * headers, and that is a property of the block's own body rather than of the page. Everything else
 * moves whole. A row taller than a page gets a page of its own and a scale, because the one thing
 * a sheet may never do is cut a figure in half.
 */
export function paginate(
  layout: LayoutSlot[],
  paper: PaperSize = "a4",
  assigned?: string[][],
  headHeight: number = REPORT_HEAD_HEIGHT,
): PaperPage[] {
  /* AN EXPLICIT PAGE ASSIGNMENT WINS OVER THE FLOW (§21). Pages are derived from the flow until
     somebody manages them — inserts one, duplicates one, empties one — and from that moment the
     reader's arrangement is the truth. An empty page can only exist here: a flow has no way to say
     "a sheet with nothing on it", and her §21 needs one ("op het canvas staat hij er met een
     gestippelde rand"). */
  if (assigned && assigned.length > 0) {
    const byId = new Map(layout.map((slot) => [slot.widgetId, slot]));
    return assigned.map((ids, index) => {
      const slots = ids
        .map((id) => byId.get(id))
        .filter((slot): slot is LayoutSlot => Boolean(slot));
      const contentHeight = contentHeightOf(paper, index + 1, headHeight);
      const rows = rowsOf(slots);
      const used = rows.reduce((total, row, at) => total + row.height + (at ? ROW_GAP : 0), 0);
      return {
        number: index + 1,
        rows,
        contentHeight,
        // Same refusal to cut as the flow: too much for one sheet is shrunk, never clipped.
        scale: used > contentHeight && used > 0 ? contentHeight / used : 1,
      };
    });
  }

  const rows = rowsOf(layout);
  const pages: PaperPage[] = [];

  let current: PaperPage = {
    number: 1,
    rows: [],
    contentHeight: contentHeightOf(paper, 1, headHeight),
    scale: 1,
  };
  let used = 0;

  for (const row of rows) {
    const fitsAlone = row.height <= current.contentHeight;
    const fitsHere =
      used + (current.rows.length ? ROW_GAP : 0) + row.height <= current.contentHeight;

    if (!fitsHere && current.rows.length > 0) {
      pages.push(current);
      const number = pages.length + 1;
      current = {
        number,
        rows: [],
        contentHeight: contentHeightOf(paper, number, headHeight),
        scale: 1,
      };
      used = 0;
    }

    current.rows.push(row);
    used += (current.rows.length > 1 ? ROW_GAP : 0) + row.height;

    if (!fitsAlone) {
      // One row, its own sheet, shrunk to fit. Never cut.
      current.scale = current.contentHeight / row.height;
      pages.push(current);
      const number = pages.length + 1;
      current = {
        number,
        rows: [],
        contentHeight: contentHeightOf(paper, number, headHeight),
        scale: 1,
      };
      used = 0;
    }
  }

  if (current.rows.length > 0 || pages.length === 0) pages.push(current);
  return pages;
}

/** The zoom steps in her chip row (§28), plus the resting value. */
/**
 * THE BLOCK TYPE DECIDES ITS OWN FOOTPRINT (`besluiten/ANTWOORD-blokgrootte.md`, unread here until
 * tonight): "Het bloktype bepaalt zijn eigen voetafdruk, en het systeem legt de indeling zelf
 * optimaal: een tabel of geldstroomkaart krijgt de volle rij; een kerncijfer of donut krijgt een
 * deel van een rij; een blok is zo hoog als zijn inhoud, en niet hoger."
 *
 * Repeated as a rule for all fourteen templates in `spec/sjablonen-14.md`: "een geldstroom, een
 * overzicht en een tabel krijgen altijd de volle rij".
 *
 * HEIGHT IS DECIDED HERE TOO, and by the same sentence: "een blok is zo hoog als zijn inhoud, en
 * niet hoger". What a type HOLDS is knowable before it holds any of it — a flow ledger is two column
 * heads, up to eight rows and a footnote; a donut is a 116px ring beside five named shares and the
 * line saying what they are shares of; a chart is a head, a 126px drawing and its ledger. Those add
 * up, and the numbers below are those sums in rows of 58 with a 16px gutter.
 *
 * Four rows for everything was the opening bid before anything had been measured, and it was wrong
 * in both directions at once: a flow ledger overran it and a donut left a third of its box empty.
 */
export function footprintOf(type: string): { w: number; h: number } {
  if (type === "note") return { w: 6, h: 2 };
  /* 5 = 354px. Her flow block runs 370: a 26px head, eight 20px rows under two column heads, and
     the transfer footnote. At four it clipped the last spending row on every household report. */
  if (type === "sankey") return { w: 12, h: 5 };
  if (type === "statement" || type === "table") return { w: 12, h: 4 };
  if (type === "kpi" || type === "custom_kpi") return { w: 3, h: 2 };
  /* HER §30: "een kwart, de maat van het kerncijfer — niet half", so figures and trends share a
     row. THREE ROWS TALL, not the kerncijfer's two: measured on :3010 at two, the block's own
     content — a 23px amount, the 30px line, and her two 10.5px axis lines under it — is 159px
     against the 132 two rows give, and the range was cut off under the line. The row takes the
     height of its tallest block, so a kerncijfer beside it stands on the same row anyway. */
  if (type === "sparkline") return { w: 3, h: 3 };
  /* 3 = 206px, and her donut block measures 186: head, ring beside its five shares, and the
     denominator line. A ring does not grow usefully, so the fourth row was empty ground. */
  if (type === "pie" || type === "radar") return { w: 6, h: 3 };
  return { w: 6, h: 4 };
}

/**
 * A BLOCK THAT HOLDS ROWS IS AS TALL AS ITS ROWS — the second half of her ruling, which the
 * footprint above could only guess at.
 *
 *   "een blok is zo hoog als zijn inhoud, en niet hoger" (`besluiten/ANTWOORD-blokgrootte.md`)
 *
 * `footprintOf` answers before any data exists, so for a table it can only state an opening bid.
 * Four rows was that bid, and it withheld rows while half the sheet under the block stood empty:
 * a sentence saying the information is not on the page, printed where it would have fitted.
 *
 * THE NUMBERS ARE MEASURED, on the running builder rather than derived from the type ladder: a
 * body row is 28px, the column-head row 29, the block's own head and hairline 33, and the article
 * pads 12 top and bottom. A block of `h` grid rows is `74h - 16` tall (58 plus a 16px gutter), so
 * the content it can hold is `74h - 40`.
 *
 * THE CAP IS PAGE ONE, and it is a refusal rather than a preference. `paginate` gives a row taller
 * than a sheet its own page and a `scale` — and scaling a table takes its type under her 10,5px
 * floor (§27), so a table may never ask for more than the smallest page holds. What does not fit
 * in ten rows keeps the honest line, until her §5 continuation exists.
 */
const TABLE_BODY_ROW = 28;
const TABLE_HEAD_ROW = 29;
const BLOCK_HEAD = 33;
const BLOCK_PADDING = 24;

/** The types whose height follows a row count. A donut has no rows, and her flow ledger is 5. */
const ROW_FED = new Set(["table", "statement"]);

/**
 * A BLOCK THAT DREW NOTHING IS AS TALL AS SAYING SO — three grid rows, whatever the type.
 *
 * `footprintOf` answers from the type alone, before any data exists, so an empty flow map would
 * ask for five rows of hairline corner around one sentence. Her empty box is 104px
 * (`ANTWOORD-leeg-blok-selectie-ongedaan.md` §1) and the block around it is 12px of padding, a
 * 33px head with its rule, the body's 10px gap, the box, and 12px more — 171px, which is three
 * rows of 58 with their 16px gutters and nothing to spare at two.
 *
 * TABLES ALREADY DID THIS and that is the tell that the rule is right rather than new: a row-fed
 * block with zero rows asks for two rows and gets a short block, so on the same report an empty
 * table was tidy and an empty donut was not.
 */
const EMPTY_GRID_HEIGHT = 3;

/** The tallest a block may be without `paginate` having to scale it, on the page it lands on.
 *  @internal Test seam (#1560): tested alone; the app reaches it through `layoutFittedToRows`. */
export function maxGridHeight(
  paper: PaperSize = "a4",
  pageNumber = 1,
  headHeight: number = REPORT_HEAD_HEIGHT,
): number {
  return Math.floor(
    (contentHeightOf(paper, pageNumber, headHeight) + ROW_GAP) / (ROW_HEIGHT + ROW_GAP),
  );
}

/**
 * How many body rows fit in a block of `h` grid rows — the inverse of `wantedGridHeight`.
 *
 * `extra` is what the block draws UNDER its rows, and it is subtracted here for the same reason it
 * is added there: a window that fills its sheet to the last row and then draws a line has drawn
 * that line on the footer. Measured before the argument existed, with her F13 line under a split
 * statement: the line stood 22px below the block's box on every sheet but the last.
 * @internal Test seam (#1560): tested alone; the app reaches it through `layoutFittedToRows`.
 */
export function rowsThatFit(h: number, extra = 0): number {
  const room =
    h * ROW_HEIGHT + (h - 1) * ROW_GAP - BLOCK_PADDING - BLOCK_HEAD - TABLE_HEAD_ROW - extra;
  return Math.max(0, Math.floor(room / TABLE_BODY_ROW));
}

/**
 * WHAT A BLOCK DRAWS UNDER ITS FIGURE, in px, reserved like everything else on this sheet.
 *
 * Her §26.2 footnote is one 10,5px line on 1.45 with 6px of air above it. It was drawn only by the
 * document the canvas replaced, so it reached no reader at all; bringing it onto the paper without
 * reserving it would push the last row of a table off a sheet that had already promised the room.
 */
export const BLOCK_FOOTNOTE_HEIGHT = 22;

/** How many grid rows all of `rowCount` rows would need, before any sheet says no. */
function wantedGridHeight(rowCount: number, extra = 0): number {
  const content = BLOCK_HEAD + TABLE_HEAD_ROW + Math.max(0, rowCount) * TABLE_BODY_ROW + extra;
  return Math.max(2, Math.ceil((content + BLOCK_PADDING + ROW_GAP) / (ROW_HEIGHT + ROW_GAP)));
}

/**
 * The layout the sheet is actually laid out from: the stored one, with every row-fed block given
 * the height its rows need.
 *
 * PURE, AND IT DOES NOT WRITE. The config keeps the `h` the reader's template stored — nothing
 * migrates, nothing is saved — because the height is a consequence of the data and the data
 * changes with the period. A stored height would be a promise about a dataset nobody has resolved
 * yet.
 * @internal Test seam (#1560): tested alone; the app reaches it through `paginateFittedToRows`.
 */
export function layoutFittedToRows(
  layout: LayoutSlot[],
  typeOf: (widgetId: string) => string | undefined,
  rowCountOf: (widgetId: string) => number | undefined,
  paper: PaperSize = "a4",
  /** Which sheet the block landed on in the previous pass — see `paginateFittedToRows`. */
  pageOf?: (widgetId: string) => number | undefined,
  headHeight: number = REPORT_HEAD_HEIGHT,
  /** Px this block draws BELOW its figure — see `BLOCK_FOOTNOTE_HEIGHT`. */
  extraOf?: (widgetId: string) => number,
): LayoutSlot[] {
  const out: LayoutSlot[] = [];
  /* A SPLIT TABLE OCCUPIES MORE GRID ROWS THAN THE STORED LAYOUT GAVE IT, so everything after it
     moves down by the rows it added. The stored config is untouched; this is the reading of it. */
  let shift = 0;
  for (const slot of layout) {
    const y = slot.y + shift;
    const answered = rowCountOf(slot.widgetId);
    /* NOTHING TO DRAW, ON ANY TYPE. `undefined` means nobody has asked yet — a block waiting for
       its first resolve keeps the footprint its type reserved, so the sheet does not jump as the
       answers land. Zero is an answer. */
    if (answered === 0) {
      out.push({ ...slot, y, h: EMPTY_GRID_HEIGHT, last: true });
      continue;
    }
    if (!ROW_FED.has(typeOf(slot.widgetId) ?? "")) {
      out.push(y === slot.y ? slot : { ...slot, y });
      continue;
    }
    const rows = answered;
    if (rows == null) {
      out.push(y === slot.y ? slot : { ...slot, y });
      continue;
    }
    const page = pageOf?.(slot.widgetId) ?? 1;
    const cap = maxGridHeight(paper, page, headHeight);
    const extra = extraOf?.(slot.widgetId) ?? 0;
    const wanted = wantedGridHeight(rows, extra);
    if (wanted <= cap) {
      out.push({ ...slot, y, h: wanted, last: true });
      continue;
    }

    /* HER CONTINUATION. One window per sheet, and the LAST one keeps at least three rows: "minimaal
       drie rijen na de breuk" — a table that breaks to leave one line on the next sheet reads as a
       mistake, and on paper there is no way to tell it from one. The rows come out of the window
       before it, which can only ever make that one shorter. */
    /* AND EVERY WINDOW BUT THE LAST CARRIES ONE MORE LINE — "Wordt vervolgd op pagina n", bottom
       right of the broken part (her b4) — so a full window keeps one footnote of room for it. */
    const perWindow = Math.max(1, rowsThatFit(cap, extra + BLOCK_FOOTNOTE_HEIGHT));
    const windows: Array<{ from: number; to: number }> = [];
    for (let from = 0; from < rows; from += perWindow) {
      windows.push({ from, to: Math.min(rows, from + perWindow) });
    }
    const last = windows[windows.length - 1]!;
    const before = windows[windows.length - 2];
    if (before && last.to - last.from < 3) {
      const borrow = 3 - (last.to - last.from);
      before.to -= borrow;
      last.from -= borrow;
    }
    windows.forEach((window, index) => {
      out.push({
        ...slot,
        y: y + index,
        h: index === windows.length - 1 ? wantedGridHeight(window.to - window.from, extra) : cap,
        rows: window,
        continued: index > 0,
        last: index === windows.length - 1,
      });
    });
    shift += windows.length - 1;
  }
  return out;
}

/**
 * THE HEIGHT AND THE PAGE DECIDE EACH OTHER, so it is measured twice.
 *
 * Page 1 carries the report head and holds 797px; every page after it holds 903. A block may never
 * ask for more than its own page (see the cap above), and until the pagination has run nobody knows
 * which page that is — so the first pass assumes the smallest and the second asks again with the
 * answer. Measured on the household report: the counterparty table lands on sheet 2, and the one
 * pass left 179px of that sheet blank under a line saying three rows were not printed.
 *
 * IT CANNOT RUN AWAY. A block only ever grows between the passes, and growing can push blocks to
 * LATER pages, which are never smaller — so the second answer is the last one. Two passes, always,
 * rather than a loop that has to be argued about.
 */
export function paginateFittedToRows(
  layout: LayoutSlot[],
  typeOf: (widgetId: string) => string | undefined,
  rowCountOf: (widgetId: string) => number | undefined,
  paper: PaperSize = "a4",
  assigned?: string[][],
  headHeight: number = REPORT_HEAD_HEIGHT,
  /** Px a block draws BELOW its figure — see `BLOCK_FOOTNOTE_HEIGHT`. */
  extraOf?: (widgetId: string) => number,
): { pages: PaperPage[]; layout: LayoutSlot[] } {
  const first = layoutFittedToRows(
    layout,
    typeOf,
    rowCountOf,
    paper,
    undefined,
    headHeight,
    extraOf,
  );
  const landed = new Map<string, number>();
  for (const page of paginate(first, paper, assigned, headHeight)) {
    for (const row of page.rows)
      for (const slot of row.slots) {
        // The page it STARTS on: a split table appears on several, and the first is the one whose
        // height decided the split.
        if (!landed.has(slot.widgetId)) landed.set(slot.widgetId, page.number);
      }
  }
  const fitted = layoutFittedToRows(
    layout,
    typeOf,
    rowCountOf,
    paper,
    (id) => landed.get(id),
    headHeight,
    extraOf,
  );
  return { pages: paginate(fitted, paper, assigned, headHeight), layout: fitted };
}

/**
 * WHERE A NEW BLOCK LANDS, as one expression (§1 of `besluiten/ANTWOORD-plek-en-filter.md`):
 * behind the selected block, or at the end when nothing is selected.
 *
 * PURE AND SHARED ON PURPOSE. The sheet draws an insert line before the click and `addWidget`
 * performs it after; if those were two readings of the same sentence they could drift, and the
 * line would promise a place the click does not deliver. One function, two callers.
 */
export function insertionIndexOf(widgetIds: string[], selectedId: string | null): number {
  if (!selectedId) return widgetIds.length;
  const at = widgetIds.indexOf(selectedId);
  return at < 0 ? widgetIds.length : at + 1;
}

export const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5] as const;

/**
 * *Passend* — the sheet scaled to the lane that is left, and **never above 100% by itself** (§28).
 * Rounded down to whole percent so the chip shows a number a reader can repeat.
 */
export function fitZoom(laneWidth: number, paper: PaperSize = "a4"): number {
  if (!laneWidth || laneWidth <= 0) return 1;
  return Math.min(1, Math.floor((laneWidth / PAPER[paper].width) * 100) / 100);
}

export type WindowBand = "normal" | "stacked";

/**
 * ONE SIDE LANE, NOT TWO — and it is the app's own column that decides.
 *
 * WHAT THIS REPLACES. Three lanes (272 library + 794 sheet + 308 inspector = 1398 of content) in a
 * shell that broke out of the page container to fit them, plus a collapsed 56px "door" for the
 * library below 1400 and an inspector that floated over a reserved margin. Four window bands, two
 * states for the library, and a sheet that only reached 100% at 1706 — or at 1280 with the library
 * shut.
 *
 * THE OWNER'S RULE IS THAT EVERY SCREEN SITS IN ONE COLUMN, the same one the rest of the app uses,
 * and that a block is sized by what is in it rather than by what is left over. 1248 of content is
 * what that column holds. A sheet is 794 and may not shrink — an amount on paper has to be readable
 * on screen without reaching for a mouse — so what is left is 430, and 430 is one lane, not two.
 *
 * ONE LANE IS ALSO THE SECOND RULE. The library and the inspector are two panels doing the same
 * job: telling you about the thing beside them. They take turns in one lane, stacked in a fixed
 * order, so the sheet never moves when a block is selected — her own promise, now true because the
 * lane is always there and always the same width, rather than because a margin was reserved.
 *
 * 272 IS HER LIBRARY WIDTH, AND IT IS ALSO WHAT THE INSPECTOR NEEDS. Her library card holds 244 of
 * content inside 14px padding; her inspector holds 248 inside 18. One lane at her 272 gives both of
 * them 244, which is the width the two panels already agreed on.
 *
 * AND THE SHEET IS FULL SIZE 526px EARLIER THAN IT WAS. With one lane instead of two, 1180 — the
 * width her §28 calls the floor of a usable window — already leaves 832 for a 794 sheet.
 */
export const PANEL_LANE = 272;

/**
 * Two states, where there were four.
 *
 * `roomy` and `narrow` existed to answer "is there room for the second lane" and "should the
 * library become a door". With one lane there is no second lane to make room for and no door: above
 * her floor the sheet stands at 100% beside the panel, below it the panel goes under the sheet.
 */
export function bandOf(width: number): WindowBand {
  return width >= 1180 ? "normal" : "stacked";
}

/** How many blocks and pages a config comes to — the library row's `n blokken · m pagina's`. */
export function sizeOf(config: ReportTemplateConfig, paper: PaperSize = "a4") {
  return {
    blocks: config.widgets.length,
    pages: paginate(config.layout as LayoutSlot[], paper).length,
  };
}

/**
 * The page assignment as it stands, derived or explicit — the shape every page action works on.
 *
 * Deriving it once and editing the result is what lets a reader manage pages they never asked for:
 * the first insert on a flowed report turns the flow into an assignment, and nothing before that
 * moment needed a field in the config.
 */
export function pagesOf(config: ReportTemplateConfig, paper: PaperSize = "a4"): string[][] {
  const explicit = config.pages;
  if (explicit && explicit.length > 0) return explicit.map((ids) => [...ids]);
  return paginate(config.layout as LayoutSlot[], paper).map((page) =>
    page.rows.flatMap((row) => row.slots.map((slot) => slot.widgetId)),
  );
}

/**
 * WHICH BLOCK STARTS ON WHICH SHEET — through the pagination the canvas itself draws.
 *
 * `pagesOf` answers the same question from the layout ALONE, so a table is as tall as the height
 * stored in its slot rather than as tall as its rows. That is the right answer for a report nobody
 * has resolved, and the wrong one for the report on the screen: measured on the running builder,
 * the canvas drew three sheets while `pagesOf` said two — and every page control reads `pagesOf`.
 * Clicking "Pagina toevoegen" therefore replaced a three-sheet flow with a two-sheet ASSIGNMENT
 * plus one empty sheet, which is three again, so the reader clicked and nothing happened.
 *
 * ONE ENTRY PER BLOCK. A split table stands on two sheets; this lists it on the one it starts on,
 * because an assignment says where a block belongs and not how far it reaches.
 */
export function sheetsFittedToRows(
  config: ReportTemplateConfig,
  typeOf: (widgetId: string) => string | undefined,
  rowCountOf: (widgetId: string) => number | undefined,
  paper: PaperSize = "a4",
  headHeight: number = REPORT_HEAD_HEIGHT,
): string[][] {
  const explicit = config.pages;
  if (explicit && explicit.length > 0) return explicit.map((ids) => [...ids]);
  const seen = new Set<string>();
  return paginateFittedToRows(
    config.layout as LayoutSlot[],
    typeOf,
    rowCountOf,
    paper,
    undefined,
    headHeight,
  ).pages.map((page) => {
    const ids: string[] = [];
    for (const row of page.rows)
      for (const slot of row.slots) {
        if (seen.has(slot.widgetId)) continue;
        seen.add(slot.widgetId);
        ids.push(slot.widgetId);
      }
    return ids;
  });
}

/** Her three chip actions (§21), as pure moves on that assignment. */
export function insertPageAfter(pages: string[][], at: number): string[][] {
  const next = pages.map((ids) => [...ids]);
  next.splice(at + 1, 0, []);
  return next;
}

export function movePage(pages: string[][], from: number, to: number): string[][] {
  if (to < 0 || to >= pages.length || from === to) return pages;
  const next = pages.map((ids) => [...ids]);
  const [moved] = next.splice(from, 1);
  next.splice(to, 0, moved ?? []);
  return next;
}

export function removePage(pages: string[][], at: number): string[][] {
  return pages.filter((_, index) => index !== at).map((ids) => [...ids]);
}

/**
 * THE ASSIGNMENT WITH ONE MORE BLOCK. Behind `afterId` on the sheet that holds it (§25: "direct
 * erachter"), or at the end of the last sheet when there is no anchor. A config that has no
 * assignment gets none: the flow places the block, as it always did. Measured 13 September (status
 * readers, §7 row 86): a block added or duplicated after the reader arranged the pages went into
 * `widgets` and `layout` and onto no sheet — counted by the shelf, drawn by nothing.
 */
export function pagesWithBlock(
  pages: string[][] | undefined,
  id: string,
  afterId: string | null | undefined,
): string[][] | undefined {
  if (!pages || pages.length === 0) return pages;
  const next = pages.map((ids) => [...ids]);
  const on = afterId ? next.findIndex((ids) => ids.includes(afterId)) : -1;
  if (on < 0) next[next.length - 1]!.push(id);
  else next[on]!.splice(next[on]!.indexOf(afterId!) + 1, 0, id);
  return next;
}
