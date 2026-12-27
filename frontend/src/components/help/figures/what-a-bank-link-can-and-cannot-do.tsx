/**
 * WHAT A BANK LINK CAN AND CANNOT DO — three parties, one direction, and a clock.
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. *Banks and consent* is the page a reader opens to decide
 * whether to hand this software access to their bank, and the two things that decide it are both
 * shapes rather than sentences: WHERE the login happens, and WHICH WAY the data moves. The article
 * says both in prose — *"Balance never sees the login and never asks for it"*, *"It cannot make a
 * payment, cannot set up a direct debit, and cannot change anything at your bank. There is no
 * screen for it because there is no capability for it"* — and a reader who is deciding whether to
 * trust it reads a picture faster than a paragraph.
 *
 * EVERY CLAIM ON IT IS THE ARTICLE'S OWN, checked line by line before it was drawn, because a
 * drawing about access is a promise and this repository has a gate
 * (`scripts/check_landing_claims.mjs`) that exists because a promise once outran its mechanism.
 * The 90 days are the PSD2 ceiling for access that works without the reader present, and the
 * drawing says "at most" rather than "90", because the article is explicit that a bank may grant
 * less and that the date shown is whatever came back.
 *
 * THE RETURN ARROW IS DRAWN AND THEN STRUCK, rather than left out. A reader deciding about access
 * is asking what COULD happen, and an absence answers nothing — the question has to be visible on
 * the page for the answer to land on it.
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
  it_can_read_and_nothing_else: "It can read, and there is no capability for anything else",
  your_bank_holds_your_login:
    "Your bank holds your login and you use it on your bank's own screen. Enable Banking, a " +
    "licensed account-information provider, carries accounts, balances and transactions one way " +
    "only, to this box on your own hardware. Nothing travels the other way: there is no payment, " +
    "no direct debit and no change at the bank, because no such capability exists. The link " +
    "lasts at most ninety days and then stops until you log in at your bank again.",
  who_holds_what: "WHO HOLDS WHAT, AND WHICH WAY IT MOVES",
  your_bank: "Your bank",
  your_login_lives_here: "your login lives here, and only here",
  enable_banking: "Enable Banking",
  licensed_provider: "a licensed provider (AISP) under PSD2",
  this_box: "Balance, on your own hardware",
  your_database: "your database, your disk",
  accounts_balances_transactions: "accounts · balances · transactions",
  one_way_only: "one way only",
  a_payment: "a payment · a direct debit · any change at the bank",
  no_capability_exists: "no screen for it, because no capability exists",
  ninety_days: "The link lasts at most 90 days",
  then_one_login: "then it stops until you log in at your bank again",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** The three parties, left to right in the order the data travels. */
const PARTIES = [
  { x: 0, title: L.your_bank, sub: L.your_login_lives_here },
  { x: 238, title: L.enable_banking, sub: L.licensed_provider },
  { x: 476, title: L.this_box, sub: L.your_database },
] as const;

const BOX = { y: 26, w: 214, h: 62 } as const;

export function WhatABankLinkCanAndCannotDo() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const safe = "rgb(var(--c-fig-safe, 63 86 66))";
  const outflow = "rgb(var(--c-fig-outflow, 142 65 48))";
  return (
    <svg viewBox="0 0 700 246" role="img" aria-labelledby="bnk-t bnk-d" className="h-auto w-full">
      <title id="bnk-t">{L.it_can_read_and_nothing_else}</title>
      <desc id="bnk-d">{L.your_bank_holds_your_login}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.who_holds_what}
        </text>

        {PARTIES.map((party) => (
          <g key={party.title}>
            <rect
              x={party.x}
              y={BOX.y}
              width={BOX.w}
              height={BOX.h}
              rx={10}
              style={{
                fill: "rgb(var(--c-bg-elevated, 240 236 227))",
                stroke: "rgb(var(--c-border-strong, 209 203 188))",
              }}
            />
            <text
              x={party.x + 14}
              y={BOX.y + 26}
              style={{
                fontSize: "13px",
                fontWeight: "600",
                fill: "rgb(var(--c-text-primary, 36 30 22))",
              }}
            >
              {party.title}
            </text>
            <text x={party.x + 14} y={BOX.y + 45} style={{ fontSize: "11px", fill: muted }}>
              {party.sub}
            </text>
          </g>
        ))}

        {/* WHAT MOVES, AND ONE WAY. Two arrowheads, both pointing right, on the two joins. */}
        {[222, 460].map((x) => (
          <g key={x}>
            <line
              x1={x}
              y1={BOX.y + BOX.h / 2}
              x2={x + 10}
              y2={BOX.y + BOX.h / 2}
              style={{ stroke: safe, strokeWidth: 1.6 }}
            />
            <path
              d={`M${x + 8} ${BOX.y + BOX.h / 2 - 4} L${x + 14} ${BOX.y + BOX.h / 2} L${x + 8} ${BOX.y + BOX.h / 2 + 4} Z`}
              style={{ fill: safe }}
            />
          </g>
        ))}
        <text x={0} y={108} style={{ fontSize: "11.5px", fontWeight: "600", fill: safe }}>
          {L.accounts_balances_transactions}
        </text>
        <text x={232} y={108} style={{ fontSize: "11px", fill: muted }}>
          {L.one_way_only}
        </text>

        {/* AND WHAT DOES NOT. Drawn so the question is on the page, then struck through so the
            answer lands on it. */}
        <rect
          x={0}
          y={126}
          width={620}
          height={40}
          rx={10}
          style={{
            fill: "rgb(var(--c-bg-surface, 252 250 246))",
            stroke: "rgb(var(--c-fig-outflow-line, 205 162 148))",
            strokeDasharray: "5 4",
          }}
        />
        <text
          x={14}
          y={151}
          style={{ fontSize: "12px", fill: outflow, textDecoration: "line-through" }}
        >
          {L.a_payment}
        </text>
        <text x={330} y={151} style={{ fontSize: "11px", fill: muted }}>
          {L.no_capability_exists}
        </text>

        <line
          x1={0}
          y1={192}
          x2={700}
          y2={192}
          style={{ stroke: "rgb(var(--c-border, 227 222 210))" }}
        />
        <text
          x={0}
          y={218}
          style={{
            fontSize: "12.5px",
            fontWeight: "600",
            fill: "rgb(var(--c-text-primary, 36 30 22))",
          }}
        >
          {L.ninety_days}
        </text>
        <text x={0} y={236} style={{ fontSize: "11px", fill: muted }}>
          {L.then_one_login}
        </text>
      </g>
    </svg>
  );
}
