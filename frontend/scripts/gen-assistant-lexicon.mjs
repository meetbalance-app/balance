#!/usr/bin/env node
/**
 * Generates the multilingual assistant lexicon used by the backend local parser.
 *
 * For every dashboard language it produces:
 *   - intent trigger phrases (translated from English seeds)
 *   - relative-period phrases (this/last month, year, …)
 *   - localized month names (via Intl, full ICU)
 *
 * Entities (category / merchant names) are matched language-independently against
 * the user's own data, so they are NOT part of the lexicon. Combined, this lets
 * the deterministic parser understand thousands of question variations per
 * language without any LLM.
 *
 * Output: backend/app/services/assistant_lexicon.json
 *
 * TRANSLATED BY THE APP'S OWN LLM. DeepL was taken out entirely on 8 September 2026 (owner:
 * "deepl mag er helemaal uit want die werkt niet meer"), and this script would otherwise have
 * become unrunnable while the file it writes is read live by `services/assistant.py`. The key and
 * the HTTP call come from `lib/llm-translate.mjs`, shared with `i18n-translate.mjs`.
 *
 * Usage: node scripts/gen-assistant-lexicon.mjs
 */
import { readFileSync, writeFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";

import {
  LANGUAGE_NAMES,
  describeTranslator,
  llmChatJson,
  loadLlmConfig,
  stripCodeFence,
} from "./lib/llm-translate.mjs";

const __dirname = dirname(fileURLToPath(import.meta.url));
const ROOT = join(__dirname, "..");
const MESSAGES_DIR = join(ROOT, "src", "lib", "i18n", "messages");
const OUT_FILE = join(ROOT, "..", "backend", "app", "services", "assistant_lexicon.json");

const INTENT_SEEDS = {
  net_worth: ["net worth", "total balance", "how much am I worth", "how much do I have in total"],
  account_balance: ["account balance", "how much is on my account", "balance of my account"],
  income_total: ["how much did I earn", "how much did I make", "my income", "total income"],
  expense_total: ["how much did I spend", "total spending", "total expenses"],
  cashflow: ["how much did I save", "how much is left over", "my cashflow", "net result"],
  top_categories: [
    "where did my money go",
    "top spending categories",
    "biggest categories",
    "spending breakdown",
  ],
  top_merchants: [
    "who did I pay the most",
    "top merchants",
    "biggest merchants",
    "where do I shop most",
  ],
  spend_by_category: ["how much did I spend on", "how much do I spend on", "spending on"],
  spend_at_merchant: ["how much did I spend at", "how much did I pay to", "spending at"],
  biggest_expense: ["biggest expense", "largest expense", "most expensive purchase"],
  biggest_income: ["biggest income", "largest deposit", "biggest paycheck"],
  transaction_count: ["how many transactions", "number of transactions", "how many payments"],
  subscriptions_total: [
    "how much do my subscriptions cost",
    "total subscriptions",
    "subscription costs",
  ],
  recurring_total: [
    "recurring payments",
    "recurring charges",
    "recurring bills",
    "recurring costs",
    "recurring expenses",
  ],
  financial_health: [
    "how am I doing financially",
    "how are my finances",
    "how do I stand financially",
    "give me an overview",
    "financial health",
    "how is my financial situation",
  ],
  recurring_cost: [
    "cost of my",
    "monthly cost",
    "the cost of",
    "how much does it cost",
    "what is the cost",
  ],
  savings_rate: [
    "what is my savings rate",
    "how much of my income do I save",
    "savings percentage",
  ],
  average_spend: [
    "how much do I spend on average",
    "average monthly spending",
    "what do I usually spend",
  ],
  budget_status: [
    "am I within budget",
    "am I over budget",
    "budget status",
    "how are my budgets doing",
  ],
  forecast_month: [
    "will I end the month positive",
    "month forecast",
    "how will this month end",
    "what will be left at the end of the month",
    "projected balance",
  ],
  compare_spending: [
    "do I spend more than",
    "am I spending more",
    "spending compared to",
    "more or less than before",
    "is my spending going up",
    "spending trend",
  ],
  last_payment: [
    "when did I last pay",
    "last time I paid",
    "when was my last payment",
    "most recent payment",
    "when did I last spend",
  ],
  safe_to_spend: [
    "how much can I safely spend",
    "safe to spend",
    "spendable",
    "how much is safe to spend",
    "how much is left to spend",
  ],
  save_tips: [
    "where can I save",
    "how can I save money",
    "help me save",
    "saving opportunities",
    "ways to save",
    "how to save money",
  ],
  month_summary: [
    "summarize my month",
    "month summary",
    "recap of my month",
    "monthly summary",
    "summary of my finances",
  ],
  biggest_change: [
    "what changed the most",
    "biggest change",
    "biggest movers",
    "what increased the most",
    "what went up the most",
  ],
  upcoming_bills: [
    "upcoming bills",
    "what bills are coming up",
    "bills due this month",
    "what do I still have to pay",
    "which payments are coming",
  ],
  goal_progress: [
    "am I on track for my goal",
    "savings goal progress",
    "will I reach my goal",
    "am I saving enough",
    "how is my savings goal",
  ],
  net_worth_trend: [
    "is my net worth growing",
    "net worth trend",
    "is my wealth increasing",
    "am I getting richer",
    "is my net worth going up",
  ],
  income_sources: [
    "income sources",
    "where my money comes from",
    "who pays me",
    "my sources of income",
    "where does my income come from",
  ],
  average_transaction: [
    "average transaction",
    "average purchase",
    "typical purchase",
    "average spend per transaction",
    "my average payment",
  ],
  remaining_budget: [
    "how much budget left",
    "budget remaining for",
    "how much can I still spend on",
    "remaining budget",
    "what is left in my budget",
  ],
  payment_frequency: [
    "how often do I pay",
    "how many times did I pay",
    "how often do I shop at",
    "frequency of payments",
    "how regularly do I pay",
  ],
  category_share: [
    "what percent of my spending",
    "what share of my spending",
    "percentage of spending on",
    "how much of my budget goes to",
  ],
  biggest_subscription: [
    "most expensive subscription",
    "biggest subscription",
    "priciest subscription",
    "largest subscription",
  ],
  account_list: [
    "list my accounts",
    "what accounts do I have",
    "show my accounts",
    "my accounts overview",
  ],
  spending_per_day: [
    "daily spending",
    "daily average",
    "average daily spending",
    "spending each day",
  ],
  merchant_count: [
    "how many different shops",
    "how many merchants",
    "number of merchants",
    "how many different stores",
  ],
  first_payment: [
    "when did I first pay",
    "since when do I pay",
    "first time I paid",
    "when did I start paying",
  ],
  recurring_count: ["how many subscriptions", "number of subscriptions"],
  recurring_expense_count: ["how many recurring payments", "number of recurring payments"],
  largest_merchant_in_category: ["where do I spend my", "which shop for my", "top store for my"],
  time_to_goal: [
    "when will I reach my goal",
    "how long until my goal",
    "time to reach my goal",
    "when will I hit my target",
  ],
};

const PERIOD_SEEDS = {
  today: ["today", "so far today"],
  yesterday: ["yesterday"],
  this_week: ["this week"],
  last_week: ["last week", "previous week"],
  last_month: ["last month", "previous month"],
  this_month: ["this month", "so far this month"],
  this_year: ["this year", "year to date"],
  last_year: ["last year", "previous year"],
  last_3_months: ["last 3 months", "last three months", "past 3 months"],
};

function localesFromMessages() {
  return readdirSync(MESSAGES_DIR)
    .filter((f) => f.endsWith(".json"))
    .map((f) => f.replace(/\.json$/, ""))
    .filter((l) => l !== "index");
}

function monthNames(locale) {
  const fmt = new Intl.DateTimeFormat(locale, { month: "long" });
  return Array.from({ length: 12 }, (_, m) =>
    fmt.format(new Date(Date.UTC(2021, m, 15))).toLowerCase(),
  );
}

/**
 * Translate trigger phrases, lowercased, keeping their order.
 *
 * These are not UI strings: they are the words a reader might TYPE to ask a question, so the
 * instruction asks for how the question is really put in that language rather than for a literal
 * rendering. A phrase that comes back missing or empty keeps its English seed — the parser matches
 * against the user's own data anyway, so an untranslated seed narrows the net without breaking it.
 */
async function translatePhrases(texts, locale, cfg) {
  const lang = LANGUAGE_NAMES[locale] || locale;
  const system =
    `You translate short search phrases for a personal-finance app into ${lang}. ` +
    "These are things a person TYPES to ask a question, so give the natural way that question is " +
    "asked in the language, not a word-for-word rendering. Keep them short and lower case. " +
    'Reply with JSON only: {"0": "…", "1": "…"} using the same indexes you were given.';
  const out = [];
  const BATCH = 40;
  for (let i = 0; i < texts.length; i += BATCH) {
    const chunk = texts.slice(i, i + BATCH);
    const asked = Object.fromEntries(chunk.map((t, j) => [String(j), t]));
    const raw = await llmChatJson(cfg, system, JSON.stringify(asked));
    let parsed;
    try {
      parsed = JSON.parse(stripCodeFence(raw));
    } catch {
      throw new Error(`${locale}: translator did not return JSON`);
    }
    chunk.forEach((seed, j) => {
      const value = parsed[String(j)];
      out.push(
        typeof value === "string" && value.trim() ? value.trim().toLowerCase() : seed.toLowerCase(),
      );
    });
  }
  return out;
}

async function main() {
  const cfg = loadLlmConfig();
  if (!cfg) {
    throw new Error(
      "no translator: set ASSISTANT_API_KEY_ANTHROPIC or ASSISTANT_API_KEY_OPENAI in " +
        "backend/.env, or LLM_TRANSLATE_PROVIDER + LLM_TRANSLATE_API_KEY",
    );
  }
  // The provider and the model, never the key.
  process.stdout.write(`translating via ${describeTranslator(cfg)}\n`);

  const locales = localesFromMessages();
  let oldLex = {};
  try {
    oldLex = JSON.parse(readFileSync(OUT_FILE, "utf8"));
  } catch {
    /* first run */
  }

  const lexicon = { intents: {}, periods: {}, months: {} };
  for (const k of Object.keys(INTENT_SEEDS)) lexicon.intents[k] = {};
  for (const k of Object.keys(PERIOD_SEEDS)) lexicon.periods[k] = {};

  const groups = [
    ["intents", INTENT_SEEDS, lexicon.intents],
    ["periods", PERIOD_SEEDS, lexicon.periods],
  ];

  for (const locale of locales) {
    const translatable = locale !== "en" && Boolean(LANGUAGE_NAMES[locale]);
    const pending = []; // {store, key, idx, text}

    for (const [groupName, seeds, store] of groups) {
      for (const [key, phrases] of Object.entries(seeds)) {
        const existing = oldLex?.[groupName]?.[key]?.[locale];
        if (!translatable) {
          store[key][locale] = phrases.map((p) => p.toLowerCase()); // English source/fallback
        } else if (Array.isArray(existing) && existing.length === phrases.length) {
          store[key][locale] = existing; // already translated → keep, no second call
        } else {
          store[key][locale] = phrases.map((p) => p.toLowerCase()); // English fallback for now
          phrases.forEach((p, idx) => pending.push({ store, key, idx, text: p }));
        }
      }
    }

    if (pending.length && translatable) {
      process.stdout.write(`  ${locale}: translating ${pending.length} new phrases…\n`);
      try {
        const translated = await translatePhrases(
          pending.map((p) => p.text),
          locale,
          cfg,
        );
        pending.forEach((p, i) => {
          p.store[p.key][locale][p.idx] = translated[i];
        });
      } catch (e) {
        process.stdout.write(
          `  ${locale}: translation failed (${String(e.message).slice(0, 50)}) → english fallback\n`,
        );
      }
    }

    lexicon.months[locale] =
      oldLex?.months?.[locale] ??
      (() => {
        try {
          return monthNames(locale);
        } catch {
          return monthNames("en");
        }
      })();
  }

  writeFileSync(OUT_FILE, JSON.stringify(lexicon, null, 2) + "\n");
  process.stdout.write(`✓ wrote ${OUT_FILE} for ${locales.length} languages\n`);
}

main().catch((e) => {
  process.stderr.write(String(e) + "\n");
  process.exit(1);
});
