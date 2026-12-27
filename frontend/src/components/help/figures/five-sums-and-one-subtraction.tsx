/**
 * FIVE SUMS AND ONE SUBTRACTION — the whole of net worth, in the article's own opening sentence.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING, and why it is this one rather than the brief that asked for
 * it. The exemption entry read "assets against debts on one line, with the date every valuation is
 * read on" — a fair guess, and the article turns out to say something simpler and stronger in its
 * first line: *"Five sums and one subtraction. Nothing else is in it."* A reader's real question
 * about this figure is what is IN it, and the answer is a list of five with a minus on the last.
 *
 * THE TWO CLAUSES UNDER IT ARE THE ONES THE ARTICLE REPEATS, so they are on the drawing rather
 * than left to the prose: every part counts ACTIVE ROWS ONLY, and switching one off changes the
 * figure from that day forward because days already recorded are never rewritten; and a currency
 * with no rate is WITHHELD as a dash rather than estimated, which is not the same as zero.
 *
 * THE FIGURES ARE ILLUSTRATION AND THEY ADD UP. 14,208 + 22,500 + 3,140 + 285,000 = 324,848, less
 * 218,400 = 106,448. A drawing of a sum whose own arithmetic is wrong teaches a reader to distrust
 * the one on their screen.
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
  five_sums_and_one_subtraction: "Five sums and one subtraction — nothing else is in it",
  accounts_investments_crypto:
    "Net worth is the balance of every account, plus recorded holdings at the value you last typed, " +
    "plus wallets at their last good value, plus possessions you entered, minus the debts you entered. In this " +
    "example 14,208 plus 22,500 plus 3,140 plus 285,000 is 324,848, less 218,400 of debt, leaving " +
    "106,448. Every part counts active rows only, and a currency with no rate is withheld as a " +
    "dash rather than estimated.",
  what_is_in_it: "WHAT IS IN IT",
  accounts: "Accounts",
  accounts_hold: "every account you have, linked or by hand",
  n14_208: "$14,208",
  investments: "+ Investments",
  investments_hold: "at the value you last typed — no market prices are fetched",
  n22_500: "$22,500",
  crypto: "+ Crypto",
  crypto_hold: "your wallets, valued at their last good sync",
  n3_140: "$3,140",
  possessions: "+ Possessions",
  possessions_hold: "property, vehicles, valuables, cash, money owed to you",
  n285_000: "$285,000",
  debts: "− Debts",
  debts_hold: "mortgages, loans, credit — the ones you entered",
  n218_400: "$218,400",
  net_worth: "Net worth",
  n106_448: "$106,448",
  active_rows_only:
    "Active rows only. Switch one off and it leaves the figure that day — never backwards, because " +
    "days already recorded are not rewritten.",
  a_dash_is_withheld:
    "A currency with no rate is withheld as a dash. A dash means not measured; it never means zero.",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/* `minus` on EVERY row, not only the last: `as const` on a mixed tuple gives each element its own
   type, and a property four of the five lack cannot be read off the union. Spelling `false` four
   times is the cheapest honest shape — the alternative is a type annotation that repeats the
   labelset's own strings. */
const PARTS = [
  { name: L.accounts, holds: L.accounts_hold, amount: L.n14_208, minus: false },
  { name: L.investments, holds: L.investments_hold, amount: L.n22_500, minus: false },
  { name: L.crypto, holds: L.crypto_hold, amount: L.n3_140, minus: false },
  { name: L.possessions, holds: L.possessions_hold, amount: L.n285_000, minus: false },
  { name: L.debts, holds: L.debts_hold, amount: L.n218_400, minus: true },
] as const;

const TOP = 34;
const ROW = 40;

export function FiveSumsAndOneSubtraction() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const ink = "rgb(var(--c-text-primary, 36 30 22))";
  const outflow = "rgb(var(--c-fig-outflow, 142 65 48))";
  const worth = "rgb(var(--c-fig-worth, 68 83 107))";
  const ruleY = TOP + PARTS.length * ROW - 14;
  return (
    <svg viewBox="0 0 700 306" role="img" aria-labelledby="nw-t nw-d" className="h-auto w-full">
      <title id="nw-t">{L.five_sums_and_one_subtraction}</title>
      <desc id="nw-d">{L.accounts_investments_crypto}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.what_is_in_it}
        </text>

        {PARTS.map((part, i) => {
          const y = TOP + i * ROW;
          return (
            <g key={part.name}>
              <text
                x={0}
                y={y}
                style={{
                  fontSize: "13px",
                  fontWeight: "600",
                  fill: part.minus ? outflow : ink,
                }}
              >
                {part.name}
              </text>
              <text x={0} y={y + 16} style={{ fontSize: "11px", fill: muted }}>
                {part.holds}
              </text>
              <text
                x={540}
                y={y}
                textAnchor="end"
                style={{
                  fontSize: "15px",
                  fontWeight: "600",
                  fill: part.minus ? outflow : ink,
                }}
              >
                {part.amount}
              </text>
            </g>
          );
        })}

        <line
          x1={0}
          y1={ruleY}
          x2={540}
          y2={ruleY}
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))" }}
        />
        <text x={0} y={ruleY + 26} style={{ fontSize: "14px", fontWeight: "600", fill: worth }}>
          {L.net_worth}
        </text>
        <text
          x={540}
          y={ruleY + 26}
          textAnchor="end"
          style={{ fontSize: "20px", fontWeight: "600", fill: worth }}
        >
          {L.n106_448}
        </text>

        <text x={0} y={ruleY + 56} style={{ fontSize: "10.5px", fill: muted }}>
          {L.active_rows_only}
        </text>
        <text x={0} y={ruleY + 74} style={{ fontSize: "10.5px", fill: muted }}>
          {L.a_dash_is_withheld}
        </text>
      </g>
    </svg>
  );
}
