/**
 * The drawings the help may name, and the only list of them.
 *
 * TWO READERS, ONE RECORD. `help-blocks.tsx` looks a `figure` block's id up here to render it, and
 * `scripts/gen-help.mjs` reads this file as TEXT to refuse a `:::figure` line naming a drawing
 * that does not exist. One list means a typo cannot pass one reader and fail the other — and
 * because the generator's check runs at build time, a bad id is a build failure rather than a
 * blank space on a help page, which is the kind of defect nothing reports.
 *
 * The keys are what a page writes: `:::figure the-card-settlement`. Keep them equal to the file
 * names — the regex in the generator matches `"<id>":` at the start of a line, so the shape of
 * this literal is load-bearing: one entry per line, quoted key, colon.
 *
 * WHY THE DRAWINGS ARE COMPONENTS AND NOT `<img>`. Her requirement, and it is the only one she
 * calls non-negotiable: `var(--c-fig-…)` does not resolve inside an `<img>`, so an image would
 * keep the light palette in the dark theme. Inline means React, which is why the SVG bytes live
 * in a .tsx file rather than in the JSON corpus the rest of a page comes from.
 */
import type { ComponentType } from "react";

import { ABrokersThreeNumbers } from "./a-brokers-three-numbers";
import { AValueThatStoodStill } from "./a-value-that-stood-still";
import { BehindAReverseProxy } from "./behind-a-reverse-proxy";
import { FiveSumsAndOneSubtraction } from "./five-sums-and-one-subtraction";
import { FourStepsFirstAnswerWins } from "./four-steps-first-answer-wins";
import { OldestMoneyIsSpentFirst } from "./oldest-money-is-spent-first";
import { OneRowAgainstItsOwnAverage } from "./one-row-against-its-own-average";
import { TheCardSettlement } from "./the-card-settlement";
import { TheInternalTransfer } from "./the-internal-transfer";
import { ThePartsAddUpToTheWhole } from "./the-parts-add-up-to-the-whole";
import { TheSameBalanceTwoValues } from "./the-same-balance-two-values";
import { TheSentenceAndTheBar } from "./the-sentence-and-the-bar";
import { TheSubtractionBehindSafeToSpend } from "./the-subtraction-behind-safe-to-spend";
import { TheSavingsGoalRing } from "./the-savings-goal-ring";
import { ThreeWindowsOnOneMonth } from "./three-windows-on-one-month";
import { WhatMakesAChargeRecurring } from "./what-makes-a-charge-recurring";
import { TwoBudgetAlertsThatNeverOverlap } from "./two-budget-alerts-that-never-overlap";
import { WhatABankLinkCanAndCannotDo } from "./what-a-bank-link-can-and-cannot-do";
import { WhatARestoreBringsBack } from "./what-a-restore-brings-back";
import { WhatCrossedYourHousehold } from "./what-crossed-your-household";
import { WhatTheProviderIsGiven } from "./what-the-provider-is-given";
import { WhatTheReviewLeavesUnticked } from "./what-the-review-leaves-unticked";
import { WhereYourDataGoes } from "./where-your-data-goes";
import { WhichBalanceCountsWhere } from "./which-balance-counts-where";

export const FIGURES: Record<string, ComponentType> = {
  "a-brokers-three-numbers": ABrokersThreeNumbers,
  "a-value-that-stood-still": AValueThatStoodStill,
  "behind-a-reverse-proxy": BehindAReverseProxy,
  "five-sums-and-one-subtraction": FiveSumsAndOneSubtraction,
  "four-steps-first-answer-wins": FourStepsFirstAnswerWins,
  "one-row-against-its-own-average": OneRowAgainstItsOwnAverage,
  "the-card-settlement": TheCardSettlement,
  "the-internal-transfer": TheInternalTransfer,
  "the-parts-add-up-to-the-whole": ThePartsAddUpToTheWhole,
  "the-same-balance-two-values": TheSameBalanceTwoValues,
  "the-sentence-and-the-bar": TheSentenceAndTheBar,
  "the-subtraction-behind-safe-to-spend": TheSubtractionBehindSafeToSpend,
  "the-savings-goal-ring": TheSavingsGoalRing,
  "three-windows-on-one-month": ThreeWindowsOnOneMonth,
  "what-makes-a-charge-recurring": WhatMakesAChargeRecurring,
  "two-budget-alerts-that-never-overlap": TwoBudgetAlertsThatNeverOverlap,
  "what-a-bank-link-can-and-cannot-do": WhatABankLinkCanAndCannotDo,
  "what-a-restore-brings-back": WhatARestoreBringsBack,
  "what-crossed-your-household": WhatCrossedYourHousehold,
  "oldest-money-is-spent-first": OldestMoneyIsSpentFirst,
  "what-the-provider-is-given": WhatTheProviderIsGiven,
  "what-the-review-leaves-unticked": WhatTheReviewLeavesUnticked,
  "where-your-data-goes": WhereYourDataGoes,
  "which-balance-counts-where": WhichBalanceCountsWhere,
};
