<!-- help
group: accounts
order: 1
summary: Link a bank, let it sync, then fix what needs fixing. Almost everything can be repaired afterwards.
keywords: getting started, first run, setup, order, import, statement, rematch, sync, country, base currency, simplefin
-->

# Setting up

New to the app entirely? [What Balance does with your money](what-balance-does.md) is the map: what arrives on its own, what Balance works out, and the few things only you can tell it.

You do not have to get this right the first time. Almost everything in Balance can be repaired afterwards with one button, so the honest advice is: start, look at what comes out, and correct it.

On a fresh install the welcome card on your board walks you in. Its first step is a choice — **Link a bank** or **Import a file** — and either way your board appears after the third step. The fourth, setting your month so the forecast starts on payday, can wait until you have seen that board: it is **Settings → Salary cycle**, and the card closes with × whenever you like.

:::key The short version

1. Link your banks and let them sync.
2. Add anything the banks do not know about — a savings account elsewhere, a broker, your house, your mortgage.
3. **Import older statements whenever you like**, before the first sync or after it.
4. Anything else that looks wrong: press **Re-sort** in Settings → Filing.

:::

## Country and time zone {#setting-region}

The first screen of a new installation asks where it is. The **country** decides how dates and numbers are written — Sep 30, 2026 and 1,842.50 in the United States, 30 Sept 2026 and 1.842,50 in the Netherlands, a month always by its name — and which day a week starts on; the language you read in chooses the words, month names included, unless your browser does not know that language in that country (Dutch in the United States): then the month names follow the country too. It also decides which bank connection is offered (Enable Banking in Europe and the United Kingdom; [SimpleFIN Bridge](simplefin.md) in the United States and Canada; importing a statement everywhere else), the price index Insights corrects for inflation with, the currency a new account starts in, and whether Balance's ten rules for Dutch statements are there (not in the United States and Canada). The **time zone** is the clock of every day and month in Balance, and of everything it does on a schedule.

Both can be changed later in **Settings → Country and time zone**, and a change takes effect at once, without a restart. An installation from before this setting counts as the Netherlands on Amsterdam's clock, and looks exactly as it did.

The first screen does not ask for the **Base currency**, the currency every total is in: it follows the country, and is the third row in **Settings → Country and time zone**, where it can be changed until the first account, asset, transaction or budget arrives — see [base currency](glossary.md#g-base-currency).

## 1 · Link your banks

Use **Link account**, in the accounts panel on the dashboard, and follow your bank's own screens. Balance can only read; it can never move money. In the United States and Canada you link your banks through **Settings → SimpleFIN Bridge** instead — see [SimpleFIN Bridge (US and Canada)](simplefin.md); where no bank link reaches, import your statements (step 3).

The first sync fetches as much history as your bank will give. That can take a while on the first run, and the app tells you it is still working rather than looking stuck.

Link every bank you have before you spend time correcting anything. Not because the order matters to the data — each account fetches its own history whenever you link it — but because a transfer between two of your own accounts can only be recognized as a transfer once both sides exist. Corrections you make before then are corrections you may redo.

## 2 · Add what the banks do not report

Anything you own or owe that no bank tells Balance about, you enter yourself:

- **A savings or broker account elsewhere** — added from the accounts panel on the dashboard. See [Brokers and investments](brokers-and-investments.md).
- **Investments** — Settings → Assets & liabilities, in the same list as your assets and debts.
- **A house, a car, a mortgage, a loan** — Settings → Assets & liabilities. See [A house, a car, a mortgage, a loan](property-and-debt.md).
- **A credit card's settlement account** — on the card itself. See [Credit cards](credit-cards.md).

Adding an account here has an effect the moment you save it: money you sent to it stops counting as spending, because it now goes somewhere you own rather than out of your household.

## 3 · Older statements

Your bank keeps only so much history; a statement file brings in the rest, and the order does not matter. Whether the bank syncs first or the file comes first, every row that arrives is checked against what the account already holds. One that is probably a transaction you already have is hidden at once as its duplicate (not deleted), and the import or the sync says how many. Two payments that really are alike, such as two coffees at one bakery on one day, stay two rows. [Importing a statement](importing.md) has the rest.

## 4 · When something looks wrong

Most "that number is not right" moments come down to the same thing: something was true when a figure was computed, and something has changed since.

**Press Re-sort.** It is in **Settings → Filing**. It re-reads what you decided, retrains the model, re-runs the transfer matcher and then the categorization engine over your whole history — so transfers to an account you have just added get recognized, and rules you have just written get applied to old transactions. Pressing it twice changes nothing, so there is no reason to be careful with it.

Use it after you:

- add an account by hand,
- mark an account as your own, or stop doing so,
- write or change a categorization rule.

If a figure still looks wrong after that, go to [When a figure is not what you expected](figure-not-right.md) — it is the five causes in the order they actually occur, and you can stop at the first that fits.

## What to do first, if you want a short list

1. Connect your banks.
2. Wait for the first sync.
3. Add your manual accounts, your investments, your house and your mortgage.
4. Point each credit card at the account that pays it.
5. Press **Re-sort**.
6. Then, if you have older statements you want in, import them.

And once, when you are done setting up: read [Backups](backups.md). It runs by itself, but a complete recovery needs two files the nightly backup does not include, and the moment to find that out is not the moment you need it.
