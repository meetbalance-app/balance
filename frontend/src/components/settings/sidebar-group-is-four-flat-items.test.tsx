/**
 * The group "How Balance reads my spending" is four flat items, and Receipts is not one of them.
 *
 * TWO DECISIONS OF 22 SEPTEMBER 2026, and they point different ways, so both are asserted here.
 * Her answer hung Rules under Filing as an indented leaf — a page you go to on purpose, kept
 * visible but demoted. The owner overruled that the same evening: Rules is a menu item like the
 * other three, at the top level. So the sidebar draws one flat list per group, and this test
 * guards the SHAPE (four items, in order, none indented) rather than the reasoning.
 *
 * The move that made the group readable stands either way: a receipt is material you hand in, so
 * it sits with the bank and the sync, not with the ways Balance reads.
 */
import { beforeEach, describe, expect, it } from "vitest";
import { renderWithI18n, screen } from "@/test/render";
import { within } from "@testing-library/react";
import { SettingsSidebar } from "./settings-sidebar";
import { SETTINGS_TOPIC_LIST } from "./registry";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({ "/api/v1/region": NO_ANSWER, "/api/v1/system/config": NO_ANSWER }),
);

const group = (id: string) => document.querySelector(`[data-nav-group="${id}"]`) as HTMLElement;

describe("the group that reads my spending", () => {
  it("is four items, in her order, none of them indented", () => {
    renderWithI18n(<SettingsSidebar activeTopicId="categorization" query="" />);

    const links = within(group("categorization")).getAllByRole("link");
    expect(links.map((a) => a.textContent)).toEqual(["Filing", "Rules", "Categories", "Shops"]);
    // The indent is gone with the nesting: no row in this group carries the leaf's class.
    for (const link of links) {
      expect(link.className).not.toContain("ml-6");
      expect(link.getAttribute("data-nested")).toBeNull();
    }
  });

  it("draws an icon on every row, Rules included", () => {
    // Her answer of 23 September 2026 (§3): at the top level a row without an icon looks like a
    // forgotten one. Rules keeps the icon it had before #1291 (TerminalSquare in the register), and
    // this pins that all four rows of the group draw theirs.
    renderWithI18n(<SettingsSidebar activeTopicId="categorization" query="" />);

    for (const link of within(group("categorization")).getAllByRole("link")) {
      expect(link.querySelector("svg"), link.textContent ?? "").not.toBeNull();
    }
  });

  it("keeps Rules reachable on its own, whatever the search hides", () => {
    renderWithI18n(<SettingsSidebar activeTopicId="categorization" query="regex" />);

    expect(screen.getByRole("link", { name: "Rules" })).toBeTruthy();
    expect(screen.queryByRole("link", { name: "Filing" })).toBeNull();
  });

  it("puts Receipts with the channels material comes in by", () => {
    renderWithI18n(<SettingsSidebar activeTopicId="categorization" query="" />);

    expect(within(group("connections")).getByRole("link", { name: "Receipts" })).toBeTruthy();
    expect(within(group("categorization")).queryByRole("link", { name: "Receipts" })).toBeNull();
  });

  it("carries no topic that claims a parent — the register has no such column", () => {
    for (const topic of SETTINGS_TOPIC_LIST) {
      expect("nestedUnder" in topic).toBe(false);
      expect("pageTitleKey" in topic).toBe(false);
    }
  });
});
