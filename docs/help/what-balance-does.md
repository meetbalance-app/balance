<!-- help
group: system
order: 1
summary: A map of the whole thing in one page — what arrives on its own, what Balance works out, and the handful of things only you can tell it.
keywords: overview, how it works, what is this, orientation, derived, computed, own data, privacy, read only, offline, self hosted, map
-->

# What Balance does with your money

Balance brings your checking, savings and credit cards together, sorts your transactions and asks about the ones it can't be sure of, and shows what you can still spend this month. It never touches your money: it reads what your bank already knows, works out what that means, and shows it to you. Everything in the app is one of three kinds, and knowing which one you see answers most questions.

:::key The three kinds

**Reported.** Your bank said so. Transactions, balances on linked accounts.

**Derived.** Balance worked it out from what was reported. Categories, transfers, budgets, forecasts, net worth — every figure on the dashboard.

**Stated.** You told it. Manual accounts and their balances, your house, your mortgage, your rules, your corrections.

Nothing else exists here. A figure that surprises you is derived, and its inputs are either reported or stated — so the question is always *which input is missing or wrong*, never *is the app broken*.

:::

## What arrives on its own

Linked banks sync in the background. Each sync adds what is new and updates what changed. **A regular sync never deletes anything** — a guarantee, not a tendency.

A bank link lasts what your bank grants, often 90 days; renewing takes one login there and keeps every transaction you already have. See [Your banks](banks-and-consent.md).

## What Balance works out

The moment a transaction lands, Balance decides two things about it.

**Is this a move between your own accounts?** If so it is not spending — nothing left your household. It can only tell when it can see *both* accounts, and that one condition causes more surprising figures than anything else. See [Moving money between your own accounts](moving-money.md).

**What is it for?** Four steps, in order; the first that answers wins, starting with what *you* decided. Balance files on its own only where that step measured 98% right for the kind of payment the bank's code names; the rest waits as a question. See [Categories and rules](categories-and-rules.md).

Everything else follows from those two: what you spent, what is left, what is coming, what you are worth.

## What only you can say

Balance cannot see:

- **accounts at a bank you have not linked** — add them from the accounts panel on the dashboard, with today's balance ([Balances](balances.md))
- **what you own that is not money** — a house, a car ([A house, a car, a mortgage, a loan](property-and-debt.md))
- **what you owe** — a mortgage, a loan, and which account settles a credit card ([Credit cards](credit-cards.md))
- **what you bought with the cash at your broker** ([Brokers and investments](brokers-and-investments.md))
- **what a contract says** — an end date, a notice period ([What is coming](forecast-and-subscriptions.md))

None of it is guessed at. A figure Balance cannot compute honestly is withheld rather than estimated, which is why a dash sometimes appears where you expected a number: that dash means *not measured*, not zero.

## The four figures, and what each one counts

They add up different parts of the same accounts. Almost every "these do not agree" is two of them answering different questions:

| Figure | counts |
|---|---|
| **Your accounts** | what is in the accounts you hold |
| **Safe to spend** | payment accounts only, minus this month's known bills and what is open on your cards ([Safe to spend](safe-to-spend.md)) |
| **Net worth** | everything you own minus everything you owe, including the house and the mortgage |
| **Spending this month** | only money that left your household — so not a transfer to your own savings |

:::figure which-balance-counts-where

## On a phone {#on-a-phone}

Below 768 pixels wide Balance draws a layout of its own rather than a narrower version of this one — its own dashboard, its own transaction list and its own Settings. Each topic page in this help says what changes for it under an **On a phone** heading; what follows is the shape of the frame itself.

<!-- generated: phone-settings -->
The phone draws its own three tabs — **Dashboard**, **Transactions**, **Settings** — and its own
Settings behind the last of them.

**11 of those settings screens do their own work:** your linked banks, your salary cycle, accounts you keep by hand, categories, envelope budgets, the categorization engine, notification channels, app lock, this machine, outside services and sessions.

**7 are a title and a sentence only** — the bank connection, SimpleFIN Bridge, syncing, rules, merchant names, what the assistant remembers and your country. They name the
setting and send you to a larger screen to change it. Outside the US and Canada, 6: SimpleFIN Bridge is offered only there.
<!-- /generated: phone-settings -->

### The way in, on a phone {#phone-chrome}

The phone's header carries three things and no more: a language switcher, a bell for [notifications](notifications.md), and a round mark with the first letter of your name on it. That last one is the phone's only menu, and **it is the only door to this help on a phone.** There is no help icon in the header, because nothing else fits beside the other two.

Tapping it raises a sheet from the bottom with your name, the word signed in under it, and then:

- a **Light / Dark / Auto** control, the same three-way choice as a larger screen
- **Sync**, the [activity row](#activity-row): what runs and what ran, with **Sync now** at the foot of its list
- **Dashboard** and **Settings**
- **Help** — this, and its label stays in English because most pages behind it are in English: seven have a German version, which a German reader is shown instead
- **Recovery codes**, **Devices and sessions** and **Two-step verification** — your account's own security, the rows the account menu carries on a larger screen; [Signing in and staying safe](security.md) says what each opens
- **Sign out**, which asks before it acts

The wordmark in the middle of the header is not decoration either: tapping it scrolls the screen you are on back to the top.

### What the period pill moves, and what it does not {#phone-period}

The pill in the corner of the phone's dashboard looks like it governs the screen. It governs part of it, and nothing on the screen says which part.

**Moves with the pill:** the net-worth block and the income and expense figures beside it, the category bars, and the money-flow, spending and income-sources cards.

**Ignores it entirely:** [safe to spend](safe-to-spend.md) at the very top — the largest figure on the screen — along with the end-of-month forecast, the income-versus-expense trend, your savings goals, subscriptions, and the net-worth line. Each of those reports its own window and always has.

So a phone dashboard set to last year shows last year's spending above this month's safe-to-spend, with nothing between them to say so. On a larger screen the same split exists; there the header makes the period it governs more obvious.

### How a sheet behaves {#phone-sheets}

Almost everything on a phone that would be a dialog or a menu on a larger screen is a sheet that rises from the bottom, and they all behave the same way. **Escape** closes one. A tap beside it closes it — unless it holds a form or a choice you are part-way through, where a stray tap would throw work away. A drag that begins inside a sheet never closes it, so scrolling a long list cannot dismiss it by accident.

There is no copilot on a phone, and no command palette worth reaching: the palette below opens with a key, and a phone has no keyboard to press it with.

## Getting anywhere quickly {#command-palette}

No button anywhere in the app opens this, which is the reason it has a section here. Press **Ctrl+K** — **⌘K** on a Mac — and a search box opens over whatever you were looking at. The same keys close it again, and so do **Esc** and a click on the dimmed area around it. The only screen that names the shortcut is the list of keys below, and that list is itself opened with a key, so on a phone with no keyboard attached there is no way in at all.

What you type is matched against nine kinds of thing. Each gets its own heading in the results, and a heading appears only when something under it matched.

| Group | What is in it |
|---|---|
| **Pages** | Dashboard, Transactions, Insights — which *reports* finds too — Report builder, Envelopes — which *budget* finds too — and Settings |
| **Help** | pages of this help once you type, matched on title, one-line summary and keywords |
| **Accounts** | your accounts, by name or by IBAN — picking one opens the transaction list filtered to that account |
| **Categories** | your categories — picking one opens the transaction list filtered to that category |
| **Counterparties** | the payees on the transactions your words find, each once — picking one opens that counterparty's own page |
| **Savings goals** | your savings goals, by the account's name — picking one opens the accounts panel, where a goal is set |
| **Assets & liabilities** | what you keep by hand under Settings — picking one opens that page of Settings |
| **Transactions** | five transactions the list's own search finds for what you typed, newest first — for a figure, the ones found by their amount first — with the amount at the right; picking one opens it in the same panel the list opens |
| **Actions** | add a transaction, sync now, switch between light and dark, hand the theme back to your system, cover the amounts, show the keyboard shortcuts |

The **Help** group matches the words a page is *about* rather than only its title, so a word like `runway`, `settlement` or `WOZ` reaches the page that explains it even though none of those is a page name. Those rows are ranked and capped at eight, so a broad word cannot fill the box and push the six actions off the bottom of it.

For a word rather than a place, the search box at the top of this help is still the better door: it reads the pages themselves rather than their one-line summaries, and says what it left out. It is the open book in the header, or your initial on a phone.

**It searches your transactions by counterparty and by amount.** Its prompt says so:

> Search pages, counterparties, amounts…

What you type goes to the same search the transaction list uses, over all time and with transfers between your own accounts included, so for words the rows offered are the newest the list would show for the same words. A figure is read there the way the list reads it: `42,15` finds the rows of that amount to the cent, paid or received, since nobody types the minus the bank stored, and `42` is the start of an amount as well, so 42.15 can be offered before you have typed the cents. When what you type is a figure, the rows it finds by their amount come first and the rows whose text holds it after them, each newest first, so a newer row that holds `42` only in its text cannot push 42.15 out of the five; a newer row of another amount `42` starts, such as 420.00, still can. Only the palette orders them this way; the list stays in date order. The counterparties offered are the ones on the twenty rows your words find, so a payee you have not paid for a while can be missing when newer rows match the same words. These four groups wait until you type something and offer five rows each at most; for more, or for the search grammar, the transaction list's own box is the door — see [The transaction list](the-transaction-list.md). The prompt still undersells itself: help pages, accounts, categories and the six actions are offered too.

Matching is deliberately loose. Your letters have to appear in the text in order, not next to each other, so a two-letter query brings back a great deal and a misspelling often still finds the thing. Arrow keys move through the results and **Enter** runs the highlighted one.

**Sync now** is the one action that can fail while the box is still open. A sync that is already running is refused, and so is a sixth request inside a minute; either way the palette stays where it is with the reason underneath:

> Could not start sync. Please wait a moment and try again.

### What it will never find {#palette-limits}

Nine kinds of thing and no more. It does not reach a budget, a saved report, a settings *section*, or a page of this help by its heading — **Settings** takes you to the top of Settings and **Help** to the top of a page, however long that page is.

For each of those there is a door somewhere else: a budget in [Budgets and envelopes](budgets-and-envelopes.md), a saved report under [Reports](reports.md), a settings section by scrolling once you are there, and a heading in this help by following a link inside it.

When nothing matches, the box says so and stops:

> No results found

That is the end of the road — no broadened search, no way back to a full list, no note about what it left out. The search box at the top of this help does all three, which is the reason to prefer it for a word.

### The empty box, and the six actions {#palette-actions}

With nothing typed, the palette lists six pages, all your accounts, all your categories, and six actions. Help pages, counterparties, savings goals, assets and transactions wait for something typed. That is dozens of rows in a window about ten tall, and the six actions sit at the bottom of it — so the only rows that *do* something rather than go somewhere are the hardest to reach by scrolling. Type any part of their name and they come to you.

| Action | What it does |
|---|---|
| **Add manual transaction** | goes to the Transactions page first, always, and opens the form there — so it moves you even if you were already somewhere you could have added one |
| **Sync now** | starts a sync and closes the box once the sync is accepted |
| **Toggle theme** | switches between light and dark |
| **Auto** | hands the choice back to your system's light-and-dark setting |
| **Cover amounts** / **Show amounts** | the same switch as the eye in the header — see below |
| **Keyboard shortcuts** | opens the same list that **?** opens |

**Toggle theme** writes light or dark, which ends Balance following your system's light-and-dark setting. **Auto** beside it hands that back, so the palette can now undo what it did — the same choice also sits in the header, and at the foot of a phone's Settings.

### The keys, and where each one works {#keyboard-shortcuts}

**?** or **h** opens a list of every key the app listens for, and **Keyboard shortcuts** in the palette's Actions group opens the same list. What that list cannot tell you is where each key works, which for several of them is not everywhere.

| Key | What it does |
|---|---|
| **⌘K** or **Ctrl+K** | opens and closes the search box above, from anywhere, even mid-word in a field |
| **?** or **h** | opens the list of keys |
| **Esc** | closes whatever is open |
| **s** | starts a sync |
| **n** | opens the form for entering a transaction by hand, wherever that list is drawn — the Transactions page, and the dashboard while its transactions card is switched on |
| **/** | jumps to that same list's search box, in the same two places |
| **←** and **→** | previous and next month, on the dashboard and nowhere else |
| **g** then **s** | goes to Settings, if the two keys land within a second of each other |
| **a** | opens and closes the accounts panel on the dashboard |

Every key except **⌘K** and **Esc** is ignored while you are typing, so a letter typed into a search box stays a letter.

While the app is locked, no key works, **⌘K** included.

The arrows are month keys rather than period keys. They move the dashboard's own header and nothing else, and pressing one while that header is on a range or a salary month puts it back on a calendar month. They stop at the month your oldest transaction is in, and at the current one. They also stand aside while a dialog is open, or while a button, a link or a menu has focus, so they do not fight with moving between controls.

A phone draws its own dashboard and its own transaction list, and neither listens for the keys tied to one of those screens: **n**, **/**, **←** and **→** do nothing there. **⌘K**, **?**, **Esc**, **s** and **g** then **s** work on both.

The list prints **⌘K** on every machine. **Ctrl+K** is the same shortcut on Windows and Linux, and the list does not say so.

## What is running, and what ran {#activity-row}

The sync row in the account menu — behind the initial at the top right — is where every long job shows itself: a sync, a re-sort, starting over, a retrain of the model, and an import. At rest it says what it always said: when the last sync succeeded. While one job runs it names the job and counts beside it — *Importing*, *1,240 of 3,000* — and a thin line along the row's bottom edge fills as it goes. With two or more it says how many are running, and the line follows the one furthest from done. When a job ends, the row says how it went for eight seconds. One that failed leaves a red dot on the row's icon and its name until you open the list.

A click on the row opens the list under it, and the menu stays open: what runs now, and what finished or failed in the last 24 hours, newest first, one line each, with **Sync now** at the foot — which does what a click on the row used to do. The list is read from the server, so it is there again after a reload — with one exception: a re-sort or a reset that failed is remembered only until the server restarts. On a phone the same row sits in the sheet behind your initial, with the same list under it.

An import runs on the server like the others: its files go up at once, and you can close the import dialog or reload while they go in. The row counts it in transactions, and a file that could not be imported stays in the list, with why, after a reload ([Importing a statement](importing.md#import-in-flight)).

## Where your data is

On this machine, and that is the whole of it. Balance is something you run yourself: there is no account with us and no cloud copy, and nothing of your ledger leaves the box unless you set up one of the things below that sends it.

What can leave the box, all of it optional or narrow:

- **Your bank's provider**, to read your accounts. Read-only, and there is no capability to do anything else. Your browser also asks it for the logo of each bank you link, and a logo's address names the bank.
- **Category proposals from Anthropic's model**, only if you switch them on under **Settings → Filing**: a counterparty's name and one description line, a name written as initials and a surname as a code — never an amount, an account number or a date, though a bare number of up to four digits stays in the name, as it is usually a shop's number ([Categories and rules](categories-and-rules.md)).
- **A notification service**, only if you set one up ([Notifications](notifications.md)).
- **An AI provider for the copilot**, only if you choose one — and the figures are always computed here regardless ([The copilot](copilot.md)).
- **An off-site backup**, only if you set one up, and only encrypted ([Backups](backups.md)).
- **E-mail**, only if you set up an outgoing mail server: a report you send as a PDF, or on a schedule, and the morning's list of alerts.
- **Public lookups** that carry nothing of your ledger: the day's exchange rates, crypto prices and the newest release on GitHub. The one exception is a crypto wallet you add to watch: its public address goes to the block explorer.
- **The map tiles** around a transaction's place, which your browser asks for when you open one: they name the town, at street level, of the transaction you opened.

**Settings → External services** lists every one of them, with what each receives — [Signing in and staying safe](security.md#setting-integrations) goes through the list.

:::figure where-your-data-goes

Even this help is part of the app rather than a website. It works with the machine offline, because documentation you cannot reach when something is wrong is documentation you do not have.

Two pages cover the rest of what "on this machine" means in practice: [Signing in and staying safe](security.md) for who can reach it, and [Backups](backups.md) for what happens if the machine does not — where the thing worth knowing early is that a nightly backup holds the database and **not** the two files beside it that a restore also needs.

## Demo mode {#demo-mode}

An installation can run a second, fake copy of itself beside the real one. It is **off** unless somebody turns it on in `backend/.env`; there is no control for it on any screen, and on a normal install nothing in this section exists.

When it is on, the backend does two things as it starts. It builds a database file for each of the demo's two households, from scratch. And it starts a backend copy for each, on loopback only: the Dutch household on port 8100, the American on 8101. The dashboard service does the third thing: a second dashboard on port 3001. English browsers see the American household, others the Dutch; `?household=` on the address chooses. Your own database is not read into them, not written to by them, and not copied into them.

The demo's contents are generated rather than borrowed, from a fixed seed that produces the same figures every time: about forty months of transactions across eight accounts — checking, fixed costs, two savings pots, a broker, a credit card, a car loan and PayPal — plus a house, a car, a mortgage, three investments, a crypto wallet, envelopes and rules. The whole thing is rebuilt from scratch at three each morning, so anything typed into the demo is gone by breakfast, and so are the receipts and reports visitors left there. Until then it takes ten such files a day from each visitor.

The American household is in dollars: checking, savings, two credit cards, two retirement accounts and two loans; its totals show in the base currency.

It asks for no second factor, and prints its credentials on its own login screen:

> Demo instance — log in with demo / balance

The settings that reach the machine rather than the data are blurred over there and marked **Not available in demo**: bank connections, SimpleFIN and sync, the salary cycle, crypto wallets, notifications and their channels, app lock, API keys, devices and sessions, the copilot, the country and time zone, System, external services, the reverse proxy and the activity log. Underneath, the demo refuses whatever would reach out or change the machine: the System and sync routes are not there at all, and adding a channel, a wallet, a model or a report by mail answers "not found".

### What it changes on your own installation

Both copies read the same setting, but only the demo's own process acts as a demo. Your installation imports bank statements, and re-runs the transfer matcher and the categorization engine after you change whether an account is your own, as with demo mode off. In the demo itself the import is refused at the last step: the preview and the review screen work, and the commit answers that import is not available in demo mode.

### The pill in the header

The header shows one status pill at a time, in a fixed order — offline first, then an available update, then **Demo**. Hovering the Demo pill gives its explanation:

> The dashboard shows generated sample data, not your real finances.

Which dashboard you have open decides the pill, not the setting. It appears on the demo dashboard and not on your own, even while a demo runs beside it: above your real figures, its explanation would be false.

When another pill stands in its place, three things still tell you which dashboard you are on. The demo answers on **port 3001** and your own dashboard on port 3000. The demo's login screen prints its credentials. And on the demo, the machine settings listed above are blurred over.

## Covering the amounts {#cover-amounts}

The four dots beside the theme switch in the header, and **Cover amounts** in the palette, are the same switch: for the moment someone is looking over your shoulder. Every amount on every screen keeps its symbol or its unit and loses its digits to four dots — always four, whatever the figure, so nothing gives away how large it was and nothing on the page moves: *$12,480.15* reads *$••••*, *2.1 months* reads *•••• months*, a score out of 100 reads *••••/100*. The digits fade out and the dots fade in, and the figure keeps its place. The figure's own explanation still opens, covered the same way. Charts keep their shapes and lose their scale — a curve without numbers shows a proportion, not an amount, which is the limit worth knowing before you count a screenshot as harmless.

It is a moment, not a setting: it holds while you move between screens in this tab, and a reload or a new tab shows the figures again. Nothing is stored, and the phone does not carry the switch yet.

## Where to go next

- Setting it up for the first time: [Setting up](getting-started.md).
- A figure that is not what you expected: [When a figure is not what you expected](figure-not-right.md).
- An error on the screen: [When Balance shows an error](errors.md).
