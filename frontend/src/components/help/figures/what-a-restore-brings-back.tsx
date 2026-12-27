/**
 * WHAT A RESTORE BRINGS BACK — the data from the backup, the sign-in as it is now (#1959).
 *
 * WHY THIS ARTICLE NEEDED A DRAWING. *Backups* passed the word floor with the section that says
 * what a restore does to signing in, and the answer is a shape: one line, with what comes from
 * the file on one side and what stays as it is on the other. The article's own sentence is the
 * spine — *"A restore brings back your data, not the way in to it."*
 *
 * EVERY ITEM IS THE ARTICLE'S OWN WORDING: the left column is *What is in a snapshot*, the right
 * one the list under *Your sign-in stays as it is now*, and the line under both is that section's
 * one exception.
 */

/**
 * THE LABELSET, written out — her §5: "de labelset per tekening opgeschreven, zodat een vertaler
 * weet wat er te vertalen is zonder de SVG te openen". An expression is not JSX text, which keeps
 * this file inside the `eslint.config.mjs` house rule; the help surface is English-only by a
 * settled decision (`help-ui.ts`).
 */
const L = {
  your_data_not_the_way_in: "A restore brings back your data, not the way in to it",
  from_the_backup:
    "From the backup come your accounts, transactions, categories, rules, budgets and envelopes, " +
    "your corrections, your settings and your bank links. As they are now stay your password, " +
    "your authenticator app, your recovery codes, your passkeys, the devices that are signed in " +
    "and your API keys. Only a new machine with no account yet takes the backup's sign-in too.",
  heading: "WHAT A RESTORE PUTS BACK, AND WHAT IT LEAVES AS IT IS",
  left_title: "From the backup",
  right_title: "As it is now",
  data_1: "accounts and transactions",
  data_2: "categories and rules",
  data_3: "budgets and envelopes",
  data_4: "your corrections and settings",
  data_5: "your bank links",
  sign_in_1: "your password",
  sign_in_2: "your authenticator app",
  sign_in_3: "your recovery codes",
  sign_in_4: "your passkeys",
  sign_in_5: "the devices signed in",
  sign_in_6: "your API keys",
  exception: "A new machine with no account yet: the backup's sign-in comes with it",
} as const;

const FONT = "'Instrument Sans',-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif";

/** Where the line between the two stands. */
const LINE_X = 330;

const DATA = [L.data_1, L.data_2, L.data_3, L.data_4, L.data_5];
const SIGN_IN = [L.sign_in_1, L.sign_in_2, L.sign_in_3, L.sign_in_4, L.sign_in_5, L.sign_in_6];

export function WhatARestoreBringsBack() {
  const muted = "rgb(var(--c-text-muted, 110 99 85))";
  const safe = "rgb(var(--c-fig-safe, 63 86 66))";
  const ink = "rgb(var(--c-text-primary, 36 30 22))";
  return (
    <svg viewBox="0 0 700 248" role="img" aria-labelledby="rst-t rst-d" className="h-auto w-full">
      <title id="rst-t">{L.your_data_not_the_way_in}</title>
      <desc id="rst-d">{L.from_the_backup}</desc>
      <g style={{ fontFamily: FONT }}>
        <text
          x={0}
          y={12}
          style={{ fontSize: "10.5px", fontWeight: "600", letterSpacing: ".09em", fill: muted }}
        >
          {L.heading}
        </text>

        <line
          x1={LINE_X}
          y1={28}
          x2={LINE_X}
          y2={196}
          strokeDasharray="5 5"
          style={{ stroke: "rgb(var(--c-border-strong, 209 203 188))" }}
        />
        <text x={0} y={44} style={{ fontSize: "13px", fontWeight: "600", fill: ink }}>
          {L.left_title}
        </text>
        <text x={LINE_X + 20} y={44} style={{ fontSize: "13px", fontWeight: "600", fill: safe }}>
          {L.right_title}
        </text>

        {DATA.map((item, i) => (
          <text key={item} x={0} y={72 + i * 22} style={{ fontSize: "12.5px", fill: ink }}>
            {item}
          </text>
        ))}
        {SIGN_IN.map((item, i) => (
          <text
            key={item}
            x={LINE_X + 20}
            y={72 + i * 22}
            style={{ fontSize: "12.5px", fill: safe }}
          >
            {item}
          </text>
        ))}

        <line
          x1={0}
          y1={212}
          x2={700}
          y2={212}
          style={{ stroke: "rgb(var(--c-border, 227 222 210))" }}
        />
        <text x={0} y={236} style={{ fontSize: "11.5px", fontWeight: "600", fill: muted }}>
          {L.exception}
        </text>
      </g>
    </svg>
  );
}
