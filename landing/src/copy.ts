/* ─── Landing copy, per locale ────────────────────────────────────────────────
   All user-facing prose for the marketing page lives here so the same components
   render EN / NL / DE from one source. English is the base; NL and DE are
   hand-written native copy (never machine-translated). The decorative mockup
   cards (Transactions, Budget, …) keep their English sample data inline in
   App.tsx — they illustrate the product UI, not marketing copy. */

import type { PaymentRoute } from './prices';

export type Locale = 'en' | 'nl' | 'de';

interface FeatureSection {
  badge: string;
  head: string;
  italic: string;
  body: string;
}
interface Tile {
  name: string;
  body: string;
}
/** One fact, said once per way of running Balance (#1275) — a row in each price column. */
interface PriceRow {
  label: string;
  self: string;
  cloud: string;
}

export interface FoundingCopy {
  meta: { title: string; description: string };
  /* The head splits the way every other display heading on the landing splits: the plain part and
     the italic tail that carries the gold. Not a rewrite — the same sentence, marked up. */
  hero: { head: string; headItalic: string; sub: string; intro: string };
  /** Who Balance is for (owner, 24 September 2026): four readers, each resting on what the app does today. */
  forWhom: { head: string; items: { who: string; what: string }[] };
  privacy: { head: string; body: string };
  bankSync: { head: string; body: string };
  /** What a reader can do today (#2604). The one-time amounts and the sponsorship they asked for
      went with the founding checkout (the owner's choice, 27 October 2026): nothing on the page is
      paid for, and each action leads somewhere that works now — the live demo and the install. */
  today: {
    head: string;
    intro: string;
    demo: { head: string; body: string; link: string };
    install: { head: string; body: string; link: string };
  };
  ctaWaitlistHead: string;
  ctaWaitlistBody: string;
  faq: { head: string; items: { q: string; a: string }[] };
}

/** Every word the mockup cards show. These used to be hard-coded in App.tsx and appeared in
    English on the Dutch and German pages; scripts/check_landing_untranslated.mjs fails on that.
    `{amount}`, `{date}` and `{name}` are filled in by the card. The Insights card's three
    (`stoodOut`, `spentMore`, `usually`) are the app's own words for its finding, word for word
    (`insightsPage.findings` title, aboveTitle and normalSub in the app's message files, #1897), and
    so are the envelope card's targets (`budgets.target.monthly`, `refill`, `byDate`) and the
    subscriptions card's `dateNext` (#2076): scripts/check_landing_render.mjs holds the cards to them. */
export interface CardsCopy {
  transactions: string; liveSync: string; salary: string;
  groceries: string; income: string; subscriptions: string; shopping: string; housing: string; transport: string; diningOut: string;
  internalTransfer: string; matchedPair: string; currentAccount: string; savings: string; countedAsSpending: string; netWorth: string; unchanged: string;
  envelopeBoard: string; toAssign: string; autoAssign: string; targetMonthly: string; targetRefill: string; targetByDate: string; overspent: string; holiday: string;
  subsTitle: string; perMonth: string; dateNext: string; gym: string;
  spendingPulse: string; pulseSub: string; total: string; avgPerDay: string; perWeekday: string;
  stoodOut: string; spentMore: string; usually: string;
  mlTitle: string; mlRule: string; mlMemory: string; mlShop: string; mlAsks: string; mlAsksChip: string;
  copyCommand: string;
}

/** One row of the example statement at the top of the page: the description as the bank exports
    it, the name the bank delivers with it, and what Balance makes of it. `cat` is the app's own name
    for the category (`categoryNames` in the app's message files); the row Balance asks about and the
    own-account transfer carry none. `recurring` marks a bill the recurring detection knows. */
export interface StatementRow {
  day: number;
  text: string;
  party: string;
  amount: number;
  cat?: string;
  kind?: 'held' | 'transfer';
  recurring?: boolean;
}

/** "Your statement, untangled": the example statement and the labels of its story. The question
    card, the three lines under the number and their labels are the app's own words, word for word
    (`questions.*` and `safeToSpend.*` in the app's message files); the fifth step is the hero's
    `freeLabel`. The data is invented and the section says so (`example`). */
export interface UntangleCopy {
  head: string;
  example: string;
  closing: string;
  steps: [string, string, string, string];
  rows: StatementRow[];
  savingsLeg: string;
  upcoming: { day: number; party: string; cat: string; amount: number }[];
  cardsDue: number;
  /** The bills still to come are known from earlier months: the detection needs three bookings. */
  earlier: string;
  ask: { which: string; unknown: string; lead: string; search: string; dontKnow: string };
  buffer: string;
  bills: string;
  cards: string;
}

export interface Copy {
  /** `questions` and `how` open the header (owner, 24 September 2026): the three questions, then the
      first story. The footer keeps the three that follow them. */
  /** `untangled` opens the header (the owner, 11 October 2026): the statement story, before the three questions. */
  nav: { untangled: string; questions: string; how: string; features: string; pricing: string; founding: string };
  hero: {
    badge: string;
    head1: string;
    headItalic: string;
    sub: string;
    ctaPrimary: string;
    ctaSecondary: string;
    /** Under the sign. Her revision of 7 September splits what was one line into three: a
        pill that says outright this is not the reader's own money, the label, and the amount
        itself. `{month}` is filled from the reader's own date so it cannot go stale between
        deploys; the amount is fixed illustration (`HERO_FREE` in App.tsx). */
    exampleBadge: string;
    freeLabel: string;
  };
  install: { caption: string };
  /** The picture under the hero (#1282): the live demo's board, one image per language (on the
      English page the American household's, in dollars whatever its switch shows, #1877), and a
      caption that says the household in it is invented — the same honesty the hero's pill keeps. */
  board: { alt: string; caption: string };
  untangle: UntangleCopy;
  /** Three questions (#1282): what a reader gets, before the list of how. */
  questions: { head: string; headItalic: string; items: { q: string; a: string; where: string }[] };
  /** Open source as its own block (#1282), written as if the repository is public — it will be,
      just before launch (owner, 22 September 2026). */
  openSource: {
    badge: string; head: string; italic: string; body: string; cloud: string; link: string;
    factsTitle: string; facts: string[];
  };
  sections: FeatureSection[];
  everything: {
    badge: string;
    head: string;
    headItalic: string;
    sub: string;
  };
  /** The four headings the feature list is grouped under; the ranges live in App.tsx. */
  tileGroups: string[];
  tiles: Tile[];
  pricing: {
    badge: string;
    /** The word on the coin between the two halves of the price split (11 October 2026). */
    or: string;
    head: string;
    headItalic: string;
    both: string;
    selfName: string;
    cloudName: string;
    /** Each column's price, beside its name. The Cloud's period is set smaller than its amount.
        In English the Cloud's figures are `{year}`, `{perMonth}`, `{month}` and `{saves}`, filled in
        the page's currency or the one its switch shows, from prices.ts (#1797, #1857);
        Dutch and German write their € prices out, and they do not change, but their savings percent is `{saves}` as well, so it cannot go stale. In all three, `{payment}`
        in `cloudTerms` is the line of the reader's route (`payment`, #1888). */
    selfPrice: string;
    cloudPrice: string;
    cloudPer: string;
    /** The same six facts in both columns, in the same order, so each row stands level with its
        twin across the hairline. */
    rows: PriceRow[];
    /** Under the Cloud price: the monthly equivalent of the annual price (owner, 21 September 2026). */
    cloudPriceNote: string;
    /** The Cloud column's box, level with the install command: the monthly price and the payment. */
    cloudTerms: string;
    /** Across from the install caption, in its style: Balance Cloud is not open and has no date (the
        owner, 5 October 2026, #2073). At the launch it goes, the two Cloud sentences
        (`openSource.cloud`, `cta.sub`) go back to the present, and the heads get the offer back. */
    cloudNotOpen: string;
    /** Under both columns: how the bank sync runs (in English, the bank line of #1822: both routes). */
    bankKey: string;
    /** Her bottom-of-page delivery puts these two under their own card rather than in one
        pre-line block — the argument was always two paragraphs, and now the layout says so. */
    privacySelf: string;
    privacyCloud: string;
    /** The rest of that paragraph. Her revision ends the visible text at the concession and puts
        what LIMITS it behind a disclosure — so this stays rendered and merely folded, never
        dropped: a concession without its limits is the half a privacy page must not keep. */
    privacyCloudMore: string;
    privacyCloudLink: string;
    /** The payment line, one per route (#1888). `paymentRoute` in prices.ts picks the route: by the
        reader's country once something knows it, by the page's language until then — never by
        the currency the switch shows. */
    payment: Record<PaymentRoute, string>;
    /** English only (#1797): the currency switch's name. Its presence is what puts the switch
        € / $ / £ on the page. */
    currency?: { label: string };
  };
  cta: { head: string; headItalic: string; sub: string; button: string };
  /** The licence line under the footer's hairline. Her footer has no tagline. */
  footerLegal: string;
  /** The three legal pages' names, and their chrome in the reader's language: the way back, and
      (not in English) the sentence saying their text is English for now. Each rendered only while
      its switch (PRIVACY_ENABLED, CLOUD_LEGAL_ENABLED in config.ts) is true. */
  legal: { privacy: string; terms: string; impressum: string; back: string; englishOnly?: string };
  waitlist: {
    badge: string;
    head: string;
    headItalic: string;
    sub: string;
    placeholder: string;
    button: string;
    submitting: string;
    success: string;
    already: string;
    invalid: string;
    mailUnavailable: string;
    rateLimit: string;
    error: string;
    privacy: string;
    founding: string;
  };
  og: { badge: string; head1: string; headItalic: string; sub: string };
  cards: CardsCopy;
  founding?: FoundingCopy;
}

const en: Copy = {
  nav: { untangled: 'Statement', questions: 'Three questions', how: 'How it works', features: 'Features', pricing: 'Pricing', founding: 'Founding' },
  hero: {
    badge: 'Open source – install in one line',
    head1: "See what's left",
    headItalic: 'before you spend it.',
    sub: "Balance brings your checking, savings and credit cards together, sorts your transactions and asks about the ones it can't be sure of, and shows what you can still spend this month.",
    ctaPrimary: 'Try the live demo',
    ctaSecondary: 'Self-host for free',
    exampleBadge: 'Example month',
    freeLabel: 'Still free to spend in {month}',
  },
  install: {
    caption: 'Debian/Ubuntu — dependencies installed automatically',
  },
  board: {
    alt: 'The Balance dashboard in Zen, in the live demo: net worth with its line, safe to spend with its bar, income, expenses, cash flow and well-being, where the money went, and spending per day.',
    caption: 'From the live demo — an invented household on the real board.',
  },
  untangle: {
    head: 'Your statement, untangled.',
    example: 'Example data',
    closing: 'Closing balance',
    steps: [
      'What it is sure of lands in its category.',
      'Recurring bills find their day.',
      'The one it is not sure of, it asks about.',
      'Transfers between your own accounts cancel out.',
    ],
    rows: [
      { day: 1, text: 'DIRECT DEP HOLLOWAY DESIGN CO PAYROLL PPD ID: 9112', party: 'Holloway Design Co', amount: 3860, cat: 'Salary' },
      { day: 1, text: 'ACH DEBIT MAPLECREST APTS WEB PMT ID: 4471820', party: 'Maplecrest Apts', amount: -1650, cat: 'Rent & Mortgage', recurring: true },
      { day: 2, text: 'POS DEBIT GREENLEAF MARKET 118 PORTLAND OR CARD 0917', party: 'Greenleaf Market', amount: -74.36, cat: 'Groceries' },
      { day: 3, text: 'ACH DEBIT CASCADE POWER & LIGHT AUTOPAY', party: 'Cascade Power & Light', amount: -96.2, cat: 'Gas, Water & Electricity', recurring: true },
      { day: 6, text: 'POS DEBIT BLUE KETTLE CAFE PORTLAND OR CARD 0917', party: 'Blue Kettle Cafe', amount: -14.85, cat: 'Food & Drinks' },
      { day: 7, text: 'ZELLE PAYMENT TO K BROOKS CONF# PP0R7XK2', party: 'K. Brooks', amount: -60, kind: 'held' },
      { day: 8, text: 'ONLINE TRANSFER TO SAV ...7310 REF# IB0DQ4', party: 'Savings ····7310', amount: -400, kind: 'transfer' },
      { day: 9, text: 'POS DEBIT RIVERLINE TRANSIT FARE PORTLAND OR CARD 0917', party: 'Riverline Transit', amount: -32.5, cat: 'Transport' },
      { day: 11, text: 'ACH DEBIT STREAMHOUSE MEMBERSHIP', party: 'StreamHouse', amount: -12.99, cat: 'Subscriptions', recurring: true },
    ],
    savingsLeg: 'ONLINE TRANSFER FROM CHK ...4821 REF# IB0DQ4',
    upcoming: [
      { day: 18, party: 'Pinecone Wireless', cat: 'Phone & Internet', amount: 65 },
      { day: 24, party: 'Harborline Mutual', cat: 'Insurance', amount: 118.4 },
    ],
    earlier: 'Known from earlier months.',
    cardsDue: 86.25,
    ask: { which: 'Which category for', unknown: "Balance doesn't know {party} yet.", lead: 'One answer files everything from that party.', search: 'Search categories…', dontKnow: "I don't know" },
    buffer: 'Available buffer',
    bills: 'Upcoming bills this month',
    cards: 'Card balances due',
  },
  questions: {
    head: 'Three questions.',
    headItalic: 'One glance.',
    items: [
      { q: 'Where do I stand?', a: 'Every account, investment and asset in one net-worth figure — and what moved it this month.', where: 'Net worth' },
      { q: 'What can I spend?', a: 'What is genuinely free until the end of the month, once the bills that are coming are set aside.', where: 'Safe to spend' },
      { q: 'What needs my attention?', a: 'The end-of-month forecast, the fixed costs still to come, and an alert only when something is off.', where: 'Forecast · fixed costs · alerts' },
    ],
  },
  openSource: {
    badge: 'Open source',
    head: 'Your money shouldn’t',
    italic: 'depend on us.',
    body: 'Balance is open source under AGPL-3.0. Run it on your own hardware, read the code it runs on, and keep it running whatever becomes of us.',
    cloud: 'Prefer convenience? Balance Cloud will give you the same product without the server maintenance.',
    link: 'Read the code on GitHub',
    factsTitle: 'What comes with the code',
    facts: ['AGPL-3.0', 'Runs on your own hardware', 'No telemetry', 'No account needed'],
  },
  sections: [
    {
      badge: 'Bank sync',
      head: 'Never type in',
      italic: 'a transaction again.',
      body: "Connect your bank through Enable Banking in Europe and the UK, or SimpleFIN in the US and Canada. Anywhere else, import your bank's statements. Both connections run on your own key, the same whether you self-host or use Balance Cloud, and Balance never sees or stores your bank login. An account the sync does not reach comes in by statement: CAMT.053, MT940, OFX, or a CSV read by its column headers — fully deduplicated.",
    },
    {
      badge: 'Internal transfers',
      head: 'Moving money to yourself is',
      italic: 'not spending.',
      body: 'Move money from your checking account to your savings, to a pot or to your account at another bank, and most apps see two things: money spent and money received. Your spending and your income both look higher than they are. Balance recognizes transfers between all your own accounts by itself, across banks too, and keeps them out of your figures. Without you having to set anything up. What’s left is what you really spent.',
    },
    {
      badge: 'Envelope budgeting',
      head: 'Know what each paycheck',
      italic: 'is for.',
      body: 'Give your money a place at the start of the month, and the board tells you what is left to assign — not what is left in the account. Eight kinds of target and eight ways to fill them, with one press that covers overspending, funds every target and counts what is still due. Balances roll over, a correction in a past month works through every month after it, and every move an envelope has ever seen stays readable in the envelope itself.',
    },
    {
      badge: 'Subscriptions',
      head: 'Find the subscriptions',
      italic: 'you forgot about.',
      body: 'Balance auto-detects subscriptions and fixed costs, tracks billing cycles and contract end dates, and warns you before a notice deadline slips by.',
    },
    {
      badge: 'Spending pulse',
      head: 'See when your money',
      italic: 'actually goes.',
      body: 'One bar per day across the whole period, with the busiest day marked. Above the strip: what an average day costs you, and what the period came to. Below it: which weekday is expensive week after week — not when you happened to spend, but the day that always does.',
    },
    {
      badge: 'Insights',
      head: 'Measured against',
      italic: 'your own normal.',
      body: 'Your normal is the average of the months before, up to a year back. Balance says in a few sentences what stood out, above it or below. Your years sit side by side in today’s prices. And a report for your accountant.',
    },
    {
      badge: 'Categorization',
      head: 'Sorted for you.',
      italic: 'Corrected by you.',
      body: 'Balance files a transaction by itself only when it can trust the answer: a rule, a correction you made before, a shop or kind of business it recognizes, or a transfer between your own accounts. The rest it asks you about, with its proposal.',
    },
  ],
  everything: {
    badge: 'Everything included',
    head: 'Every feature you need.',
    headItalic: "Nothing you don't.",
    sub: 'Self-hosted Balance ships with the full feature set out of the box — every feature, no add-ons, no paywalls.',
  },
  tileGroups: ['Getting the data in', 'Making sense of it', 'Looking ahead', 'Yours to run'],
  tiles: [
    { name: 'Bank sync', body: 'Live connections via Enable Banking in Europe and the UK, and SimpleFIN in the US and Canada.' },
    { name: 'CAMT.053, MT940, OFX & CSV import', body: 'CAMT.053, MT940, OFX and QFX, and CSV exports read by their column headers — parsed, deduplicated and merged automatically.' },
    { name: 'Auto deduplication', body: 'Every transaction has a stable key, so syncing twice never creates duplicates.' },
    { name: 'Duplicate detection', body: 'Look-alikes across two imports are surfaced as suspects and merged reversibly — hidden, never deleted.' },
    { name: 'Inter-account transfers', body: 'Both sides of a transfer between your own accounts are matched and linked, so neither counts as spending.' },
    { name: 'Receipt inbox with OCR', body: 'Photo or PDF receipts; the amount and the date are read, and the receipt is linked to its transaction.' },
    { name: 'Smart categorization', body: 'Rules that file a payment by a word you choose — and a correction on one transaction is remembered for everything from that counterparty.' },
    { name: 'Asks instead of guessing', body: 'What Balance cannot file with certainty becomes one question per counterparty — with its last payments and, where it has one, its proposal one click away.' },
    { name: 'AI Financial Copilot', body: 'Ask anything about your money in plain language, answered from local data.' },
    { name: 'Rich transaction details', body: 'Notes, tags and attachments; split one payment across multiple categories.' },
    { name: 'Bulk actions', body: 'Select any transactions and give them one category or the same tags together — and any row you filed yourself can go back to automatic.' },
    { name: 'Net worth tracking', body: 'All accounts and investments in one chart, in your base currency at daily ECB FX rates.' },
    { name: 'Investments', body: 'ETFs, stocks, pensions and property you value yourself; crypto wallets read from the chain and priced live.' },
    { name: 'Zen', body: 'Zen keeps the same numbers and lets the detail rest until you ask for it. One switch moves between the two.' },
    { name: 'Envelope budgeting', body: 'Month-by-month envelopes with carry-over, a board you order yourself, and a correction in a past month that works through every month after it.' },
    { name: 'Targets and auto-assign', body: 'Eight kinds of target and eight ways to fill them — one press covers overspending, funds every target and counts what is still due this month.' },
    { name: 'Safe to spend', body: 'One number for what is genuinely free this month, once the bills still to come and your credit-card balances are set aside. Savings stay out of it.' },
    { name: 'Savings goals', body: 'Set a target and deadline; Balance calculates the pace and tracks you to it.' },
    { name: 'Your month, your dates', body: 'A budget month that starts on payday rather than the 1st — Balance finds your salary itself.' },
    { name: 'End-of-month forecast', body: 'A 6-month rolling baseline with outlier resistance and income smoothing.' },
    { name: 'Subscription intelligence', body: 'Auto-detects recurring charges with billing cycles and renewal warnings.' },
    { name: 'Bills still to come', body: 'Every recurring charge Balance recognizes that is still to leave this month, each on its expected day.' },
    { name: 'Spending pulse', body: 'A bar per day with the peak marked, and a weekday histogram under it — the day that is always expensive.' },
    { name: 'Smart alerts', body: 'Budget overruns, low balance and expiring bank tokens, surfaced before they bite.' },
    { name: 'Apprise notifications', body: 'Push alerts and monthly reports to Slack, Telegram, Discord, email and 60+ channels.' },
    { name: 'Report Builder', body: 'Drag-and-drop P&L, cash flow and net-worth statements, exported as multi-page PDF.' },
    { name: 'Self-hosted, free forever', body: 'Run the whole app on your own hardware under AGPL-3.0 — no telemetry, no account, no artificial limits.' },
    { name: 'Encrypted backups', body: 'Fernet-encrypted .bkp archives, safe to store on any drive without exposing data.' },
    { name: 'TOTP + WebAuthn 2FA', body: 'Authenticator apps and hardware security keys (passkeys) built in from day one.' },
    { name: 'Instant Mobile App', body: 'Install on phone or desktop in seconds with a fluid, native-app feel.' },
    { name: '22 languages', body: 'English, Dutch, German, French and 18 more — with a live locale switcher.' },
    { name: 'Full REST API', body: 'A documented REST API to automate syncs, pull reports or integrate your tools.' },
    { name: 'Dark mode', body: 'A carefully crafted dark theme using warm dark tones — easy on the eyes for late-night budget sessions.' },
  ],
  pricing: {
    badge: 'Pricing',
    head: 'Two options.',
    headItalic: "That's the whole menu.",
    or: 'or',
    both: 'Every feature is in both — the only difference is who runs the server.',
    selfName: 'Self-hosted',
    cloudName: 'Balance Cloud',
    selfPrice: 'Free',
    cloudPrice: '{year}',
    cloudPer: '/ year',
    rows: [
      { label: 'Server', self: 'You run it', cloud: 'We run it' },
      { label: 'Updates', self: 'You install them', cloud: 'Automatic' },
      { label: 'Backups', self: 'You make them', cloud: 'Included' },
      { label: 'Your data', self: 'On your own hardware', cloud: 'On our server — technically, we can reach it' },
      { label: 'Features', self: 'All of them', cloud: 'All of them' },
      { label: 'Open source', self: 'Yes, AGPL-3.0', cloud: 'Yes, the same code' },
    ],
    cloudPriceNote: '{perMonth} / month when billed yearly · no feature limits, no separate tiers',
    cloudTerms: 'Cloud month to month is {month}; paying yearly saves about {saves}%. {payment}',
    cloudNotOpen: 'Balance Cloud is not open yet — there is no date yet',
    bankKey: 'Bank sync runs on your own key: Enable Banking in Europe and the UK, SimpleFIN in the US and Canada. Everywhere else, import your statements.',
    privacySelf:
      'Self-hosting: the machine, the database and the key are yours. No third party can reach it, because there is no third party.',
    privacyCloud:
      'Balance Cloud: we run it for you, and then it is only fair to say what that means — your data sits on our server, and technically we can reach it.',
    privacyCloudMore:
      'What limits that: what is encrypted on disk — your two-factor secret, your SimpleFIN access, your notification channels and the backup you download — guards against a stolen disk or a copied backup, not against us: the key sits on the same server. It does not cover the Enable Banking key and the copilot API key you bring; those sit on that server as files. The bank connection is read-only, and nothing is sold, mined or shared. If you want a server nobody else can reach, self-hosting is the honest choice — and it stays free.',
    privacyCloudLink: 'What limits that, in full',
    payment: { eu: 'Payment by card, Apple Pay or Google Pay, through Stripe.', card: 'Payment by card.' },
    currency: { label: 'Currency' },
  },
  cta: {
    head: 'Spend without',
    headItalic: 'second-guessing.',
    sub: 'Try the live demo, or install Balance on your own server with one line. Self-hosted or, once it opens, in the Cloud — it will be the same Balance.',
    button: 'Install Balance',
  },
  footerLegal: '© 2026 Balance · Open source, AGPL-3.0',
  legal: { privacy: 'Privacy', terms: 'Terms', impressum: 'Imprint', back: 'Back to balance' },
  waitlist: {
    badge: 'Balance Cloud',
    head: 'Be first when',
    headItalic: 'the Cloud opens.',
    sub: "Balance Cloud opens when it is ready, and there is no date yet. Leave your email and you'll get one short note when it does — the real progress and the honest misses. Nothing else.",
    placeholder: 'you@example.com',
    button: 'Join the waitlist',
    submitting: 'Adding you…',
    success: 'Check your mail, open the link and press the button — then you\'re on the list.',
    already: "You're already on the list.",
    invalid: "That doesn't look like an email address.",
    mailUnavailable: "We can't send the confirmation mail right now. Please try again later.",
    rateLimit: 'Too many attempts — give it a minute.',
    error: 'Something went wrong. Please try again.',
    privacy: 'Your email, your language and when you confirmed — only for launch news. No spam, unsubscribe anytime.',
    founding: 'Back Balance before Balance\u00a0Cloud launches',
  },
  founding: {
    meta: {
      title: 'Back Balance before Balance Cloud launches — founding supporter',
      description: 'Private budgeting with bank sync in Europe, the UK, the US and Canada — self-hosted or in the Cloud. Back Balance before Balance Cloud launches. Self-hosting stays free forever: try the live demo, or install it on your own server today.',
    },
    hero: {
      head: 'Back Balance',
      headItalic: 'before Balance\u00a0Cloud launches',
      sub: "See what's left before you spend it. Private budgeting with bank sync in Europe, the UK, the US and Canada — self-hosted or in the Cloud.",
      intro: "I'm Mark. I build Balance in the evenings, once my actual job is done. It's a slow way to build software — but it also means nobody's rushing me into decisions I'd regret later.\n\nYour backing helps me finish something that already works. Self-hosting is free, and it stays free. Balance Cloud is for everyone who'd rather not wrestle a server into shape at nine in the evening.\n\nThe app is real: it already works, the code is public, and there's a live demo. Go poke at it first. If it's not for you, that's genuinely fine. And if it is — this is the moment where backing it actually makes a difference.",
    },
    forWhom: {
      head: 'Who is Balance for?',
      items: [
        { who: 'The household that wants to know what is left this month', what: 'Envelopes that give your money a place, one figure for what is safe to spend once the bills still to come are set aside, and a month that can start on payday.' },
        { who: 'Anyone with accounts at more than one bank', what: 'Bank sync on your own key — Enable Banking in Europe and the UK, SimpleFIN in the US and Canada — and statements for what the sync does not reach. Balance matches the two sides of a transfer between your own accounts, so neither counts as spending.' },
        { who: 'Anyone building wealth', what: 'Net worth across accounts, investments and the assets you value yourself, in more than one currency at daily ECB rates, and savings goals for which Balance works out the pace.' },
        { who: 'Anyone who wants to decide where their data lives', what: 'Self-host it for free: open source under AGPL-3.0, on your own hardware. Or Balance Cloud, if you would rather not look after a server — then your data sits on our server, and technically we can reach it.' },
      ],
    },
    privacy: {
      head: 'What “private” actually means here',
      body: "Here's the honest version, and it has two halves. Self-hosted, the server is YOURS: the app, the database and the key all sit on a machine you own, and nobody else — us included — can reach any of it. That is the version we would pick, and it is free. Balance Cloud is the other half: we host it, so technically we can reach your data. We would rather write that down than let a word like sealed do the work. What protects it there: what is encrypted on disk — your two-factor secret, your SimpleFIN access, your notification channels and the backup you download — guards against a stolen disk or a copied backup, not against us, because the key sits on the same server; the Enable Banking key and the copilot API key you bring are files on that server, not encrypted. The bank connection is read-only and can never move money, and nothing is sold, mined or shared with anyone.",
    },
    bankSync: {
      head: 'The automatic bank sync',
      body: 'Automatic bank sync runs through Enable Banking in 31 countries of Europe (the EEA and the UK), where it reaches 2,700+ banks, and through SimpleFIN Bridge in the US and Canada. Both run on a key of your own, the same whether you self-host or use Balance Cloud: an Enable Banking key is free and runs in restricted mode, where you link your own accounts in its control panel, and SimpleFIN Bridge is a paid subscription of your own. Anywhere else, you import your statements.',
    },
    today: {
      head: 'Back it today',
      intro: 'There is nothing to pay for yet. The way to back Balance today is to try it — and, if it fits, to run it yourself.',
      demo: {
        head: 'Try the live demo',
        body: 'An invented household on the real app: its accounts, envelopes and net worth, right in your browser. Nothing to install, no sign-up.',
        link: 'Open the demo',
      },
      install: {
        head: 'Self-host for free',
        body: 'Install Balance on your own server with one line. Open source under AGPL-3.0, free now and free for good, on a machine nobody else can reach.',
        link: 'How to install',
      },
    },
    ctaWaitlistHead: 'Not ready? Just watch.',
    ctaWaitlistBody: "Join the waitlist — no money, no obligation. You'll get one short note when Balance Cloud opens.",
    faq: {
      head: 'A few honest questions',
      items: [
        {
          q: 'What if Balance Cloud never launches?',
          a: "Then you still have live open-source software — Balance is AGPL-3.0 and free to self-host, and that doesn't change.",
        },
        {
          q: 'Is my budget really private?',
          a: "Depends which one you run, and the difference is real. Self-hosted: the server is yours, so the answer is simply yes — nobody else can reach it. Balance Cloud: we host it, so we can technically reach your data, and we would rather name that than bury it. Your two-factor secret, your SimpleFIN access, your notification channels and the backup you download are encrypted on disk, which guards against a stolen disk or a copied backup and not against us — the key sits on the same server. Unlike the SimpleFIN access, the Enable Banking key and the copilot API key you bring are plain files there. The bank connection is read-only, and nothing is ever sold, mined or shared.",
        },
      ],
    },
  },
  cards: {
    transactions: 'Transactions', liveSync: 'Live sync', salary: 'Salary',
    groceries: 'Groceries', income: 'Income', subscriptions: 'Subscriptions', shopping: 'Shopping', housing: 'Housing', transport: 'Transport', diningOut: 'Dining out',
    internalTransfer: 'Internal transfer', matchedPair: 'Matched pair', currentAccount: 'Checking', savings: 'Savings', countedAsSpending: 'Counted as spending', netWorth: 'Net worth', unchanged: 'unchanged',
    envelopeBoard: 'Envelopes', toAssign: 'Left to assign', autoAssign: 'Auto-assign',
    targetMonthly: '{amount} / mo', targetRefill: 'up to {amount}', targetByDate: '{amount} · {date}', overspent: 'overspent', holiday: 'Holiday',
    subsTitle: 'Subscriptions & Fixed costs', perMonth: '/ mo', dateNext: 'next', gym: 'Gym Membership',
    spendingPulse: 'Spending pulse', pulseSub: 'per day, with the peak marked', total: 'total', avgPerDay: 'average per day · peak {amount} on {date}', perWeekday: 'per weekday',
    stoodOut: 'What stood out', spentMore: 'You spent {amount} more on {name} than usual.', usually: 'Usually {amount} a month.',
    mlTitle: 'Filed by itself', mlRule: 'your rule', mlMemory: 'as last time', mlShop: 'known shop', mlAsks: 'Balance asks you', mlAsksChip: 'Which category?',
    copyCommand: 'Copy command',
  },
  og: {
    badge: 'Open source – install in one line',
    head1: "See what's left",
    headItalic: 'before you spend it.',
    sub: "Balance brings your checking, savings and credit cards together, sorts your transactions and asks about the ones it can't be sure of, and shows what you can still spend this month.",
  },
};

const nl: Copy = {
  nav: { untangled: 'Afschrift', questions: 'Drie vragen', how: 'Hoe het werkt', features: 'Functies', pricing: 'Prijzen', founding: 'Founding' },
  hero: {
    badge: 'Open source – installeer met één regel',
    head1: 'Weet waar je staat.',
    headItalic: 'Weet wat je kunt uitgeven.',
    sub: 'Balance brengt je financiën bij elkaar en maakt er één helder beeld van: wat je hebt, wat je kunt uitgeven en wat je aandacht nodig heeft.',
    ctaPrimary: 'Bekijk de live demo',
    ctaSecondary: 'Gratis zelf hosten',
    exampleBadge: 'Voorbeeldmaand',
    freeLabel: 'Nog vrij te besteden in {month}',
  },
  install: {
    caption: 'Debian/Ubuntu — dependencies worden automatisch geïnstalleerd',
  },
  board: {
    alt: 'Het dashboard van Balance in Zen, in de live demo: vermogen met zijn lijn, vrij te besteden met zijn balk, inkomsten, uitgaven, kasstroom en welzijn, waar het geld heen ging, en uitgaven per dag.',
    caption: 'Uit de live demo — een verzonnen huishouden op het echte bord.',
  },
  untangle: {
    head: 'Je afschrift, ontward.',
    example: 'Voorbeeld',
    closing: 'Eindsaldo',
    steps: [
      'Wat zeker is, valt in zijn categorie.',
      'Vaste lasten vinden hun dag.',
      'Waar het niet zeker van is, vraagt het na.',
      'Overboekingen tussen je eigen rekeningen vallen tegen elkaar weg.',
    ],
    rows: [
      { day: 1, text: 'SEPA Overboeking  Naam: Bureau Vermeer B.V.  Omschrijving: Salaris', party: 'Bureau Vermeer B.V.', amount: 3420, cat: 'Salaris' },
      { day: 1, text: 'SEPA Incasso  Naam: Woonstichting De Linde  Machtiging: WL-20311  Omschrijving: Huur', party: 'Woonstichting De Linde', amount: -1150, cat: 'Huur & hypotheek', recurring: true },
      { day: 2, text: 'BEA, Betaalpas  Supermarkt Korenbloem,PAS042  NR:7R1A4  ZWOLLE', party: 'Supermarkt Korenbloem', amount: -63.48, cat: 'Boodschappen' },
      { day: 3, text: 'SEPA Incasso  Naam: Energie Noordwind B.V.  Machtiging: EN-88412  Omschrijving: Termijnbedrag', party: 'Energie Noordwind B.V.', amount: -128, cat: 'Gas, Water & Licht', recurring: true },
      { day: 6, text: 'Betaalautomaat  CCV*Lunchroom Het Pleintje  PAS042  ZWOLLE', party: 'Lunchroom Het Pleintje', amount: -18.4, cat: 'Eten & drinken' },
      { day: 7, text: 'iDEAL  S. de Boer  Omschrijving: bedankt!', party: 'S. de Boer', amount: -45, kind: 'held' },
      { day: 8, text: 'Online bankieren  Naar Spaarrekening NL20 INGB 0001 2345 67', party: 'Spaarrekening', amount: -300, kind: 'transfer' },
      { day: 9, text: 'BEA, Betaalpas  Parkeergarage Stadshart,PAS042  ZWOLLE', party: 'Parkeergarage Stadshart', amount: -24.6, cat: 'Vervoer' },
      { day: 11, text: 'SEPA Incasso  Naam: StreamHuis B.V.  Machtiging: SH-50917  Omschrijving: Abonnement', party: 'StreamHuis B.V.', amount: -12.99, cat: 'Abonnementen', recurring: true },
    ],
    savingsLeg: 'Online bankieren  Van Betaalrekening NL91 ABNA 0417 1643 00',
    upcoming: [
      { day: 18, party: 'Kabelhuis Internet', cat: 'Telefoon en internet', amount: 45 },
      { day: 24, party: 'Zorgverzekeraar De Waal', cat: 'Verzekering', amount: 142.35 },
    ],
    earlier: 'Bekend uit eerdere maanden.',
    cardsDue: 74.15,
    ask: { which: 'In welke categorie hoort', unknown: 'Balance kent {party} nog niet.', lead: 'Eén antwoord deelt alles van die partij in.', search: 'Zoek een categorie…', dontKnow: 'Weet ik niet' },
    buffer: 'Beschikbare buffer',
    bills: 'Aankomende betalingen deze maand',
    cards: 'Openstaand op je creditcards',
  },
  questions: {
    head: 'Balance beantwoordt',
    headItalic: 'drie\u00a0vragen.',
    items: [
      { q: 'Waar sta ik?', a: 'Elke rekening, belegging en bezitting in één vermogen — en wat het deze maand heeft bewogen.', where: 'Vermogen' },
      { q: 'Wat kan ik uitgeven?', a: 'Wat er tot het eind van de maand echt vrij is, als de rekeningen die nog komen apart staan.', where: 'Vrij te besteden' },
      { q: 'Wat vraagt mijn aandacht?', a: 'De prognose voor het eind van de maand, de vaste lasten die nog komen, en een melding alleen als er iets niet klopt.', where: 'Prognose · vaste lasten · meldingen' },
    ],
  },
  openSource: {
    badge: 'Open source',
    head: 'Je geld hoort niet',
    italic: 'van ons af te hangen.',
    body: 'Balance is open source onder AGPL-3.0. Draai het op je eigen hardware, lees de code waarop het draait, en houd het draaiende, wat er ook van ons wordt.',
    cloud: 'Liever gemak? Balance Cloud zal je hetzelfde product geven, zonder het serveronderhoud.',
    link: 'Lees de code op GitHub',
    factsTitle: 'Wat je bij de code krijgt',
    facts: ['AGPL-3.0', 'Draait op je eigen hardware', 'Geen telemetrie', 'Geen account nodig'],
  },
  sections: [
    {
      badge: 'Banksync',
      head: 'Je afschrift,',
      italic: 'altijd up-to-date.',
      body: 'Koppel je bank via Enable Banking in Europa en het Verenigd Koninkrijk, of via SimpleFIN in de VS en Canada. Daarbuiten importeer je de afschriften van je bank. Beide koppelingen lopen via je eigen sleutel, dezelfde of je nu zelf host of Balance Cloud gebruikt, en Balance ziet of bewaart je inloggegevens nooit. Een rekening die de sync niet bereikt, haal je binnen met een afschrift: CAMT.053, MT940, OFX of een CSV die op zijn kolomkoppen wordt gelezen — volledig ontdubbeld.',
    },
    {
      badge: 'Interne overboekingen',
      head: 'Overmaken naar jezelf is',
      italic: 'geen uitgave.',
      body: 'Zet je geld van je betaalrekening op je spaarrekening, naar een potje of naar je rekening bij een andere bank, dan zien de meeste apps twee dingen: geld besteed en geld binnengekomen. Je uitgaven en je inkomen lijken allebei hoger dan ze zijn. Balance herkent overboekingen tussen al je eigen rekeningen vanzelf, ook tussen verschillende banken, en houdt ze buiten je cijfers. Zonder dat je iets hoeft in te stellen. Wat overblijft is wat je écht hebt besteed.',
    },
    {
      badge: 'Enveloppen',
      head: 'Elke euro heeft een taak',
      italic: 'voordat je hem uitgeeft.',
      body: 'Geef elke euro aan het begin van de maand een plek, en het bord zegt wat er nog te verdelen is — niet wat er nog op de rekening staat. Acht soorten streefbedrag en acht manieren om ze te vullen, met één druk die het rood dekt, elk streefbedrag volmaakt en meetelt wat er deze maand nog vervalt. Saldi rollen door, een correctie in een voorbije maand werkt door in elke maand erna, en elke verplaatsing die een envelop ooit heeft gezien blijft leesbaar in de envelop zelf.',
    },
    {
      badge: 'Abonnementen',
      head: 'Elke vaste last,',
      italic: 'onder controle.',
      body: 'Balance herkent abonnementen en vaste lasten automatisch, volgt facturatiecycli en contracteinddata, en waarschuwt je voordat een opzegtermijn verloopt.',
    },
    {
      badge: 'Uitgavenpatroon',
      head: 'Het ritme dat je',
      italic: 'maand echt heeft.',
      body: 'Eén balk per dag over de hele periode, met de drukste dag gemarkeerd. Boven de strip: wat een gemiddelde dag je kost, en waar de periode op uitkwam. Eronder: welke weekdag week na week duur is — niet wanneer je toevallig uitgaf, maar de dag die het altijd doet.',
    },
    {
      badge: 'Inzichten',
      head: 'Gemeten aan',
      italic: 'jouw eigen normaal.',
      body: 'Jouw normaal is het gemiddelde van hooguit twaalf maanden ervoor. Balance zegt in een paar zinnen wat opviel en zet je jaren naast elkaar, vergeleken in de prijzen van nu. En een rapport voor je boekhouder.',
    },
    {
      badge: 'Indelen',
      head: 'Vanzelf ingedeeld.',
      italic: 'Jij houdt de regie.',
      body: 'Balance deelt een transactie alleen zelf in als het antwoord te vertrouwen is: een regel, een correctie die je eerder hebt gedaan, een winkel of soort zaak die het herkent, of een overboeking tussen je eigen rekeningen. De rest legt het aan je voor, met een voorstel.',
    },
  ],
  everything: {
    badge: 'Alles inbegrepen',
    head: 'Elke functie die je nodig hebt.',
    headItalic: 'Niets wat je niet nodig hebt.',
    sub: 'Self-hosted Balance komt met de volledige functieset uit de doos — elke functie, geen add-ons, geen betaalmuren.',
  },
  tileGroups: ['De data naar binnen', 'Er wijs uit worden', 'Vooruitkijken', 'In eigen beheer'],
  tiles: [
    { name: 'Banksync', body: 'Live koppelingen via Enable Banking in Europa en het VK, en SimpleFIN in de VS en Canada.' },
    { name: 'CAMT.053-, MT940-, OFX- & CSV-import', body: 'CAMT.053, MT940, OFX en QFX, en CSV-exports die op hun kolomkoppen worden gelezen — automatisch geparseerd, ontdubbeld en samengevoegd.' },
    { name: 'Automatische ontdubbeling', body: 'Elke transactie heeft een stabiele sleutel, dus twee keer syncen maakt nooit dubbele transacties.' },
    { name: 'Dubbele transacties opsporen', body: 'Lijkt iets uit twee imports op elkaar, dan komt het als verdachte boven en voeg je het omkeerbaar samen — verborgen, nooit weggegooid.' },
    { name: 'Overboekingen tussen rekeningen', body: 'Beide kanten van een overboeking tussen je eigen rekeningen worden aan elkaar gekoppeld, dus geen van beide telt als uitgave.' },
    { name: 'Bonnen-inbox met OCR', body: 'Foto- of PDF-bonnen; bedrag en datum worden herkend, en de bon wordt aan zijn transactie gekoppeld.' },
    { name: 'Slimme categorisatie', body: 'Regels die een betaling indelen aan de hand van een woord dat jij kiest — en een correctie op één transactie onthoudt Balance voor de hele tegenpartij.' },
    { name: 'Vraagt in plaats van te gokken', body: 'Wat Balance niet zeker kan indelen, wordt één vraag per tegenpartij — met de laatste betalingen erbij en, als Balance er een heeft, het voorstel, met één klik te bevestigen.' },
    { name: 'AI Financial Copilot', body: 'Vraag in gewone taal alles over je geld, beantwoord vanuit lokale data.' },
    { name: 'Rijke transactiedetails', body: 'Notities, tags en bijlagen; splits één betaling over meerdere categorieën.' },
    { name: 'Bulkacties', body: 'Vink transacties aan en geef ze samen één categorie of dezelfde tags — en elke transactie die je zelf hebt ingedeeld, kan terug naar automatisch.' },
    { name: 'Vermogen volgen', body: 'Alle rekeningen en beleggingen in één grafiek, in je basisvaluta tegen dagelijkse ECB-wisselkoersen.' },
    { name: 'Beleggingen', body: "ETF's, aandelen, pensioen en vastgoed waardeer je zelf; cryptowallets worden van de chain gelezen en live gewaardeerd." },
    { name: 'Zen', body: 'Zen houdt dezelfde getallen en laat de details rusten tot je erom vraagt. Eén schakelaar wisselt tussen de twee.' },
    { name: 'Begroten met enveloppen', body: 'Maandelijkse enveloppen met overdracht, een bord in jouw eigen volgorde, en een correctie in een voorbije maand die doorwerkt in elke maand erna.' },
    { name: 'Streefbedragen en automatisch toewijzen', body: 'Acht soorten streefbedrag en acht manieren om ze te vullen — één druk dekt het rood, vult elk streefbedrag en telt mee wat er deze maand nog vervalt.' },
    { name: 'Vrij te besteden', body: 'Eén getal voor wat er deze maand echt vrij is, nadat de vaste lasten die nog komen en het saldo van je creditcards opzij staan. Je spaargeld telt niet mee.' },
    { name: 'Spaardoelen', body: 'Stel een doel en deadline in; Balance berekent het tempo en houdt je op koers.' },
    { name: 'Jouw maand, jouw datums', body: 'Een begrotingsmaand die begint op de dag dat je salaris komt, niet op de 1e — Balance vindt je salaris zelf.' },
    { name: 'Eind-van-de-maand-prognose', body: 'Een voortschrijdende basislijn over 6 maanden, bestand tegen uitschieters en met inkomstenafvlakking.' },
    { name: 'Abonnementen-inzicht', body: 'Herkent terugkerende transacties automatisch, met facturatiecycli en verlengwaarschuwingen.' },
    { name: 'Aankomende betalingen', body: 'Elke terugkerende betaling die Balance herkent en die deze maand nog van je rekening gaat, op de dag waarop ze verwacht wordt.' },
    { name: 'Uitgavenpatroon', body: 'Een balk per dag met de piek gemarkeerd, en eronder een weekdag-histogram — de dag die altijd duur is.' },
    { name: 'Slimme meldingen', body: 'Begrotingsoverschrijdingen, laag saldo en verlopende banktokens, gesignaleerd voordat ze bijten.' },
    { name: 'Apprise-meldingen', body: 'Push-meldingen en maandrapporten naar Slack, Telegram, Discord, e-mail en 60+ kanalen.' },
    { name: 'Rapportbouwer', body: 'Sleep-en-neerzet winst-en-verlies-, kasstroom- en vermogensoverzichten, geëxporteerd als meerpagina-PDF.' },
    { name: 'Self-hosted, voor altijd gratis', body: 'Draai de hele app op je eigen hardware onder AGPL-3.0 — geen telemetrie, geen account, geen kunstmatige limieten.' },
    { name: 'Versleutelde back-ups', body: 'Met Fernet versleutelde .bkp-archieven, veilig op elke schijf op te slaan zonder data bloot te geven.' },
    { name: 'TOTP + WebAuthn 2FA', body: 'Authenticator-apps en hardware-beveiligingssleutels (passkeys), vanaf dag één ingebouwd.' },
    { name: 'Direct een mobiele app', body: 'Installeer in seconden op telefoon of desktop, met een vloeiend, native gevoel.' },
    { name: '22 talen', body: 'Engels, Nederlands, Duits, Frans en 18 meer — met een live taalwisselaar.' },
    { name: 'Volledige REST-API', body: 'Een gedocumenteerde REST-API om syncs te automatiseren, rapporten op te halen of je tools te koppelen.' },
    { name: 'Donkere modus', body: 'Een zorgvuldig ontworpen donker thema met warme, donkere tinten — rustig voor je ogen tijdens late begrotingssessies.' },
  ],
  pricing: {
    badge: 'Prijzen',
    head: 'Twee opties.',
    headItalic: 'Meer is er niet.',
    or: 'of',
    both: 'Elke functie zit in beide — het enige verschil is wie de server draait.',
    selfName: 'Self-hosted',
    cloudName: 'Balance Cloud',
    selfPrice: 'Gratis',
    cloudPrice: '€69',
    cloudPer: '/ jaar',
    rows: [
      { label: 'Server', self: 'Draai je zelf', cloud: 'Draaien wij' },
      { label: 'Updates', self: 'Installeer je zelf', cloud: 'Automatisch' },
      { label: 'Back-ups', self: 'Maak je zelf', cloud: 'Inbegrepen' },
      { label: 'Je gegevens', self: 'Op je eigen hardware', cloud: 'Op onze server — technisch kunnen wij erbij' },
      { label: 'Functies', self: 'Allemaal', cloud: 'Allemaal' },
      { label: 'Open source', self: 'Ja, AGPL-3.0', cloud: 'Ja, dezelfde code' },
    ],
    cloudPriceNote: '€5,75 / maand bij jaarbetaling · geen functiegrenzen, geen aparte pakketten',
    cloudTerms: 'Cloud per maand kost €7,99; jaarlijks betalen scheelt zo’n {saves}%. {payment}',
    cloudNotOpen: 'Balance Cloud is nog niet open — een datum is er nog niet',
    payment: { eu: 'Betalen met een kaart, Apple Pay of Google Pay, via Stripe.', card: 'Betalen met een kaart.' },
    bankKey: 'Bij beide loopt de banksync via je eigen sleutel: Enable Banking in Europa en het VK, SimpleFIN in de VS en Canada. Daarbuiten importeer je je afschriften.',
    privacySelf:
      'Zelf hosten: de machine, de database en de sleutel zijn van jou. Er is geen derde partij die erbij kan, want er is geen derde partij.',
    privacyCloud:
      'Balance Cloud: wij draaien het voor je, en dan is het eerlijk om te zeggen wat dat betekent — je gegevens staan op onze server en technisch kunnen wij erbij.',
    privacyCloudMore:
      'Wat dat begrenst: wat versleuteld op schijf staat — je tweestapscode, je SimpleFIN-toegang, je meldingskanalen en de back-up die je downloadt — beschermt tegen een gestolen schijf of een gekopieerde back-up, niet tegen ons: de sleutel staat op dezelfde server. Het dekt de Enable Banking-sleutel en de copilot-API-sleutel die je meebrengt niet; die staan daar als bestanden. De bankkoppeling is alleen-lezen, en er wordt niets verkocht, doorzocht of gedeeld. Wil je een server waar niemand anders bij kan, dan is zelf hosten de eerlijke keuze — en die blijft gratis.',
    privacyCloudLink: 'Wat dat begrenst, volledig',
  },
  cta: {
    head: 'Weet waar je staat,',
    headItalic: 'en wat je kunt uitgeven.',
    sub: 'Probeer de live demo, of installeer Balance met één regel op je eigen server. Self-hosted of, zodra die opengaat, in de Cloud — het wordt dezelfde Balance.',
    button: 'Installeer Balance',
  },
  footerLegal: '© 2026 Balance · Open source, AGPL-3.0',
  legal: {
    privacy: 'Privacy', terms: 'Voorwaarden', impressum: 'Colofon', back: 'Terug naar balance',
    englishOnly: 'Deze tekst is er voorlopig alleen in het Engels.',
  },
  waitlist: {
    badge: 'Balance Cloud',
    head: 'Als eerste erbij als',
    headItalic: 'de Cloud opengaat.',
    sub: 'Balance Cloud gaat open zodra het klaar is, en een datum is er nog niet. Laat je e-mail achter, dan krijg je één kort bericht zodra het zover is — de echte voortgang én de eerlijke tegenvallers. Meer niet.',
    placeholder: 'jij@voorbeeld.nl',
    button: 'Op de wachtlijst',
    submitting: 'Bezig…',
    success: 'Kijk in je mail, open de link en druk op de knop, dan sta je op de lijst.',
    already: 'Je stond al op de lijst.',
    invalid: 'Dat lijkt geen e-mailadres.',
    mailUnavailable: 'We kunnen de bevestigingsmail nu niet versturen. Probeer het later opnieuw.',
    rateLimit: 'Te veel pogingen — even een minuutje wachten.',
    error: 'Er ging iets mis. Probeer het opnieuw.',
    privacy: 'Je e-mail, je taal en wanneer je bevestigde — alleen voor launch-nieuws. Geen spam, altijd uitschrijfbaar.',
    founding: 'Steun Balance vóór de lancering van Balance\u00a0Cloud',
  },
  founding: {
    meta: {
      title: 'Steun Balance vóór de lancering van Balance Cloud — founding supporter',
      description: 'Privacy-first begroten met banksync in Europa, het VK, de VS en Canada — self-hosted of in de Cloud. Steun Balance vóór de lancering van Balance Cloud. Self-hosten blijft altijd gratis: probeer de live demo, of installeer het vandaag op je eigen server.',
    },
    hero: {
      head: 'Steun Balance',
      headItalic: 'vóór de lancering van Balance\u00a0Cloud',
      sub: 'Weet waar je staat. Weet wat je kunt uitgeven. Privacy-first begroten met banksync in Europa, het VK, de VS en Canada — self-hosted of in de Cloud.',
      intro: "Ik ben Mark. Balance bouw ik 's avonds, als mijn echte werk erop zit. Het schiet daardoor niet hard op, maar er is ook niemand die me opjaagt — en dus maak ik geen keuzes waar ik later spijt van krijg.\n\nJe steun helpt me iets af te maken dat al werkt. Self-hosten is gratis en dat blijft zo. Balance Cloud is er voor iedereen die om negen uur 's avonds geen zin heeft om een server aan de praat te krijgen.\n\nDe app bestaat echt: hij werkt al, de code staat online en er is een demo. Kijk daar eerst rond. Is het niks voor je — ook prima. Maar is het dat wél, dan is dit precies het moment waarop steun verschil maakt.",
    },
    forWhom: {
      head: 'Voor wie is Balance?',
      items: [
        { who: 'Het huishouden dat wil weten wat er deze maand nog kan', what: 'Enveloppen die elke euro een taak geven, één getal voor wat er vrij te besteden is als de vaste lasten die nog komen apart staan, en een maand die op salarisdag kan beginnen.' },
        { who: 'Wie bij meer dan één bank zit', what: 'Banksync met je eigen sleutel — Enable Banking in Europa en het VK, SimpleFIN in de VS en Canada — en afschriften voor wat de sync niet bereikt. Overboekingen tussen je eigen rekeningen koppelt Balance aan elkaar, zodat geen van beide kanten als uitgave telt.' },
        { who: 'Wie vermogen opbouwt', what: 'Je vermogen over rekeningen, beleggingen en bezittingen die je zelf waardeert, in meer dan één valuta tegen dagelijkse ECB-wisselkoersen, en spaardoelen waarvoor Balance het tempo uitrekent.' },
        { who: 'Wie zelf wil bepalen waar zijn gegevens staan', what: 'Zelf hosten, gratis en open source onder AGPL-3.0, op je eigen hardware. Of Balance Cloud, als je liever geen server onderhoudt — dan staan je gegevens op onze server en kunnen wij er technisch bij.' },
      ],
    },
    privacy: {
      head: "Wat ‘privé’ hier echt betekent",
      body: 'Even eerlijk, en het bestaat uit twee helften. Host je zelf, dan is de server van JOU: de app, de database en de sleutel staan op een machine die jij bezit, en niemand anders — wij ook niet — kan daarbij. Dat is de versie die wij zelf zouden kiezen, en hij is gratis. Balance Cloud is de andere helft: wij hosten het, dus wij kunnen er technisch bij. Dat schrijven we liever op dan dat we een woord als verzegeld het werk laten doen. Wat er daar versleuteld op schijf staat — je tweestapscode, je SimpleFIN-toegang, je meldingskanalen en de back-up die je downloadt — beschermt tegen een gestolen schijf of een gekopieerde back-up, niet tegen ons, want de sleutel staat op dezelfde server; de Enable Banking-sleutel en de copilot-API-sleutel die je meebrengt staan daar als bestanden, niet versleuteld. De bankkoppeling is alleen-lezen en kan nooit geld verplaatsen, en er wordt niets verkocht, doorzocht of met wie dan ook gedeeld.',
    },
    bankSync: {
      head: 'De automatische banksync',
      body: 'De automatische banksync loopt via Enable Banking in 31 Europese landen (de EER en het Verenigd Koninkrijk), waar het 2.700+ banken bereikt, en via SimpleFIN Bridge in de VS en Canada. Beide werken met een eigen sleutel, dezelfde of je nu zelf host of Balance Cloud gebruikt: een Enable Banking-sleutel is gratis en werkt in restricted mode, waarbij je je eigen rekeningen koppelt in het Control Panel, en SimpleFIN Bridge is een eigen, betaald abonnement. Daarbuiten importeer je je afschriften.',
    },
    today: {
      head: 'Steun het nu al',
      intro: 'Er valt nog niets te betalen. Balance steun je vandaag door het te proberen — en als het bevalt, door het zelf te draaien.',
      demo: {
        head: 'Bekijk de live demo',
        body: 'Een verzonnen huishouden in de echte app: rekeningen, enveloppen en vermogen, gewoon in je browser. Niets te installeren, geen account nodig.',
        link: 'Open de demo',
      },
      install: {
        head: 'Gratis zelf hosten',
        body: 'Installeer Balance met één regel op je eigen server. Open source onder AGPL-3.0, nu gratis en dat blijft zo, op een machine waar niemand anders bij kan.',
        link: 'Zo installeer je het',
      },
    },
    ctaWaitlistHead: 'Nog niet zover? Kijk gewoon mee.',
    ctaWaitlistBody: 'Schrijf je in voor de wachtlijst — kost niets, verplicht niets. Je krijgt één kort bericht zodra Balance Cloud opengaat.',
    faq: {
      head: 'Een paar eerlijke vragen',
      items: [
        {
          q: 'Wat als Balance Cloud er nooit komt?',
          a: 'Dan heb je nog steeds werkende open-source software — Balance is AGPL-3.0 en gratis te self-hosten, en daar verandert niets aan.',
        },
        {
          q: 'Is mijn begroting echt privé?',
          a: 'Hangt ervan af welke je draait, en dat verschil is echt. Host je zelf: dan is de server van jou en is het antwoord gewoon ja — niemand anders kan erbij. Balance Cloud: dat hosten wij, dus wij kunnen technisch bij je gegevens, en dat noemen we liever dan dat we het wegmoffelen. Je tweestapscode, je SimpleFIN-toegang, je meldingskanalen en de back-up die je downloadt staan versleuteld op schijf; dat beschermt tegen een gestolen schijf of een gekopieerde back-up en niet tegen ons, want de sleutel staat op dezelfde server. Anders dan de SimpleFIN-toegang zijn de Enable Banking-sleutel en de copilot-API-sleutel die je meebrengt daar gewone bestanden. De bankkoppeling is alleen-lezen, en er wordt niets verkocht, doorzocht of gedeeld.',
        },
      ],
    },
  },
  cards: {
    transactions: 'Transacties', liveSync: 'Live sync', salary: 'Salaris',
    groceries: 'Boodschappen', income: 'Inkomen', subscriptions: 'Abonnementen', shopping: 'Winkelen', housing: 'Wonen', transport: 'Vervoer', diningOut: 'Uit eten',
    internalTransfer: 'Interne overboeking', matchedPair: 'Gekoppeld paar', currentAccount: 'Betaalrekening', savings: 'Spaarrekening', countedAsSpending: 'Geteld als uitgave', netWorth: 'Vermogen', unchanged: 'onveranderd',
    envelopeBoard: 'Enveloppen', toAssign: 'Nog te verdelen', autoAssign: 'Automatisch toewijzen',
    targetMonthly: '{amount} / mnd', targetRefill: 'tot {amount}', targetByDate: '{amount} · {date}', overspent: 'rood', holiday: 'Vakantie',
    subsTitle: 'Abonnementen & vaste lasten', perMonth: '/ mnd', dateNext: 'volgt', gym: 'Sportschool',
    spendingPulse: 'Uitgavenpatroon', pulseSub: 'per dag, met de piek gemarkeerd', total: 'totaal', avgPerDay: 'gemiddeld per dag · piek {amount} op {date}', perWeekday: 'per weekdag',
    stoodOut: 'Wat opviel', spentMore: 'Je gaf {amount} meer uit aan {name} dan normaal.', usually: 'Normaal is {amount} per maand.',
    mlTitle: 'Vanzelf ingedeeld', mlRule: 'jouw regel', mlMemory: 'net als vorige keer', mlShop: 'bekende winkel', mlAsks: 'Balance vraagt het jou', mlAsksChip: 'Welke categorie?',
    copyCommand: 'Commando kopiëren',
  },
  og: {
    badge: 'Open source – installeer met één regel',
    head1: 'Weet waar je staat.',
    headItalic: 'Weet wat je kunt uitgeven.',
    sub: 'Balance brengt je financiën bij elkaar en maakt er één helder beeld van: wat je hebt, wat je kunt uitgeven en wat je aandacht nodig heeft.',
  },
};

const de: Copy = {
  nav: { untangled: 'Kontoauszug', questions: 'Drei Fragen', how: 'So funktioniert es', features: 'Funktionen', pricing: 'Preise', founding: 'Founding' },
  hero: {
    badge: 'Open Source – mit einer Zeile installiert',
    head1: 'Wissen, wo du stehst.',
    headItalic: 'Wissen, was du ausgeben kannst.',
    sub: 'Balance bringt deine Finanzen zusammen und macht daraus ein klares Bild: was du hast, was du ausgeben kannst und was deine Aufmerksamkeit braucht.',
    ctaPrimary: 'Zur Live-Demo',
    ctaSecondary: 'Kostenlos selbst hosten',
    exampleBadge: 'Beispielmonat',
    freeLabel: 'Noch frei verfügbar im {month}',
  },
  install: {
    caption: 'Debian/Ubuntu — Abhängigkeiten werden automatisch installiert',
  },
  board: {
    alt: 'Das Balance-Dashboard in Zen, in der Live-Demo: Vermögen mit seiner Linie, frei verfügbar mit seinem Balken, Einnahmen, Ausgaben, Cashflow und Gesundheit, wohin das Geld ging, und Ausgaben pro Tag.',
    caption: 'Aus der Live-Demo — ein erfundener Haushalt auf der echten Übersicht.',
  },
  untangle: {
    head: 'Dein Kontoauszug, entwirrt.',
    example: 'Beispieldaten',
    closing: 'Endsaldo',
    steps: [
      'Was sicher ist, landet in seiner Kategorie.',
      'Wiederkehrende Zahlungen finden ihren Tag.',
      'Wo es nicht sicher ist, fragt es nach.',
      'Umbuchungen zwischen deinen eigenen Konten heben sich auf.',
    ],
    rows: [
      { day: 1, text: 'Lohn/Gehalt  Weber & Stein Planung GmbH  Gehalt', party: 'Weber & Stein Planung GmbH', amount: 3240, cat: 'Gehalt' },
      { day: 1, text: 'Dauerauftrag  Hausverwaltung Lindenhof GmbH  Miete Whg. 3', party: 'Hausverwaltung Lindenhof GmbH', amount: -980, cat: 'Miete & Hypothek', recurring: true },
      { day: 2, text: 'Kartenzahlung girocard  MARKTHALLE KORN//Freiburg/DE', party: 'Markthalle Korn', amount: -58.73, cat: 'Lebensmittel' },
      { day: 3, text: 'SEPA-Lastschrift  Stadtwerke Talbach  Abschlag Strom  Mandat SWT-40213', party: 'Stadtwerke Talbach', amount: -112, cat: 'Strom/Gas/Wasser', recurring: true },
      { day: 6, text: 'Kartenzahlung girocard  CAFE ALTSTADT//Freiburg/DE', party: 'Café Altstadt', amount: -16.9, cat: 'Essen & Trinken' },
      { day: 7, text: 'Echtzeitüberweisung  S. Bauer  Danke!', party: 'S. Bauer', amount: -50, kind: 'held' },
      { day: 8, text: 'Umbuchung  auf Sparkonto DE68 2105 0170 0012 3456 78', party: 'Sparkonto', amount: -250, kind: 'transfer' },
      { day: 9, text: 'Kartenzahlung girocard  FAHRKARTENAUTOMAT TALBACH//Freiburg/DE', party: 'Fahrkartenautomat Talbach', amount: -28.4, cat: 'Auto & Verkehr' },
      { day: 11, text: 'SEPA-Lastschrift  StreamHaus GmbH  Abo  Mandat STH-77120', party: 'StreamHaus GmbH', amount: -12.99, cat: 'Abos', recurring: true },
    ],
    savingsLeg: 'Umbuchung  von Girokonto DE89 3704 0044 0532 0130 00',
    upcoming: [
      { day: 18, party: 'Funkhaus Mobil', cat: 'Telefon & Internet', amount: 39.95 },
      { day: 24, party: 'Talbacher Versicherung', cat: 'Versicherungen', amount: 86.4 },
    ],
    earlier: 'Aus früheren Monaten bekannt.',
    cardsDue: 64.9,
    ask: { which: 'Welche Kategorie für', unknown: 'Balance kennt {party} noch nicht.', lead: 'Eine Antwort ordnet alles von dieser Partei ein.', search: 'Kategorien durchsuchen…', dontKnow: 'Ich weiß nicht' },
    buffer: 'Puffer',
    bills: 'Anstehende Zahlungen diesen Monat',
    cards: 'Kreditkartensalden fällig',
  },
  questions: {
    head: 'Balance beantwortet',
    headItalic: 'drei\u00a0Fragen.',
    items: [
      { q: 'Wo stehe ich?', a: 'Jedes Konto, jede Anlage und jeder Wert in einer Vermögenszahl — und was sie in diesem Monat bewegt hat.', where: 'Vermögen' },
      { q: 'Was kann ich ausgeben?', a: 'Was bis zum Monatsende wirklich frei ist, wenn die kommenden Rechnungen beiseitegelegt sind.', where: 'Frei verfügbar' },
      { q: 'Was braucht meine Aufmerksamkeit?', a: 'Die Prognose zum Monatsende, die Fixkosten, die noch kommen, und eine Meldung nur, wenn etwas nicht stimmt.', where: 'Prognose · Fixkosten · Meldungen' },
    ],
  },
  openSource: {
    badge: 'Open Source',
    head: 'Dein Geld sollte nicht',
    italic: 'von uns abhängen.',
    body: 'Balance ist Open Source unter AGPL-3.0. Betreib es auf deiner eigenen Hardware, lies den Code, auf dem es läuft, und halte es am Laufen, was auch immer aus uns wird.',
    cloud: 'Lieber bequem? Balance Cloud wird dir dasselbe Produkt bieten, ohne die Serverpflege.',
    link: 'Den Code auf GitHub lesen',
    factsTitle: 'Was mit dem Code kommt',
    facts: ['AGPL-3.0', 'Läuft auf deiner eigenen Hardware', 'Keine Telemetrie', 'Kein Konto nötig'],
  },
  sections: [
    {
      badge: 'Bankabgleich',
      head: 'Dein Kontoauszug,',
      italic: 'immer aktuell.',
      body: 'Verbinde deine Bank über Enable Banking in Europa und Großbritannien oder über SimpleFIN in den USA und Kanada. Überall sonst importierst du die Auszüge deiner Bank. Beide Verbindungen laufen mit deinem eigenen Schlüssel, demselben, ob du selbst hostest oder Balance Cloud nutzt, und Balance sieht oder speichert deine Anmeldedaten nie. Ein Konto, das der Abgleich nicht erreicht, holst du per Auszug herein: CAMT.053, MT940, OFX oder eine CSV, die anhand ihrer Spaltenköpfe gelesen wird — vollständig dedupliziert.',
    },
    {
      badge: 'Umbuchungen',
      head: 'Geld an dich selbst ist',
      italic: 'keine Ausgabe.',
      body: 'Schiebst du Geld vom Girokonto aufs Sparkonto, in einen Topf oder auf dein Konto bei einer anderen Bank, sehen die meisten Apps zwei Dinge: Geld ausgegeben und Geld eingegangen. Deine Ausgaben und deine Einnahmen wirken beide höher, als sie sind. Balance erkennt Umbuchungen zwischen all deinen eigenen Konten von selbst, auch zwischen verschiedenen Banken, und hält sie aus deinen Zahlen heraus. Ohne dass du etwas einstellen musst. Was übrig bleibt, ist das, was du wirklich ausgegeben hast.',
    },
    {
      badge: 'Umschläge',
      head: 'Jeder Euro hat eine Aufgabe,',
      italic: 'bevor du ihn ausgibst.',
      body: 'Gib jedem Euro am Monatsanfang einen Platz, und die Übersicht sagt dir, was noch zu verteilen ist — nicht, was noch auf dem Konto liegt. Acht Arten von Zielbeträgen und acht Wege, sie zu füllen, mit einem Druck, der Überziehungen deckt, jedes Ziel auffüllt und einrechnet, was diesen Monat noch fällig wird. Salden werden übertragen, eine Korrektur in einem vergangenen Monat wirkt in jedem Monat danach weiter, und jede Umbuchung, die ein Umschlag je gesehen hat, bleibt im Umschlag selbst lesbar.',
    },
    {
      badge: 'Abos',
      head: 'Jede wiederkehrende Zahlung,',
      italic: 'unter Kontrolle.',
      body: 'Balance erkennt Abos und Fixkosten automatisch, verfolgt Abrechnungszyklen und Vertragsenden und warnt dich, bevor eine Kündigungsfrist verstreicht.',
    },
    {
      badge: 'Ausgabenrhythmus',
      head: 'Der Rhythmus, den',
      italic: 'dein Monat wirklich hat.',
      body: 'Ein Balken pro Tag über den ganzen Zeitraum, der teuerste Tag markiert. Über dem Streifen: was ein durchschnittlicher Tag kostet und worauf der Zeitraum hinausläuft. Darunter: welcher Wochentag Woche für Woche teuer ist — nicht wann du zufällig ausgegeben hast, sondern der Tag, der es immer tut.',
    },
    {
      badge: 'Einblicke',
      head: 'Gemessen an',
      italic: 'dir selbst.',
      body: 'Der Maßstab ist dein Durchschnitt der Vormonate, bis zu einem Jahr zurück. Balance sagt dir in wenigen Sätzen, was aufgefallen ist, nach oben wie nach unten. Deine Jahre stehen nebeneinander, in heutigen Preisen. Dazu ein Bericht für deinen Steuerberater.',
    },
    {
      badge: 'Kategorisierung',
      head: 'Automatisch kategorisiert.',
      italic: 'Du behältst die Kontrolle.',
      body: 'Balance ordnet einen Umsatz nur dann selbst zu, wenn die Grundlage verlässlich ist: eine Regel, eine frühere Korrektur von dir, ein erkanntes Geschäft, eine erkannte Branche oder eine Umbuchung zwischen deinen eigenen Konten. Den Rest legt es dir mit einem Vorschlag vor.',
    },
  ],
  everything: {
    badge: 'Alles inklusive',
    head: 'Jede Funktion, die du brauchst.',
    headItalic: 'Nichts, was du nicht brauchst.',
    sub: 'Selbst gehostet kommt Balance mit dem vollen Funktionsumfang out of the box — jede Funktion, keine Add-ons, keine Paywalls.',
  },
  tileGroups: ['Die Daten hinein', 'Sinn daraus machen', 'Vorausschauen', 'In deiner Hand'],
  tiles: [
    { name: 'Bankabgleich', body: 'Live-Verbindungen über Enable Banking in Europa und Großbritannien und SimpleFIN in den USA und Kanada.' },
    { name: 'CAMT.053-, MT940-, OFX- & CSV-Import', body: 'CAMT.053, MT940, OFX und QFX sowie CSV-Exporte, die anhand ihrer Spaltenköpfe gelesen werden — automatisch geparst, dedupliziert und zusammengeführt.' },
    { name: 'Automatische Deduplizierung', body: 'Jeder Umsatz hat einen stabilen Schlüssel, zweimaliges Abgleichen erzeugt also nie Duplikate.' },
    { name: 'Duplikate aufspüren', body: 'Ähnliches aus zwei Importen taucht als Verdacht auf und wird umkehrbar zusammengeführt — ausgeblendet, nie gelöscht.' },
    { name: 'Umbuchungen zwischen Konten', body: 'Beide Seiten einer Umbuchung zwischen eigenen Konten werden verknüpft, also zählt keine davon als Ausgabe.' },
    { name: 'Beleg-Eingang mit OCR', body: 'Foto- oder PDF-Belege; Betrag und Datum werden erkannt, und der Beleg wird mit seinem Umsatz verknüpft.' },
    { name: 'Intelligente Kategorisierung', body: 'Regeln, die eine Zahlung anhand eines Wortes deiner Wahl zuordnen — und eine Korrektur an einem Umsatz merkt sich Balance für alles von diesem Zahlungspartner.' },
    { name: 'Fragt statt zu raten', body: 'Was Balance nicht sicher zuordnen kann, wird zu einer Frage pro Zahlungspartner — mit den letzten Zahlungen und, wo es einen gibt, dem Vorschlag, mit einem Klick bestätigt.' },
    { name: 'KI-Finanzassistent', body: 'Frag in normaler Sprache alles über dein Geld, beantwortet aus lokalen Daten.' },
    { name: 'Umfangreiche Umsatzdetails', body: 'Notizen, Schlagwörter und Anhänge; teile eine Zahlung auf mehrere Kategorien auf.' },
    { name: 'Massenaktionen', body: 'Markiere beliebige Umsätze und gib ihnen gemeinsam eine Kategorie oder dieselben Schlagwörter — und jeden Umsatz, den du selbst zugeordnet hast, kannst du wieder auf automatisch zurücksetzen.' },
    { name: 'Vermögens-Tracking', body: 'Alle Konten und Anlagen in einem Diagramm, in deiner Basiswährung zu täglichen EZB-Wechselkursen.' },
    { name: 'Anlagen', body: 'ETFs, Aktien, Altersvorsorge und Immobilien bewertest du selbst; Krypto-Wallets werden von der Chain gelesen und live bewertet.' },
    { name: 'Zen', body: 'Zen behält dieselben Zahlen und lässt die Details ruhen, bis du danach fragst. Ein Schalter wechselt zwischen beiden.' },
    { name: 'Umschlag-Budgetierung', body: 'Monatliche Umschläge mit Übertrag, eine Übersicht in deiner eigenen Reihenfolge, und eine Korrektur in einem vergangenen Monat, die in jedem Monat danach weiterwirkt.' },
    { name: 'Zielbeträge und automatisch zuweisen', body: 'Acht Arten von Zielbeträgen und acht Wege, sie zu füllen — ein Druck deckt Überziehungen, füllt jedes Ziel und rechnet ein, was diesen Monat noch fällig wird.' },
    { name: 'Frei verfügbar', body: 'Eine Zahl für das, was diesen Monat wirklich frei ist — nachdem die noch anstehenden Fixkosten und deine Kreditkartensalden beiseitegelegt sind. Ersparnisse bleiben außen vor.' },
    { name: 'Sparziele', body: 'Setz ein Ziel und eine Frist; Balance berechnet das Tempo und hält dich auf Kurs.' },
    { name: 'Dein Monat, deine Daten', body: 'Ein Budgetmonat, der am Zahltag beginnt statt am Ersten — Balance findet dein Gehalt selbst.' },
    { name: 'Monatsend-Prognose', body: 'Eine gleitende Basislinie über 6 Monate, robust gegen Ausreißer und mit Einkommensglättung.' },
    { name: 'Abo-Erkennung', body: 'Erkennt wiederkehrende Abbuchungen automatisch, mit Abrechnungszyklen und Verlängerungswarnungen.' },
    { name: 'Anstehende Zahlungen', body: 'Jede wiederkehrende Zahlung, die Balance erkennt und die diesen Monat noch vom Konto geht, jeweils an ihrem erwarteten Tag.' },
    { name: 'Ausgabenrhythmus', body: 'Ein Balken pro Tag mit markiertem Spitzenwert und darunter ein Wochentags-Histogramm — der Tag, der immer teuer ist.' },
    { name: 'Intelligente Warnungen', body: 'Budgetüberschreitungen, niedriger Saldo und ablaufende Bank-Tokens, gemeldet, bevor sie zubeißen.' },
    { name: 'Apprise-Benachrichtigungen', body: 'Push-Warnungen und Monatsberichte an Slack, Telegram, Discord, E-Mail und 60+ Kanäle.' },
    { name: 'Berichtsgenerator', body: 'Per Drag-and-drop GuV-, Cashflow- und Vermögensübersichten, exportiert als mehrseitiges PDF.' },
    { name: 'Selbst gehostet, für immer kostenlos', body: 'Betreibe die ganze App auf deiner eigenen Hardware unter AGPL-3.0 — keine Telemetrie, kein Konto, keine künstlichen Limits.' },
    { name: 'Verschlüsselte Backups', body: 'Mit Fernet verschlüsselte .bkp-Archive, sicher auf jedem Laufwerk zu speichern, ohne Daten preiszugeben.' },
    { name: 'TOTP + WebAuthn 2FA', body: 'Authenticator-Apps und Hardware-Sicherheitsschlüssel (Passkeys), von Tag eins an eingebaut.' },
    { name: 'Sofort eine mobile App', body: 'In Sekunden auf Handy oder Desktop installiert, mit flüssigem, nativem Gefühl.' },
    { name: '22 Sprachen', body: 'Englisch, Niederländisch, Deutsch, Französisch und 18 weitere — mit Live-Sprachumschalter.' },
    { name: 'Vollständige REST-API', body: 'Eine dokumentierte REST-API, um Abgleiche zu automatisieren, Berichte abzurufen oder deine Tools anzubinden.' },
    { name: 'Dunkelmodus', body: 'Ein sorgfältig gestalteter Dunkelmodus in warmen dunklen Tönen — angenehm für die Augen bei späten Budget-Sessions.' },
  ],
  pricing: {
    badge: 'Preise',
    head: 'Zwei Optionen.',
    headItalic: 'Mehr nicht.',
    or: 'oder',
    both: 'Jede Funktion steckt in beiden — der einzige Unterschied ist, wer den Server betreibt.',
    selfName: 'Selbst gehostet',
    cloudName: 'Balance Cloud',
    selfPrice: 'Kostenlos',
    cloudPrice: '69 €',
    cloudPer: '/ Jahr',
    rows: [
      { label: 'Server', self: 'Betreibst du', cloud: 'Betreiben wir' },
      { label: 'Updates', self: 'Spielst du ein', cloud: 'Automatisch' },
      { label: 'Backups', self: 'Machst du selbst', cloud: 'Inklusive' },
      { label: 'Deine Daten', self: 'Auf deiner eigenen Hardware', cloud: 'Auf unserem Server — technisch kommen wir heran' },
      { label: 'Funktionen', self: 'Alle', cloud: 'Alle' },
      { label: 'Open Source', self: 'Ja, AGPL-3.0', cloud: 'Ja, derselbe Code' },
    ],
    cloudPriceNote: '5,75 € / Monat bei jährlicher Zahlung · keine Funktionsgrenzen, keine getrennten Pakete',
    cloudTerms: 'Monatlich kostet die Cloud 7,99 €; jährlich zu zahlen spart rund {saves} %. {payment}',
    cloudNotOpen: 'Balance Cloud ist noch nicht geöffnet — ein Datum gibt es noch nicht',
    payment: { eu: 'Bezahlung per Karte, Apple Pay oder Google Pay, über Stripe.', card: 'Bezahlung per Karte.' },
    bankKey: 'Bei beiden läuft der Bankabgleich mit deinem eigenen Schlüssel: Enable Banking in Europa und Großbritannien, SimpleFIN in den USA und Kanada. Überall sonst importierst du deine Auszüge.',
    privacySelf:
      'Selbst hosten: Maschine, Datenbank und Schlüssel gehören dir. Es gibt keinen Dritten, der herankommt, weil es keinen Dritten gibt.',
    privacyCloud:
      'Balance Cloud: Wir betreiben es für dich, und dann ist es nur fair zu sagen, was das bedeutet — deine Daten liegen auf unserem Server, und technisch kommen wir heran.',
    privacyCloudMore:
      'Was das begrenzt: Was verschlüsselt auf der Platte liegt — dein Zwei-Schritt-Geheimnis, dein SimpleFIN-Zugang, deine Meldungskanäle und das Backup, das du herunterlädst — schützt gegen eine gestohlene Platte oder ein kopiertes Backup, nicht gegen uns: Der Schlüssel liegt auf demselben Server. Den Enable-Banking-Schlüssel und den Assistent-API-Schlüssel, die du mitbringst, deckt es nicht; die liegen dort als Dateien. Die Bankverbindung ist nur lesend, und es wird nichts verkauft, durchsucht oder weitergegeben. Willst du einen Server, an den sonst niemand herankommt, ist Selbsthosten die ehrliche Wahl — und die bleibt kostenlos.',
    privacyCloudLink: 'Was das begrenzt, vollständig',
  },
  cta: {
    head: 'Wissen, wo du stehst,',
    headItalic: 'und was du ausgeben kannst.',
    sub: 'Probier die Live-Demo aus oder installiere Balance mit einer Zeile auf deinem eigenen Server. Selbst gehostet oder, sobald sie öffnet, in der Cloud — es wird dasselbe Balance sein.',
    button: 'Balance installieren',
  },
  footerLegal: '© 2026 Balance · Open Source, AGPL-3.0',
  legal: {
    privacy: 'Datenschutz', terms: 'AGB', impressum: 'Impressum', back: 'Zurück zu balance',
    englishOnly: 'Diesen Text gibt es vorerst nur auf Englisch.',
  },
  waitlist: {
    badge: 'Balance Cloud',
    head: 'Sei dabei, wenn',
    headItalic: 'die Cloud öffnet.',
    sub: 'Balance Cloud öffnet, sobald es fertig ist, und ein Datum gibt es noch nicht. Lass deine E-Mail da und du bekommst eine kurze Nachricht, wenn es so weit ist — den echten Fortschritt und die ehrlichen Fehlschläge. Sonst nichts.',
    placeholder: 'du@beispiel.de',
    button: 'Auf die Warteliste',
    submitting: 'Wird eingetragen…',
    success: 'Schau in dein Postfach, öffne den Link und drück auf den Knopf, dann stehst du auf der Liste.',
    already: 'Du stehst bereits auf der Liste.',
    invalid: 'Das sieht nicht nach einer E-Mail-Adresse aus.',
    mailUnavailable: 'Wir können die Bestätigungsmail gerade nicht senden. Bitte versuch es später erneut.',
    rateLimit: 'Zu viele Versuche — warte kurz einen Moment.',
    error: 'Etwas ist schiefgelaufen. Bitte versuch es erneut.',
    privacy: 'Deine E-Mail, deine Sprache und wann du bestätigt hast — nur für Launch-News. Kein Spam, jederzeit abbestellbar.',
    founding: 'Unterstütze Balance vor dem Start von Balance\u00a0Cloud',
  },
  founding: {
    meta: {
      title: 'Unterstütze Balance vor dem Start von Balance Cloud — Founding Supporter',
      description: 'Datenschutzfreundliches Budgetieren mit Bankabgleich in Europa, Großbritannien, den USA und Kanada — selbst gehostet oder in der Cloud. Unterstütze Balance vor dem Start von Balance Cloud. Selbst hosten bleibt kostenlos: Probier die Live-Demo aus oder installiere es noch heute auf deinem eigenen Server.',
    },
    hero: {
      head: 'Unterstütze Balance',
      headItalic: 'vor dem Start von Balance\u00a0Cloud',
      sub: 'Wissen, wo du stehst. Wissen, was du ausgeben kannst. Datenschutzfreundliches Budgetieren mit Bankabgleich in Europa, Großbritannien, den USA und Kanada.',
      intro: 'Ich bin Mark. Balance baue ich abends, wenn mein eigentlicher Job erledigt ist. Das geht langsam — heißt aber auch: Mich drängt niemand zu Entscheidungen, die ich später bereue.\n\nDeine Unterstützung hilft mir, etwas fertigzustellen, das schon läuft. Selbst hosten ist kostenlos und bleibt es. Balance Cloud ist für alle, die abends um neun keine Lust haben, sich mit einem eigenen Server herumzuschlagen.\n\nDie App gibt es wirklich: Sie funktioniert schon, der Code ist öffentlich, und es gibt eine Demo. Schau sie dir erst an. Wenn das nichts für dich ist — völlig in Ordnung. Und wenn doch, dann ist genau jetzt der Moment, in dem Unterstützung den Unterschied macht.',
    },
    forWhom: {
      head: 'Für wen ist Balance?',
      items: [
        { who: 'Der Haushalt, der wissen will, was diesen Monat noch geht', what: 'Umschläge, die jedem Euro eine Aufgabe geben, eine Zahl für das, was frei verfügbar ist, wenn die anstehenden Zahlungen beiseitegelegt sind, und ein Monat, der am Zahltag beginnen kann.' },
        { who: 'Wer Konten bei mehreren Banken hat', what: 'Bankabgleich mit deinem eigenen Schlüssel — Enable Banking in Europa und Großbritannien, SimpleFIN in den USA und Kanada — und Kontoauszüge für alles, was der Abgleich nicht erreicht. Umbuchungen zwischen deinen eigenen Konten verknüpft Balance, damit keine Seite als Ausgabe zählt.' },
        { who: 'Wer Vermögen aufbaut', what: 'Dein Vermögen über Konten, Anlagen und Besitz, den du selbst bewertest, in mehr als einer Währung zu täglichen EZB-Wechselkursen, und Sparziele, für die Balance das Tempo berechnet.' },
        { who: 'Wer selbst bestimmen will, wo die eigenen Daten liegen', what: 'Selbst hosten, kostenlos und Open Source unter AGPL-3.0, auf deiner eigenen Hardware. Oder Balance Cloud, wenn du lieber keinen Server pflegst — dann liegen deine Daten auf unserem Server, und technisch kommen wir heran.' },
      ],
    },
    privacy: {
      head: 'Was „privat“ hier wirklich bedeutet',
      body: 'Ganz ehrlich — und es hat zwei Hälften. Hostest du selbst, gehört der Server DIR: App, Datenbank und Schlüssel liegen auf einer Maschine, die dir gehört, und niemand sonst kommt daran, wir auch nicht. Das ist die Fassung, die wir selbst wählen würden, und sie ist kostenlos. Balance Cloud ist die andere Hälfte: Wir hosten es, kommen also technisch an deine Daten. Das schreiben wir lieber auf, als ein Wort wie versiegelt die Arbeit machen zu lassen. Was dort schützt: Was verschlüsselt auf der Platte liegt — dein Zwei-Schritt-Geheimnis, dein SimpleFIN-Zugang, deine Meldungskanäle und das Backup, das du herunterlädst — schützt gegen eine gestohlene Platte oder ein kopiertes Backup, nicht gegen uns, denn der Schlüssel liegt auf demselben Server; der Enable-Banking-Schlüssel und der Assistent-API-Schlüssel, die du mitbringst, sind dort Dateien und nicht verschlüsselt. Die Bankverbindung ist nur lesend und kann niemals Geld bewegen, und es wird nichts verkauft, durchsucht oder weitergegeben.',
    },
    bankSync: {
      head: 'Der automatische Bankabgleich',
      body: 'Der automatische Bankabgleich läuft über Enable Banking in 31 europäischen Ländern (dem EWR und dem Vereinigten Königreich), wo es 2.700+ Banken erreicht, und über SimpleFIN Bridge in den USA und Kanada. Beide laufen mit einem eigenen Schlüssel, demselben, ob du selbst hostest oder Balance Cloud nutzt: Ein Enable-Banking-Schlüssel ist kostenlos und läuft im „restricted mode“, in dem du deine eigenen Konten im Control Panel verknüpfst, und SimpleFIN Bridge ist ein eigenes, kostenpflichtiges Abo. Überall sonst importierst du deine Auszüge.',
    },
    today: {
      head: 'Unterstütze es schon heute',
      intro: 'Noch gibt es nichts zu bezahlen. Unterstützen kannst du Balance heute, indem du es ausprobierst — und, wenn es passt, selbst betreibst.',
      demo: {
        head: 'Probier die Live-Demo aus',
        body: 'Ein erfundener Haushalt in der echten App: Konten, Umschläge und Vermögen, direkt im Browser. Nichts zu installieren, keine Anmeldung nötig.',
        link: 'Demo öffnen',
      },
      install: {
        head: 'Kostenlos selbst hosten',
        body: 'Installiere Balance mit einer Zeile auf deinem eigenen Server. Open Source unter AGPL-3.0, heute kostenlos und dauerhaft kostenlos, auf einem Rechner, an den niemand sonst herankommt.',
        link: 'So installierst du es',
      },
    },
    ctaWaitlistHead: 'Noch nicht bereit? Schau einfach zu.',
    ctaWaitlistBody: 'Trag dich in die Warteliste ein — kostet nichts, verpflichtet zu nichts. Du bekommst eine kurze Nachricht, sobald Balance Cloud öffnet.',
    faq: {
      head: 'Ein paar ehrliche Fragen',
      items: [
        {
          q: 'Und wenn Balance Cloud nie startet?',
          a: 'Dann bleibt dir trotzdem lebendige Open-Source-Software — Balance ist AGPL-3.0 und kostenlos selbst zu hosten, daran ändert sich nichts.',
        },
        {
          q: 'Ist mein Budget wirklich privat?',
          a: 'Kommt darauf an, welche du betreibst — und der Unterschied ist echt. Hostest du selbst: Der Server gehört dir, die Antwort ist also schlicht ja, niemand sonst kommt daran. Balance Cloud: Das hosten wir, wir kommen also technisch an deine Daten, und das nennen wir lieber, als es zu verschweigen. Dein Zwei-Schritt-Geheimnis, dein SimpleFIN-Zugang, deine Meldungskanäle und das Backup, das du herunterlädst, liegen verschlüsselt auf der Platte; das schützt gegen eine gestohlene Platte oder ein kopiertes Backup und nicht gegen uns, denn der Schlüssel liegt auf demselben Server. Der Enable-Banking-Schlüssel und der Assistent-API-Schlüssel, die du mitbringst, sind dort gewöhnliche Dateien. Die Bankverbindung ist nur lesend, und es wird nichts verkauft, durchsucht oder weitergegeben.',
        },
      ],
    },
  },
  cards: {
    transactions: 'Umsätze', liveSync: 'Live-Abgleich', salary: 'Gehalt',
    groceries: 'Lebensmittel', income: 'Einnahmen', subscriptions: 'Abos', shopping: 'Einkaufen', housing: 'Wohnen', transport: 'Verkehr', diningOut: 'Essen gehen',
    internalTransfer: 'Umbuchung', matchedPair: 'Verknüpftes Paar', currentAccount: 'Girokonto', savings: 'Sparkonto', countedAsSpending: 'Als Ausgabe gezählt', netWorth: 'Vermögen', unchanged: 'unverändert',
    envelopeBoard: 'Umschläge', toAssign: 'Noch zu verteilen', autoAssign: 'Automatisch zuweisen',
    targetMonthly: '{amount} / Monat', targetRefill: 'bis {amount}', targetByDate: '{amount} · {date}', overspent: 'überzogen', holiday: 'Urlaub',
    subsTitle: 'Abos & Fixkosten', perMonth: '/ Mon.', dateNext: 'nächste', gym: 'Fitnessstudio',
    spendingPulse: 'Ausgabenrhythmus', pulseSub: 'pro Tag, der teuerste Tag markiert', total: 'gesamt', avgPerDay: 'im Schnitt pro Tag · Spitze {amount} am {date}', perWeekday: 'pro Wochentag',
    stoodOut: 'Was ist aufgefallen', spentMore: 'Du hast {amount} mehr für {name} ausgegeben als sonst.', usually: 'Sonst {amount} im Monat.',
    mlTitle: 'Von selbst einsortiert', mlRule: 'deine Regel', mlMemory: 'wie beim letzten Mal', mlShop: 'erkanntes Geschäft', mlAsks: 'Balance fragt dich', mlAsksChip: 'Welche Kategorie?',
    copyCommand: 'Befehl kopieren',
  },
  og: {
    badge: 'Open Source – mit einer Zeile installiert',
    head1: 'Wissen, wo du stehst.',
    headItalic: 'Wissen, was du ausgeben kannst.',
    sub: 'Balance bringt deine Finanzen zusammen und macht daraus ein klares Bild: was du hast, was du ausgeben kannst und was deine Aufmerksamkeit braucht.',
  },
};

export const COPY: Record<string, Copy> = { en, nl, de };

export const LOCALE_LABEL: Record<Locale, string> = { en: 'EN', nl: 'NL', de: 'DE' };
