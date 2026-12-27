import { afterEach, describe, expect, it } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import type { CalcStep, FigureTrace } from "@/lib/types";

import { stepMessage } from "./figure-steps";

/**
 * THE LEDGER'S WORDS, AND THE COLLISION THAT DECIDES ITS KEY.
 *
 * `CalcStep.label` is English by the schema's own description; `op` is the stable code it always
 * said was "for client-side labelling". This file holds the two things that can silently go wrong
 * in the mapping between them: a key that names no message, and two different steps resolving to
 * one sentence.
 */

const MESSAGES = en.figures.step as Record<string, string>;

afterEach(() => setInstallationRegion({ ...DEFAULT_REGION }));

function trace(specVersion: string): FigureTrace {
  return {
    figure_id: "probe",
    spec_version: specVersion,
    result: 0,
    currency: "EUR",
    computed_at: "2026-09-06T00:00:00Z",
    side: "both",
    flags: [],
    steps: [],
  };
}

function step(op: string, over: Partial<CalcStep> = {}): CalcStep {
  return {
    op,
    label: "ENGLISH FALLBACK",
    result: 0,
    count: 3,
    currency: "EUR",
    detail: null,
    ...over,
  };
}

/** Every (figure, op) a reader can actually meet today, with the figure that gives it meaning. */
const LIVE: [string, string][] = [
  ["net_worth.v1", "sum_accounts"],
  ["net_worth.v1", "sum_investments"],
  ["net_worth.v1", "sum_crypto"],
  ["net_worth.v1", "sum_manual_assets"],
  ["net_worth.v1", "subtract_manual_liabilities"],
  ["cashflow.v1", "income"],
  ["cashflow.v1", "expenses"],
  ["cashflow.v1", "income_chf"],
  ["cashflow.v1", "expense_usd"],
  ["safe_to_spend.v2", "buffer"],
  ["safe_to_spend.v2", "upcoming_bills"],
  ["safe_to_spend.v2", "card_balances_due"],
  ["safe_to_spend.v2", "rounding_adjustment"],
  ["buffer.v1", "buffer_total"],
  ["buffer.v1", "buffer_eur"],
  ["buffer.v1", "unbooked_debits"],
  ["category_spend.v1", "categorized"],
  ["category_spend.v1", "uncategorized"],
  ["budget_board.v1", "opening"],
  ["budget_board.v1", "budgeted"],
  ["budget_board.v1", "spent"],
  ["budget_board.v1", "rounding_adjustment"],
  ["ready_to_assign.v3", "accounts"],
  ["ready_to_assign.v3", "envelopes"],
  ["ready_to_assign.v3", "overspent"],
  ["ready_to_assign.v3", "put_aside"],
  ["ready_to_assign.v3", "rounding_adjustment"],
  ["investments_total.v1", "sum_investments_eur"],
  ["investments_total.v1", "sum_investments_usd"],
  ["net_worth.v1", "fx_rate_missing"],
  ["net_worth.v1", "card_sign_unestablished"],
  ["net_worth.v1", "balance_never_measured"],
  // Passed as a constant, so the coverage gate did not see it until #1995.
  ["safe_to_spend.v2", "amount_unreadable"],
  ["buffer.v1", "amount_unreadable"],
];

describe("every step a reader can open", () => {
  it.each(LIVE)("%s / %s resolves to a message English actually has", (spec, op) => {
    const detail =
      op === "accounts" && spec === "ready_to_assign.v3"
        ? { as_of: "2026-08-31" }
        : op.startsWith("budget_") || op.startsWith("spent_") || op.startsWith("env_")
          ? { category_name: "Groceries" }
          : null;
    const message = stepMessage(trace(spec), step(op, { detail }));

    expect(message, `${spec}|${op} fell through to its English label`).not.toBeNull();
    const leaf = message!.key.replace("figures.step.", "");
    expect(MESSAGES[leaf], `en.json has no figures.step.${leaf}`).toBeTruthy();
  });
});

describe("the collisions that made the key (figure, op) and not op", () => {
  /* Measured across all 37 construction sites: `op` alone is not unique. Each pair below is one
     code naming two different sentences, and keying on the code alone would have put one pair
     member's words under the other's number. */
  it.each([
    /* `income` and `budgeted` collided with `ready_to_assign.v1` until B2 made the pool a stock,
       and its two legs are named `accounts` and `envelopes` now. The rule that made this file key
       on (figure, op) did not depend on those two pairs: MEASURED over this file's own map,
       `rounding_adjustment` is now the only op carrying more than one spec version -- and it
       carries SIX spec versions, with four different sentences. So the reasoning is pinned on the collisions
       that still exist rather than on ones the codebase no longer has. */
    ["rounding_adjustment", "safe_to_spend.v2", "budget_board.v1"],
    ["rounding_adjustment", "budget_board.v1", "ready_to_assign.v3"],
  ])("`%s` says something different under %s than under %s", (op, a, b) => {
    const first = stepMessage(trace(a), step(op, { detail: { month: "2026-09" } }));
    const second = stepMessage(trace(b), step(op, { detail: { month: "2026-09" } }));

    expect(first).not.toBeNull();
    expect(second).not.toBeNull();
    expect(first!.key).not.toBe(second!.key);
  });
});

describe("what it refuses to translate", () => {
  it("keeps the English label for a step it has no phrasing for", () => {
    expect(stepMessage(trace("net_worth.v1"), step("something_new"))).toBeNull();
  });

  it("keeps the English label for a named row whose name did not travel", () => {
    /* A NAME IS NEVER GUESSED. Before the backend put `category_name` in `detail` the name existed
       only inside the English sentence, and a message rendering "{name}" with an empty name would
       be a line about nothing. */
    expect(stepMessage(trace("budget_spent.v1"), step("env_cat_groceries"))).toBeNull();
    expect(
      stepMessage(
        trace("budget_spent.v1"),
        step("env_cat_groceries", { detail: { category_name: "Groceries" } }),
      ),
    ).not.toBeNull();
  });

  it("reads the currency off the op, because the EUR step carries no detail", () => {
    const message = stepMessage(trace("buffer.v1"), step("buffer_chf"));
    expect(message?.vars.currency).toBe("CHF");
  });

  it("does not tell a euro step it was converted to euros", () => {
    /* The panel explains arithmetic, so a line claiming a conversion the calculation never made is
       the one thing it may not print. The backend writes two different English labels here for the
       same reason. */
    const foreign = stepMessage(trace("buffer.v1"), step("buffer_chf"));
    const euros = stepMessage(trace("buffer.v1"), step("buffer_eur"));

    expect(foreign!.key).not.toBe(euros!.key);
    expect(euros!.key).toMatch(/Eur$/);
  });

  it("tells the base's own step it was not converted, whichever the base is (#1850)", () => {
    // On a dollar installation the dollar step was told it had been converted to the base, and
    // the euro step that it had not.
    setInstallationRegion({ ...DEFAULT_REGION, country: "US", baseCurrency: "USD" });
    expect(stepMessage(trace("buffer.v1"), step("buffer_usd"))!.key).toMatch(/Eur$/);
    expect(stepMessage(trace("buffer.v1"), step("buffer_eur"))!.key).not.toMatch(/Eur$/);
  });

  it("gives the investments ledger its own words, in every currency", () => {
    /* It was the ONE step a reader could open on the dashboard and the only one still in English:
       `sum_investments_<code>` matched no rule, so the panel behind the Investments headline
       printed "Sum of 3 EUR investment value(s)" whatever the locale. */
    const eur = stepMessage(trace("investments_total.v1"), step("sum_investments_eur"));
    const usd = stepMessage(trace("investments_total.v1"), step("sum_investments_usd"));

    expect(eur).not.toBeNull();
    expect(usd?.vars.currency).toBe("USD");
    expect(eur!.key).not.toBe(usd!.key);
  });
});

/**
 * A CATEGORY IN THE LEDGER READS THE READER'S WORD.
 *
 * The budget ledger's steps carry `detail.category_name` — the DATABASE name, English on every
 * install because that is what the seeded categories are called — and the step's own `op` carries
 * the id: `env_cat_groceries`. The glossary entry
 * `categoryNames.<id>` has held the translation in all 22 locale files all along, and this module
 * was one of the surfaces not asking for it (#912).
 *
 * A RESOLVER, NOT A NAME, because this file is not a component and cannot call a hook —
 * `useCategoryName()` returns exactly `(id, fallback) => string` for that reason. The parameter is
 * optional, so every existing caller and the forty cases above keep the English name they had.
 */
describe("a category step resolves its name by id", () => {
  const budgetStep = (op: string, name: string): CalcStep =>
    step(op, { detail: { category_name: name } });

  it("hands the id and the server's name to the resolver, and prints what comes back", () => {
    const seen: Array<[string, string]> = [];
    const message = stepMessage(
      trace("budget_spent.v1"),
      budgetStep("env_cat_groceries", "Groceries"),
      (id, fallback) => {
        seen.push([id, fallback]);
        return "Boodschappen";
      },
    );
    expect(seen).toEqual([["cat_groceries", "Groceries"]]);
    expect(message?.vars.name).toBe("Boodschappen");
  });

  it("keeps the server's name when no resolver is given", () => {
    const message = stepMessage(
      trace("budget_spent.v1"),
      budgetStep("env_cat_groceries", "Groceries"),
    );
    expect(message?.vars.name).toBe("Groceries");
  });

  it("reads the board's Spent trace the same way: one env_ step per envelope, then rounding (#1255)", () => {
    const named = stepMessage(
      trace("budget_spent.v1"),
      budgetStep("env_cat_groceries", "Groceries"),
    );
    expect(named?.key).toBe("figures.step.categoryPlain");
    expect(named?.vars.name).toBe("Groceries");
    expect(stepMessage(trace("budget_spent.v1"), step("rounding_adjustment"))?.key).toBe(
      "figures.step.rounding",
    );
  });

  it("still refuses to invent a name the backend never sent", () => {
    /* A message with an empty {name} is a sentence about nothing. The resolver does not change
       that rule — it is consulted only once there is something to fall back to. */
    expect(
      stepMessage(trace("budget_spent.v1"), step("env_cat_groceries"), () => "Boodschappen"),
    ).toBeNull();
  });
});
