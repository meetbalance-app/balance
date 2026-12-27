<!-- help
group: accounts
order: 15
summary: Balance can only read, a bank link lasts what the bank grants, and renewing it costs one login. What to do before it lapses and what to do after.
keywords: bank, link, connect, consent, expiry, expires, 90 days, reconnect, renew, psd2, read only, unlink, resync, reload, simplefin, canada
-->

# Your banks

Linking a bank is the one part of Balance that involves anyone else, so it is the one part with rules Balance does not set. The two that matter: **it can only read**, and **the permission runs out**.

## Balance can never move money

:::figure what-a-bank-link-can-and-cannot-do

The connection is read-only, by design and by license. Balance can ask your bank for accounts, balances and transactions. It cannot make a payment, cannot set up a direct debit, and cannot change anything at your bank. There is no screen for it because there is no capability for it.

## Not in Europe? {#not-in-europe}

The bank links on this page are Enable Banking's, for banks in the European Economic Area and the United Kingdom. The installation's country decides the way in (**Settings → Country and time zone**). In the United States and Canada it is SimpleFIN Bridge, with your own subscription and setup token: see [SimpleFIN Bridge (US and Canada)](simplefin.md). Everywhere else, [import your statements](importing.md).

## Linking a bank {#link-a-bank}

**Link account** in the accounts panel — which the header menu opens — opens the dialog that does it. Its subtitle names where the list of banks comes from:

> Choose country and bank via Enable Banking

There are three choices, in the order it asks for them.

### Personal or business

**Account type** comes first because it decides which banks you are offered: the list below it is fetched again the moment you switch, filtered by the type you picked. It also travels to your bank with the request, where it decides which accounts you are shown. Get it wrong and the link can succeed with no account behind it:

> Use 'Business' for corporate accounts or if no accounts appear after linking.

**Personal** is the default, and it is right for an ordinary current or savings account in your own name. Closing the dialog and opening it again puts the account type back to **Personal** and clears the search box and the bank you had picked, while leaving the country where you left it — worth a glance before you link a second bank.

### Country and bank

**Country** is a list of 31: every country in the European Economic Area, and the United Kingdom. It starts on the installation's own country, and the names are written — and sorted — in the language you are reading Balance in. Changing it fetches a new list of banks.

**Bank** is that list, with a search box over it. Only banks Balance can read are in it — one that offers payments and nothing else never appears, because payments are not something this app does. When the country has none:

> No banks found for this country.

When the country has banks but your search has narrowed them to nothing, the wording is different:

> No bank matches the search term.

**Link** stays disabled until you have picked one.

### Handed to the bank

**Link** opens a new tab and sends you to your own bank. Everything from there is theirs: their login, their app or card reader, their screen for confirming which accounts you are sharing. Balance never sees the login and never asks for it. If a popup blocker takes the new tab away, the current one is used instead.

Meanwhile the dialog waits; come back without finishing and the wait gives up after five minutes, leaving the dialog open so you can start again.

When the link cannot be started, the dialog prints the reason, adds a link into this help where that failure has a section written for it, and offers the Enable Banking setup guide. [When Balance shows an error](errors.md) covers each of those.

### What comes back

The bank returns you to a small page saying the link succeeded, which closes itself where the browser allows it. The dialog closes too, the account list refreshes, and the dashboard confirms it:

> Account linked successfully.

**What has arrived is the link, not the accounts.** The connection appears under **Bank links** with the number of accounts it covers, and that is all: nothing is in Balance's own account list until a sync has run. On a first link the panel says so outright:

> No accounts found in the database. First link an account via Enable Banking and then start a sync.

The first sync creates the accounts and fetches their transactions in one pass. How much history it asks for is set further down this page.

Two things can still be missing. A bank can authorize the link and hand back no accounts at all ([below](#if-the-bank-authorised-the-link-and-sent-nothing-back)). And some banks give one account per consent, which means going through this several times for the same bank — see the restore counter below.

Linking a bank you already have does not leave you with two connections. The older link to that bank in that country is closed in favor of the new one.

## A link lasts what the bank grants, and no longer {#a-link-lasts-90-days-and-no-longer}

Balance asks each bank for the longest access it grants — often **90 days**, 180 at some banks — and for 90 days when the bank does not say. The bank decides what it gives, and the date Balance shows is whatever came back rather than the date it asked for. No link can be extended without you logging in at the bank again.

The **accounts panel** lists every link with the date its access ends, and warns you before one lapses. Within 35 days of the end the date is marked on the row it belongs to, so the warning sits against the connection it is about rather than in a bar over the whole list.

**Renewing does not reset anything.** Your transactions, categories, rules, corrections and manual accounts are yours and stay where they are. The only thing being renewed is permission to fetch what comes next — it costs one login at the bank.

### Renewing

Open the row menu on any account under that bank and choose **Refresh link**. You are sent to your own bank, you log in the way you always do, and you come back.

Where one bank holds several authorizations, this renews the one that ends first. If the bank refuses, the panel says so, with the provider's own words under it and a help link where one exists. The bank picker stays shut; **Link account** at the panel's foot picks a bank by hand.

### If it has already lapsed

Nothing is lost — syncing has simply stopped. The account keeps everything it had, and the connection is listed as needing attention rather than as working.

The bank's card in the accounts panel then says **Restore needed**. Press **Restore** on that card, or **Restore link** in the row menu of any account under it, and you log in at your bank again, as when renewing. When the link is back, the sync fills in the gap. Whether the whole gap comes back depends on how far your bank looks back, which is the next section.

## How far back the first sync goes

The first sync of an account fetches as much history as your bank is willing to give. **Settings → Sync & matching** decides how much you ask for:

| Setting | What it fetches |
|---|---|
| Automatic | everything available — the default |
| Since 1 January | the current year |
| Last 12 months | one year back |
| Last 24 months | two years back |
| Custom | a number of days, 30 to 3650 |

Banks rarely keep more than about twenty-four months; asking for more is not an error, you get
what there is. Anything older has to be imported from a statement — see [Importing a statement](importing.md). Where your bank refuses the older days, the account reads *some transactions missing* — a note, not an alert — until statements you import cover those days.

## The accounts panel {#accounts-panel}

The panel behind **Accounts** in the header is where your links live day to day. It opens as a sheet over the page and has three parts, top to bottom.

**Your accounts, grouped and totaled.** **Bank accounts** first, **Manual accounts** under it, each group with its own subtotal, and a **Total balance** over both. Every figure there is in the base currency: an account held in another currency is converted at the rate Balance last fetched, and the heading says so — it reads *Total balance · n accounts · converted to the base currency* rather than pretending the sum was always in one currency. An account whose currency has no rate at all turns the total and its group's subtotal into a dash, and a line names the currency.

**Your own order.** Within each group the accounts stand in the order you give them. Drag an account by its icon to where you want it; from the keyboard, the icon lifts with Space and moves with the arrow keys. An account moves within its own group, and each move offers **Undo**. The order is kept with your accounts rather than in the browser, so another device shows the same one. Until you move one, a group reads alphabetically, and an account you add later joins the foot of its group.

**Closed, or left out.** **Close account**, on the account's card, takes its last open day, today or earlier. It then counts in every figure up to and including that day and in none after it, no sync or reload reads it, and **Reopen** undoes it. Switch off **Counts in your figures** and it counts in no figure on any day, as if hidden. Either way it stays in this list, its transactions in the transaction list, and out of the total.

**Bank links.** One card per bank, not one per connection — a bank you linked twice appears once. Each card carries the bank's name, a badge, and a line reading how many accounts are linked and how long the permission has left. That date is the *soonest* of the accounts under it, so a card can say two weeks while one of its accounts has two months.

The badge is one of two words. **Active** means the permission is good and syncing works. **Restore needed** means something is not right with the link — the bank asked for a fresh login, the permission has run out, or the bank authorized the link and handed back nothing.

**Link account** at the foot opens the dialog described at the top of this page. With no links yet the panel says so instead:

> No active links. Click 'Link account' to connect your bank.

### The account table under a bank card

| Column | What it says |
|---|---|
| **account** | the name **you** gave it, not the name the bank sends — renaming an account here changes only what you see |
| **access until** | the date the permission for that one account ends, or *no end date* where the bank set none |
| **last sync** | when transactions last arrived for it |

**never** in the last column is a state rather than a blank. It means no sync has yet fetched anything for that account — normal on the day you link it, and worth asking about a week later.

### The three dots on a row {#row-menu}

The menu is headed **Options for this account** and holds **Refresh link**, **Unlink**, and the account's internal id at the foot in small type — the id is there for when something has gone wrong and you need to say *which* one, and it is deliberately not a heading.

**Refresh link** sends you to the bank to log in again, which is the same act as renewing. What it is not is a sync: it renews the permission, and transactions arrive on the next sync afterwards.

### Restore needed, and the counter beside it

Where accounts have lost their link, the section grows its own block: a heading saying how many, the sentence below explaining why it can take more than one go, and a **Restore all 3** button. Only accounts with no link left are counted, so three stopped accounts read 3; a card reading **Restore needed** whose link still exists is not, and neither is a closed account. Inside a bank's own card the button is gray and reads **Restore**: one bank at a time; the block above acts for all.

Some banks hand back one account per permission, so restoring takes several rounds. The panel says so where that happens:

> Some banks only allow selecting one account per consent. Repeat the restore until the counter reaches 0.

### If the bank authorized the link and sent nothing back {#if-the-bank-authorised-the-link-and-sent-nothing-back}

One cause is the usual one, and the panel names it: an account has to be activated in the Enable Banking portal before Balance can see it, under **Activate by linking accounts**. Only accounts linked there are reachable. If that is already done, the panel's advice is to disconnect and link again, and to check that account sharing was confirmed during the authorization.

### On a phone

There is no accounts panel on a phone, and no way to link a bank there — the dialog is a larger-screen thing. **Settings → Bank connections** on a phone lists one row per connection with the bank's name and its state, and **Disconnect** on a row asks before it acts. **Reconnect** beside it sends you to your bank to renew that link, as **Refresh link** does on a larger screen. What is not there: the IBAN, the last-sync column, the expiry warning, and **Connect**.

## Reloading and resetting {#setting-sync}

**Last** on this screen, in the account menu and under System is the last sync that succeeded — the newest round that fetched at least one account, read from the record the sync itself writes, so it survives a restart, never moves forward on a round that failed, and stays after the activity log's thirty days and after a bank is disconnected. A round in which no account could be synchronized while a bank is linked counts as failed. When an attempt after the last success failed, that failure stands beside the date, with the reason, until a round succeeds again. With a bank linked and no round yet succeeded, this screen says *No sync on record yet*; with none linked it says *No sync is scheduled — link a bank first*, System shows a dash and the account menu names no sync.

Two buttons on a connection differ.

**Reload transactions** re-fetches from a date you choose. It adds what is missing and leaves the rest. Use it when you suspect a gap.

**Full reset + reload** deletes what the bank sent for this account and fetches it again:

> This deletes the transactions the bank sent for this account from the reload's start date on, and fetches them again. Imported statements, anything older and rows whose category you set by hand stay. A copy of the database is made first; notes, tags, splits and receipts on the deleted rows are not kept.

Balance first copies the database into `backups/manual`; it deletes nothing if that fails, or, saying so, if the bank resends a row without an id. Older copies are pruned like the daily snapshots; the newest copy of each kind stays. A deleted row's receipt is removed from disk. Use it when the data is wrong, not merely stale.

:::key A regular sync never deletes anything

Balance's own words for it:

> Balance never deletes transactions during a regular sync.

A sync only adds and updates. If a transaction has gone, something else removed it — a full reset, a merge, or a deleted account.

:::

## Unlinking and deleting

**Unlink** ends the bank connection and keeps the accounts and their history in Balance. They stay bank accounts, not manual ones: nothing new arrives, and until you link that bank again the panel marks them [Restore needed](#restore-needed-and-the-counter-beside-it).

**It ends the whole connection, not one account.** A bank grants one permission covering every account you checked when you linked it, and unlinking gives that permission back — so all of them stop syncing together. The same entry sits in the three-dot menu on a single account row in the accounts panel, where the menu is headed **Options for this account** and the entry still acts on the connection.

It asks first, and it names what goes: the connection, and every account under it by the name you gave it. Canceling changes nothing.

**Delete account** removes the account and its transactions. Before you confirm, Balance names the account and how many transactions go with it.

**Hide** is the reversible one, and it works on a bank account and a manual account alike. A hidden account leaves the board, the totals and the lists, and keeps everything: its transactions, its history, and — for a bank account — the connection, which keeps syncing it in the background. Its bookings count nowhere either — not in an envelope's Spent, the subscriptions or the top merchants — and only the transaction list still shows them. It stays hidden until you bring it back yourself: the accounts panel shows **hidden accounts** with a count and a switch, and every row there has **Restore**. A sync never un-hides an account.

## If a bank link is not offered at all

If the dialog offers nothing to link, Enable Banking has not been set up on this machine: it needs the keys in the [Configuration reference](../self-hosting/configuration.md) and a certificate uploaded on this box. An install with no bank link is still a complete Balance: add your accounts by hand and import your statements.
