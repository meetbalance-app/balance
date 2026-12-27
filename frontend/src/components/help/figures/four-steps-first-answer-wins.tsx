/**
 * FOUR STEPS, FIRST ANSWER WINS — the order a transaction is tried in, and where the answer goes.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. *Categories and rules* is past the length where the help
 * draws (the owner's rule of 24 September 2026: above 1,500 words at least one drawing), and its
 * spine is an order: four steps, tried one after another, the first that answers stopping the walk
 * — and then a fork, filed on its own or kept as a proposal for **Questions**. The article says it
 * across five sections; a reader wondering why a row landed where it did reads the order faster.
 *
 * EVERY CLAIM ON IT IS THE ARTICLE'S OWN: the four steps and their order; your choice as a rule,
 * the memory of a correction, or the row set by hand; filed on its own when you taught it or at
 * 98% measured right with the bank's code beside it; the model's answer only ever a proposal;
 * everything else Uncategorised with the answer kept, asked per counterparty on Questions.
 *
 * HER REVIEW OF 24 SEPTEMBER 2026 (B8). No colour: colour is for the four figures alone (her rule
 * 4), and *Filed on its own* and *Asked on Questions* are neither Safe to spend, nor an account
 * balance, nor what leaves the household — so everything is ink and muted ink, and the edge carries
 * the difference: both outcomes solid, *only ever a proposal* dashed. The bold names are 11.5px,
 * her maximum; they were 12.5. The width cap of 700 is held for every drawing in `help-blocks.tsx`.
 */

/**
 * THE LABELSET, written out — her §5. The help surface is English-only by a settled decision
 * (`help-ui.ts`), so these are not i18n keys; they are what a translator would be handed.
 */
const L = {
  title: "Four steps in order, and the first that answers decides",
  desc:
    "A transaction is tried against four steps in this order: your own transfers, your choice " +
    "(a rule you wrote, what Balance remembers of your corrections, or a category you set on the " +
    "row), the shops Balance knows, and smart guessing. The first step that answers stops the " +
    "walk. The answer is filed on its own when you taught it or when that step has measured at " +
    "least 98 percent right with the bank's transaction code beside it; otherwise the transaction " +
    "stays Uncategorized with the answer kept as a proposal, and Questions asks about it one " +
    "counterparty at a time. Smart guessing only ever proposes.",
  header: "TRIED IN THIS ORDER — THE FIRST THAT ANSWERS DECIDES",
  s1: "1 · Your own transfers",
  s1_sub: "both sides of a move",
  s2: "2 · Your choice",
  s2_sub: "rule · memory · the row",
  s3: "3 · Shops Balance knows",
  s3_sub: "chains and kinds of business",
  s4: "4 · Smart guessing",
  s4_sub: "learns from your corrections",
  filed: "Filed on its own",
  filed_sub: "the answer is the category",
  asked: "Asked on Questions",
  asked_sub: "Uncategorized, the answer kept as a proposal",
  always_proposal: "only ever a proposal",
  question: "Taught by you, or 98% measured right?",
  yes: "yes",
  no: "no",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

const STEPS = [
  { title: L.s1, sub: L.s1_sub },
  { title: L.s2, sub: L.s2_sub },
  { title: L.s3, sub: L.s3_sub },
  { title: L.s4, sub: L.s4_sub },
] as const;

const STEP = { y: 28, w: 158, h: 54, gap: 22 } as const;

export function FourStepsFirstAnswerWins() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const primary = "rgb(var(--c-text-primary, 36 30 22))";
  const border = "rgb(var(--c-border-strong, 209 203 188))";
  const elevated = "rgb(var(--c-bg-elevated, 240 236 227))";
  const xOf = (i: number) => i * (STEP.w + STEP.gap);
  const busY = 104;
  const outY = 176;
  const yesX = xOf(0) + STEP.w / 2;
  const noX = xOf(2) + STEP.w / 2;
  return (
    <svg viewBox="0 0 700 244" role="img" aria-labelledby="fsw-t fsw-d" className="h-auto w-full">
      <title id="fsw-t">{L.title}</title>
      <desc id="fsw-d">{L.desc}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.header}
        </text>

        {STEPS.map((step, i) => (
          <g key={step.title}>
            <rect
              x={xOf(i)}
              y={STEP.y}
              width={STEP.w}
              height={STEP.h}
              rx={10}
              style={{ fill: elevated, stroke: border }}
            />
            <text
              x={xOf(i) + 12}
              y={STEP.y + 23}
              style={{ fontSize: "11.5px", fontWeight: "600", fill: primary }}
            >
              {step.title}
            </text>
            <text x={xOf(i) + 12} y={STEP.y + 41} style={{ fontSize: "10.5px", fill: muted }}>
              {step.sub}
            </text>
            {i < STEPS.length - 1 && (
              <path
                d={`M${xOf(i) + STEP.w + 5} ${STEP.y + STEP.h / 2 - 4} L${xOf(i) + STEP.w + 13} ${STEP.y + STEP.h / 2} L${xOf(i) + STEP.w + 5} ${STEP.y + STEP.h / 2 + 4} Z`}
                style={{ fill: muted }}
              />
            )}
          </g>
        ))}

        {/* THE FORK. Steps 1-3 answer into one question; step 4 only ever proposes. */}
        {[0, 1, 2].map((i) => (
          <line
            key={i}
            x1={xOf(i) + STEP.w / 2}
            y1={STEP.y + STEP.h}
            x2={xOf(i) + STEP.w / 2}
            y2={busY}
            style={{ stroke: muted, strokeWidth: 1.2 }}
          />
        ))}
        <line
          x1={xOf(0) + STEP.w / 2}
          y1={busY}
          x2={xOf(2) + STEP.w / 2}
          y2={busY}
          style={{ stroke: muted, strokeWidth: 1.2 }}
        />
        <text
          x={xOf(1) + STEP.w / 2}
          y={busY + 20}
          textAnchor="middle"
          style={{ fontSize: "11px", fontWeight: "600", fill: primary }}
        >
          {L.question}
        </text>
        {[
          { x: yesX, color: primary, label: L.yes, dashed: false },
          { x: noX, color: primary, label: L.no, dashed: false },
          { x: xOf(3) + STEP.w / 2, color: muted, label: "", dashed: true },
        ].map((arrow) => (
          <g key={arrow.x}>
            <line
              x1={arrow.x}
              y1={arrow.dashed ? STEP.y + STEP.h : busY}
              x2={arrow.x}
              y2={outY - 6}
              style={{
                stroke: arrow.color,
                strokeWidth: 1.6,
                strokeDasharray: arrow.dashed ? "4 3" : undefined,
              }}
            />
            <path
              d={`M${arrow.x - 4} ${outY - 8} L${arrow.x} ${outY} L${arrow.x + 4} ${outY - 8} Z`}
              style={{ fill: arrow.color }}
            />
            {arrow.label && (
              <text x={arrow.x + 7} y={outY - 14} style={{ fontSize: "10.5px", fill: arrow.color }}>
                {arrow.label}
              </text>
            )}
          </g>
        ))}
        <text
          x={xOf(3) + STEP.w / 2 - 8}
          y={outY - 30}
          textAnchor="end"
          style={{ fontSize: "10.5px", fill: muted }}
        >
          {L.always_proposal}
        </text>

        <rect
          x={xOf(0)}
          y={outY}
          width={2 * STEP.w + STEP.gap}
          height={52}
          rx={10}
          style={{ fill: elevated, stroke: primary, strokeWidth: 1.4 }}
        />
        <text
          x={xOf(0) + 14}
          y={outY + 22}
          style={{ fontSize: "11.5px", fontWeight: "600", fill: primary }}
        >
          {L.filed}
        </text>
        <text x={xOf(0) + 14} y={outY + 40} style={{ fontSize: "10.5px", fill: muted }}>
          {L.filed_sub}
        </text>

        <rect
          x={xOf(2)}
          y={outY}
          width={2 * STEP.w + STEP.gap - 2}
          height={52}
          rx={10}
          style={{ fill: elevated, stroke: primary, strokeWidth: 1.4 }}
        />
        <text
          x={xOf(2) + 14}
          y={outY + 22}
          style={{ fontSize: "11.5px", fontWeight: "600", fill: primary }}
        >
          {L.asked}
        </text>
        <text x={xOf(2) + 14} y={outY + 40} style={{ fontSize: "10.5px", fill: muted }}>
          {L.asked_sub}
        </text>
      </g>
    </svg>
  );
}
