/**
 * The note is the only block whose content nobody computed, and that is exactly why it is measured.
 *
 * The owner's sentence for it: "een met de hand getypt bedrag in dezelfde inkt, dezelfde kolom en op
 * hetzelfde vel als de gerekende bedragen, is een getal dat eruitziet als gemeten en dat het niet
 * is." Three things keep those apart, and all three are assertions here rather than intentions: the
 * face and the ink (the body face in the secondary ink, never the amount face), the place (a running
 * line, never an aligning column), and the WORD — a chip beside the title that says the sentence was
 * written.
 */
import { describe, expect, it, vi } from "vitest";
import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { renderWithI18n } from "@/test/render";

import { NOTE_COUNTER_FROM, NOTE_MAX_LENGTH, ReportNoteBlock } from "./report-note-block";
import { ScopeChip } from "./scope-chip";

describe("a sentence the reader typed", () => {
  it("says so, in the same chip every other block uses for its provenance", () => {
    const { container } = renderWithI18n(<ScopeChip written />);
    const chip = container.querySelector("[data-scope-chip]");
    expect(chip?.getAttribute("data-scope-chip")).toBe("written");
    expect(chip?.textContent?.trim()).toBe("Written");
    /* THE LONGER SENTENCE IS THE TITLE, exactly as it is for the twelve that read data — so the
       chip is one word on the page and a full explanation to anyone who asks for it. */
    expect(chip?.getAttribute("title")).toMatch(/typed by the reader/i);
  });

  it("is not the amount face and not the primary ink, with or without a heading", () => {
    const { container, unmount } = renderWithI18n(
      <ReportNoteBlock text="De piek in juli is de jaarlijkse premie van € 1.284,00." />,
    );
    const field = container.querySelector("textarea");
    expect(field?.className).toContain("text-[12.5px]");
    expect(field?.className).toContain("text-text-secondary");
    /* `.num` IS THE AMOUNT FACE. A note that carried it would put a typed figure in the serif the
       computed ones use — the single thing this block must never look like. */
    expect(field?.className).not.toContain("num");
    expect(field?.className).not.toContain("tabular");
    unmount();

    const withHeading = renderWithI18n(<ReportNoteBlock text="Same sentence." showHeading />);
    const headed = withHeading.container.querySelector("textarea");
    expect(headed?.className).not.toContain("num");
    expect(headed?.className).not.toContain("tabular");
    withHeading.unmount();
  });

  it("prints nothing at all when it is empty — leeg drukt niet", () => {
    const { container } = renderWithI18n(<ReportNoteBlock text="   " editable={false} />);
    expect(container.querySelector("[data-note-block]")).toBeNull();
    /* And on the canvas the same emptiness is an invitation, not an absence. */
    const canvas = renderWithI18n(<ReportNoteBlock text="" />);
    expect(canvas.container.querySelector("textarea")?.getAttribute("placeholder")).toBe(
      "Click and type. As long as it is empty, it does not go in the PDF.",
    );
  });

  it("is one paragraph: a return does not start a second one", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderWithI18n(<ReportNoteBlock text="" onChange={onChange} />);
    const field = screen.getByRole("textbox");
    await user.type(field, "first{Enter}second");
    for (const [value] of onChange.mock.calls) {
      expect(value).not.toContain("\n");
    }
  });

  it("counts down only over the last hundred characters, and stops at five hundred", () => {
    const short = renderWithI18n(
      <ReportNoteBlock text={"x".repeat(NOTE_MAX_LENGTH - NOTE_COUNTER_FROM)} />,
    );
    expect(short.container.querySelector("[data-note-remaining]")).toBeNull();
    short.unmount();

    const near = renderWithI18n(<ReportNoteBlock text={"x".repeat(NOTE_MAX_LENGTH - 12)} />);
    expect(
      near.container.querySelector("[data-note-remaining]")?.getAttribute("data-note-remaining"),
    ).toBe("12");
    expect(near.container.querySelector("textarea")?.getAttribute("maxLength")).toBe(
      String(NOTE_MAX_LENGTH),
    );
  });
});
