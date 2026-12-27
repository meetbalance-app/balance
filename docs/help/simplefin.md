<!-- help
group: accounts
order: 16
summary: Banks in the US and Canada come in through SimpleFIN Bridge, with your own subscription and one setup token. What Balance keeps, how often it asks, and how to switch it off.
keywords: simplefin, simplefin bridge, setup token, united states, usa, canada, american bank, canadian bank, connect, disconnect, revoke, token leaked
-->

# SimpleFIN Bridge (US and Canada)

Banks in the United States and Canada reach Balance through SimpleFIN Bridge, a service you subscribe to yourself. Balance has no account there and stands between you and nobody: you give Balance one token, and Balance reads what your subscription allows.

:::key The short version

- Take a SimpleFIN Bridge subscription — $1.50 a month or $15 a year, plus tax — and add your banks there.
- Create a setup token for Balance, paste it into **Settings → SimpleFIN Bridge** and press **Connect**. A token works once.
- Balance syncs every six hours and when you press **Sync now**. It reads only; it can never move money.
- **Disconnect** makes Balance forget its access. Revoke the access at SimpleFIN Bridge too — that part is done there.

:::

## Connecting {#setting-simplefin}

The page walks you through three steps.

1. **A SimpleFIN Bridge subscription of your own.** Sign up at SimpleFIN Bridge and add each bank you want Balance to read. You sign in to your bank there, never in Balance.
2. **A setup token.** At SimpleFIN Bridge, create a setup token for Balance and copy it.
3. **Paste the setup token** and press **Connect**. Balance exchanges it for an access of its own on the spot, keeps that access encrypted on this machine, and starts the first sync.

After that the page lists your banks with their accounts, when Balance last synced, and how many of the day's requests it used.

### If Balance says the token may have leaked

A setup token can be claimed once. When SimpleFIN refuses it, the token had been claimed already or does not exist. If you did not claim it yourself, someone else may have: disable that token at SimpleFIN Bridge, create a new one and connect again.

## What comes in, and how often

Your accounts arrive with their balances, each in its own currency, and with the day the bank stated the balance. Transactions follow, pending ones included; a pending payment is replaced by its booking once the bank books it.

- **Every six hours**, at a minute Balance picks once when you connect, and whenever you press **Sync now** — on the SimpleFIN page or in the header.
- **The first sync reads back as far as your bank goes**, in steps of ninety days, a few steps per sync, until nothing older comes back or your history setting ends it.
- **At most 20 requests a day.** SimpleFIN allows about 24. When Balance has used its 20, **Sync now** says so and the next sync waits.

One sync runs at a time: a SimpleFIN sync and a European bank sync never run together.

## The same rules as every bank

A booking that also came in from a statement, or that you typed by hand, is recognized and counted once — the second copy is hidden, not deleted, and you can put it back. See [Duplicates](duplicates.md).

A payment between two of your own accounts is a transfer, not spending. American banks send no IBAN, so Balance pairs the two sides on the amount, a few days, and the bank's own words on both rows — "transfer", "payment", "autopay", "thank you". When a payment could belong to two rows, Balance does not guess; mark it yourself. When everything fits but the words — the same amount, a few days, one row on each side — Balance asks on **Questions**: *Is this a payment on your credit card?* when the money lands on a card, *Is this a transfer from Checking to Savings?* (with your accounts' names) between two others, with both rows under it. **Yes** links the two, as linking the other leg by hand does; **No** leaves them apart, and Balance does not ask about them again unless you press **Undo**. See [Moving money between your own accounts](moving-money.md).

**In the United States and Canada** Balance also knows the card issuers' own payment lines — *CHASE CREDIT CRD AUTOPAY*, *AMEX EPAYMENT*, and *PAYMENT - THANK YOU* on the card, also where your bank shortens the payee to the issuer's name, such as *Capital One*, and keeps that line in the description — and files them under **Credit card payment**, a category that is not counted in income, expenses or cash flow: the payment is a transfer to the card, and the purchases count on the card itself. A card whose purchases are not in Balance has nothing to count them, so for such a card switch **Exclude from totals** off on that category, and the payment counts as your spending instead. Interest and the annual fee on the card are filed under **Card interest & fees**.

## An account you imported before connecting {#simplefin-link-imported}

A statement you imported into an account of your own before SimpleFIN came stays an account of its own beside the one SimpleFIN brings: there is no account number to join the two on. Join them yourself. Under the last sync on the SimpleFIN page, each new account has **Link to an existing account** at the right of its row; it lists the manual accounts in the same currency, each with its transactions and the months they cover. Choose one, press **Link** and confirm.

The SimpleFIN account then takes over that account: its transactions and imports stay, the bank's transactions join them, and from then on it is one account with the bank's balance, synced like any other. A booking that came from both the statement and the bank is counted once, as with every bank, and what you put on the bank's copy — a category, a note, a split, the other leg of a transfer you linked — goes to the statement's row that stays. This can't be undone.

When your manual accounts are all in another currency, the row says so instead; with no manual account at all there is nothing to link.

## When SimpleFIN reports a problem

Messages from SimpleFIN Bridge appear on the SimpleFIN page, cleaned of anything that looks like a password. A bank whose login needs renewing says so on its accounts: sign in to that bank again at SimpleFIN Bridge. An account kept in points or another unit that is no currency is not synced, and the page names it. When SimpleFIN refuses a request for older history, the page says so until the next sync, which asks again.

If SimpleFIN refuses Balance's access altogether — because you revoked it there, or it was disabled — the sync stops and the page says so. Disconnect, create a new setup token and connect again.

## Disconnecting

**Disconnect** on the SimpleFIN page makes Balance forget its access and stops the syncing. Your accounts and transactions stay. The access itself stays valid at SimpleFIN until you revoke it there, so do that at SimpleFIN Bridge as well.
