import React from "react";

/**
 * A SENTENCE WITH ONE PART CARRYING THE WEIGHT, kept as ONE string.
 *
 * "**Samenvoegen verwijdert niets** — de tweede transactie wordt verborgen": the emphasis is part
 * of what the sentence means, not decoration applied afterwards. Splitting it into two keys and
 * gluing them in JSX would hand a translator two fragments and let the word order of twenty-two
 * languages fall where it may — the exact failure `check-i18n-placeholder-glue` exists for, one
 * level up.
 *
 * So the marker travels inside the string, where a translator can see the whole sentence and move
 * the emphasis to wherever their grammar puts it. `**` because every translator already reads it.
 */
export function Emphasised({
  text,
  className,
  // The ink is the default because emphasis usually means "this clause, in the reading colour".
  // A line that is already carrying a colour of its own — a warning, say — passes the weight
  // alone and lets the strong inherit, or the emphasis would repaint the sentence mid-way.
  strongClassName = "font-semibold text-text-primary",
}: {
  text: string;
  className?: string;
  strongClassName?: string;
}) {
  const parts = text.split("**");
  return (
    <span className={className}>
      {parts.map((part, i) =>
        // Odd indices are what stood between the markers.
        i % 2 === 1 ? (
          <strong key={i} className={strongClassName}>
            {part}
          </strong>
        ) : (
          <React.Fragment key={i}>{part}</React.Fragment>
        ),
      )}
    </span>
  );
}
