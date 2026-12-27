import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";

/**
 * A CATEGORY IS CHOSEN IN ONE PICKER (#1388).
 *
 * The owner's wish of 23 September 2026: wherever a category is chosen, the same designed list
 * stands. Her C2 picker (`CategoryPickerButton`, which opens `CategoryCommandPicker`) was built to
 * replace the Radix select, not to join it, and six forms still chose one category from the
 * select: no search field, no parent beside a child. The rule form is where the owner met that
 * second picker. The six open hers now, and this scan keeps a seventh from being written: a file
 * that imports `components/ui/select` and lists categories inside a `SelectContent` fails here.
 *
 * WHAT COUNTS AS LISTING CATEGORIES is read off the code between `<SelectContent` and
 * `</SelectContent>`, with comments and string literals blanked first, so a sentence or a message
 * key that says "categories" is not taken for a list of them: a category-name resolver called
 * there, a `category_id`, or a list named for categories.
 */

const SRC = join(__dirname, "..", "..");

const IMPORTS_SELECT = /from\s+["']@\/components\/ui\/select["']/;

/** A category-name resolver called in the list, a `category_id`, or a list named for categories. */
const CATEGORY_LIST =
  /\b(?:catName|categoryName|formatCategoryLabelWithParent)\(|\bcategory_id\b|\b(?:categories|cats|sortedCats)\b/;

/**
 * Files that may still list categories in a Select, each with its reason. Every entry is a
 * question put to the designer in #1388: these choices hold more than a category to file under.
 */
// #1464 moved the envelope pickers and the group picker onto her picker as well. A new entry needs
// its reason here.
const STILL_A_SELECT: Record<string, string> = {
  "components/tester/tester-page.tsx":
    "the tester's label page (#1563): the owner asked for one list per row with every category and " +
    '"I don\'t know", the form of the label page he used himself; it is no filing screen.',
};

/** The forms #1388 moved onto her picker; the sixth, the scenario drawer, left with #1392. */
const MOVED = [
  "components/settings/rules-section.tsx",
  "components/settings/merchants-section.tsx",
  "components/dashboard/transaction-split-editor.tsx",
  "components/dashboard/manual-transaction-dialog.tsx",
  "components/reports/builder/sparkline-inspector.tsx",
];

function sources(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    if (statSync(path).isDirectory()) return name === "node_modules" ? [] : sources(path);
    return /\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) ? [path] : [];
  });
}

/** The code inside each `<SelectContent>`, comments and string literals blanked. */
function selectContents(text: string): string[] {
  const code = text
    .replace(/\/\*[\s\S]*?\*\//g, "")
    .replace(/(^|[^:])\/\/[^\n]*/gm, "$1")
    .replace(/"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`/g, '""');
  return code.match(/<SelectContent\b[\s\S]*?<\/SelectContent>/g) ?? [];
}

function listsCategories(text: string): boolean {
  return selectContents(text).some((block) => CATEGORY_LIST.test(block));
}

describe("a category is chosen in one picker (#1388)", () => {
  const files = sources(SRC).map((path) => ({
    rel: relative(SRC, path),
    text: readFileSync(path, "utf8"),
  }));
  const selects = files.filter(({ text }) => IMPORTS_SELECT.test(text));

  it("no file lists categories in a Select, outside the allow-list", () => {
    const offenders = selects
      .filter(({ rel, text }) => listsCategories(text) && !(rel in STILL_A_SELECT))
      .map(({ rel }) => rel);
    expect(offenders).toEqual([]);
  });

  it.each(MOVED)("%s chooses its category with CategoryPickerButton", (rel) => {
    const file = files.find((f) => f.rel === rel);
    expect(file, rel).toBeDefined();
    expect(file?.text).toMatch(/<CategoryPickerButton\b/);
    expect(listsCategories(file?.text ?? "")).toBe(false);
  });

  it("the allow-list names only files that still list categories in a Select", () => {
    for (const rel of Object.keys(STILL_A_SELECT)) {
      const file = selects.find((f) => f.rel === rel);
      expect(file, rel).toBeDefined();
      expect(listsCategories(file?.text ?? ""), rel).toBe(true);
    }
  });

  it("reads a list of categories, and not a comment or a message key that names them", () => {
    const mapped =
      "<SelectContent>{categories.map((c) => <SelectItem value={c.id}>{c.name}</SelectItem>)}</SelectContent>";
    const resolved =
      "<SelectContent>{rows.map((r) => <SelectItem value={r.id}>{catName(r.id, r.name)}</SelectItem>)}</SelectContent>";
    const named =
      '<SelectContent>{/* categories */}<SelectItem value="x">{t("settings.categories.x")}</SelectItem></SelectContent>';
    expect(listsCategories(mapped)).toBe(true);
    expect(listsCategories(resolved)).toBe(true);
    expect(listsCategories(named)).toBe(false);
  });
});
