/**
 * EVERY ICON THE SHIPPED TREE NAMES HAS ITS OWN GLYPH (#1971). `sparkles` (Overige Ontspanning) and
 * `heart-handshake` (Giften & Goede doelen) were not in the map, so both categories fell back to the
 * tag. The icons are read from `backend/app/data/shipped_categories.py` itself, so a row added there
 * with an icon the map lacks fails here.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { getCategoryIconOption } from "./category-icons";

const SHIPPED = readFileSync(
  resolve(__dirname, "../../../backend/app/data/shipped_categories.py"),
  "utf8",
);

/** The fourth field of every `("cat_…", "…", parent, "icon", is_system)` row. */
const SHIPPED_ICONS = [
  ...new Set(
    [
      ...SHIPPED.matchAll(
        /\("cat_\w+", "[^"]*", (?:None|"cat_\w+"), "([\w-]+)", (?:True|False)\)/g,
      ),
    ].map((match) => match[1] ?? ""),
  ),
];

describe("the category icons", () => {
  it("reads the shipped tree", () => {
    expect(SHIPPED_ICONS.length).toBeGreaterThan(10);
    expect(SHIPPED_ICONS).toContain("sparkles");
    expect(SHIPPED_ICONS).toContain("heart-handshake");
  });

  it.each(SHIPPED_ICONS)("draws %s as itself, not as the tag", (icon) => {
    expect(getCategoryIconOption(icon).value).toBe(icon);
  });
});
