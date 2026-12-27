<!-- help
group: transactions
order: 15
summary: What a correction actually teaches, where the learned names are kept, what the model trains on, and the two screens where you can see it and change it.
keywords: learning, learns, memory, category memory, counterparty, merchant, merchants, shops, services, alias, dictionary, places, overture, foursquare, curated, model, machine learning, ml, retrain, retraining, training data, confidence threshold, feedback, governance, re-sort, recategorise, not yet sorted, remember this, questions, proposal, proposals, external model, test round, tester, labels, anonymised export, anonymise, recategorize, anonymized export, anonymize
-->

# How Balance learns

[Categories and rules](categories-and-rules.md) covers what decides a category and the three ways to overrule it. This page is the other half of the same engine: what Balance keeps from a decision, what it trains on afterwards, and where you can watch it.

One thing is worth knowing before the detail. A correction you make is not a one-off edit. The moment you save it, Balance also writes two things it will reuse: a memory of that counterparty, and an entry in the dictionary of shops. Neither waits for you to approve it — your own corrections never sit in a queue. The third thing a correction feeds, the smart model, changes only when the model is next rebuilt.

Two screens carry all of it: the dictionary of shops, and the panel that reports on the whole engine and holds its one switch, for proposals from an external model.

## Shops {#setting-merchants}

**Settings → How Balance reads my spending → Shops** is the merchant dictionary — a list of shops and service providers, each with a category and one or more names it can be recognized by.

> Known shops and services for recognition and automatic categorization.

It is one stage of the engine, and it is why a first sync already files most supermarket payments correctly, before you have taught Balance anything. The line above the search box counts two different things: how many merchants are in the dictionary, and — labeled *learned from you* — how many individual names your own corrections have written.

### Where the names come from

Every entry records which source it came from, and that is what settles a tie.

- **Curated.** About 1,400 Dutch and international names ship inside Balance, loaded offline when the database is set up or half a minute after the backend starts. In Germany alone, *OTTO* is the shop; elsewhere it is a first name.
- **Places.** Chain names — every shop, garage or gym with three or more locations — from Overture Maps and Foursquare, for the 31 European countries Balance can bank in. All 31 load at the first start, marked **Places**: a ledger holds the shops of every place you have been. A name two countries carry is your own country's, and so are the cash machines; banks and exchange offices load nowhere. In the United States and Canada none load: there a city on a statement, *CHARLOTTE NC*, reads as a European place. Change the country and they follow within a minute. Nothing is fetched live.
- **Learned from you.** Correcting a category writes a name for that counterparty, marked **Learned**. Filing something as *Uncategorized* or as an internal transfer teaches nothing, and neither does a counterparty name of one or two characters. A learned name lasts as long as a transaction you filed by hand under that category still matches it. When none does any more — you set them back to automatic, or filed them again from the selection bar, which teaches nothing — the name goes at the next start or **Re-sort**, and what it filed is sorted again; if it had taken the place of a curated name, that name comes back, and a Places name comes back with the next version of the Places list.

When two entries could match the same payment, the longer name wins. Where they are equally long, yours beats curated, curated beats Places, and Places beats the older built-in list.

### Searching and changing it

Nothing is listed until you type: two characters is the minimum, and it then searches as you go. Each result is one name rather than one merchant — the text that gets matched, the merchant it belongs to, whether it is a name or an IBAN, and where it came from. At most fifty come back at a time, shortest match first.

The pencil re-points that name at a different category. Doing so also marks the row as yours, so a later seeding run cannot overwrite it, and it stays even with no transaction of yours behind it, and through **Forget what Balance learned from you**.

Deleting is the one action here with a confirmation, because this screen has no way to put a name back:

> {alias} stops matching to {merchant}. If it is that merchant's last alias, {merchant} is removed with it, and aliases cannot be added back here.

A deleted name stays deleted: no start, update or reset puts a shipped name back. There is one way back, and it is not on this screen: correcting a transaction from that counterparty writes the name again, this time as **Learned**.

Changing a merchant's category does not move transactions you already have. It changes what the dictionary answers from now on. To apply it backwards, re-run the engine — **Re-sort** under **Settings → Filing**.

### Where the shipped names come from

A credit line at the bottom names the two sources of the shipped merchant names: Overture Maps Foundation and Foursquare OS Places. The Places fixture also carries each chain's website — the address the chain's own places agree on — so the link in a transaction's detail panel needs nothing looked up.

The buttons that used to stand above that line, the OSM seed and the **Wikidata websites** job, went on 21 September 2026: the Places fixture brings what they fetched, and Balance ships no OpenStreetMap data.

## The smart model {#the-smart-model}

The model is the last stage that tries to recognize anything before the engine gives up, and the only stage that is genuinely trained. It reads the words in the counterparty and the description, the size and the direction of the amount, the day of the month, the day of the week, and the bank code inside the counterparty's IBAN. It is fitted to your own transactions, stored as a file beside your database, and it makes no external calls at all.

**What it trains on: your own choices, and nothing else.** Only a transaction you filed by hand is a training example, and not one you filed from the selection bar, which teaches nothing, or one **Forget** left in place. What the merchant list, a rule or the model itself filed is not: trained on its own answers, the model was wrong on three of every ten new counterparties it filed with confidence, measured on a real ledger. Trained on corrections alone it answers for fewer new counterparties and is right on far more of them.

**When there is not enough.** Under 20 corrections a retrain writes no model at all. On a fresh install the stage then answers nothing; it fixes itself as you correct.

**The confidence bar, and why the model still files nothing.** The model reports how sure it is, and its answer counts only when it clears a bar Balance sets itself at every retrain. Even then it is not filed: Balance files on its own only what you taught it and the answers of the steps that measured at least 98% right — [Categories and rules](categories-and-rules.md) has the list — and the model is not one of them. A transaction the model recognizes waits in *Uncategorized*, with its answer kept as the proposal. The fallback's answer waits the same way: when every stage has failed, money out stays *Uncategorized*, and money in waits too, with *Other Income* as its proposal. There is nothing for you to set here: a threshold is a model parameter, not a choice a reader can make.

Waiting does not mean hidden from you. The proposal you see when you open a transaction's category picker comes from this same model and ignores the bar entirely, and **Questions** asks about what waits one counterparty at a time, with Balance's answer as the proposal. A guess too weak to be filed is still offered for you to accept.

**When it retrains.** Balance does this itself; there is no button for it.

- After a sync, when you have corrected 20 or more of the transactions it trains on since the model file was written — a transaction counts once, however often you changed it. Before there is a model every correction counts, so on a fresh install the first sync after your twentieth trains it. On unless the `ML_AUTO_RETRAIN` setting is turned off, which no settings screen offers.
- Every Sunday at 05:00, under the same rule of 20.
- As the second step of **Re-sort**, below.
- After one answer on **Questions** — or a bulk assign in the transaction list — filed five or more transactions, at most once every fifteen minutes.

Every run is recorded: how many corrections it used, whether it finished, and when. A run that fails is written down as failed and leaves the previous model in place. A run on too little data reports zero samples, not an error.

**Your choice always wins.** A category you set by hand is never overwritten — not by a rule, not by the merchant list, not by the model, not by a sync, and not by **Re-sort**. The engine skips those rows on every run. Your corrections go *into* the next model as its only training data, which makes it likelier to agree with you on transactions you have never seen. They are the input, never the casualty. The one thing that clears them is **Clear all filing**, under **Start over** below, which asks first.

## Categorization {#setting-governance}

**Settings → Filing** is where the sorting is reported back to you, in one sentence and one bar, and where the four things you can do about it stand in a row each: your rules, proposals from an external model, **Re-sort**, and — behind a click at the foot — **Start over**.

> Balance sorted 1,164 of your 1,238 transactions by itself.

:::figure the-sentence-and-the-bar

Two counts, never a percentage: a percentage is a figure about the engine, and two counts are a figure about your transactions. The bar under it draws the same ratio, with *Sorted* on the left and *Waiting for you* on the right. Under a thin line the waiting count is written out — *74 transactions are waiting for you.* — with **Categorize** beside it, which opens **Questions**, where they are asked about one counterparty at a time.

The sentence counts what Balance was asked to sort. A transaction you filed by hand is your own work and stands outside both numbers; a transaction in *Uncategorized* — because no stage could place it, or because that stage measured under 98% for that kind of payment — is waiting for you. Close its question with *I don't know* and it leaves the waiting count, but not the bar: Balance did not sort it, so it stays on the right, as it stays outside the share on the dashboard's pill.

**Zero is drawn; nothing is not.** With a single transaction on the ledger the sentence reads *Balance has not sorted any of your 1 transactions yet* and the bar is an empty track, so a zero cannot be mistaken for a broken bar. With no transactions at all and an engine that has never run, there is no bar and no button: only *There is nothing to sort yet*, and the line that says what will stand here once your first transactions are in.

### Your rules

One row: how many rules of your own you have — the ones Balance ships are not counted — and **See rules**, which opens **Settings → Rules**.

### Proposals from an external model

One row with a switch, off until you turn it on; it needs the assistant's Anthropic key. With it on, Balance asks a model from Anthropic to suggest a category for each counterparty, once, the most-used first: straight away when you switch it on, then nightly for any not yet asked about. Once you have transactions, one real line from them stands under the switch, exactly as it would be sent, with what never goes:

> No amount, no date, no balance, no account number — also where the bank wrote one into the text. One exception: a bare number of up to four digits stays in a counterparty's name, because it is usually a shop's number. A name written as initials and a surname goes as a code; a first name on its own goes as written.

Its answer is only ever a proposal on **Questions**. Where it is certain and names another category than the one Balance would file on its own, that transaction is asked about instead of filed.

### Re-sort

One row, one button, no confirmation — it changes nothing you decided, and pressing it twice lands on the same answer. Four steps, in this order:

1. It drops the learned names that no transaction you filed by hand still matches, and reads the counterparty memory from those transactions — not from the selection bar's or those **Forget** left in place.
2. It retrains [the model](how-balance-learns.md#the-smart-model) on those same rows.
3. It matches transfers between your own accounts again — so an account you have just added, or marked as your own, is recognized in the history.
4. It re-runs the whole engine over every transaction you have not filed yourself.

While it runs, the row's line becomes the count — *412 of 1,238 transactions checked.* — with a bar under it, and afterwards what it did: how many things it remembered, how many transfers it matched, how many transactions it re-filed.

### Start over

At the foot of the page, behind a click on **Start over**, because it is the one thing here that cannot be undone. Two rows.

**Forget what Balance learned from you** clears it — the merchant names it learned from your corrections, the counterparty memory, the correction log and the trained model. Your transactions keep their categories but teach nothing until you file one again, and your rules stay: a rule is a choice you wrote down. A shipped name that one of your corrections had taken over comes back straight away.

**Clear all filing** clears all of that and the sorting itself: every rule you made goes, every transaction returns to *Uncategorized* with its lock lifted, and Balance files the whole ledger again the way it would for a new reader — the rules Balance ships, the merchant list, the places fixture, and nothing learned. A shipped rule you deleted or changed stays your decision, though off and on again is no change, and one you corrected keeps asking; one that went missing otherwise comes back, with a line in the activity log that leads to it; in the United States and Canada there are none. Your categories, budgets, splits, notes, attachments, accounts and the transfers between your own accounts stay.

Both ask first, and the question names the numbers: **Forget** how many learned names go, **Clear** how many transactions are filed again and how many of them you filed yourself — that second number is your own work. Both take a copy of your database before they touch a row, in `backend/data/backups/manual`, named `…pre-reset-learning-…` or `…pre-reset-all-…` with the time, pruned like the daily snapshots but never the newest copy of each kind; the demo takes none. A database that cannot be copied stops the reset before it starts.

### Your corrections are not held for review

When you change a category on a transaction, or answer a question about a whole counterparty, Balance writes the correction down as **already approved** and promotes what it learned in the same breath — the counterparty memory and the merchant name. Nothing waits; there is no queue to approve.

### What teaches, and what does not

An answer on **Questions** files the whole counterparty and always teaches: choosing a category for a counterparty is the rule-making act. In the transaction list, setting the category on rows you checked files those rows and teaches nothing — a handful of rows can be the exception — and it does not teach the counterparty memory or the model later either: not when Balance rebuilds its memory, not when it retrains the model, and not when you reset another transaction of the same counterparty. **I don't know** teaches nothing; it only stops the question coming back.

### What a correction actually stores

Two keys, both taken from the counterparty.

- Its **IBAN**, unless that IBAN is used by more than one counterparty name. Payment processors collect for many shops through one account, and a key there would mis-file all of them at once.
- Its **name**, reduced to letters and digits. Names under four characters are refused, because they match too much.

Choosing a different category for the same counterparty later does not add a second memory beside the first — it replaces the old one under each key it writes, and the newest choice wins at once. A key speaks only for the rows that carry it: a correction on a row without an IBAN changes only the name's memory, and a later row with the IBAN still follows the choice made for that IBAN, which Balance reads first.

*Reset to automatic* on a transaction undoes the learning as well as the category: the memory keys are forgotten, the names your override wrote are dropped, and the row is handed back to the engine, which files it the way it would any row — an answer outside the 98% cut waits as a question. The counterparty's other rows your correction had re-filed are filed again without it.

## A test round {#tester}

For a test round Balance has a screen of its own, at the address `/tester` after you log in. No menu links to it: whoever runs the test gives you the address. It shows fifty transactions drawn at random, each with its shop, its description, its amount, its date and whether the money came in or went out, and without the category Balance chose. Nothing on the screen says what that was, so nothing can steer you. A transaction you filed yourself is never among the fifty: your label on it would measure you, not Balance.

For each one, choose the category you would file it under, or **I don't know** when you cannot tell; that is an answer of its own. Every choice is saved the moment you make it, so you can close the page and carry on later. The same fifty stay until you press **New sample**, which draws fifty others and clears your choices.

Two buttons write a file to your own computer. Balance sends nothing; you send the files yourself, after reading them.

- **Write out labels**: one row per transaction, with your choice beside the category Balance chose and how it chose, and the answer Balance worked out even where it waits as a question, why it waits and the bank's code for the payment.
- **Anonymized export**: every transaction in the ledger, in the same anonymized form, with the category it is filed under.

In both files an account number, yours or the other party's and also where a bank wrote it into the description, becomes a code such as `ACCOUNT-01`, the same code for the same number throughout the file. A person's name becomes `PERSON`, an amount becomes a range such as `−25 to −50`, and a date becomes its month and weekday, never the day. An amount or a date the bank wrote into the description becomes `AMOUNT` or `DATE`, and so does a whole number of up to six digits there, such as the 750 of *Huur mei 750*. The shop's name, the rest of the description and the category stay as they are. The top of each file says how many of each were replaced. Nothing in Balance changes: the replacements exist only in the file.

**What to read before you send a file.** Names are recognized by their shape: initials and a surname, with or without a title, and a surname found that way is also replaced where it stands on its own elsewhere. A first name on its own, a name that is also a brand, and a payment reference or customer number are not recognized and stay as they were. Read every row, and replace what you still recognize with `PERSON` or delete the row.

If a category is wrong today, fix it on the transaction — that is [Categories and rules](categories-and-rules.md), and this page is what happens next. If a total is wrong rather than a category, start at [When a figure is not what you expected](figure-not-right.md). The one-line definitions for the terms on these screens are in [Words this app uses](glossary.md).
