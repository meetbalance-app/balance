/**
 * Her §25 has one rule that governs every shortcut, and it is the only one worth a gate of its own:
 * **none of them fires while the cursor is in a field or in a note.**
 *
 * Without it every text field in the builder is a trap — `cmd-Z` in a title undoes the last block
 * that moved instead of the typing, and `Delete` in the note removes the block the note is in.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it } from "vitest";

import { isTyping } from "./use-report-shortcuts";

function element(tag: string, editable = false): HTMLElement {
  const el = document.createElement(tag);
  if (editable) el.setAttribute("contenteditable", "true");
  return el;
}

describe("a shortcut never fires while somebody is typing", () => {
  it("recognises every field a reader can be inside", () => {
    expect(isTyping(element("input"))).toBe(true);
    expect(isTyping(element("textarea"))).toBe(true);
    expect(isTyping(element("select"))).toBe(true);
  });

  it("and a block, a button and the page itself are not typing", () => {
    expect(isTyping(element("article"))).toBe(false);
    expect(isTyping(element("button"))).toBe(false);
    expect(isTyping(document.body)).toBe(false);
    expect(isTyping(null)).toBe(false);
  });

  it("counts contenteditable, which is the one that looks like neither", () => {
    const rich = element("div", true);
    /* jsdom does not implement `isContentEditable`, so the property is set for the assertion to
       mean anything — without this the case passes on `false === false` and measures nothing. */
    Object.defineProperty(rich, "isContentEditable", { value: true });
    expect(isTyping(rich)).toBe(true);
  });
});

/**
 * The set itself, measured against her table (§25) rather than against the code that implements it.
 *
 * A behavioural test per key would need the whole studio mounted for a one-line handler; what is
 * worth guarding is that no key from her table quietly stops being handled. `cmd-0` was the one
 * that was never there: her §28 gives it "terug naar passend", and the zoom had no keyboard route
 * at all — so on a narrow window a reader who had zoomed in could only get back with a mouse.
 */
describe("her twelve keys are all handled", () => {
  const SOURCE = readFileSync(join(__dirname, "use-report-shortcuts.ts"), "utf8");

  const CASES = [
    ["Escape", 'event.key === "Escape"'],
    ["Delete", 'event.key === "Delete"'],
    ["Backspace", 'event.key === "Backspace"'],
    ["cmd-D", 'case "d"'],
    ["cmd-Z and cmd-shift-Z", 'case "z"'],
    ["cmd-P", 'case "p"'],
    ["cmd-F", 'case "f"'],
    ["cmd-0", 'case "0"'],
    ["cmd-up", 'case "arrowup"'],
    ["cmd-down", 'case "arrowdown"'],
    ["cmd-left", 'case "arrowleft"'],
    ["cmd-right", 'case "arrowright"'],
  ] as const;

  for (const [name, token] of CASES) {
    it(`handles ${name}`, () => {
      expect(SOURCE).toContain(token);
    });
  }

  it("keeps redo on the shifted undo, which is the only key that carries two answers", () => {
    expect(SOURCE).toContain("if (event.shiftKey) h.onRedo?.();");
  });
});
