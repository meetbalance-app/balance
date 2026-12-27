/**
 * THE INTRO IS ONE LINE, AND THE LOCK IS IN THE CODE — her panel 28c, and her own acceptance
 * line: "geen enkele aanhef staat op meer dan één regel, bij geen enkele vensterbreedte boven
 * 1300px, en een kunstmatig verlengde vertaling kapt af met puntjes."
 *
 * Two classes carry that, and one of them is the half that gets forgotten:
 *
 *   - `truncate` is `nowrap` + `overflow:hidden` + `text-overflow:ellipsis`
 *   - `min-w-0` is what lets the flex child shrink BELOW its content width. Without it the
 *     sentence never clips; it pushes the state column off the right edge of the card instead,
 *     and the failure looks like a layout bug rather than a missing class.
 *
 * Reading the source rather than rendering is deliberate: what is asserted is a property of the
 * FILE. A rendered assertion would need a browser to tell the two failures apart, because jsdom
 * has no layout and reports the same width either way.
 */
import { describe, it, expect } from "vitest";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const SOURCE = readFileSync(
  join(process.cwd(), "src/components/settings/section-card.tsx"),
  "utf8",
);

/** The sentence's own element: `<p …>` through its closing tag, inside the intro component. */
function introParagraph(): string {
  const start = SOURCE.indexOf("export function SettingsIntroBand");
  expect(
    start,
    "SettingsIntroBand is gone or renamed — this gate would be measuring nothing",
  ).toBeGreaterThan(-1);
  const body = SOURCE.slice(start);
  const open = body.indexOf("<p");
  const close = body.indexOf("</p>");
  expect(open, "the intro no longer renders a paragraph").toBeGreaterThan(-1);
  expect(close, "the intro's paragraph is never closed").toBeGreaterThan(open);
  return body.slice(open, close);
}

describe("the card intro holds its one line", () => {
  it("clips the sentence instead of wrapping it", () => {
    expect(introParagraph()).toContain("truncate");
  });

  it("can shrink below its content, so it clips instead of pushing the state away", () => {
    expect(introParagraph()).toContain("min-w-0");
  });

  it("keeps the sentence reachable once it is clipped", () => {
    // An ellipsis that hides the rest with no way to read it trades one failure for another.
    expect(introParagraph()).toContain("title={intro}");
  });

  it("draws the sentence in the serif face her panel 28c moved it to", () => {
    /* The probe that says the measurement happened: if the paragraph ever stops being the
       18px serif line, these assertions are pointed at the wrong element. */
    const p = introParagraph();
    expect(p).toContain("font-serif");
    expect(p).toContain("text-[19px]");
  });

  it("no longer carries the tint that made it read as a table header", () => {
    const start = SOURCE.indexOf("export function SettingsIntroBand");
    const band = SOURCE.slice(start, SOURCE.indexOf("function TopicState"));
    expect(band).not.toContain("bg-bg-tint");
  });
});
