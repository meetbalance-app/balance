/**
 * THE PARTS ADD UP TO THE WHOLE — one payment split across three categories, and the four rules
 * that decide whether it saves.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. The split panel is the one place in the transaction list that
 * REFUSES, and the article has to spend a paragraph on why: *"every part needs a real category, no
 * part may be zero, every part must carry the same sign as the transaction, and the parts must add
 * up to its amount to within half a cent. Anything else is refused rather than saved."* Four rules
 * in a sentence is a list to memorise; four rules beside the sum they guard is a picture.
 *
 * THE SIGN IS THE HALF READERS GET WRONG, which is why the drawing carries it everywhere. The
 * article is explicit: *"The figure it names is the transaction's own signed amount, so for a
 * payment out it is negative — a €48.60 payment asks the parts to add up to −€48.60."* A drawing
 * with bare positive numbers would teach the arithmetic and lose the rule.
 *
 * CHECKED BEFORE IT WAS DRAWN, because the previous brief on this list turned out to be false.
 * `api/v1/endpoints/transactions.py:2053` refuses a split whose total differs from the parent by
 * more than `_SPLIT_SUM_TOLERANCE` (`MONEY_EPSILON`), with "Split amounts must sum to the
 * transaction amount." The half cent in the article and the tolerance in the code are the same
 * rule, and the drawing says half a cent because that is what a reader can act on.
 */

/**
 * THE LABELSET, written out — her §5: "de labelset per tekening opgeschreven, zodat een vertaler
 * weet wat er te vertalen is zonder de SVG te openen". It is also what keeps this file inside the
 * house rule: `eslint.config.mjs` errors on JSX text containing a letter anywhere under
 * `src/components/**`, and an expression is not JSX text. The help surface is English-only by a
 * settled decision (`help-ui.ts`), so these are not i18n keys — they are the list a translator
 * would be handed on the day that decision changes.
 */
const L = {
  a_split_that_does_not_add_up: "A split that does not add up is refused, not saved",
  one_payment_of_48_60:
    "One payment of 48.60 dollars out is split across three categories: groceries 28.40, gifts 15.20 " +
    "and household 5.00, all negative, adding up to minus 48.60 — the transaction's own signed " +
    "amount — so it saves. Change one part so the three add up to minus 45.60 and the panel " +
    "refuses it: there is no half-saved split.",
  one_payment_three_categories: "ONE PAYMENT, THREE CATEGORIES",
  albert_heijn: "Trader Joe's",
  n48_60: "−$48.60",
  groceries: "Groceries",
  n28_40: "−$28.40",
  gifts: "Gifts",
  n15_20: "−$15.20",
  household: "Household",
  n5_00: "−$5.00",
  the_parts: "The parts",
  saved: "adds up — saved",
  or_this: "OR THIS, WHICH IS REFUSED",
  n25_40: "−$25.40",
  n45_60: "−$45.60",
  three_euros_short: "$3 short — the panel will not save it",
  every_part_a_real_category: "every part a real category",
  no_part_zero: "no part zero",
  the_same_sign: "the same sign as the payment",
  within_half_a_cent: "adding up to within half a cent",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** The split that saves, and the one that does not — the same three rows, one figure changed. */
const GOOD = [
  { name: L.groceries, amount: L.n28_40 },
  { name: L.gifts, amount: L.n15_20 },
  { name: L.household, amount: L.n5_00 },
] as const;

const ROW = 26;

export function ThePartsAddUpToTheWhole() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const safe = "rgb(var(--c-fig-safe, 63 86 66))";
  const outflow = "rgb(var(--c-fig-outflow, 142 65 48))";
  const ink = "rgb(var(--c-text-primary, 36 30 22))";
  return (
    <svg viewBox="0 0 700 318" role="img" aria-labelledby="spl-t spl-d" className="h-auto w-full">
      <title id="spl-t">{L.a_split_that_does_not_add_up}</title>
      <desc id="spl-d">{L.one_payment_of_48_60}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.one_payment_three_categories}
        </text>

        {/* THE WHOLE, on the left — the figure the parts are measured against. */}
        <rect
          x={0}
          y={24}
          width={220}
          height={56}
          rx={10}
          style={{
            fill: "rgb(var(--c-fig-balance-bg, 239 230 206))",
            stroke: "rgb(var(--c-fig-balance-line, 201 183 132))",
          }}
        />
        <text
          x={16}
          y={46}
          style={{ fontSize: "12.5px", fill: "rgb(var(--c-fig-balance, 107 83 17))" }}
        >
          {L.albert_heijn}
        </text>
        <text
          x={16}
          y={68}
          style={{
            fontSize: "19px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-balance, 107 83 17))",
          }}
        >
          {L.n48_60}
        </text>

        {/* THE PARTS, on the right, with their own total under a rule — the shape of a sum, so the
            equality is read rather than asserted. */}
        <text x={272} y={20} style={{ fontSize: "11px", fill: muted }}>
          {L.the_parts}
        </text>
        {GOOD.map((part, i) => (
          <g key={part.name}>
            <text x={272} y={40 + i * ROW} style={{ fontSize: "12.5px", fill: ink }}>
              {part.name}
            </text>
            <text
              x={470}
              y={40 + i * ROW}
              textAnchor="end"
              style={{ fontSize: "12.5px", fill: ink }}
            >
              {part.amount}
            </text>
          </g>
        ))}
        <line
          x1={272}
          y1={50 + 2 * ROW}
          x2={470}
          y2={50 + 2 * ROW}
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))" }}
        />
        <text
          x={470}
          y={72 + 2 * ROW}
          textAnchor="end"
          style={{ fontSize: "17px", fontWeight: "600", fill: safe }}
        >
          {L.n48_60}
        </text>
        <text x={484} y={72 + 2 * ROW} style={{ fontSize: "11.5px", fill: safe }}>
          {L.saved}
        </text>

        <line
          x1={0}
          y1={166}
          x2={700}
          y2={166}
          style={{ stroke: "rgb(var(--c-border, 227 222 210))" }}
        />

        {/* THE SAME SPLIT WITH ONE FIGURE CHANGED. Drawn rather than described, because "it is
            refused" is only meaningful beside the thing that would have saved. */}
        <text
          x={0}
          y={192}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.or_this}
        </text>
        <text x={272} y={214} style={{ fontSize: "12.5px", fill: ink }}>
          {L.groceries}
        </text>
        <text x={470} y={214} textAnchor="end" style={{ fontSize: "12.5px", fill: outflow }}>
          {L.n25_40}
        </text>
        <text x={272} y={214 + ROW} style={{ fontSize: "12.5px", fill: ink }}>
          {L.gifts}
        </text>
        <text x={470} y={214 + ROW} textAnchor="end" style={{ fontSize: "12.5px", fill: ink }}>
          {L.n15_20}
        </text>
        <text x={272} y={214 + 2 * ROW} style={{ fontSize: "12.5px", fill: ink }}>
          {L.household}
        </text>
        <text x={470} y={214 + 2 * ROW} textAnchor="end" style={{ fontSize: "12.5px", fill: ink }}>
          {L.n5_00}
        </text>
        <line
          x1={272}
          y1={224 + 2 * ROW}
          x2={470}
          y2={224 + 2 * ROW}
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))" }}
        />
        <text
          x={470}
          y={246 + 2 * ROW}
          textAnchor="end"
          style={{ fontSize: "17px", fontWeight: "600", fill: outflow }}
        >
          {L.n45_60}
        </text>
        <text x={484} y={246 + 2 * ROW} style={{ fontSize: "11.5px", fill: outflow }}>
          {L.three_euros_short}
        </text>

        {/* THE FOUR RULES, beside the sum they guard. */}
        <text x={0} y={214} style={{ fontSize: "11px", fill: muted }}>
          {L.every_part_a_real_category}
        </text>
        <text x={0} y={214 + 20} style={{ fontSize: "11px", fill: muted }}>
          {L.no_part_zero}
        </text>
        <text x={0} y={214 + 40} style={{ fontSize: "11px", fill: muted }}>
          {L.the_same_sign}
        </text>
        <text x={0} y={214 + 60} style={{ fontSize: "11px", fill: muted }}>
          {L.within_half_a_cent}
        </text>
      </g>
    </svg>
  );
}
