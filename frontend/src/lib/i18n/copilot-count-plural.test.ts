/**
 * The copilot's count sentences have a singular (#2147, #2168).
 *
 * "You have {value} active subscriptions." had no singular, so a count of one read "You have 1
 * active subscriptions"; the transactions, the payments to one party and the merchants paid read
 * "1 transactions" and "1 times" until #2168. Each sentence is now a singular with a `_plural`
 * sibling, picked by the count, in English and in the hand-written Dutch.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { loadLocaleMessages } from "./messages";
import { translate } from "./translate";

describe("the copilot's count sentences", () => {
  beforeAll(async () => {
    await loadLocaleMessages("nl");
  });

  it.each([
    ["en", "recurring_count", 1, "You have 1 active subscription."],
    ["en", "recurring_count", 2, "You have 2 active subscriptions."],
    ["nl", "recurring_count", 1, "Je hebt 1 actief abonnement."],
    ["nl", "recurring_count", 2, "Je hebt 2 actieve abonnementen."],
    [
      "nl",
      "recurring_expense_count",
      1,
      "Je hebt 1 actieve terugkerende betaling: vaste lasten en abonnementen samen.",
    ],
    [
      "nl",
      "recurring_expense_count",
      2,
      "Je hebt 2 actieve terugkerende betalingen: vaste lasten en abonnementen samen.",
    ],
    ["en", "transaction_count", 1, "You made 1 transaction this month."],
    ["en", "transaction_count", 2, "You made 2 transactions this month."],
    ["nl", "transaction_count", 1, "Je hebt 1 transactie uitgevoerd deze maand."],
    ["nl", "transaction_count", 2, "Je hebt 2 transacties uitgevoerd deze maand."],
    ["en", "payment_frequency", 1, "You paid Gym 1 time this month."],
    ["en", "payment_frequency", 2, "You paid Gym 2 times this month."],
    ["nl", "payment_frequency", 1, "Je hebt Gym 1 keer deze maand betaald."],
    ["nl", "payment_frequency", 2, "Je hebt Gym 2 keer deze maand betaald."],
    ["en", "merchant_count", 1, "You paid 1 merchant this month."],
    ["en", "merchant_count", 2, "You paid 2 different merchants this month."],
    ["nl", "merchant_count", 1, "Je hebt deze maand 1 verkoper betaald."],
    ["nl", "merchant_count", 2, "Je hebt deze maand 2 verschillende verkopers betaald."],
  ] as const)("%s %s with %d", (locale, key, count, sentence) => {
    const period = locale === "en" ? "this month" : "deze maand";
    expect(
      translate(locale, `assistant.answer.${key}`, {
        value: String(count),
        count,
        period,
        entity: "Gym",
      }),
    ).toBe(sentence);
  });
});
