import { describe, expect, it } from "vitest";

import { chipUnderPointer, pagesAfterMove } from "./page-moves";

const box = (left: number, top: number, w = 26, h = 26) => ({
  left,
  top,
  right: left + w,
  bottom: top + h,
});

describe("pagesAfterMove — her §6 'naar pagina' and the drop on a chip are one move", () => {
  const pages = [["a", "b"], ["c", "d"], ["e"]];

  it("moves one block to the end of an existing sheet", () => {
    expect(pagesAfterMove(pages, ["a"], 2)).toEqual([["b"], ["c", "d", "a"], ["e"]]);
  });

  it("moves a whole selection, in its own order, and drops the sheet it emptied", () => {
    expect(pagesAfterMove(pages, ["e", "b"], 1)).toEqual([
      ["a", "e", "b"],
      ["c", "d"],
    ]);
  });

  it("'new' starts a sheet after the last one", () => {
    expect(pagesAfterMove(pages, ["c"], "new")).toEqual([["a", "b"], ["d"], ["e"], ["c"]]);
  });

  it("a target past the last sheet lands on the last sheet, never on a page that is not there", () => {
    expect(pagesAfterMove(pages, ["a"], 9)).toEqual([["b"], ["c", "d"], ["e", "a"]]);
  });

  it("dropping a block on the sheet it is already on puts it last there and changes nothing else", () => {
    expect(pagesAfterMove(pages, ["a"], 1)).toEqual([["b", "a"], ["c", "d"], ["e"]]);
  });

  it("never lists a block twice, whatever the caller handed it", () => {
    expect(pagesAfterMove(pages, ["a", "a"], 3)).toEqual([["b"], ["c", "d"], ["e", "a"]]);
  });
});

describe("chipUnderPointer — the drop is decided by geometry, because the chips sit outside the paper's drag context", () => {
  const chips: Array<readonly [number | "new", ReturnType<typeof box>]> = [
    [1, box(100, 10)],
    [2, box(130, 10)],
    ["new", box(160, 10)],
  ];

  it("names the chip the pointer is inside, edges included", () => {
    expect(chipUnderPointer(chips, 100, 10)).toBe(1);
    expect(chipUnderPointer(chips, 156, 36)).toBe(2);
    expect(chipUnderPointer(chips, 170, 20)).toBe("new");
  });

  it("is null beside the row and below it — a drop there is the reorder it always was", () => {
    expect(chipUnderPointer(chips, 90, 20)).toBeNull();
    expect(chipUnderPointer(chips, 110, 40)).toBeNull();
    expect(chipUnderPointer([], 110, 20)).toBeNull();
  });
});
