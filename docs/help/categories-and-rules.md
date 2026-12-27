<!-- help
group: transactions
order: 10
summary: How a transaction gets its category — in four steps — when Balance files it on its own and when it asks you, and how you overrule it: on the row, with a rule, or by what Balance remembers of your choices.
keywords: category, categories, rule, rules, categorisation, categorization, uncategorised, smart matching, machine learning, confidence, exclude from totals, regex, questions, question screen, proposal, internal transfer, memory, uncategorized
-->

# Categories and rules

Balance works out a category for every transaction, in four steps, in this order, and stops at the first one that answers. It FILES that answer on its own only where it has measured itself right 98 times in a hundred; everything else waits for you with the answer as a proposal, and **Questions** asks about it one counterparty at a time.

:::figure four-steps-first-answer-wins

## 1. Your own transfers

Money you move between your own accounts is not spending and not income. Balance recognizes the two sides of such a move — the same amount leaving one of your accounts and arriving on another — and files both as an internal transfer before anything else is tried. They stay out of income, expenses and cash flow; your net worth does not change by moving money around inside it. [Moving money between your own accounts](moving-money.md) has the details, including what to do when one side is missing.

## 2. Your choice wins — always

Whatever you have decided comes before anything Balance works out for itself. You decide in three ways, and they are tried in this order:

**A rule you wrote.** **Settings → Rules** takes a pattern and files anything matching it. A rule is an instruction, so it comes even before what Balance remembers of you: one payee that sends you three kinds of payment — a tax office billing three different taxes — is told apart by your rules, where the memory below could hold only one answer for the whole payee.

**What Balance remembers of you.** Change the category on one transaction and Balance remembers that counterparty. The next transaction from it is filed the same way, and so are the ones you already have that Balance had filed on its own — a correction is the rule for that counterparty from then on. The memory holds only your choices, never what Balance or your rules filed.

**The transaction itself.** A category you set by hand stays. No rule, no re-run and no sync overwrites it; if you want a row back in Balance's hands, use **Reset to automatic**, which also forgets what that correction taught.

## 3. Shops Balance knows

Next come the shops and businesses Balance ships with. A curated list of chains for all 31 countries the bank connection knows — supermarkets, fuel stations, telecom companies, insurers — and the words that say what kind of business a line is when no list knows the name: a bakery, a hairdresser, a pharmacy, a parking garage, a garden center. A bakery, a butcher and a liquor store are groceries here; a health insurer's premium is insurance and what it pays you back is health. A person's name is no shop: *J. Flink*, *Kapper, R.* and *Jan Zeeman* wait for you, *Leen Bakker* is still the chain, and *GEA* is cash only as the bank's booking, not in *Gea de Vries*. This step answers most of a fresh ledger; a wrong answer is worth correcting: the memory comes first.

<!-- src: backend/app/services/categorization.py sym: _propagate_employer_salary -->

One answer of this step reaches past its own row: salary. Banks write *salary* in the description in some months and not in others. So once a payer that has paid you at least three times has one payment filed as salary, its other payments of at least half what it usually pays — the plain months, vacation pay, a thirteenth month — are filed as salary too, under the same 98% rule as any answer of this step. A small one-off from the same payer stays where it was, and so does a row that you filed yourself, or that one of your rules or a correction Balance remembers put somewhere else.

## 4. Smart guessing — as a proposal

<!-- src: backend/app/services/categorization.py sym: _evaluate_ml_fallback -->

What is left goes to [a model](how-balance-learns.md#the-smart-model) that learns from your own corrections alone. It answers only above a bar measured at every retrain, and even then its answer is a proposal, never a filing: the transaction stays **Uncategorized** until you confirm it. A payment request or a payment service — a Tikkie, PayPal, Mollie, Venmo, Zelle or Cash App — whose line does not say who was paid always waits for you: the rail is not the shop. Venmo, Zelle and Cash App write the person or shop into the line itself (*Zelle payment to John Smith*), and that is who Balance files and remembers. So does money back from a shop Balance does not know: a refund is not income.

A transaction says which step decided it. In the list, pointing at the mark beside its category shows *Categorized by a rule*, *Categorized by smart matching* or *Categorized automatically*; its detail says Bank, Rule, Dictionary, Manual or Model's proposal under *Categorization source*. Neither gives a percentage.

:::note What you can change

Not the bar, and not the order. Both are Balance's own, and a weak step moved up would answer before a strong one gets to. What you change is what the engine learns from — your corrections — and your rules.

:::

## What Balance files on its own, and what it asks

An answer is filed on its own when you taught it — a rule, the memory of a correction, your own transfers — or when the step that found it measured 98% right for the kind of payment the bank's code names. Everything else stays **Uncategorized**, Balance's answer kept as a proposal. The ten rules an installation outside the United States and Canada starts with are Balance's, and yours win: one files on its own only where it was right on all of at least 50 measured transactions, today groceries alone, and one correction of a transaction it filed makes it ask again, for good, **Start over** included. What Balance filed or held under an earlier bar is sorted again once after an update, though a bank code measured nowhere waits for a test round. What the ten filed before stays filed, also through a re-sort.

**Questions** is where the rest is settled:

> One answer files everything from that party.

It asks about a counterparty, never about a single transaction, and the counterparties that cover the most transactions come first. One answer files all of them and is remembered, so the next one is filed without asking.

Each question shows the counterparty's name once, how many transactions it covers and whether the money came in or went out, and its last three payments with the bank's text. Under them are three categories to tap: Balance's proposal first, then the ones you use most for money that way. When nothing Balance knows points at the counterparty, there are none, and the full list stands open instead; otherwise **Something else…** opens it. **I don't know** leaves that counterparty uncategorized and Balance does not ask again; skipping a question keeps it for later.

A series — the same amount to the same person every month — is asked once for all of it and the ones to come, and a run of card payments abroad is offered as a trip label, which adds a tag and changes no category.

After the first sync, a pill in the dashboard's month row says how many questions there are to answer, twenty at most at a time, one per counterparty. Click it and a card shows how much Balance filed itself, how far twenty questions would take you, and the first question it has categories for, to answer there. It is never required and disappears once nothing is left. A phone has no pill: the bell's sheet opens with the count as a line — *3 questions about your spending* — and **Settings → Filing** carries a **Categorize** button; both open **Questions**.

The share counts only what Balance filed itself, out of what it was asked to file. What you file, by hand or by answering a question, is yours: it stands outside both numbers. A question you close with *I don't know* files nothing, so those transactions stay Balance's to file: the pill's share and the sentence on **Settings → Filing** both leave them unsorted, and the question leaves the bell's count as its transactions leave the waiting count on Settings.

**An external model, only if you switch it on.** Under **Settings → Filing**, Balance can ask Anthropic's model about each counterparty once: straight away when you switch it on, and at night after that for the ones it has not asked about yet. What would leave the machine is shown there first, line by line: the counterparty's name and one description line, a person's name replaced by a code — never an amount, an account number or a date, and Balance takes those out of the description line too, along with any long number such as a payment reference. In the counterparty's name a short number on its own, such as a shop's branch number, stays, because Balance cannot tell it from an amount written without a currency; the description line keeps no number at all, and a masked card number goes with the digits it still shows. A name is recognized by its shape, initials and a surname, so a first name on its own goes as written. Its answer is only ever a proposal on **Questions**; where it is certain and disagrees with what Balance would file on its own, that transaction is asked about instead of filed. If a run fails — the key is refused, Anthropic cannot be reached, your credit with Anthropic has run out, or the model gives no answer, which includes a reply without a single proposal — the switch stays on and a red line under it says which, with **Try again** beside it; while Balance asks again, *Working…* stands in its place. The line goes after the next run that works. The same line appears when the answers Balance kept from earlier runs cannot be read: none of them is used then, and **Try again** asks about every counterparty afresh.

## Three ways to overrule it {#setting-rules}

<!-- src: backend/app/services/correction_propagation.py sym: propagate_correction -->
<!-- src: backend/app/services/correction_propagation.py sym: propagate_unlearning -->

**On the transaction.** Change the category on the row or in its detail. That correction is remembered for the counterparty and applied to its other transactions at once. **Reset to automatic** hands the row back to Balance, forgets what the correction taught, and re-files the rows that followed. If you corrected other transactions of that counterparty too, those corrections stand, and the row is filed the way they say. A counterparty you have filed under two categories yourself is a split, not a habit — nothing follows; a rule by amount or by a word in the description is how you divide it.

**With a rule.** **Settings → Rules**:

> Patterns that file a transaction under a category.

A pattern is what Balance looks for in the field you choose — the description, the counterparty or its IBAN. A word is enough, or part of one: it is found wherever it stands, capitals or not. A `|` between two words finds either of them. For readers who know them, a pattern is a regular expression — a regex.

Your rules go before Balance's, whatever the numbers. Among either, the higher number goes first, and with equal numbers the one higher in the list; the list shows them in that order.

A rule can also be limited by amount — a minimum, a maximum, or both — which separates "the $12 one is a lunch, the $900 one is not" without two different counterparties. While you are writing one, Balance tells you how many of your transactions it would match, however old. A pattern too slow to check gets no count, and the form asks for a simpler one. A repeat inside a repeat, like `(a+)+`, can take minutes on one description: it is refused, and a rule that has one is marked *pattern skipped* and files nothing. The quickest way to make one: open a transaction that is filed wrongly and choose **Create categorization rule**; the form opens pre-filled from that row.

**In bulk.** **Questions**, above, takes the backlog one counterparty at a time and is the fastest way through a first sync. For a handful of rows, check them in the transaction list and set their category there.

## After you change a rule

**A rule reaches the transactions you already have.** Saving one — new, edited, or deleted — files the transactions it matches straight away, and the card says how many moved. Editing a rule re-files both sides: the transactions the old pattern claimed are released, and the ones the new pattern claims are filed.

"Nothing moved" means those transactions were already there, or you had filed them by hand. When finding them takes too long, the card says so, and the next sync files them.

To re-run the engine over your whole history, press **Re-sort** in **Settings → Filing**.

## Categories that do not count {#setting-categories}

A category can be marked **Exclude from totals**:

> Transactions in this category are not counted in income, expenses and cash flow.

They are still in your net worth. That is the point of it — the money genuinely moved, but you do not want it in the picture of what you earn and spend. Reimbursed expenses are the usual case, and a house purchase is the dramatic one; see [Buying a house, taking a loan, paying it back](big-events.md). For a single booking you need no category: the same words in its row menu take that one out. Two categories ship switched off: **One-off income** — an inheritance or the sale of a house is not a month's income — and **Construction deposit**, the mortgage paying itself out. Either can be switched back on. In the United States and Canada two more ship switched off: **Transfers** (your own money moving between accounts Balance cannot pair) and **Credit card payment** under it, a transfer to the card, whose purchases count on the card itself; see [Credit cards](credit-cards.md).

The dashboard says when this is in play, so an excluded category is never invisible:

> {count} categories are not counted in the totals

**Your own order.** Drag a group by its icon, or a category within its own row, to put them in the order you want. From the keyboard, a group's icon lifts with Space and moves with the arrow keys, and a category moves one place with Ctrl (⌘ on a Mac) and the left or right arrow key. Nothing moves to another group this way: the **Group** field in its open row is for that. The order is the budget board's too — envelopes stand in it under their group, and **Auto-assign** fills them in that order when there is not enough for all of them. Each move offers **Undo**.

**Archived categories.** **Delete** archives a category: it leaves every picker and gets no new transaction; those filed under it keep it. A rule to it stays, marked *category archived*, and files again once **Bring back**, at the list's foot, returns it. A group archives once all its categories are; bringing one back restores the group.

## Working through what is left

Uncategorized transactions are worth clearing, because every answer teaches step 2. **Questions** takes them one counterparty at a time — the ones that cover the most transactions first — and ends on the share Balance now files on its own, measured, not promised. It asks in rounds of up to twenty, and a counterparty with a single transaction is in none of them: once nothing that covers more is left, the end of the last round offers those as well — *12 single payments left* — one at a time, the largest amount first, with no bar and no promise: a counter under the heading says how many are left. **Stop** keeps your place; the next time, the end says the new number and its link carries on where you were.

If a category is wrong but your overall spending is right, this is the whole of it — a miscategorised transaction moves two categories and no total. [When a figure is not what you expected](figure-not-right.md) covers the cases where a total moves too.

:::note The small print

One more signal sits beside the steps: the bank's own code for the kind of transaction — a card payment at home or abroad, a direct debit, a standing order. It rarely answers on its own, and when it does the answer waits as a question. What it does is decide, with the step that answered, whether that answer is filed: only where that step and code measured 98%, which iDEAL payments and transfers did not. A code never measured, another bank's, counts as the kind it names — *IDEAL* waits, *BETAALAUTOMAAT* is filed — or, naming none, as no code, like an imported statement's row. It never overrules a choice of yours.

:::
