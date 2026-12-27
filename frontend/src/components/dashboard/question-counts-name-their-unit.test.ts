/**
 * THE PILL, THE BELL AND SETTINGS SAY WHAT THEY COUNT (#1586).
 *
 * All three take their number from one tally on the server (`questions.tally`): the pill the
 * questions it offers, the bell the open questions, Settings the transactions behind them. The
 * pill said "{n} transactions to sort" over a count of questions, and every one of those covers
 * two transactions or more, so the work it named was larger than its number.
 *
 * NOT COVERED: that the number beside the words is the one they name. The server's half of that is
 * `backend/tests/test_the_three_counts_are_one_tally.py`.
 */
import { describe, expect, it } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";

type Tree = { [key: string]: string | Tree };

function at(tree: Tree, path: string): string {
  let node: string | Tree | undefined = tree;
  for (const part of path.split(".")) {
    if (typeof node !== "object" || node === null) return "";
    node = node[part];
  }
  return typeof node === "string" ? node : "";
}

/** The pill's label, its card's goal line, and the bell's line: counts of questions. */
const QUESTION_LINES = [
  "questions.pill.label",
  "questions.pill.label_plural",
  "questions.pill.goal",
  "questions.pill.goal_plural",
  "alerts.questionsLine",
  "alerts.questionsLine_plural",
];

describe.each([
  {
    locale: "en",
    messages: en as unknown as Tree,
    question: /\bquestions?\b/,
    transaction: /\btransactions?\b/,
  },
  {
    locale: "nl",
    messages: nl as unknown as Tree,
    question: /\bvra(ag|gen)\b/,
    transaction: /\btransacties?\b/,
  },
])("the counts of what waits, in $locale", ({ messages, question, transaction }) => {
  it.each(QUESTION_LINES)("%s names questions, not transactions", (key) => {
    expect(at(messages, key)).toMatch(question);
    expect(at(messages, key)).not.toMatch(transaction);
  });

  it("Settings' waiting line names transactions", () => {
    expect(at(messages, "settingsGovernance.waitingLineTail")).toMatch(transaction);
  });
});
