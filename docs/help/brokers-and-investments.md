<!-- help
group: accounts
order: 30
summary: Cash at your broker is an account; the things you bought with it are investments. Why both, and what doubles if you are not careful.
keywords: broker, investment, etf, stock, fund, pension, holdings, double counted, safe to spend
-->

# Brokers and investments

Money you invest lives in two places in Balance, and they are separate on purpose: the **cash standing ready at your broker** is an account, and **the things you bought with it** are investments. Getting this right is what makes a transfer to your broker stop looking like spending.

:::key The short version

- Enter your broker twice: once as an account of the kind **Broker**, for the cash, and once as one or more **Investments**, for what you own.
- The app already says it on the account itself: *"Only the money standing ready at your broker. Your investments themselves stay under Assets & liabilities."*
- **If you keep the broker account by hand, you must lower its balance yourself after you buy something.** Nothing does it for you, and if you skip it the same money is counted twice.

:::

## Why two places and not one

A share of an ETF and the cash waiting to buy one are different things, and the app treats them differently.

:::figure a-brokers-three-numbers

**A broker account** is cash. It behaves like a bank account with two adjustments: it is left out of Safe to spend, because that money is meant to be invested rather than spent, and it never raises a low-balance warning, because a low cash balance at a broker is the normal state. It gets its own line on the balance statement.

**An investment** is a holding. It has a kind — stock, ETF, fund, pension or other investment — and a value **you keep current yourself**. Balance does not fetch prices for holdings. That is a deliberate choice: asking a price service what a share is worth means telling it which shares you own, and this app does not send that anywhere.

Both count toward your net worth. They are added as two separate steps, and nothing connects them: there is no link in the data between "the cash at my broker" and "the fund I bought with it".

## Setting it up {#setting-investments}

1. Add the broker's cash account. If your broker sends data over PSD2, link it like any bank. If not, add it by hand from the accounts panel on the dashboard and set its kind to **Broker**.
2. Add what you own under **Settings → Assets & liabilities**, in the one list: **Add**, then pick the kind. One entry per holding.
3. Update the value whenever you want it to be right — after a statement, at the end of a quarter, or whenever you look.

A house is not a holding but an asset of the kind **Property** — see [A house, a car, a mortgage, a loan](property-and-debt.md). A holding entered as real estate earlier keeps that kind and counts as before, under Property in the list and its bar.

A holding is worth whatever you last typed, and it stays there until you change it. Nothing updates it for you: after six months its row says **Behind**, and every other screen shows the old value as it is.

:::warn Read this before you enter a broker account by hand

**This is the one way Balance can report a number that is too high, and it happens without you doing anything wrong.**

Here is the sequence. You transfer $1,000 from your checking account to your broker. Balance recognizes that transfer — the money went to an account you own, so it is not spending — and **it raises the broker account's balance by $1,000 for you**. That is correct, and it is convenient.

Then you buy $1,000 of a fund inside your broker. That purchase never reaches Balance: nothing syncs an account you keep by hand, so no transaction arrives and no balance changes.

So now two things are true at the same time. The broker account still says $1,000 of cash is sitting there. And your investment says $1,000 is in the fund. **Your net worth counts the same $1,000 twice.** Every day you leave it, the figure stays wrong by exactly the amount you invested.

Balance says so on the account itself: a hand-kept broker account holding cash, while you have at least one active holding, carries the note *“If the purchase never arrived here, the cash and the holding are both counted.”* That is a caveat about the situation, not a check on your figures — it appears whenever the double count is possible, and Balance cannot tell whether it has actually happened. Only you know what you bought.

The fix is one line of typing: after you buy, open the broker account and set its cash balance to what is actually left. If you invest the whole amount, that is usually zero.

**This does not happen with a broker account you linked over PSD2.** There, the broker reports the new cash balance itself, and Balance follows it.

:::

## Keeping it honest

A short habit covers it: **every time you buy or sell inside your broker, update the broker account's cash balance to match.** Your broker's own screen tells you the number.

If you would rather not keep that habit, the alternative is to enter only the holdings and not the cash account. You lose something real by doing that — transfers to your broker will count as spending, because there is no account for them to land on — so it is a trade, not a simplification.

A holding's value history can be corrected one row at a time: each row carries a pencil to edit its date and value, and a cross to remove that one observation. The newest observation left is the holding's figure, unless the holding carries a figure dated later, such as the value you gave it when you added it: correcting or removing an older row never replaces that. A new value typed on the holding itself lands in the history too, as today's row. A row imported from a pension statement says so under its date; a row you typed says nothing.

A report reads that history as a level, never as a sum. On the last day of every period an investment block draws — a month, a day, or the whole period when the block splits by kind or by holding — each holding stands at the newest value on record by then, and one with no value on record by then at its current value. A period still running ends today. So a holding valued twice in one month counts once, at the later value, and a holding you have not revalued still counts. When the period reaches back past the first value on record, the block says under its title from which day its data begins. Each holding is converted from its own currency to the base; a holding in a currency without a rate leaves a dash on the row it is counted in, rather than an estimate.

## Pensions

A pension is an investment of the kind **Pension**, and it carries extra fields for the provider, the type, your retirement age and the expected monthly payout. The yearly Dutch pension statement (UPO) can be imported; its rows land as dated valuations, and the holding's figure follows the newest date on record, the same rule as a valuation you type in: an older statement imported after a newer entry adds its history and leaves the figure where it is. The value you gave the pension when you added it is such an entry too, dated that day, so a statement from before that day leaves the figure and the expected payout as they are. Its amounts are read the way a bank statement's are: *1.234,56* and *1234.56* are the same figure. A file is refused whole when an amount reads two ways (such as *1.234*), is no figure, or has more decimals than its currency has (the pension's own for the capital, your base currency for the payout), or a row has fewer cells than its heading. A date that stands on two rows is read from the later row.

Anything you enter here counts toward your net worth at its full value. That is worth a thought before you enter it: accrued pension capital is money you genuinely have, but it is money you cannot reach for decades, and putting it in the headline figure changes what that figure means to you.

## Crypto wallets {#setting-crypto}

A wallet is the one holding whose size you never have to tell Balance: you give it a public address, and the number of coins is read off the chain. It sits apart from everything above, under **Settings → Crypto wallets**, and the scope is deliberately narrow — Bitcoin and Ethereum, and no third chain.

> Link Bitcoin and Ethereum wallets. Balances are synced automatically.

**A wallet entry is three fields**: a label you choose, the chain, and the public address. The address is checked as you add it — a Bitcoin address starting 1, 3 or bc1, an Ethereum address as 0x followed by forty hex characters — and an address already on the list is refused. **No private key is asked for and none is stored.** A public address can be read; it cannot be spent from.

**The value is the coins times their price.** How many coins the address holds comes from the chain itself: blockstream.info for Bitcoin, Etherscan for Ethereum — so the address you entered does leave your machine. What one coin is worth comes from CoinGecko, into the rate table every conversion in the app uses, and from there into your base currency. Ethereum needs no key of your own; an `ETHERSCAN_API_KEY` in the backend's `.env`, empty out of the box, only raises the request limit.

:::key The value on a row is written by a sync and by nothing else

It is the figure worked out the last time that wallet synced successfully — the coins it held then, at that moment's price — and [what you are worth](what-you-are-worth.md) counts that stored figure.

The rate refresh does not move it either. CoinGecko prices are fetched again every four hours, a fixed interval whatever you set the sync interval to, but that updates the rate table. Only a wallet sync writes a new value onto the wallet.

:::

**The scheduled sync runs every four hours by default**, set by `CRYPTO_SYNC_INTERVAL_HOURS` in the backend's `.env`; the [Configuration reference](../self-hosting/configuration.md) lists it and the Etherscan key. The first run of a session comes one whole interval after the backend starts, so restarting is not a way to refresh. **Sync** in an opened row, beside its refresh arrow, does that one wallet now; **Sync** beside *What this means*, under the list, does every wallet at once. A wallet you have just added reads zero until something syncs it, because adding one fetches nothing.

**A row carries** the label, the chain (in a grouped list, in the group's head), a shortened address, the coins to six decimals and their value in the base currency; the full address is in the opened row, and the total is the answer of *What this means* under the list. To change the label, open the row and choose **Save**; **Cancel** or Escape leaves it, and a blank label keeps the old name. A switched-off wallet stays listed and in the total; **Sync** skips it, and its opened row offers **Switch back on**. A row's value is a whole amount, shortened from $10,000 up; the total is a whole amount too and is never shortened.

**When a sync fails, the last good value stays.** The row reads **Sync failed** and gives the reason when you hover it. One refusal is worth knowing about: if no rate for the coin can be had, Balance will not value it one-for-one with the base currency. It keeps the last known amount and records the failure. The same holds for your base currency's rate: a sync without it fetches the ECB's rates once, and if that fails, the failure names the base.

**Deleting is undoable rather than confirmed.** A wallet is three fields you still have and a balance that lives on the chain, so there is no confirmation step: the toast that follows the delete puts it back, re-created and synced at once.

**There is no way to switch a wallet off.** No setting, and no on/off switch on the row — a wallet you no longer want counted is deleted. With nothing added the section says so, and nothing is added to your net worth.

**Coins have one place, and it is this one.** A holding has no kind for crypto, so the same bitcoin cannot be entered once as a wallet and once as a holding and counted twice in your net worth. A holding that was entered as crypto before that is now of the kind **Other investment**, with its name and value unchanged; if a wallet here holds the same coins, delete that holding.

## What I own {#what-i-own}

Everything you tell Balance yourself, rather than let a bank send it, sits under one heading in the settings menu: **What I own**. It holds two entries, each its own screen.

| Screen | What belongs on it |
|---|---|
| **Assets & liabilities** | a house, a car, valuables, cash and money owed to you, and the mortgages, loans and other debts you owe — see [A house, a car, a mortgage, a loan](property-and-debt.md). In the same list, your investments: one entry per holding, stock, ETF, fund, pension or other investment — **Setting it up**, above |
| **Crypto wallets** | a public address Balance watches on-chain — **Crypto wallets**, above |

Between them the two hold every part of your net worth except one: accounts. A bank you have linked sends its own; a bank you have not linked is added by hand from the accounts panel on the dashboard — see [Balances](balances.md), or [Credit cards](credit-cards.md) for a card.

Each screen has an address of its own, so a link that reaches one of these from the dashboard opens the screen it means rather than a page you then have to search. An old link to Investments opens **Assets & liabilities**.

A list with nothing on it says so rather than disappearing, so an empty list means you have entered nothing there — not that a feature is switched off.

## The Investments card {#card-investments}

<!-- fig: investments_total.v1 -->

One card on the dashboard reads all of this back to you.

**The big figure is what your holdings are worth**, as a whole amount: every active holding at the value Balance last recorded for it, each currency converted to the base currency before anything is added. It shows no cents on purpose — a figure that came out of an exchange rate does not have that much accuracy.

It counts holdings and nothing else. Not the cash at your broker, which is an account. Not a wallet under **Settings → Crypto wallets**. Not the assets and debts under **Settings → Assets & liabilities**. Those parts meet in one place only, and it is not this card: [What you are worth](what-you-are-worth.md).

**The dashboard's period does not move this figure.** Set the header to last March and it is still the value as it stands now, which is what the line under the figure says — *total value as of today*. That line then carries the unrealized gain, and ends on **your own values**, words you can open:

> Each holding counts at the value you last entered or imported for it. Balance fetches no share prices — this is not a trading screen.

Under the title stand two things: how many classes there are — the card's own word for them is *categories* — and the date of the newest value on the card, one you entered or imported. That stamp is a clock time when the value is today's and carries its date on any other day, so a value four days old cannot pass as this morning's.

The gain in the reading line is what your holdings are worth above what you paid for them, on paper: first as an amount, then as a percentage of what you paid.

> unrealized gain since purchase (+7.2%)

Below what you paid it reads *loss* instead, and exactly at cost $0 *equal to the purchase price*, with no percentage.

:::warn The gain and the total are not measured over the same holdings

**The gain and its percentage count only the holdings whose purchase price you entered. The figure above them counts every holding.**

The two do not reconcile. Say you hold $50,000 across three holdings, and for one of them, now worth $1,100, you recorded a purchase price of $1,000. The card reads $50,000, and under it a gain of $100 at +10% — ten percent of the thousand dollars it knows you paid, printed beneath fifty thousand dollars of value.

A class row works the same way. A class holding that $1,100 holding and a $30,000 one you never entered a price for reads +10%: its return counts only the holdings that carry a purchase price.

The card does not mark which holdings carry a purchase price. A dash in the return column does say that class has none at all — but a class showing a percentage can still be a mix of both. A percentage that describes the whole portfolio needs a purchase price on every holding; enter none at all and the gain drops out of the line instead, leaving the total value on its own.

:::

**One row per asset class, largest first**, under a single stacked bar in the same order. The shades run strongest at the largest class to faintest at the smallest, and the ladder has four steps, so a fifth class and anything after it repeat the faintest one. They mean size and nothing else — green and red are kept for return. No slice is drawn narrower than 1%, so the smallest classes take slightly more of the bar than their share says.

Each row carries five things.

| Part of the row | What it is |
|---|---|
| **Swatch** | the color tying the row to its slice of the bar |
| **Class** | the kind you gave the holdings in it |
| **Share** | that class's share of the total, rounded to a whole number, so the shares need not add up to exactly 100 |
| **Value** | the class's value in the base currency, no cents, shortened above $10,000 |
| **Return** | the class's own gain or loss as a percentage, or a dash where nothing in it has a purchase price |

**The card is compact out of the box** — the title, the figure, the reading line and the bar, without the line under the title and without the row list. **Customize dashboard** switches it to full.

**With nothing entered there is no card.** Balance does not show it empty and does not show a zero: it takes the card off the board, and lists it grayed in **Customize dashboard** with the reason.

> appears as soon as you have recorded an investment

One holding in a currency Balance has no exchange rate for stops the total rather than estimating it, and names the currency in a line above it.

> Rate for USD unknown — this total cannot be converted.

The figure itself becomes a dash then, and the division goes with it: the bar empties, and on the full card every share falls to 0%.

**Every holding keeps the value you last typed** while counting in full toward the total, the asset-class shares and the return. So the largest class on this card can be the least current thing on it — and a pension or a property, the two people update least often, are usually the largest.

## What Balance does not do

- **It does not reconcile your broker cash against your holdings.** They are two independent numbers you maintain.
- **It does not know what you bought.** A purchase inside a broker is invisible unless the broker reports it over PSD2.
- **It does not track cost basis on an account.** Only an investment records what you paid, which is why the return figure comes from there.
