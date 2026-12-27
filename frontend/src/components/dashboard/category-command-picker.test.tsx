import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { CategoryCommandPicker } from "./category-command-picker";
import { I18nProvider } from "@/lib/i18n/context";
import { SYSTEM_CATEGORY_IDS } from "@/lib/category-labels";
import type { CategoryRead } from "@/lib/types";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/preferences/categorize.recent": NO_ANSWER }));

/**
 * The picker shows DESTINATIONS, and nothing is armed until there is something to arm.
 *
 * Both are the designer's blocking items of 14 August, and both were reachable with one keystroke
 * on the screen whose entire purpose is emptying the uncategorised bucket.
 */
const cat = (id: string, name: string, parent_id: string | null = null): CategoryRead =>
  ({ id, name, parent_id, icon: "tag", monthly_budget: 0 }) as CategoryRead;

/** Real ids, because the picker renders the TRANSLATED name for a known id and not the one
 *  carried on the row — so a fixture with invented ids would not exercise the same labels. */
const CATEGORIES = [
  cat("cat_uncategorized", "Uncategorised"),
  cat("cat_internal", "Internal Transfer"),
  cat("cat_groceries", "Groceries"),
  cat("cat_home", "Home & Garden"),
];

/** The counts that put the system buckets at the top of the list, as on the real screen. */
const COUNTS = { cat_uncategorized: 1145, cat_internal: 3116, cat_groceries: 210, cat_home: 44 };

function open(props: Partial<Parameters<typeof CategoryCommandPicker>[0]> = {}) {
  const onPick = vi.fn();
  render(
    <I18nProvider>
      <CategoryCommandPicker
        categories={CATEGORIES}
        counts={COUNTS}
        onPick={onPick}
        onClose={() => {}}
        {...props}
      />
    </I18nProvider>,
  );
  return { onPick };
}

describe("the picker shows destinations, not system buckets", () => {
  it("offers neither the bucket you are leaving nor the matcher's conclusion", () => {
    open({ exclude: SYSTEM_CATEGORY_IDS });

    expect(screen.queryByRole("button", { name: /Uncategorized/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Internal Transfer/ })).toBeNull();
    expect(screen.getByRole("button", { name: /Groceries/ })).toBeTruthy();
  });

  it("still offers them where the question is what to LOOK AT", () => {
    // The filter pill on this very screen: "show me what is not categorised" is the point of it.
    open();

    expect(screen.getByRole("button", { name: /Uncategorized/ })).toBeTruthy();
  });
});

describe("nothing is armed until there is something to arm", () => {
  it("does not file anything when Enter is pressed on an untouched panel", () => {
    // Without the fix this was the whole defect: the counts sort the biggest bucket to the top,
    // row 0 is armed on mount, and one Enter files the selection under it.
    const { onPick } = open({ exclude: SYSTEM_CATEGORY_IDS });

    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Enter" });

    expect(onPick).not.toHaveBeenCalled();
  });

  it("arms the first row once something is typed", () => {
    const { onPick } = open({ exclude: SYSTEM_CATEGORY_IDS });
    const input = screen.getByRole("textbox");

    fireEvent.change(input, { target: { value: "groc" } });
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Enter" });

    expect(onPick).toHaveBeenCalledWith("cat_groceries");
  });

  it("arms the engine's suggestion at rest, because that IS an answer to a question", () => {
    // Her own reasoning, applied: "what is this counterparty?" has an answer here, where "the
    // biggest category" is merely the top of a sorted list.
    const { onPick } = open({ exclude: SYSTEM_CATEGORY_IDS, suggestedId: "cat_home" });

    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Enter" });

    expect(onPick).toHaveBeenCalledWith("cat_home");
  });

  it("walks to the first row on the first arrow down, not the second", () => {
    const { onPick } = open({ exclude: SYSTEM_CATEGORY_IDS });
    const dialog = screen.getByRole("dialog");

    fireEvent.keyDown(dialog, { key: "ArrowDown" });
    fireEvent.keyDown(dialog, { key: "Enter" });

    expect(onPick).toHaveBeenCalledTimes(1);
  });
});

/**
 * HER THREE BLOCKS — 3 September 2026, `SPEC/ANTWOORD-categoriekiezer-volgorde.md`.
 *
 * "One block, one order, one drawing. A block that ranks draws no levels. A block that draws
 * levels does not rank across families."
 *
 * The fixture is HER panel B and panel C, names and figures both, so these assertions are her
 * drawing and not a restatement of the code they check. Panel A — one flat list on count, a child
 * at row 0 — is the stand this replaces.
 */
const HER = [
  cat("c_vaste", "Vaste lasten"),
  cat("c_verz", "Verzekering", "c_vaste"),
  cat("c_tel", "Telefoon en internet", "c_vaste"),
  cat("c_len", "Leningen en aflossingen", "c_vaste"),
  cat("c_eten", "Eten & drinken"),
  cat("c_shop", "Shoppen"),
  cat("c_vrij", "Vrije tijd"),
  cat("c_reis", "Reizen & Vakantie", "c_vrij"),
  cat("c_ink", "Inkomsten"),
  cat("c_sal", "Salaris", "c_ink"),
];
/** Her nine measured rows, plus the one row she marks in the drawing as derived: Inkomsten at 0. */
const HER_COUNTS = {
  c_verz: 749,
  c_eten: 715,
  c_vaste: 553,
  c_shop: 422,
  c_vrij: 345,
  c_tel: 329,
  c_reis: 189,
  c_sal: 186,
  c_len: 185,
  c_ink: 0,
};

/** Every row of the panel in the order a reader meets it, each one as it is DRAWN: an indent
 *  marked, a sticky parent marked, a kop in braces, the text exactly as rendered. */
function drawn(): string[] {
  const out: string[] = [];
  const walk = (el: Element, sticky = false) => {
    for (const child of Array.from(el.children)) {
      if (child.tagName === "SPAN" && child.classList.contains("label-micro"))
        out.push(`[${child.textContent}]`);
      else if (child.tagName === "BUTTON")
        out.push(
          (sticky ? "sticky " : "") +
            (child.className.includes("pl-[24px]") ? "  " : "") +
            child.textContent,
        );
      else if (child.hasAttribute("data-kop")) out.push(`{${child.textContent}}`);
      else walk(child, sticky || child.className.includes("sticky"));
    }
  };
  walk(screen.getByRole("dialog").querySelectorAll("div")[1]!);
  return out;
}

describe("her three blocks: one block, one order, one drawing", () => {
  it("draws panel B row for row — a flat shortcut over a grouped list", () => {
    window.localStorage.setItem(
      "balance.categorize.recent",
      JSON.stringify(["c_verz", "c_eten", "c_reis", "c_shop"]),
    );
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );

    expect(drawn()).toEqual([
      "[recently used]",
      // Flat, on what was last chosen — which is why 189 stands above 422 — and the path is in
      // the name, because no parent is drawn above it to read the level from.
      "Vaste lasten › Verzekering749",
      "Eten & drinken715",
      "Vrije tijd › Reizen & Vakantie189",
      "Shoppen422",
      "[all categories]",
      // Families on their TOTAL: Vaste lasten 1816, Eten & drinken 715, Vrije tijd 534,
      // Shoppen 422, Inkomsten 186. Parent first, children on their own count, and the child
      // drops its path because the sticky parent above it carries the family in view.
      "sticky Vaste lasten553",
      "  Verzekering749",
      "  Telefoon en internet329",
      "  Leningen en aflossingen185",
      "sticky Eten & drinken715",
      "sticky Vrije tijd345",
      "  Reizen & Vakantie189",
      "sticky Shoppen422",
      // F1 — a parent shows its own count even at 0. Grouped, that reads as "how much is in
      // here"; it was this row sinking under its own child that made the flat order unreadable.
      "sticky Inkomsten0",
      "  Salaris186",
    ]);
    window.localStorage.clear();
  });

  it("keeps a family whole even when one of its children is also a shortcut", () => {
    // Verzekering is a recent AND the biggest child of Vaste lasten. Lifting it out of the
    // family, as the panel used to, leaves that family ranked on a total it no longer shows.
    window.localStorage.setItem("balance.categorize.recent", JSON.stringify(["c_verz"]));
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );

    const rows = drawn();
    expect(rows.filter((r) => r.includes("Verzekering"))).toEqual([
      "Vaste lasten › Verzekering749",
      "  Verzekering749",
    ]);
    // And Vaste lasten still leads, on the 1816 it can still show.
    expect(rows[rows.indexOf("[all categories]") + 1]).toBe("sticky Vaste lasten553");
    window.localStorage.clear();
  });

  it("draws panel C flat — the hit first, then the count, and no indent on a child", () => {
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={[
            cat("c_wonen", "Wonen"),
            cat("c_woninr", "Woninginrichting", "c_wonen"),
            cat("c_vastek", "Vaste kosten"),
            cat("c_wonhyp", "Wonen en hypotheek", "c_vastek"),
          ]}
          counts={{ c_wonen: 142, c_woninr: 18, c_vastek: 0, c_wonhyp: 36 }}
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "woN" } });

    // 18 above 36: the earlier match wins and the count only settles a tie. Sorting on depth
    // first ranked the two children by count and turned her order round.
    expect(drawn()).toEqual([
      "[best match]",
      "Wonen142↵",
      "Wonen › Woninginrichting18",
      "Vaste kosten › Wonen en hypotheek36",
    ]);
  });

  it("keeps six recents, not four", () => {
    window.localStorage.setItem(
      "balance.categorize.recent",
      JSON.stringify(["c_verz", "c_eten", "c_reis", "c_shop", "c_tel", "c_len", "c_sal"]),
    );
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );

    const rows = drawn();
    expect(rows.indexOf("[all categories]") - rows.indexOf("[recently used]") - 1).toBe(6);
    window.localStorage.clear();
  });
});

describe("the shelf separates itself with a line, not with a ground", () => {
  it("cancels exactly the scroll container's padding, so the rule reaches both edges", () => {
    // Her ruling of 3 September: "Recent gebruikt" is a shelf, and it is separated by its heading
    // plus one line across the FULL width. Not by a fill — against `--card2` the two free grounds
    // reach 1.06 and 1.12 where R5 asks 1.28, and `--card2` is the active row in both blocks.
    //
    // This asserts the RELATIONSHIP rather than the number: a full-bleed rule inside a padded
    // scroller only works while the negative margin equals that padding. Change one without the
    // other and the line stops short of the edge — visible to a reader, invisible to a test that
    // pinned "6" twice.
    window.localStorage.setItem("balance.categorize.recent", JSON.stringify(["c_eten"]));
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );

    const scroller = screen.getByRole("dialog").querySelectorAll("div")[1]!;
    const padding = /(^|\s)p-\[(\d+)px\]/.exec(scroller.className)?.[2];
    expect(padding).toBeDefined();

    const rule = Array.from(scroller.querySelectorAll("span.label-micro")).find((el) =>
      el.className.includes("border-t"),
    );
    expect(rule, "the divider between the shelf and the catalogue").toBeDefined();
    expect(rule!.className).toContain(`-mx-[${padding}px]`);

    // And it is the catalogue heading that carries it — the shelf is what stands above the line.
    expect(rule!.textContent).toBe("all categories");
    window.localStorage.clear();
  });

  it("draws no second ground: the active row keeps the one ground active rows have", () => {
    // "Active is one role and takes one ground." The shelf rows and the catalogue rows come out of
    // the same component, so this passes by construction — which is the point: it fails the day
    // somebody gives the shelf its own row styling.
    window.localStorage.setItem("balance.categorize.recent", JSON.stringify(["c_eten"]));
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );
    const dialog = screen.getByRole("dialog");

    // P2: nothing is armed until the first arrow — the active row appears after ↓, not on opening.
    expect(dialog.querySelector('[data-active="true"]')).toBeNull();
    fireEvent.keyDown(dialog, { key: "ArrowDown" });

    const active = dialog.querySelector('[data-active="true"]')!;
    // Step 1 is on the shelf, and it carries the return keycap her panel D draws on the active
    // row — the enter hint is drawn for the row the arrows are on, and only for that row.
    expect(active.textContent).toBe("Eten & drinken715\u21b5");
    expect(active.className).toContain("bg-bg-elevated");
    window.localStorage.clear();
  });
});

/**
 * HER ANSWER A1 OF 24 SEPTEMBER 2026 — move money's Ready to assign is "een eigen blok van één rij
 * bovenaan, boven Recent gebruikt, met een haarlijn eronder. Het blijft staan als er getypt wordt,
 * zolang het woord matcht" — and, being a block rather than a category, it has no square and no
 * count.
 */
describe("her one-row block above everything", () => {
  const POOL = { id: "__pool__", label: "Ready to assign" };
  const openPool = (onPick = vi.fn()) => {
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          pool={POOL}
          onPick={onPick}
          onClose={() => {}}
        />
      </I18nProvider>,
    );
    return onPick;
  };

  it("stands first, above the recents, with the hairline under it and no square or count", () => {
    window.localStorage.setItem("balance.categorize.recent", JSON.stringify(["c_eten"]));
    openPool();

    expect(drawn().slice(0, 3)).toEqual([
      "Ready to assign",
      "[recently used]",
      "Eten & drinken715",
    ]);
    const list = screen.getByRole("dialog").querySelectorAll("div")[1]!;
    const next = Array.from(list.querySelectorAll("span.label-micro")).find(
      (el) => el.textContent === "recently used",
    );
    expect(next!.className, "the hairline under the block").toContain("border-t");
    expect(screen.getByRole("button", { name: "Ready to assign" }).querySelector("i")).toBeNull();
    window.localStorage.clear();
  });

  it("is reached by the arrows and Enter like a row, and never lands on the recents shelf", () => {
    window.localStorage.clear();
    const onPick = openPool();
    const dialog = screen.getByRole("dialog");

    fireEvent.keyDown(dialog, { key: "ArrowDown" });
    fireEvent.keyDown(dialog, { key: "Enter" });

    expect(onPick).toHaveBeenCalledWith("__pool__");
    expect(window.localStorage.getItem("balance.categorize.recent") ?? "").not.toContain(
      "__pool__",
    );
    window.localStorage.clear();
  });

  it("stays while typing as long as the word matches, and goes when it does not", () => {
    window.localStorage.clear();
    openPool();
    const input = screen.getByRole("textbox");

    fireEvent.change(input, { target: { value: "ready" } });
    expect(drawn()).toEqual(["Ready to assign↵"]);

    fireEvent.change(input, { target: { value: "eten" } });
    expect(drawn()).toEqual(["[best match]", "Eten & drinken715\u21b5"]);
  });
});

/**
 * The designer's answer A2, given for the category picker of 24 September 2026 (#1464), which
 * this block holds the group picker to — "Een groep kiezen: de kiezer, met alleen de bovenste laag. Dat is één niveau, dus
 * geen inspringing en geen plakkende ouderrij. Er is geen Recent gebruikt. Het blok Alle groepen
 * staat op het totaal van de familie, zoals de ouders nu staan."
 */
describe("her group picker: the upper layer only", () => {
  it("draws one flat level on the family total, with no recents, no indent and no sticky row", () => {
    window.localStorage.setItem("balance.categorize.recent", JSON.stringify(["c_verz", "c_shop"]));
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          levels="top"
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );

    const rows = drawn();
    // Vaste lasten leads on 553 + 749 + 329 + 185; on its own 553 it would stand below Eten.
    expect(rows.map((r) => r.replace(/[\d.,\u00a0\u202f]+$/, ""))).toEqual([
      "[all groups]",
      "Vaste lasten",
      "Eten & drinken",
      "Vrije tijd",
      "Shoppen",
      "Inkomsten",
    ]);
    expect(rows).toContain("Vrije tijd534");
    expect(rows).toContain("Inkomsten186");
    window.localStorage.clear();
  });

  it("offers no child, not even one whose parent is archived", () => {
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={[
            cat("p_home", "Home"),
            cat("p_kid", "Garden", "p_home"),
            { ...cat("p_gone", "Gone"), is_archived: true } as CategoryRead,
            cat("p_orphan", "Orphan", "p_gone"),
          ]}
          levels="top"
          onPick={() => {}}
          onClose={() => {}}
        />
      </I18nProvider>,
    );

    expect(screen.getByRole("button", { name: "Home" })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /Garden/ })).toBeNull();
    expect(screen.queryByRole("button", { name: /Orphan/ })).toBeNull();
  });
});

/**
 * HER ANSWER A2 — "Meerdere categorieën: één vorm, de kiezer met vinkjes": a 16px tick left of the
 * square that ticks and does not close, a parent's tick for the whole family with the half state
 * when only part is on, and a fixed last line "3 gekozen · Wissen · Klaar". Esc closes and keeps.
 */
describe("her multi-select: the picker with ticks", () => {
  function openMulti(chosen: string[]) {
    window.localStorage.clear();
    const onChange = vi.fn();
    const onClose = vi.fn();
    render(
      <I18nProvider>
        <CategoryCommandPicker
          categories={HER}
          counts={HER_COUNTS}
          multiple={{ chosen, onChange }}
          onClose={onClose}
        />
      </I18nProvider>,
    );
    return { onChange, onClose };
  }

  it("ticks on a click and stays open", () => {
    const { onChange, onClose } = openMulti([]);

    fireEvent.click(screen.getByRole("checkbox", { name: /^Shoppen/ }));

    expect(onChange).toHaveBeenCalledWith(["c_shop"]);
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole("dialog")).toBeTruthy();
  });

  it("ticks a whole family from its parent, which shows the half state while only part is on", () => {
    const { onChange } = openMulti(["c_verz"]);
    const parent = screen.getByRole("checkbox", { name: /^Vaste lasten/ });

    expect(parent.getAttribute("aria-checked")).toBe("mixed");
    expect(parent.textContent).toContain("–");
    fireEvent.click(parent);

    expect([...onChange.mock.calls[0]![0]].sort()).toEqual(["c_len", "c_tel", "c_vaste", "c_verz"]);
  });

  it("unticks the whole family when all of it is on", () => {
    const { onChange } = openMulti(["c_vaste", "c_verz", "c_tel", "c_len"]);
    const parent = screen.getByRole("checkbox", { name: /^Vaste lasten/ });

    expect(parent.getAttribute("aria-checked")).toBe("true");
    fireEvent.click(parent);

    expect(onChange).toHaveBeenCalledWith([]);
  });

  it("puts a 16px tick in a column of its own on every row, a child's too", () => {
    openMulti([]);
    const rows = screen.getAllByRole("checkbox");

    expect(rows.length).toBe(HER.length);
    for (const row of rows) expect(row.firstElementChild!.className).toContain("h-[16px] w-[16px]");
  });

  it("carries her last line: how many, Clear and Done; Esc closes and keeps the choice", () => {
    const { onChange, onClose } = openMulti(["c_shop", "c_eten", "c_reis"]);

    expect(screen.getByText("3 chosen")).toBeTruthy();
    fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole("button", { name: "Clear" }));
    expect(onChange).toHaveBeenCalledWith([]);
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(onClose).toHaveBeenCalledTimes(2);
  });

  it("writes nothing to the recents: ticking a filter is not filing a category", () => {
    openMulti([]);

    fireEvent.click(screen.getByRole("checkbox", { name: /^Shoppen/ }));

    expect(window.localStorage.getItem("balance.categorize.recent")).toBeNull();
  });
});

/**
 * HER ANSWER C7 OF 25 SEPTEMBER 2026 — "Enveloppen: zonder zoekterm de groep als kop erboven; in
 * zoekresultaten Groep › Envelop." The envelope pickers leave out the groups, and an envelope under
 * one stood alone as "Groep › Envelop" with nothing above it.
 */
describe("her envelope picker: the group is a kop above its envelopes", () => {
  const ENVELOPES = [
    cat("g_wonen", "Wonen"),
    cat("e_huur", "Huur", "g_wonen"),
    cat("e_energie", "Energie", "g_wonen"),
    cat("e_kleding", "Kleding"),
  ];
  const openEnvelopes = () => {
    window.localStorage.clear();
    return open({
      categories: ENVELOPES,
      counts: { e_huur: 12, e_energie: 30, e_kleding: 5 },
      exclude: ["g_wonen"],
    });
  };

  it("draws the group as a kop at rest, ranked on its envelopes, and the arrows skip it", () => {
    const { onPick } = openEnvelopes();

    expect(drawn()).toEqual([
      "[all categories]",
      // The kop chooses nothing; its envelopes drop the path because the kop above carries it.
      "{Wonen}",
      "  Energie30",
      "  Huur12",
      "sticky Kleding5",
    ]);
    expect(screen.queryByRole("button", { name: /^Wonen/ })).toBeNull();

    const dialog = screen.getByRole("dialog");
    fireEvent.keyDown(dialog, { key: "ArrowDown" });
    fireEvent.keyDown(dialog, { key: "Enter" });
    expect(onPick).toHaveBeenCalledWith("e_energie");
  });

  it("reads Groep › Envelop in the search results, where no kop stands above", () => {
    openEnvelopes();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "hu" } });

    expect(drawn()).toEqual(["[best match]", "Wonen › Huur12↵"]);
  });
});

/**
 * HER ANSWER C7 OF 25 SEPTEMBER 2026 — "Nieuwe categorie '…': zolang geen treffer exact de getypte
 * naam heeft." The offer stood as soon as anything was typed, hits or not.
 */
describe("her offer to make a category stands only while no hit is the typed name", () => {
  it("stands beside hits that only contain the word", () => {
    open({ exclude: SYSTEM_CATEGORY_IDS, onCreate: vi.fn() });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "groc" } });

    expect(screen.getByRole("button", { name: /New category/ })).toBeTruthy();
  });

  it("goes once a hit has exactly the typed name, whatever the case", () => {
    open({ exclude: SYSTEM_CATEGORY_IDS, onCreate: vi.fn() });
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "groceries" } });

    expect(screen.getByRole("button", { name: /^Groceries/ })).toBeTruthy();
    expect(screen.queryByRole("button", { name: /New category/ })).toBeNull();
  });
});

/**
 * HER A1 OF 5 OCTOBER 2026 — on a question nothing knows the picker opens by itself, and "het
 * zoekveld krijgt geen focus bij het openen": the reader may want I don't know instead.
 */
describe("the search field takes focus unless the caller says the picker opened by itself", () => {
  it("focuses the search field by default, as every other caller has it", () => {
    open();

    expect(document.activeElement).toBe(screen.getByRole("textbox"));
  });

  it("leaves the focus where it was with autoFocus off", () => {
    open({ autoFocus: false });

    expect(document.activeElement).not.toBe(screen.getByRole("textbox"));
  });
});
