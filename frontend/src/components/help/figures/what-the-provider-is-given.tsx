/**
 * WHAT THE PROVIDER IS GIVEN — the boundary, and what crosses it under each of the three choices.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. *The copilot* is the page a reader opens to decide whether an
 * AI provider gets to see their money, and the answer has a shape: a line, with the arithmetic on
 * this side of it and a sentence-writer on the other. The article's own framing is the drawing's
 * spine — *"the figures are computed on this machine, always. A language model is never asked what
 * you spent. It is asked to put an answer into a sentence."*
 *
 * THE BRIEF THAT ASKED FOR THIS SAID "what never leaves the box", AND THAT WOULD HAVE BEEN A
 * HALF-TRUTH. Two of the three choices send nothing; the third sends a named list, and the article
 * spells it out precisely: the questions, the category and account names, the computed figures, a
 * short summary of this month, the facts it remembers, and a shop's name only when asked about. Drawing only the reassuring two would
 * have made the picture an advertisement. Every item on the right is the article's own wording.
 *
 * THE FOURTH ROW IS OFF BY DEFAULT and is drawn dimmer for that reason rather than left out: a
 * reader deciding about a switch needs to see the switch, and a setting that can send individual
 * transactions is the one on this page most worth meeting before it is on.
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
  the_numbers_never_leave: "The numbers are worked out here, whatever you choose",
  under_local_only_nothing:
    "Under Local only and under Ollama, nothing leaves this machine. Under a cloud provider the " +
    "provider receives your questions, your category and account names, the computed figures, " +
    "a short summary of this month, up to 30 facts it remembers about you, and a shop's name when " +
    "your question was about that shop. A separate setting, off by default, " +
    "can also send recent individual transactions with their date, amount and counterparty. In " +
    "every case the figures themselves are computed on this server; the model is asked to put an " +
    "answer into a sentence.",
  computed_here_always: "COMPUTED HERE, ALWAYS — THE MODEL ONLY PHRASES THE REPLY",
  this_machine: "This machine",
  the_provider: "The provider",
  local_only: "Local only",
  local_only_sends: "nothing",
  ollama: "Ollama",
  ollama_sends: "nothing — it runs on this box",
  a_cloud_provider: "A cloud provider",
  cloud_sends_1: "your questions",
  cloud_sends_2: "your category and account names",
  cloud_sends_3: "the computed figures",
  cloud_sends_4: "a short summary of this month",
  cloud_sends_5: "up to 30 facts it remembers about you",
  cloud_sends_6: "a shop's name, only when you asked about that shop",
  and_one_switch: "And one switch, off by default",
  switch_sends: "recent individual transactions — date, amount, counterparty",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** Where the boundary stands. Everything left of it stays; everything right of it is sent. */
const LINE_X = 250;

export function WhatTheProviderIsGiven() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const safe = "rgb(var(--c-fig-safe, 63 86 66))";
  const outflow = "rgb(var(--c-fig-outflow, 142 65 48))";
  const ink = "rgb(var(--c-text-primary, 36 30 22))";
  return (
    <svg viewBox="0 0 700 328" role="img" aria-labelledby="cop-t cop-d" className="h-auto w-full">
      <title id="cop-t">{L.the_numbers_never_leave}</title>
      <desc id="cop-d">{L.under_local_only_nothing}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.computed_here_always}
        </text>

        {/* THE BOUNDARY. Dashed because it is a choice rather than a wall — two of the three
            settings put nothing across it at all. */}
        <line
          x1={LINE_X}
          y1={26}
          x2={LINE_X}
          y2={300}
          strokeDasharray="5 5"
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))" }}
        />
        <text x={0} y={40} style={{ fontSize: "11px", fontWeight: "600", fill: muted }}>
          {L.this_machine}
        </text>
        <text x={LINE_X + 16} y={40} style={{ fontSize: "11px", fontWeight: "600", fill: muted }}>
          {L.the_provider}
        </text>

        <text x={0} y={74} style={{ fontSize: "13px", fontWeight: "600", fill: ink }}>
          {L.local_only}
        </text>
        <text x={LINE_X + 16} y={74} style={{ fontSize: "12.5px", fill: safe }}>
          {L.local_only_sends}
        </text>

        <text x={0} y={104} style={{ fontSize: "13px", fontWeight: "600", fill: ink }}>
          {L.ollama}
        </text>
        <text x={LINE_X + 16} y={104} style={{ fontSize: "12.5px", fill: safe }}>
          {L.ollama_sends}
        </text>

        <text x={0} y={140} style={{ fontSize: "13px", fontWeight: "600", fill: ink }}>
          {L.a_cloud_provider}
        </text>
        {[
          L.cloud_sends_1,
          L.cloud_sends_2,
          L.cloud_sends_3,
          L.cloud_sends_4,
          L.cloud_sends_5,
          L.cloud_sends_6,
        ].map((item, i) => (
          <text
            key={item}
            x={LINE_X + 16}
            y={140 + i * 21}
            style={{ fontSize: "12.5px", fill: outflow }}
          >
            {item}
          </text>
        ))}

        <line
          x1={0}
          y1={280}
          x2={700}
          y2={280}
          style={{ stroke: "rgb(var(--c-border, 227 222 210))" }}
        />
        <text x={0} y={300} style={{ fontSize: "11.5px", fontWeight: "600", fill: muted }}>
          {L.and_one_switch}
        </text>
        <text x={LINE_X + 16} y={300} style={{ fontSize: "11.5px", fill: muted }}>
          {L.switch_sends}
        </text>
      </g>
    </svg>
  );
}
