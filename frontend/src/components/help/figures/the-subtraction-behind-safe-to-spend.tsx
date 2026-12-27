/**
 * THE SUBTRACTION BEHIND SAFE TO SPEND — three accounts, one of which counts, minus what is
 * already promised: the bills still due, and what is open on the cards (four parts since #1883).
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. Safe to spend is the figure readers ask about most, and the
 * two things that surprise them are both subtractions the prose has to spend a paragraph on: that
 * savings and broker cash are NOT in the buffer, and that the number is therefore lower than the
 * balance on purpose. A reader who sees the three boxes with two of them struck out has the whole
 * of "What is not in the buffer" before reading it.
 *
 * NOT CONVERTED FROM A DELIVERY. The ten figures before this one are the designer's, traced from
 * `SPEC/tekeningen/`. This one is built here, from her tokens and the measures the others
 * established — same viewBox width, same type sizes, same `--c-fig-*` families in the same roles
 * (balance for what you hold, outflow for what leaves, safe for what is left, worth for what is
 * deliberately not counted). If she wants it drawn differently, the labelset and the geometry are
 * both in this file and nothing else reads them.
 */

/**
 * THE LABELSET, written out — her §5: "de labelset per tekening opgeschreven, zodat een vertaler
 * weet wat er te vertalen is zonder de SVG te openen". It is also what keeps this file inside the
 * house rule: `eslint.config.mjs` errors on JSX text containing a letter anywhere under
 * `src/components/**`, and an expression is not JSX text. The help surface is English-only by a
 * settled decision (`help-ui.ts`), so these are not i18n keys — they are the list a translator
 * would be handed on the day that decision changes.
 *
 * `title` is the drawing's accessible name and `desc` its long description; both are referenced by
 * `aria-labelledby`, so a screen reader gets the whole lesson without seeing the picture.
 */
const L = {
  lower_than_your_balance: "Lower than your balance, and that is the point",
  three_accounts_hold:
    "Three accounts hold 2,140 dollars in a checking account, 6,205 in vacation savings and 5,350 in a " +
    "broker. Only the checking account is in the buffer; savings and broker cash are deliberately " +
    "left out. From that buffer of 2,140 dollars, 1,180 dollars of recurring bills still due this " +
    "month and 360 dollars open on a credit card are subtracted, leaving 600 dollars safe to spend — " +
    "40 dollars a day for the 15 days left in the month.",
  what_is_in_your_accounts: "WHAT IS IN YOUR ACCOUNTS",
  current_account: "Checking",
  n2_140: "$2,140",
  in_the_buffer: "in the buffer",
  holiday_savings: "Vacation savings",
  n6_205: "$6,205",
  broker: "Broker",
  n5_350: "$5,350",
  money_you_decided_not: "money you decided not to spend — not in the buffer",
  buffer: "Buffer",
  n2_140_2: "$2,140",
  upcoming_bills: "Upcoming bills",
  n1_180: "−$1,180",
  seven_recurring_charges: "7 recurring charges still due this month",
  card_balances_due: "Card balances due",
  n360: "−$360",
  open_on_one_card: "open on 1 credit card",
  safe_to_spend: "Safe to spend",
  n600: "$600",
  n40_a_day: "$40 a day, 15 days left",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** The one place the three account boxes agree about their geometry. */
const BOX = { y: 34, h: 62, w: 204 } as const;
const COL = [0, 220, 440] as const;

export function TheSubtractionBehindSafeToSpend() {
  return (
    <svg viewBox="0 0 700 318" role="img" aria-labelledby="sts-t sts-d" className="h-auto w-full">
      <title id="sts-t">{L.lower_than_your_balance}</title>
      <desc id="sts-d">{L.three_accounts_hold}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{
            fontSize: "10.5px",
            fontWeight: "600",
            letterSpacing: ".09em",
            fill: "rgb(var(--c-text-muted, 110 99 85))",
          }}
        >
          {L.what_is_in_your_accounts}
        </text>

        {/* THE ONE THAT COUNTS. Solid, and in the balance family the other figures use for money
            you hold — so a reader who has met `which-balance-counts-where` recognises the role
            before reading the label. */}
        <rect
          x={COL[0]}
          y={BOX.y}
          width={BOX.w}
          height={BOX.h}
          rx={10}
          style={{
            fill: "rgb(var(--c-fig-balance-bg, 239 230 206))",
            stroke: "rgb(var(--c-fig-balance-line, 201 183 132))",
          }}
        />
        <text
          x={COL[0] + 16}
          y={BOX.y + 24}
          style={{ fontSize: "12px", fill: "rgb(var(--c-fig-balance, 107 83 17))" }}
        >
          {L.current_account}
        </text>
        <text
          x={COL[0] + 16}
          y={BOX.y + 47}
          style={{
            fontSize: "18px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-balance, 107 83 17))",
          }}
        >
          {L.n2_140}
        </text>
        <text
          x={COL[0] + 16}
          y={BOX.y + BOX.h + 18}
          style={{ fontSize: "11px", fill: "rgb(var(--c-fig-balance, 107 83 17))" }}
        >
          {L.in_the_buffer}
        </text>

        {/* THE TWO THAT DO NOT. Dashed rather than faded: a faded box reads as "loading" or
            "disabled", and neither is true — these accounts are perfectly real and deliberately
            outside the sum. */}
        {[
          { x: COL[1], name: L.holiday_savings, amount: L.n6_205 },
          { x: COL[2], name: L.broker, amount: L.n5_350 },
        ].map((box) => (
          <g key={box.name}>
            <rect
              x={box.x}
              y={BOX.y}
              width={BOX.w}
              height={BOX.h}
              rx={10}
              strokeDasharray="5 4"
              style={{
                fill: "rgb(var(--c-bg-elevated, 240 236 227))",
                stroke: "rgb(var(--c-border-strong, 209 203 188))",
              }}
            />
            <text
              x={box.x + 16}
              y={BOX.y + 24}
              style={{ fontSize: "12px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
            >
              {box.name}
            </text>
            <text
              x={box.x + 16}
              y={BOX.y + 47}
              style={{
                fontSize: "18px",
                fontWeight: "600",
                fill: "rgb(var(--c-text-muted, 110 99 85))",
              }}
            >
              {box.amount}
            </text>
          </g>
        ))}
        <text
          x={COL[1] + 16}
          y={BOX.y + BOX.h + 18}
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.money_you_decided_not}
        </text>

        <line
          x1={0}
          y1={140}
          x2={700}
          y2={140}
          style={{ stroke: "rgb(var(--c-border, 227 222 210))" }}
        />

        {/* THE SUBTRACTION, on one column so the three amounts line up under each other — which is
            the whole argument: a reader can see that the last line is smaller than the first
            without reading a single word. */}
        <text
          x={0}
          y={175}
          style={{ fontSize: "13px", fill: "rgb(var(--c-fig-balance, 107 83 17))" }}
        >
          {L.buffer}
        </text>
        <text
          x={300}
          y={175}
          textAnchor="end"
          style={{
            fontSize: "17px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-balance, 107 83 17))",
          }}
        >
          {L.n2_140_2}
        </text>

        <text
          x={0}
          y={207}
          style={{ fontSize: "13px", fill: "rgb(var(--c-fig-outflow, 142 65 48))" }}
        >
          {L.upcoming_bills}
        </text>
        <text
          x={300}
          y={207}
          textAnchor="end"
          style={{
            fontSize: "17px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-outflow, 142 65 48))",
          }}
        >
          {L.n1_180}
        </text>
        <text
          x={318}
          y={207}
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.seven_recurring_charges}
        </text>

        {/* THE FOURTH PART (#1883, her answer of 1 October 2026): what is open on the cards,
            in the outflow family as the bills are, last in the row as on the card. */}
        <text
          x={0}
          y={239}
          style={{ fontSize: "13px", fill: "rgb(var(--c-fig-outflow, 142 65 48))" }}
        >
          {L.card_balances_due}
        </text>
        <text
          x={300}
          y={239}
          textAnchor="end"
          style={{
            fontSize: "17px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-outflow, 142 65 48))",
          }}
        >
          {L.n360}
        </text>
        <text
          x={318}
          y={239}
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.open_on_one_card}
        </text>

        <line
          x1={0}
          y1={256}
          x2={300}
          y2={256}
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))" }}
        />

        <rect
          x={0}
          y={268}
          width={308}
          height={42}
          rx={10}
          style={{
            fill: "rgb(var(--c-fig-safe-bg, 222 230 220))",
            stroke: "rgb(var(--c-fig-safe-line, 168 184 166))",
          }}
        />
        <text
          x={14}
          y={295}
          style={{
            fontSize: "13px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-safe, 63 86 66))",
          }}
        >
          {L.safe_to_spend}
        </text>
        <text
          x={294}
          y={296}
          textAnchor="end"
          style={{
            fontSize: "20px",
            fontWeight: "600",
            fill: "rgb(var(--c-fig-safe, 63 86 66))",
          }}
        >
          {L.n600}
        </text>
        <text
          x={318}
          y={295}
          style={{ fontSize: "11px", fill: "rgb(var(--c-text-muted, 110 99 85))" }}
        >
          {L.n40_a_day}
        </text>
      </g>
    </svg>
  );
}
