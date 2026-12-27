<!-- help
group: system
order: 50
summary: Ask questions in plain language. The numbers are always worked out here; what an AI provider sees, and how to keep it at nothing.
keywords: copilot, assistant, ai, ollama, anthropic, openai, privacy, local, provider, model, api key, share transactions, rate limit, digest, insights with ai
-->

# The copilot

You can ask Balance about your money in ordinary words, instead of building a filter.

> Ask questions about your money in plain language.

That sentence is the design, and the order of it matters: **the figures are computed on this machine, always.** A language model is never asked what you spent. It is asked to put an answer into a sentence.

## It is off until you switch it on {#setting-assistant}

Out of the box there is no provider configured and the copilot does nothing. There are three ways to change that, and they are meaningfully different in what leaves your machine.

:::figure what-the-provider-is-given

| Choice | What leaves this machine |
|---|---|
| **Local only** | nothing |
| **Ollama**, on this box | nothing |
| **Ollama**, on another machine | what a cloud provider receives, sent to that machine |
| **A cloud provider** — Anthropic or OpenAI | see below |

> Leave on "Local only" to keep everything on this server. Ollama does the same when it runs on this machine.

Ollama is worth knowing about, because it is the option people assume does not exist:

> Running on this machine, Ollama keeps your questions, names and figures on this server: the most private option, and free to run. Point the Ollama server URL at another machine and that machine receives them.

It needs a model pulled on the machine that runs it and the address of its server. No key and no account, and on this machine no traffic.

## If you do choose a cloud provider

Balance states what is sent, in plain terms, on the screen where you choose:

> The numbers are always computed on this server. The provider receives your questions, your category and account names, the computed figures, a short summary of this month, up to 30 facts it remembers about you, and a shop's name when your question is about that shop. Nothing that names a shop is sent unless you asked for it.

So: your question, what your categories and accounts are called, and the totals that were computed here. With every question go a short summary of this month — income, spending, net worth, the biggest category — and the facts it [remembers](#copilot-memory). A shop's name goes only when your question names that shop. Ask *who did I pay the most this year?* and the ranking still goes, but with its shops numbered — shop 1, shop 2 — and the answer you read says shop 1 as well, because nothing here turns the number back into a name. Name the shop, or switch individual transactions on below, and the name comes with it. Not your transaction list, and never a shop you did not ask about.

**Asked for, or not asked for.** That line runs through everything below, and it is the one worth remembering. What you ask about, Balance may have to name in order to answer you. What you did not ask about does not go at all.

**Individual transactions are a separate switch, and it is off.**

> Off by default. When on, the copilot may send recent individual transactions (date, amount, counterparty) to the AI provider to answer detail questions.

Leave it off and questions about *totals* still work; questions about *which payment* will be answered less specifically. Turn it on only if you have decided that trade is worth it, and know that counterparty names are the most personal thing in a bank record.

What the switch governs is wider than the word *transactions* suggests, and deliberately so. It also holds back the things Balance noticed about your month — a recurring charge that started, one that stopped, a price that crept up, a possible double charge — because each of those names a counterparty with an amount and a date, which is a transaction whatever else you call it. With the switch off those observations stay here, whether the copilot asks for them or not.

The same goes for the payments behind a total. Ask why a month was expensive and the answer still comes — the amount, how it compares with the month before, and which categories moved — but the list of individual payments underneath it does not leave the machine unless you switched them on.

One kind of observation still goes: a category whose spending is rising. That names a category and two monthly averages, both of which the screen above already promises.

**Insights with AI is a switch of its own, under that one, and it is off too.** It appears once a provider is chosen, and it is what puts *Why?* under each finding on Insights. Switched on, it says underneath what an explanation is built from, and that follows the transactions switch. With transactions off, the provider hears the category's name, the figures Balance computed for the finding, and a trip as a country, a number of days and a number of payments, never its dates. With them on, it also hears the month's three largest shops in that category and its largest payment, with shop, amount and date. Under both stands the same line:

> The amounts and the comparisons on Insights do not change. They always come from Balance.

The API key is stored in `backend/.env` on this machine and is never shown back to you. Leaving
the field blank on save keeps the key that is already there.

## What it costs, and the caps

A cloud provider charges per question. Two limits are in place so a loop or a stuck screen cannot run up a bill: a per-minute rate limit and a daily cap on calls. The weekly digest has its own smaller cap, so a background job cannot eat the allowance you wanted for asking questions.

If you hit one, the copilot is refusing rather than failing. Waiting is the fix.

Faster models are cheaper; more capable ones give richer answers but cost more per question.

## What it can and cannot do

It reads. It can look at your accounts, your categories, your transactions and the figures Balance computed, and answer about them. It cannot move money — nothing in Balance can — and it cannot change your bank.

Where it proposes a change inside Balance, it proposes: you confirm before anything is written.

### The questions it knows how to answer {#copilot-intents}

<!-- generated: copilot-intents -->
There are **43** of them. Each is a shape of question rather than a phrasing, so
the words you use do not have to match.

| Question shape | What it answers |
|---|---|
| `spend_by_category` | total spent in ONE named category — you have to name the one you mean |
| `spend_at_merchant` | total spent at ONE named merchant — you have to name the one you mean |
| `top_categories` | ranked list of the biggest spending categories |
| `top_merchants` | ranked list of the biggest merchants by spend |
| `income_total` | total money in (income) for the period |
| `expense_total` | total money out (spending) for the period |
| `cashflow` | income minus expenses (net) for the period |
| `net_worth` | current net worth — prefer the `holdings` tool for a breakdown |
| `account_balance` | the available balance of the payment accounts (the Safe-to-spend buffer), or one named account's balance — you have to name the one you mean |
| `biggest_expense` | the single largest expense transaction in the period |
| `biggest_income` | the single largest income transaction in the period |
| `transaction_count` | how many transactions in the period |
| `subscriptions_total` | total monthly cost of detected subscriptions |
| `financial_health` | the board's financial well-being score: value 0-100, entity = grade A-F, rows = its four parts (0-25 each) |
| `recurring_cost` | total monthly cost of all recurring expenses (subs + fixed) |
| `savings_rate` | percentage of income kept (saved) in the period |
| `average_spend` | typical monthly spending (baseline) |
| `budget_status` | spending vs budget across categories that have budgets |
| `forecast_month` | projected end-of-month spending and balance |
| `compare_spending` | this period's spending vs the previous — prefer the `compare` tool |
| `last_payment` | date + amount of the most recent payment — you have to name the one you mean |
| `safe_to_spend` | how much is safe to spend now — prefer `affordability` for what-if |
| `save_tips` | suggestions on where to cut spending |
| `month_summary` | a recap of the month (income, spend, top categories) |
| `biggest_change` | the category whose spending moved most vs last period |
| `upcoming_bills` | bills / recurring charges due soon |
| `goal_progress` | progress toward savings and income goals |
| `net_worth_trend` | how net worth changed over time |
| `income_sources` | top sources of income by counterparty |
| `average_transaction` | average size of a single transaction |
| `remaining_budget` | budget left for the month |
| `payment_frequency` | how often a merchant is paid — you have to name the one you mean |
| `category_share` | a category's share of total spending — you have to name the one you mean |
| `biggest_subscription` | the most expensive single subscription |
| `account_list` | list of accounts with their balances |
| `spending_per_day` | average spend per day in the period |
| `merchant_count` | number of distinct merchants paid |
| `first_payment` | date + amount of the earliest payment — you have to name the one you mean |
| `recurring_count` | number of active subscriptions (the Subscriptions tab; fixed costs not counted) |
| `recurring_expense_count` | number of active recurring payments, fixed costs and subscriptions together |
| `largest_merchant_in_category` | top merchant within a category — you have to name the one you mean |
| `time_to_goal` | estimated time to reach a savings goal |
| `explain_period` | why a period cost what it did — prefer the `explain` tool |
<!-- /generated: copilot-intents -->

Anything outside those shapes gets the honest refusal rather than a guess.

### The tools behind an answer {#copilot-tools}

<!-- generated: copilot-tools -->
Behind the answer sit **11** read tools. The copilot chooses one, Balance runs it
on this machine, and only the result is phrased.

| Tool | What it reads |
|---|---|
| `query` | a single figure for a period — the workhorse behind most answers |
| `transactions` | a capped sample of individual rows, never a complete list — this one is behind the individual-transactions switch |
| `affordability` | whether a named amount fits, and what it would leave |
| `compare` | one figure against another period |
| `holdings` | what you own, priced |
| `recurring` | the charges Balance believes repeat |
| `explain` | why a figure is what it is |
| `category_variation` | which categories move most from month to month |
| `breakdown` | a period split by category |
| `insights` | what Balance noticed without being asked |
| `chart` | a series over time rather than one number |
<!-- /generated: copilot-tools -->

### What goes up before you have asked anything {#copilot-brief}

With a cloud provider switched on, every turn carries a short snapshot of your month, built fresh each time and put in front of your question so the copilot can be comparative without asking first. It is small, and it is the same every turn:

- this month so far, to the day: income, spending and the difference, as whole amounts; this month is the calendar month the dashboard opens on, also when you have set up a salary cycle
- a typical recent month, the same three figures, so "more than usual" means something: income as the forecast counts a normal month, spending as [Safe to spend](safe-to-spend.md) does
- your net worth and what is available now
- the category you have spent most in this month, and how much
- how many alerts are active, and the first three by name
- the one or two things Balance noticed this month without being asked — **only the ones that name no counterparty**, unless you switched individual transactions on

Everything on that list is a total or a category name, which is what the screen above promises. The last line is the one that changes with the switch.

## Asking it something

The copilot has one door. In the bottom-right corner of the dashboard sits a small round mark; clicking it opens **Ask Balance**, a panel that hangs over the page. Nothing else opens it — no menu entry, no keyboard shortcut.

### The orb

The mark is a meter as well as a button: a needle on a lit plate, and the length of its shadow is the reading. It reads one figure — how much of this month's room is still free. The room is what is still safe to spend plus what you have already spent this month, and the reading is the first as a share of the two together. A stub of a shadow means none of the month's room has gone; a shadow reaching the rim of the plate means all of it has. It is [Safe to spend](safe-to-spend.md), drawn rather than written.

It dims when there is nothing to read — a fresh install, both figures at zero, a figure Balance could not convert, or the second before the two arrive. **Dim is not zero.** Zero is a month whose room is spent, and that is a shadow at the rim rather than a dimmed plate.

**A dimmed orb is not a door.** While it is dim it does not respond to a click, cannot be reached with the keyboard, and is hidden from a screen reader — so on a fresh install, before anything has been synced, there is no way to open the copilot from here at all.

A small dot in the lower right of the plate means there are insights waiting on the dashboard. It sits in the same place whatever the shadow is doing — the shadow is the reading and moves with your month; the dot only says whether there is something to look at.

The orb is on the dashboard and nowhere else — not on the transaction list, not on reports, not in settings. It is not a card either: you can switch dashboard cards off, and this stays.

**On a phone there is no copilot.** Below 768 pixels wide Balance draws its own phone layout, and that layout has no orb, so nothing opens the panel.

### One conversation at a time

Thirty conversations are kept in that list — the thirty you used most recently — and each is titled with your own first question, cut at eighty characters. There is no way to retitle one.

Conversations do not last forever. A weekly job removes any that has not been touched for **180 days**, and it takes their messages with it. That number is a setting (`ASSISTANT_HISTORY_RETENTION_DAYS`); set it to zero and nothing is ever removed. See the [Configuration reference](../self-hosting/configuration.md).

### When the sentence is not the model's {#copilot-fallbacks}

Two things drop the copilot back to an answer Balance computed itself, unannounced:

- **No provider is configured at all.** The local engine answers in figures, not sentences.
- **The question took too long.** An answer may use up to eight tool steps and thirty seconds; past either, whatever has been worked out is phrased and the rest is dropped. Both are settings.

A failed provider (network error, bad key, provider down) gets no local answer: the reply names the provider and error, pointing to Settings → Assistant and its **Test connection** button.

The tell is the shape, not a warning: a local answer is a figure with its label, a model's answer prose with follow-up questions under it. Without a provider, a **Connect AI** link sits under an answer the local engine could not give.

### What it remembers, and the two limits on it {#copilot-memory}

**Remember something** stores a fact and hands it back to the copilot in every later conversation. Two limits are worth knowing because neither is shown to you:

- Each fact is cut at **500 characters**.
- Only the **first thirty** are handed to the model — while Settings lists every one you have. Past thirty, a fact is stored and listed and never used.

An exact duplicate of a fact you already have is dropped rather than added twice.

The panel opens empty every time, and nothing is lost by that: every turn is saved as it happens. The history icon in the panel's header lists your recent conversations, the most recently used first, and picking one loads its messages back. That icon appears only once there is something to load; the pencil beside it starts a new conversation, and appears only once the current one has something in it.

Deleting a conversation asks first, and says plainly that it cannot be undone — which is true here in a way it usually is not. The only way a conversation comes to exist is that you had it, so nothing can put one back.

**Escape** closes the panel, and so does the close button in its header. A click outside does not, deliberately. Enter sends your question and Shift with Enter makes a new line. While an answer is arriving the send orb becomes a stop button: pressing it leaves whatever had already arrived on the screen and asks for nothing more.

Dragging the panel's top-left corner resizes it: the panel is anchored bottom-right, so it grows up and to the left, and it will not go below 320 pixels either way. The size is not remembered — it returns to its default next time.

### What an answer looks like

Three shapes, depending on what was asked:

- **Prose**, streamed as it is written, with amounts and bold picked out.
- **A figure with its parts** — a headline sentence, then rows, with a small bar beside each row once there are two or more and all of them are in the same unit, and a line underneath saying how many transactions the figure was computed from.
- **A chart** — a monthly series you can switch between area, line and bar, or a ring for a breakdown such as which supermarket you use most.

A category or a shop named in an answer is a link. Clicking it closes the panel and opens [the transaction list](the-transaction-list.md) filtered to it.

A figure Balance could not work out honestly is a dash and never a zero, and a breakdown missing one slice keeps its rows but drops the ring — a share of a total nobody knows is not a share. [When a figure is not what you expected](figure-not-right.md) covers the general case. When the question itself did not land, the answer says so rather than guessing:

> I couldn't answer that yet. Try one of the suggestions, or rephrase your question.

An empty panel is not blank. It carries the week's recap — the same one the [weekly digest](notifications.md) delivers, computed when the panel asks for it rather than copied from the last one sent — and then up to five suggested questions. Those are built from your own figures, so they name a category, a shop or an amount you recognize; an install with nothing to name yet gets general ones instead.

After an answer, up to three follow-up questions appear under the newest one, written by the model. With no provider configured there are none: the local engine answers, and a **Connect AI** link sits in the empty panel and under any question that engine could not answer.

### What's sent

With a provider configured, the line under **Ask Balance** names it, and beside that name sits a small info mark, **What's sent**. It opens a short list, headed with the provider's name and then:

> The numbers are always computed on this server. The AI provider only receives:

Four lines follow: your question and the conversation; your category and account names plus a shop when your question is about one; the computed totals; and one for individual transactions that changes with the switch — grayed out while it is off, where it says no transaction rows go and nothing about a shop you did not ask about. **Change in Settings** at the foot goes to the section that sets all of it, and the sections above explain what those choices mean. With no provider there is no popover, because there is nothing to send; the line reads **Local · private** instead.

### What it can change, once you confirm

Where the copilot proposes something, it arrives as a card under the answer with one button on it, **Apply**. Pressing that button writes to your data straight away. There is no second confirmation, and the panel has no undo.

Know what you are reading before you press it: the card shows the one-line summary **the model wrote**, not the fields it is about to write. The line that replaces the button afterwards is the server's own, and that one names what actually happened — the category it matched, the amount it set. The dashboard behind the panel updates at the same moment.

Seven kinds of action exist:

| What it proposes | What confirming it writes |
|---|---|
| Set a category budget | the monthly budget on the category whose name matched |
| Set a savings goal | a target amount, plus a target date when one was given, on the account whose name matched |
| Set a target date | the target date on the account whose name matched |
| Create a rule | a new categorization rule — and then re-files every transaction you have |
| Rename a category | the category's name |
| Set the low-balance alert | the shared low-balance threshold in `backend/.env` |
| Remember something | a fact the copilot is handed again in every later conversation |

Two of those deserve a second look. **Create a rule** is the largest write on the list: adding the rule re-runs categorization across your whole history, exactly as adding one by hand does in [Categories and rules](categories-and-rules.md). **Set the low-balance alert** writes the shared threshold that [Notifications](notifications.md) describes, as **Default low-balance warning** does, and it takes effect without a restart.

Names are matched loosely: a category by its exact name first and then by any name containing what you said, an account by the containing match only, and the first hit wins. An amount has to be a number, and not a negative one; anything else is refused with a line saying so instead of written. Actions only ever come from a model — with no provider configured the local engine answers questions and never asks to change anything.

Unpicking one happens where the thing lives, not in the chat: a rule is removed in settings, a renamed category renamed back, a goal cleared where [savings goals](budgets-and-envelopes.md#card-goals) are set. What the copilot remembers has a list of its own in settings:

> Durable facts and preferences the copilot uses to personalize answers. It can also ask to remember things during a chat; you stay in control here.

### Which categories can carry a budget

The **Set budgets…** dialog offers one row per top-level expense category, and that list is a rule rather than a convenience: no subcategories, no income categories, and neither Internal Transfer nor Uncategorized. Ask the copilot to budget one of those and it will refuse, in a sentence saying which of the three it is.

The reason is that a budget that lands somewhere the dialog will not show you is not invisible, it is misplaced. The envelope board draws a row for every category carrying a monthly amount, so it would turn up there, on a screen that can fill the envelope but has no field for the budget underneath it. The dashboard's **Budgets** card would leave it out, because a subcategory's ceiling belongs to its parent. The alerts would read it — so spending under that subcategory could pass a limit the card never draws and the dialog cannot clear.

An income category is refused for a reason of its own — a budget is a ceiling on spending, and income is not spending: see [Income has no target of its own](budgets-and-envelopes.md#income-has-no-target-of-its-own).

## The weekly digest

Separate from asking questions: a recap of what changed and what to watch, delivered like any other notification. It uses the same provider, so it is subject to the same choice about what leaves the machine — and it is off unless you switch it on. See [Notifications](notifications.md).

## If it will not answer

- **Nothing happens at all.** No provider is configured — the copilot is off, which is the shipped state.
- **"No models found for this key."** The key was accepted but the account has no models available to it.
- **"Couldn't load models."** The key is wrong, no key is saved for this provider yet and none is typed in, or an Ollama server is not running at the address given.
- **It answers vaguely about a specific payment.** That is the transactions switch being off, working as intended.
- **It stops mid-conversation.** Most likely a rate limit or the daily cap. Try again in a minute.
