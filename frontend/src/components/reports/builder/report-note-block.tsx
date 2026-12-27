"use client";

import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

/** Her §22: one paragraph, five hundred characters, no formatting, no second paragraph.
 *  @internal Test seam (#1560): the test writes up to the limit. */
export const NOTE_MAX_LENGTH = 500;
/** The counter appears under a hundred remaining — not before, or it is furniture.
 *  @internal Test seam (#1560): the test writes up to the threshold. */
export const NOTE_COUNTER_FROM = 100;

/**
 * The note block — her §22, and **the only block in a report that reads no data**.
 *
 * YOU TYPE ON THE PAPER, not in the inspector. "Bij elk ander blok is de inhoud data; hier ís de
 * inhoud de invoer, en die hoort te staan waar hij komt te staan — zelfde regelbreedte, zelfde
 * regelafstand als op de afdruk."
 *
 * THE WORD IS OURS, and it answers a real risk rather than a stylistic one. The owner put it
 * plainly: a hand-typed amount in the same ink, the same column and on the same sheet as the
 * computed ones is a figure that looks measured and is not. Measured against her own drawing, her
 * form already separates it on two of the three axes — the note is the body face in the secondary
 * ink, in a running line, where a computed amount is the serif in the primary ink in an aligning
 * column. What it did not have was ATTRIBUTION: every other block says what it counted, in a chip
 * beside its title that she designed herself, and this one said nothing at all.
 *
 * So it carries the same chip, with a thirteenth value: **written**. One word, in her own form,
 * where a reader already looks for the provenance of a block — and it is the only one of the three
 * axes that reaches the reader of a PDF without asking them to recognise a typeface.
 */
export function ReportNoteBlock({
  text,
  showHeading,
  heading,
  onChange,
  editable = true,
}: {
  text: string;
  showHeading?: boolean;
  heading?: string;
  onChange?: (next: string) => void;
  /** False on the printed page and in a shared read-only view: a note is typed once, where it lives. */
  editable?: boolean;
}) {
  const t = useT();
  const remaining = NOTE_MAX_LENGTH - text.length;

  /* WITHOUT A HEADING IT IS A CAPTION to the block above: 12,5px, muted ink, never wider than the
     text column. With one it is an ordinary block and follows §5 — which the page around it draws,
     so all this has to do is stop dimming itself. */
  const body = cn(
    "w-full resize-none border-0 bg-transparent p-0 leading-[1.65] outline-none",
    showHeading ? "text-[13px] text-text-secondary" : "text-[12.5px] text-text-secondary",
  );

  if (!editable) {
    /* "Leeg drukt niet" (§22, and §21 for a page): an empty note is not an empty box on paper,
       it is absent. The invitation belongs to the canvas, never to the sheet that leaves the
       house. */
    if (!text.trim()) return null;
    return (
      <p data-note-block className={cn(body, "max-w-[62ch]")}>
        {text}
      </p>
    );
  }

  return (
    <div data-note-block className="max-w-[62ch]">
      <textarea
        value={text}
        maxLength={NOTE_MAX_LENGTH}
        rows={showHeading ? 3 : 2}
        aria-label={heading || t("reports.builderUi.note.aria")}
        placeholder={t("reports.builderUi.note.placeholder")}
        onChange={(event) => {
          /* ONE PARAGRAPH. A newline is not rejected with a message — it simply is not accepted,
             the same way the character limit is not (§22: "boven de grens neemt het veld niets
             meer aan, zonder foutmelding"). */
          onChange?.(event.target.value.replace(/[\r\n]+/g, " "));
        }}
        onKeyDown={(event) => {
          if (event.key === "Enter") event.preventDefault();
        }}
        className={body}
      />
      {remaining < NOTE_COUNTER_FROM ? (
        <p data-note-remaining={remaining} className="mt-1 text-[10.5px] text-text-muted">
          {t("reports.builderUi.note.remaining", { count: remaining })}
        </p>
      ) : null}
    </div>
  );
}
