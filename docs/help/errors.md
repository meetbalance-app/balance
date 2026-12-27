<!-- help
group: system
order: 5
summary: What each error Balance can show actually means, whether you caused it, and what to do next. Nothing here loses data.
keywords: error, errors, failed, message, code, sync error, provider, database, session not found, oauth, redirect, retry, request id
-->

# When Balance shows an error

Most of what can go wrong here is a conversation with your bank going wrong, and almost none of it costs you anything. Balance does not delete on failure: a sync that fails leaves your history exactly as it was and tries again on the next run.

This page covers the errors that name themselves. If what you are looking at is not an error but a figure you did not expect, that is a different question — see [Balances](balances.md).

## What an error looks like

An error is a sentence, written by the part of the app that could not finish. Where a screen shows one, it is the server's own wording, not a translation of a status code.

Two things may sit with it:

- **A code**, like `sync.provider_error`. That is the app's name for a *kind* of failure, and it is what the sections below are keyed on.
- **A request id**, a long string of letters and digits that starts with `req`. It ties what you saw to a line in the logs. It stands on its own line under the sentence, with a **Copy** button, on these screens: **Link bank**; renewing a bank's link in the accounts panel or on the phone; **Test the key** under **Settings → Enable Banking**; reloading an account.

Where a screen shows no id, find the failed request by its time under **Settings → Activity log**, kind **Technical**.

## The bank connection

### The bank refused or could not be reached {#sync-provider-error}

Code `sync.provider_error`. Whatever your bank's provider said, passed through unchanged.

It means the request left Balance and came back unhappy. Common and unremarkable causes: the bank is having a moment, the consent has lapsed, or the bank is refusing an account it no longer considers linked.

**What to do.** Try again in a few minutes. If it persists, open the row menu on the account in the accounts panel — an expired link reports as a provider error rather than as anything friendlier. See [Your banks](banks-and-consent.md).

**When disconnecting.** If the provider refuses to close a connection — after a change of app ID or certificate it answers with a refusal rather than with "gone" — Balance keeps the connection instead of removing its own record under a warning: the consent at the bank is still running, and the record is exactly what a later attempt needs. Fix the credentials, then disconnect again. A connection the provider no longer knows is removed as before.

### That connection is not there any more {#sync-session-not-found}

Code `sync.session_not_found`. Balance asked about an account or a bank session it can no longer find.

Usually it means the link was removed — by you, at the bank, or because it lapsed and was cleaned up. The account and its transactions are untouched; only the connection is gone.

**What to do.** Open the row menu on any account under that bank and choose **Refresh link**. Your history stays where it is.

### That account has no bank connection to remove {#sync-disconnect-not-supported}

Code `sync.disconnect_not_supported`. Balance was asked to disconnect an account that has no bank session behind it — one you added by hand, or one whose link is long gone and which lives on as local data only. There is no connection to remove, and removing the account itself would take its history with it, which disconnecting must never do.

Nothing has changed: the account and every transaction on it are still there.

**What to do.** If you no longer want to see the account, use **Hide** on its card in the accounts panel — hiding keeps the transactions. The dashboard does not offer **Disconnect** on such an account, so this code only appears when the request reached the app another way.

### The connection flow was interrupted {#sync-invalid-oauth-state}

Code `sync.invalid_oauth_state`. Its own words:

> Invalid or expired OAuth state. Please restart the connection flow.

Linking a bank sends you out to your bank and back, and Balance checks that the trip it gets back is the one it sent you on. That check failed. It happens when the round trip took too long, when the tab was reopened from history, or when the link was started twice in two tabs.

It is also the check that would refuse a forged return, which is why it is strict rather than forgiving.

**What to do.** Start again from **Link bank** and finish it in one go, in one tab.

### The bank did not complete the link {#sync-bank-declined}

Code `sync.bank_declined`. Your bank sent you back without the code Balance needs — because you canceled on the bank's page, or because the bank refused the request. Nothing was linked, and the link you started is closed.

The tab that came back says so, and the **Link bank** dialog that started it stops waiting and says the same.

**What to do.** Start again from **Link bank** and finish it in one go. If the bank refuses every time, the account may not be one it offers over PSD2, or the consent screen may have timed out — see [Your banks](banks-and-consent.md).

### The bank sent something Balance could not use {#sync-invalid-provider-payload}

Code `sync.invalid_provider_payload`. The provider answered, but not with what the protocol requires — a session without a session id, for example.

This one is not yours to fix. Nothing is wrong with your data or your setup.

**What to do.** Try the link again. If it repeats, it is worth reporting with the request id — this is the code that most often means something changed on the other side.

### The redirect address is out of date {#sync-redirect-url-outdated}

Code `sync.redirect_url_outdated`. This one only appears on a production install:

> The Enable Banking redirect URL still points at port :8000, which is no longer reachable from your browser since the security update.

**What to do.** Change it to your dashboard's `:3000` address under **Settings → Enable Banking**, then register that exact URL in your Enable Banking application — both sides have to say the same thing. The [Configuration reference](../self-hosting/configuration.md) lists the key.

### The key file is not there {#sync-cert-missing}

Code `sync.cert_missing`. Balance signs every request to Enable Banking with the private key you uploaded, and the file that key lives in could not be read — it was never uploaded, or every upload was refused, or it was moved, or its permissions changed. An upload that is refused stores nothing and says why under **Settings → Enable Banking**: the file held no private key, the key could not be read, or it is not an RSA key. Nothing was sent to the bank; the message names the path Balance looked at.

**What to do.** Upload the key under **Settings → Enable Banking** — the `.pem` file that belongs to the certificate in your Enable Banking Control Panel. If the upload is refused, its sentence says what to choose instead. If the section already says *Uploaded* and this still appears, the file exists but the service cannot read it: make it belong to the service user again (`chown balance:balance` on the path in the message).

### Enable Banking does not accept the key {#sync-key-rejected}

Code `sync.key_rejected`. Balance signed a request with the key you uploaded and Enable Banking refused the signature — its own words, usually *Wrong signature*, follow the sentence. That means the key and the app ID do not belong together: the key is not the private half of the certificate registered under that app ID in the Control Panel. Nothing reached a bank; the request never got past Enable Banking's door.

**What to do.** Under **Settings → Enable Banking**, either upload the `.pem` that belongs to the certificate you registered, or set the app ID of the application that certificate belongs to — and press **Test the key**, which spends one request on exactly this question. If the answer names the redirect address instead, [Giving Balance a name](giving-balance-a-name.md) is the page for that. The pair can be checked on the command line too: `openssl x509 -noout -modulus -in cert.pem` and `openssl rsa -noout -modulus -in key.pem` must print the same line.

### Enable Banking is not configured {#sync-not-configured}

Code `sync.not_configured`. No Enable Banking app ID is set, so nothing was sent to Enable Banking. SimpleFIN is not affected.

**What to do.** Enter the app ID under **Settings → Enable Banking**.

## This machine

### Balance cannot write its own settings {#config-env-not-writable}

Code `config.env_not_writable`. You changed something under **Settings** and Balance could not save it, because the file it keeps that setting in refused the write.

This is about permissions on your machine, not what you typed. Balance runs sandboxed: it may write its `data` directory and its own `.env`, nothing else. When one of those is not writable, the settings kept in the file cannot be saved while those in the database still can, so part of a change can go through. The message names the file and repeats what the filesystem said.

**What to do.** Look at **Settings → System**: the *writable* line says which of the two Balance can reach. If it says the configuration file is read-only, the usual causes are an ownership change (the file no longer belongs to the service user) or an install that was moved without its permissions. Nothing was half-written: Balance keeps a copy of the previous file under `backend/.env-backups/` before it rewrites it.

### A copy of the database does not open {#backup-copy-refused}

Code `backup.copy_refused`. A restore under **Settings → System** got an encrypted copy this server's key does not open — one of another machine, or the off-host copy — or a recovery key that does not fit it. Nothing changed.

**What to do.** Type the copy's recovery key in the field under the restore's warning (the old one, if you made a new key since). [Backups](backups.md) says where it comes from.

### Something went wrong in the database {#sync-database-error}

Code `sync.database_error`. A long-running job — re-categorizing, re-checking transfers, reloading an account, detecting recurring payments — hit a storage error and stopped.

**Nothing partial is left behind.** The work runs in a transaction, so a failure rolls back to where it started.

**What to do.** Try it again. If it repeats, check free disk space and whether a backup or restore runs at the same time; **Settings → Activity log** has the detail, found by the request id under the message or by its time.

### Something went wrong that has no better name {#sync-unexpected-error}

Code `sync.unexpected_error`. The honest one: an operation failed in a way the code did not anticipate, so it says that instead of inventing a cause.

**What to do.** Try it again; many of these pass. If it repeats, the log line for that request id says what it was, and it is worth reporting.

## The activity log {#setting-logs}

**Settings → Activity log** is one row per thing that happened, newest first:

> What happened, one row at a time.

**It records what you did, and what the app did for you.** Ten kinds of row: **Access** (a sign-in or a security change — a passkey, an authenticator, recovery codes, an API key, signing out everywhere — or a refused attempt or confirmation, with its address and browser, which the demo leaves out, and the passkey or recovery code it took), **Sync** (a bank sync that ran, with how many accounts and new transactions, or failed and why), **Import** (a statement file, with the rows it brought in and skipped), **Rule** (a rule made, changed, turned on or off, or deleted, with its pattern and how many transactions it moved), **Category** (a category made, renamed, changed, archived, restored or deleted; the ledger re-sorted; a correction not remembered), **Receipt** (a receipt uploaded, linked or deleted), **Backup** (a backup downloaded or restored; the nightly [snapshot](backups.md) writes none), **Update** (an update started), **Setting** (which setting changed), and, where the public landing page runs, **Waitlist** (its addresses opened, searched, exported or erased, or the launch mail sent, with how many rows). A rolled-back action leaves no row.

**Reading it.** Each row has four columns: the kind, the time, what happened, and the facts that sentence needs — a count, a file name, a pattern. Today's rows show the hour only; earlier rows carry the day as well. Nothing is colored except what failed: a refused sign-in, a failed sync, an aborted import stand in the danger color, with no box and no icon, so one failure is impossible to miss.

**Four filters, one row.** The search field looks through the event and its facts, and **Failures only** is the checkbox beside it. On the right, **All kinds** narrows to one of the nine — or to the technical log, below — and the date range starts on this month so far and opens a calendar: two clicks for the first and the last day, the same day twice for one day, and **Today**, **7 days**, **30 days** and **All** as quick picks. The calendar reaches no further than the days the log actually covers — the oldest row to the newest — and the days outside that are grayed. Twenty-five rows make a page; the line above the rows says which rows you are looking at and how many match in total, and the pages stand on its right. **Refresh** re-reads the log; it does not reload itself.

**How long it is kept.** Thirty days. Rows older than that are removed every night, and the pager line says so — all but the newest successful bank sync, which **Last** on the sync screen reads, so that date survives a quiet month. The number is `ACTIVITY_LOG_RETENTION_DAYS` in `backend/.env` if you want a longer or a shorter memory; the [Configuration reference](../self-hosting/configuration.md) has the key.

**What is never in it.** No amount, no counterparty, no transaction. A rule's row carries its pattern and a count; an import's row carries the file's name and a count; a sync's row carries the bank's error sentence when there was one. The log is a table like any other — kept, exported with the rest, restored with the rest — and it is written on the assumption that it will be read by someone who should not see your ledger through it.

**The technical log is a kind of its own.** A request id goes to the backend service's own journal, the last choice in **All kinds**: **Technical**. It is never part of "all kinds", where a busy install's thousands of lines a day would drown the rest. Chosen by name, it reads the journal for the date range you set, newest first (the demo reads none: its journal is the host's), and the four filters cut it the same way: the search looks through the line, **Failures only** keeps the errors. Each row shows the level as the event — **Error**, **Warning**, **Info** — and the part of the app that wrote the line, then the line itself. Only the newest two thousand lines of a range are read; narrow the range or the search to reach further back.

**It records what the service did, not what you did.** A click that worked leaves nothing behind; a click that broke leaves the method and the path it called. What is in it: every start-up, naming the version, the environment, whether the bank link is configured and the slow-request threshold; every sync and what it fetched, counted as accounts done, accounts failed and transactions written; the scheduled jobs; and one line for each request that failed or was slow. A line appears at 4xx or 5xx, or when a request took three seconds or more — never for a health or metrics probe. Those three seconds are `SLOW_REQUEST_MS` in `backend/.env` (zero drops the slow lines, not the failures); the [Configuration reference](../self-hosting/configuration.md) has the key. Security events are the exception: a lock, too many attempts, a sign-out, a refused password-and-code check in **Settings**, a wrong setup password, a failed passkey unlock. Search `security event`.

**What a request id finds.** One line, naming the method, the path (a name or a number in it shown as a placeholder, such as `{name}`), the status, how long it took, the client's address, the user or API key that asked, and the id itself after `request_id=`. When the failure was unhandled, a second line lands beneath it in the same moment: the method, the path, and the last line of the exception. That one carries no id of its own. The id finds the neighborhood; the line under it is usually the answer.

**How long the technical log is kept.** It reads the system journal, so how far back it goes is the machine's journald setting. Balance keeps its own copy at `backend/data/logs/balance.jsonl`: five megabytes per file, three older files behind it, the oldest rolling off. Nothing in Balance deletes on a schedule. On a host whose journal never captured the service's output, that copy is what the technical log reads instead.

**What is not in the technical log.** Balance's own lines are redacted twice: once by a filter the backend puts in front of its own logging, tracebacks included, and again on the way to the screen or the ZIP. Lines from the frontend service, which only the ZIP carries, get the second pass alone. Between them they take out:

- e-mail addresses, IBANs (even one glued into a file name), phone numbers written with a country code, and card numbers that pass the checksum
- bearer tokens, credentials embedded in a URL, and the value after any key named `session`, `cookie`, `csrf` or `authorization`, or ending in `password`, `secret`, `token` or `api_key` — the `apikey=` in a web address included
- the value of any field whose name ends in `name` — counterparty, creditor, owner
- the value of any field whose name ends in `amount` or `balance` — `new_balance`, `transaction_amount` — and of `rolled_over`, amounts written beside a currency's sign, code or abbreviation (`€`, `EUR`, `kr`, `zł`, `₹`), before or after the number, and any run of eight digits or more
- the values a failed database statement was sent with: the `[parameters: …]` part of its error, which would name the row's amount, shop and counterparty

Each becomes a bracketed marker naming what it replaced — an `IBAN`, an `EMAIL`, an `AMOUNT` — so you can see that something was removed rather than guess.

:::warn A filter matches shapes, not meaning

It masks a counterparty sitting in a field called `name`, and it will just as happily mask a file name or a host name for having the same shape. It does not mask a shop's name written into the middle of an ordinary sentence, because nothing in that text says what it is. Read a log before you paste it in public. The filter removes the shapes it knows; you are the one who can see the rest.

:::

**Diagnostics ZIP.** The button beside Refresh downloads a diagnostics bundle: both services' log lines, masked the same way, plus what anyone helping you would ask for next — version, migration state, whether each service is running and how often it has restarted, disk and database size, the state of the bank sync, and a count of the errors it found with the last ten of them spelled out. The backend's lines come from Balance's own copy of its log, which went through the filter before it was written, and from the journal only when that copy is empty. Configuration goes in by name and switch only: which provider is set, whether a key is present, never the key.

Two things in it are yours: the file paths on this machine, and the addresses this install points at — the redirect URL, and the copilot's address when that machine is your own. Neither is a secret; both are a reason to open the ZIP before it leaves your hands.

**When it is empty.** A fresh install says so:

> Nothing has happened yet. The log fills as you use Balance.

A filter that finds nothing on an install with a history says something else:

> Nothing matches these filters.

On a demo instance the topic is blurred out behind **Not available in demo**: the access rows of a public demo are other people's addresses.

## Enable Banking setup {#setting-eb}

Every error above assumes a bank link exists. **Settings → Enable Banking** is where one is set up. While it is empty the screen says what has to be true:

> Match three things here and at Enable Banking, and Balance reads your accounts.

and shows them as three numbered steps; once all three are there they become three checked lines with one action each, and the sentence shortens to what the link is:

> The link Balance reads your accounts through.

| Step | What it is |
|---|---|
| **The app ID** | the identifier of the application you registered; it rides along on every call Balance makes |
| **This address, on their side too** | the address your browser lands on once you have finished logging in at your bank |
| **The certificate that belongs to that app ID** | the private key Balance signs those calls with |

The certificate only signs; it never serves TLS. Enable Banking verifies with the public half you upload in their Control Panel; this machine holds the private one.

**These are your credentials, not Balance's.** The application is registered in your own name in their Control Panel, and the key pair is yours. Nothing ships filled in, so a fresh copy of Balance links no banks until you have done that — and an install that never does is a working install rather than a broken one, as [Your banks](banks-and-consent.md) explains.

**Account information only.** The registration is for reading accounts. Balance asks for the list of banks by the account-information service, so a bank that offers only payment initiation never appears in the picker. What that read-only access does and does not allow is in [Your banks](banks-and-consent.md).

**When they are not set.** Step 3 is a drop zone for the `.pem` rather than a checked line, and step 1's field is empty with a zero app ID as its placeholder. Nothing else complains until you try: **Link bank** cannot fetch the bank list, reports that it could not load the banks for that country, and offers a link to the [Enable Banking setup guide](../self-hosting/enable-banking.md).

**Both sides have to say the same thing.** The address's tail is fixed and drawn as part of the field:

> The fixed part is fixed; only the beginning is yours.

A fresh install stores `http://localhost:3000/api/v1/sync/callback` until you save something else — the installer rewrites this address only when it is empty or still on the retired `:8000` one. That stored value works only if you browse Balance on the machine it runs on, so while it is still in place the screen proposes the address you actually reached it on, and **Save** is ready. The identical string has to be registered in your Enable Banking application; **Copy** puts it on the clipboard so it is never typed twice. Balance refuses to save an address that is not `http://` or `https://` ending in `/api/v1/sync/callback`, so a typo in the path is caught here, not on the way back from your bank. The beginning is still yours to get right, and there is one rule about it the screen states as a single line:

> Enable Banking wants https on a name. An IP address cannot do that.

That line stands under the field while the beginning is `http://` or an IP address, and goes away when it is `https://` on a name. What a name takes — DNS, a reverse proxy, a certificate that renews itself — is on [Giving Balance a name](giving-balance-a-name.md). On a production install a leftover `:8000` address is caught earlier — see [The redirect address is out of date](#sync-redirect-url-outdated).

**Saving.** One **Save** covers both text boxes; it sends whichever of them you changed and takes effect at once, with nothing to restart. An App ID cannot be saved blank. The certificate has no Save at all. It uploads the moment you pick the file, and it is checked before it is kept: a PEM, 64 KB at most, holding a private key that actually parses. A file with only the public certificate in it is refused.

Neither is stored in the database. The two text fields go to `backend/.env`, the key to `backend/data/certs/`, both readable only by the account Balance runs as — which is why a database restored onto a new machine has no bank link until those are put back too. [Backups](backups.md) covers what to keep alongside the snapshot.

## Errors that carry no code

Most messages in Balance are not on this list, and that is not an omission. A message like *"Select an account"* or *"Min amount is greater than max amount"* is written for the moment it appears and needs no page: it says what is wrong and where.

If a message tells you nothing useful, that is worth reporting as a defect in the message rather than something for you to decode.

## What never happens on an error

:::key Failing is not destructive

- A failed sync changes nothing. Your transactions, categories and corrections are as they were.
- A failed background job rolls back rather than leaving half its work behind.
- A regular sync never deletes transactions, whether it succeeds or fails.

A full reset of an account and deleting an account ask first; deleting a category archives it with **Undo**; Settings asks first only when its envelope holds money. None of them is an accident or an error.

:::
