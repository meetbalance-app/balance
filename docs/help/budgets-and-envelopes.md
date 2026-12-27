<!-- help
group: planning
order: 20
summary: Give all the money on your accounts a job. What a target means, what rolls into next month, and what the board does about a payment that has not happened yet.
keywords: budget, envelope, envelopes, allocate, ready to assign, rollover, carry, deficit, surplus, target, median, planned, upcoming
-->

# Budgets and envelopes

An envelope is a category with money put aside for it this month. The idea is old and it is the whole of it: decide where this month's income goes *before* you spend it, and then look at what is left in each envelope instead of at one big balance.

All money that comes in gets an envelope. What you spend comes out of that envelope, and what is left over moves to next month.

The thing the sentence does not say is load-bearing: what is left does not vanish and nobody has to do anything for it to move. **The balance simply carries**, month after month, the way a bank balance does.

## Ready to assign

<!-- fig: ready_to_assign.v3 -->

The card at the top is what you still have to give out. Its chip says how the month is doing:
*in balance*, *{n} envelopes in the red*, *over-allocated* or *waiting for salary*; a sentence
under the figure says why, and a meter shows how much of your money is already in envelopes.

The figure is **what is on your accounts, minus what your envelopes hold** — the ones you put
aside included. Nothing else is in it, and money is always in exactly one place. A payment your bank
has not booked yet is already off your accounts here, as it is spent in its envelope. One on its way
to another account counted here, a card's repayment included, moves nothing.

**An envelope that has gone into the red is the one thing it reads past.** What it is short has
already left your account, so counting it would offer you the same money twice: the pool would go
*up* by exactly what you overspent. So it is set aside, and a line under the sentence says how
much — *$29 is in the red and is not counted*. Then the figures add up: what is left to assign,
plus what the envelopes hold, plus what they are short, plus what an envelope you put aside kept,
is what is on your accounts.

Its date fits the month on screen: today in the running month, the last day in one that is over or
still ahead, because money that arrived after August was not there in August. A month ahead counts
each envelope's monthly budget, as its row shows, until you assign otherwise, so the figure falls
month by month ahead. Overspending in March is felt in April, as in a household.

**Ready to assign at zero is the goal**, not a warning. It means all your money has a job. A negative pool means you have promised more than you have.

**Which categories are on the board.** Every category with a monthly budget, and every category
without one that is still an envelope this month: it holds money, you assigned it money this
month, or it carries a target. A category whose budget you moved to its child keeps its row with
*Budgeted* at zero for as long as it holds something, so the money stays findable; once it is empty
it is no row this month. An archived category and one you put aside are never rows, whatever their
old rows say. **Archiving an envelope that still holds money hands that money back to Ready to
assign** — the archive dialog names the amount before you confirm, and *Undo* puts the envelope and
its balance back. **Putting one aside keeps its money**: the balance waits beside its name under
*Show N hidden envelopes*, outside Ready to assign, pays a late bill filed under it, and returns
with *Bring back*. One put aside under a budgeted parent keeps nothing: its bookings stay the
parent's. **An envelope that holds money takes it along when it moves under a group with its own
budget**: there it is no envelope, so what it holds, now and in later months, goes into the
group's envelope, a shortfall included. Ready to assign rises only by what the move covers: the
shortfall the group can pay from what it holds, or the part of the group's overspending the moved
money pays off. Moved out of a group or between groups, every envelope keeps what it holds, the
category starts at zero and Ready to assign stays. The **Group** field in Settings → Categories
says what went along and what Ready to assign did, month by month, or that a month could not be
measured. A move it cannot carry out is refused, says why and changes nothing.

## Filling envelopes {#setting-envelopes}

<!-- fig: budget_board.v1 -->

The envelope board is its own screen: **Envelopes**, in the top bar beside Insights. It used to sit
inside Settings, where you set a thing up once — this is a screen you come back to, on the
day the money moves. Until September 2026 it was called *Budgets*, which was also the name of the
card on the dashboard — two different things wearing one word. The card kept it.

**The bar above the list is where money moves.** One line: the envelope, what you want to do to it,
the amount, an optional note, and Apply. The verb carries the direction, so you never type a minus:

**Assign** · **Take back** · **Move to**

*Assign* puts the amount into that envelope. *Take back* returns it to Ready to assign. *Move to*
opens a second picker and sends it to another envelope. Each can be undone from the bar that
appears afterwards, so none asks you to confirm first. **The bar is there on a month that has gone
by, too.** Page back to August, change an amount, and it works through into every month after it
— the undo bar says so, the only warning there is, because a correction is not dangerous, only
wider than you might expect.

**Or let Balance fill them for you.** *Auto-assign*, at the right above the list, offers eight ways
and each line carries the figure it would actually move. Five of them decide how much an envelope
should get:

**To their target** · **Like last month** · **Average assigned** · **Average spent** · **What went
out last month**

The two averages look a year back and leave out the month you are in. They are different questions:
*assigned* is what you meant to put in, *spent* is what actually went out — and over a year those
part company on exactly the envelopes where it matters, the ones with a season in them. Neither
counts a month that was not there: *assigned* skips a month the envelope had no row in, and *spent*
skips a month Balance did not see from its first day — the months before your first transaction,
and the month it falls in unless that was the 1st. A ledger with three whole months behind it
averages those three, not a year with nine empty months in it.

**To their target** does more than its name says, and deliberately: it finishes the month. First it
clears any envelope that is in the red, then it funds the target in full, and then it covers
whatever of a payment on its way the first two did not pay for. Those are three
different claims on the same envelope rather than three readings of one, so they add up: an envelope
that is $29 short *and* owes $210 next week needs both. Before this it only measured the distance to
the target, so you could press it, empty the pool, and still be looking at a red row.

Under a line, because they go the other way, three that hand money back — narrowest first:

**Take back what is over target** returns only what an envelope holds beyond what it asked for, and
leaves an envelope without a target alone: it never named an amount, so there is no line
for it to be above. **Everything back to Ready to assign** undoes this month's assignments and
leaves whatever rolled in from last month. **Empty every envelope** goes further and takes that
carried balance too, so every envelope lands on nothing.

None of the eight assigns more than there is left to distribute; when the pool cannot cover a line,
that line says so rather than promising a figure the month cannot pay. Check some envelopes first
and the same eight run over just those.

**A row says what is still coming.** Where Balance has recognized a payment that repeats — the
energy bill, an insurance premium, a subscription — and the next one has still to leave your
account this month, the envelope's row says so beside its name: *$210 planned*. It counts the
payment at the amount [Safe to spend](safe-to-spend.md) sets aside for it, and for as long: a
payment expected later this month, and one whose expected day has come but that has not appeared
at your bank, booked or pending. Until it appears it has not happened, so it stays planned. It turns the color of a warning only when the envelope cannot cover it, because a
payment you have the money for is not news.

**And the envelope itself names them.** Open it and each expected payment stands in the same list
as the spending, on the day it falls due, marked *· gepland* and written more quietly — because it
has not happened yet. One column, read top to bottom, answers both what happened to this envelope
and what is still going to.

It is **not** taken off what the envelope holds. The money has not left your account yet, so an
envelope with $90 in it says $90, and says $210 is coming. Subtracting it here and again when it
books would be the same money spent twice. You see both figures on the row and draw the
conclusion — and *To their target* will fund it for you.

**The envelope does the sum, once.** Open it and one line at the top of the right-hand column says
where the month lands if every planned payment books: *Expected over the end of September — $90*,
with the two terms under it, *available $300 − $210 planned*. It can be negative, and then it is
the shortfall. An envelope with nothing planned shows no such line: the figure is an addition of
payments Balance has recognized, never a guess about how the rest of the month will go, and with
nothing to add there is nothing to say. The **budget pace** notification reads the same sum — see
[Notifications](notifications.md).

A payment in a currency Balance has no exchange rate for is still coming. It stands in the list
with a dash where its amount would be, and the envelope shows no line for where the month lands:
a sum with a part nobody could measure is not a sum. The row's planned figure is a dash too.
The **budget pace** notification speaks only when the priced payments alone land past its
line, and says *at least*; *To their target* leaves the envelope alone.

It is only ever on the current month. A payment planned in a month that has already been is not a
payment, and a month that has not started yet shows nothing.

**And the envelope shows its last twelve months.** In the same column, above the target, a small
line draws what the envelope spent in each of the twelve months up to the one on screen — the
*Spent* the board prints for each of them, so a refund is netted and the whole branch counts. Under
it stand the months it covers and its lowest and highest month. A month before your first
transaction is left out rather than drawn as nothing spent, a month that has not begun is not in
it, and a month Balance could not convert breaks the line instead of pulling it down to zero.
Looking at it changes nothing on the board.

**The list underneath is what you read the month in.** Envelopes sit under the group they belong to
— a category's parent — with the group's own budgeted, spent and available beside its name, and a
foot under the whole list with the same three for the month. Four chips narrow it: *All*, *Red*,
*Below target*, *With a balance*. Filtering hides rows and a group with nothing left in it
disappears, but a group's own count and subtotals keep describing the whole group, so what a
heading says never changes with the chips.

There is no status column. A red envelope **is** the red figure, and one that has been spent to
nothing is $0 in muted ink — the state is carried by the number that has it rather than repeated in
a word beside it.

**A refund comes back into the envelope that paid.** A shop's refund lands in the shop's own
category (see [how Balance learns](how-balance-learns.md)), and the envelope's *Spent* counts it:
$200 out and $12 back is $188 spent, and *Available* rises by the $12. The line under the envelope's
name says what came back — *$12 back*, after what was carried in and what is planned, rounded like
every sum on this screen — only in a month that has one; a dash where Balance has no exchange rate
for it. A refund is a spend undone, not new money: it does not go to *Ready to assign*, and it is
not income on the board (a category of your own that holds real income should sit under *Income*, or
the board reads its inflows as refunds). When more comes back than went out, *Spent* shows a minus
in the ordinary ink and the bar stands empty; that is correct. The phone's list reads the same
figures.

**The envelope is the whole branch.** A budget sits on one level of a branch: budget *Groceries*,
and *Supermarket* and *Bakery* underneath it carry no budget of their own. The envelope of
*Groceries* counts everything booked anywhere in that branch — on *Groceries* itself, on
*Supermarket*, on *Bakery* — so a payment the categorizer files on a subcategory still comes out
of the envelope you set the ceiling on. A payment still coming on a subcategory is *planned* on
that envelope too. Nothing counts twice: those subcategories have no
envelope. A subcategory you hang under a budgeted category later counts from
then on. A budgeted subcategory under an unbudgeted parent keeps its own envelope, and what is
booked directly on that parent is in no envelope, because nobody gave it a ceiling.

<!-- fig: budget_spent.v1 -->
**The foot's Spent** adds every envelope's Spent up — net, the whole branch — and it is the figure
the dashboard's Budgets card prints. How it is calculated opens as one line per envelope.

**What was spent outside the envelopes has one line under the list.** A category that spent money
this month and has no envelope, neither its own nor one above it whose branch it is in, is counted
there: *4 categories without an envelope · $312 this month*. Click the line and the transaction list
opens on exactly those categories, for that month. It is net, like *Spent*: a category that got
back at least what it paid is not on it. A transaction without a category is not either;
**Questions** asks about those. A category you put aside counts, because what it spends still
leaves your account. When a currency has no exchange rate, the line gives the count without the
amount, and when everything spent this month reached an envelope, there is no line.

## Taking it from somewhere else

One envelope is short and another has room. Moving money between the two is one handling, not two
adjustments that happen to cancel: both sides are recorded together, so a month you look back at
says *this came from there*.

**And you can see it.** Open an envelope and its left-hand column answers one question — what
happened to this envelope — with spending and moves in the same list, in the order they happened:

| 20 Sep | Trader Joe's | −$62.40 |
|---|---|---|
| 18 Sep | $40 from Groceries · “vacation is coming” | +$40 |
| 2 Sep | Target | −$18.95 |

A move is written more quietly than a transaction: it is money that changed rooms, not money that
left the house. There is no time limit on what is kept: the column shows the month you are looking
at, and paging back shows that month's.

**Ready to assign does not move** while no envelope crosses zero: the same money is inside envelopes
before and after, and a move is neither income nor an allocation.

The envelope you take from may go negative — refusing it would close the only way out of an
overspend — and the part below zero then comes off the pool; a move into a red envelope raises the
pool by what it fills.

An envelope that is already in the red has a shorter way back. The **Ready to assign** card names it
under a hairline — *Clothing is at −$29* — and offers to **cover it from Ready to assign** in one
press. That is an ordinary allocation: the shortfall goes into the envelope and the pool stays put —
it was already set aside, so only the *in the red* line goes. It happens without asking, and is
taken back from the bar that appears, or from the card itself while you stay on that month.

## A target is what the envelope should hold

Separate from the monthly amount, an envelope can have a **target**: how much should be *sitting in it*, not how much to add each month.

A target is not a limit on spending, and it is not a lid on what an envelope may hold. It is a statement about how full the envelope should be, and the board reads it to answer one question: how much does this envelope still need this month.

### The eight kinds, and why the amount cannot be read without one

The amount on its own says nothing: $600 means one thing if you put it aside every month and quite another if it is the level the envelope is topped back up to. So a target has a **kind**, and the row of chips in the envelope detail reads in pairs — three rhythms, each taken two ways, then the two that build a balance.

| kind | what it asks for |
|---|---|
| monthly | $X assigned every month, whatever is already in it |
| top up | the balance brought back up **to** $X each month |
| weekly | $X a week — a month counts as 4.35 of them |
| weekly top up | the same week, topped up rather than added to |
| yearly | a balance of $X by a day that comes around every year |
| yearly set aside | $X put aside over a year — a twelfth a month, whatever is in it |
| by date | a balance of $X by a date, spread over the months that are left |
| balance | $X with no date at all; the detail reports how far along it is |

Set an amount without a kind and the envelope asks for nothing — the row shows a dash. That is deliberate rather than a gap: guessing a rule you never chose would put a number in the fourth gauge with nothing behind it.

### A day it falls due, and a month you skip

**Monthly** and **top up** targets can carry a **due day**. It changes no figure. What it does is tell auto-assign that this envelope is a bill: run out of money before you reach it and the pill says so by name, instead of leaving you to find it.

**Skip this month** sits under the sentence in the target block. The target then asks for nothing this month — it leaves the fourth gauge, the *Below target* filter and auto-assign entirely — and it starts asking again by itself when the month turns. Nothing has to be switched back on. Press it again in the same month to undo it.

**It no longer caps what rolls over.** An envelope targeted at $600 that ends the month with $900 in it opens the next one at $900. Moving money out of an envelope is something you do rather than something the calendar does.

## What carries into next month

<!-- fig: budget_close.v1 -->
<!-- fig: budget_rollover.v1 -->

**Nothing on this screen closes a month, and there is nothing to press.** What an envelope holds
is worked out from your own figures every time the screen is drawn — what it opened with, plus what you put in, minus what went out —
so the balance carries by itself and there is no moment at which it is written down.

**A month that has gone by says so and nothing more.** Its heading reads *August 2026 · gone by ·
16 envelopes*, it carries the same chip any other month with that standing would carry, and every
part of it still works: the bar and the auto-assign menu.

**You can still change it.** Page back, correct an amount, and it works through into every month
after it — which is what you want when you file a statement from three months ago. A budget you
cannot correct is a budget that stands crooked for good after one forgotten transaction.

**Looking back changes nothing.** A month you have not changed an amount in is shown with its
monthly budget, but looking at it writes nothing into it. Page back and forth as often as you like:
what the months after it open with, and what you have left to assign, stay exactly where they were.
The month you are in counts ahead as well: next month already opens with what this month's budget
leaves in each envelope, so that money is never offered to you twice. When the month ends, Balance
writes that budget down for it, once, and nothing you see moves.

**What is left rolls over**, in full, and it is no longer capped by the target.

**What was overspent does not.** An envelope that ends the month in the red opens the next one at zero, and the shortfall comes out of what you have left to assign. The month it happened keeps its red — look back and it is still there — but a new month does not start owing.

That is not forgiveness: an overspend is money already off your account, and it has to be paid for out of the plan somewhere. It comes out of the pool because that is the honest place for it. Leave it on the envelope instead and *Ready to assign* would grow by exactly the amount you had already spent, and offer it to you again.

:::warn A figure Balance cannot price is withheld, not estimated

If you hold anything in a currency Balance has no exchange rate for, the totals that would have to include it show an em-dash instead of a number, and the card says why. It never estimates one-to-one.

Behind the screen the same rule is stricter still. Balance keeps a bookkeeping close of its own, which nothing on the screen presses, and that close **writes**:

> No rate from USD into EUR; month not closed — closing would carry a 1:1 estimate into next month's opening balance

A wrong figure on screen is corrected on the next load; a wrong figure written down becomes the foundation every later month is built on. So it refuses, and the balances you see are worked out from your transactions either way.

:::

### A month left open

Balance closes each month in its own books on the 1st. When one stays open, a line under the
heading names it with its year — *September 2026 is still open* — and says why. Usually that is
*Balance closes it by itself*: a few minutes after Balance next starts, it makes a copy, closes
every past month still open, oldest first, and the dashboard says how many. It waits while that
month spends a currency with no exchange rate, retrying once a rate refresh brings one, or when no
copy could be made; the line says which. Your envelopes and Ready to assign stay as they were.

## If envelopes are not what you want

You do not have to use them. A category can carry a plain monthly budget without any of the assigning and carrying, and the dashboard will show progress against it. Envelopes are the stricter version for people who want all their money assigned; nothing else in Balance depends on them.

**Where each one lives.** They used to share a name, which was the thing most likely to confuse you; the screen is called Envelopes now and the card is still called Budgets.

| | Where you open it | What you set | What carries |
|---|---|---|---|
| **Envelopes** | **Envelopes** in the menu bar at the top | How much of the money you actually have goes into each envelope, this month | What is left in an envelope moves to next month by itself |
| **A monthly ceiling** | The **Budgets** card on the dashboard, its `…` menu, then **Set budgets** | One amount per category, standing until you change it | Nothing — each month starts against the same ceiling |

The difference in one line: an envelope divides money you **have**, and a ceiling is a number you **decided**. You can spend past a ceiling with money you never budgeted; you cannot fill an envelope with money that is not on your accounts.

They are not exclusive, and they meet in one place: the Budgets card reads the envelope board — one row per envelope, for the current month, whatever period the dashboard is set to — so the card and the board never disagree about a month. Where the card can differ is from the category figures elsewhere on the dashboard, which the section *Why the card can differ from the category figures* below is about.

Each screen also names the other, next to its figure. Under the board's **Budgeted** total stands *from the monthly plan · $4,080* — a link to the Set budgets dialog, so you can see where the month started from; under the card's figure stands *this month · Envelopes*, a link to the board. Two figures about the same month, each saying where the other lives.

## The card on the dashboard {#card-budget}

<!-- fig: budget_spent.v1 -->

The dashboard reports on all of this in one card, **Budgets**, and the card reads the envelope board: one row per envelope, for the current month. Each row shows what the envelope has spent, its ceiling — what carried in plus what you put in this month, the figure the board's own meter runs to — and a bar. The row's Spent is the envelope's: net of what came back, and counting the whole branch under the category, exactly as on the board. So the card and the board never disagree about a month.

The figure at the top is the board's own foot: every envelope's Spent added up; how it is calculated opens as one line per envelope. The line under it puts the two together: what the ceilings come to, then either what is left — the envelopes' Available added up — or what you are over by. When you hold a currency Balance has no exchange rate for, the board withholds those two figures and the card shows the dash it always shows for a figure nobody measured.

Every envelope the board has is on the card, one you spent nothing on included — its ceiling is in the "of … budgeted" total and its bar is empty. The period at the top of the dashboard does not move this card: an envelope belongs to a calendar month, and the board opens a month's envelopes when you go to that month yourself. The card shows the month the board opens on — this one — and says so under its figure.

### Remaining, and the percentage

Remaining is the envelope's own Available — what carried in plus what you put in this month, less what it spent — never a subtraction the card does for itself. At the top of the card that is the board's Available total; hovering a row shows that row's, what came back into it when anything did, and what carried in from last month when anything did. A group row and a row that opens a drawer show the same panel.

The percentage on the hover panel is spent over ceiling. A row's bar says it without the number: it changes color at 90% of the ceiling, and turns red only past the ceiling, never on it — red is the board's own word, an envelope's Available below zero. Once a row is over, the bar fills its whole track and the color changes where the ceiling fell, so the red measures the overspend against what you spent — spend twice the ceiling and half the bar is red. An envelope with more back than out this month reads below zero, in the ordinary ink, and its bar stands at nothing.

### A parent and its children

A budgeted category with subcategories has one envelope and one row, and the row's Spent is the whole branch — the category's own transactions plus every subcategory's — measured against that one ceiling, as on the board. When a subcategory spent this month, clicking that row opens a drawer under the card that says where within the branch the money went: one line per subcategory that spent, a line for what was booked directly on the category, and a line *back* for what came back into the envelope. The three add up to the row — to the cent in the base currency. Each converted line is converted on its own, so the sum can be off by up to a cent per converted currency in each category of the branch. When everything was booked on the category itself the row is plain: clicking it sends the transaction list below to that category, for the card's month, whatever period the dashboard is set to.

The other shape is a parent without a budget whose subcategories carry envelopes of their own. The card shows one row for the group, adding the envelopes up, and clicking it opens a drawer with one row per envelope, each measured against its own ceiling — otherwise a subcategory at 380% of its own would read as a calm share of the group.

A row that is neither — a leaf envelope — sends the transaction list further down the dashboard to that category.

### When there is nothing to show

The card needs an envelope before it can draw anything. When the month has none — nothing budgeted at all — it drops the figure, the bar and the list, and shows one line and a button:

> Without a budget we cannot tell you when something is too much. Start with one category — groceries is the easiest.

That button and the **Set budgets…** entry in the card menu open the same dialog: one monthly amount per top-level expense category, where empty or 0 means no budget. Its **Suggest** fills in the envelope board's own suggestion, for a category without a budget too: the median of what the category spent in the three months before this one, counted as its envelope counts it — the whole branch, net of what came back, only the months Balance saw from their first day — or, under a target, what tops the envelope up to it. Without a target a category needs spending in two of those months; with nothing to suggest, the button stays off. The figure under a category fills in that one alone.

Changing an amount here reaches the months that are still following it. An envelope for this month or a later one takes the new figure straight away, as long as you have not moved money into or out of it on the envelope board — once you have, it is yours and the dialog leaves it alone. A month you have already lived through is left alone too: it is not frozen, and you can still change it yourself on the envelope board, but a standing amount you set today is not backdated over it.

### Why the card can differ from the category figures

The same category in the same month can show one figure on the Budgets card and another on the category donut, in the Expenses figure or in a report. Neither is wrong: they count differently.

| Where they part | The Budgets card and the envelope board | The category figures |
|---|---|---|
| Accounts counted | every account you have not hidden or left out, the ones you keep by hand included, and a closed one up to its closing day | ones a bank syncs, while they are still active, not hidden and not left out |
| Cash you recorded on a manual account | in it | not in it |
| A refund from a shop, filed under the category | taken off Spent — a spend undone | not taken off the spending |
| A subcategory under a budgeted category | in that envelope — the envelope is the whole branch | its own row |
| A split with one part under a category you excluded from totals | that part left out, the other parts counted | the same in the categories — but the Expenses figure counts the booking or leaves it out whole, by the category it is filed under |
| A converted payment | rounded per envelope | rounded per month, then shared out |

Past those they agree. Both leave out transfers between your own accounts, hidden duplicates, categories you excluded from totals (part by part for a split) and bookings you took out on their own; both convert each currency before adding and follow a split into each part's category. And both end the running month today: a booking dated later this month counts from its own day, on the board and in the budget notification.

Which figure you want depends on the question. **How much is left in this envelope**, and how much the month's envelopes have spent between them, is the card's and the board's — one figure, and the one the envelope's Available and its rollover are both built on. **How much has gone out of my bank accounts under this heading** is the category figures'. [What came in and what went out](money-in-and-out.md) sets out the account rule those follow, which most of the dashboard follows too.

**The report builder's budget block reads the envelope, not the category.** Its budget is the board's — what carried in plus what went in that month, also for a month the board has not opened yet, where the monthly budget stands for what went in — and its actual counts the envelope's whole branch and each part of a split, leaving out a part under a category you excluded from totals, as the board does. One difference stays: the actual is what went out, so a refund is not taken off it. It counts the report's own dates, so in the running month a booking dated after today is not in it yet, as on the board. An envelope budgeted for a month has its row there, at 0 if nothing was spent.

## Savings goals {#card-goals}

An envelope is this month's money for a category. A savings goal is the other shape entirely: an amount you want an account to be *holding*, with no month in it at all. The two never touch. Filling an envelope does not move a goal, and no goal is part of ready to assign.

A goal is set on **an account** — one per account, never on a category and never on an envelope. It is an amount in the base currency plus an optional date to reach it by. You set both with **Set a goal** in the account's own settings drawer on the accounts panel, on an account typed as savings; once the goal exists, its row on this card opens the same small editor.

A synced account can be typed as savings too, which is worth doing for a second reason: it then counts in your savings total and stays out of spendable balance. Its goal is set in the same place as any other — that used to be true only of accounts you keep by hand, and a goal on a synced account could be put there by nothing but the [copilot](copilot.md).

The copilot can still set one, and it matches accounts by name — including a checking account, which then appears on this card like any other goal.

### Where the figures come from

The amount saved is not added up from anything. It is the account's own balance, converted to the base currency; nothing on this card sums transactions or transfers. On a manual account that balance is the figure you last stated, and on a synced one it is whatever the bank last reported. The conversion is always into the base currency, because a goal is an amount in the base currency even when the account is not.

Progress is that balance divided by the target, clamped between 0% and 100%. It measures what is in the account, not what you put in — money that was already sitting there when you set the goal counts in full. The headline adds those balances across every goal, anchored to today rather than to the period the dashboard is set to.

A balance Balance cannot state — an account in a currency it has no exchange rate for, or one whose balance nothing ever established — is withheld rather than estimated. That row shows a dash for its balance, and its ring draws the empty track with a dash inside. The saved total at the top of the card becomes a dash as well, and the bar that draws it is left out: a total missing one of its goals is not a total.

A goal's row on this card opens a small editor: the target amount, the target date — which can go back to *No date* — and **Remove goal**. Saving closes it with no message, because the row itself shows the new goal. Removing asks nothing first; the strip at the bottom offers **Undo** for a few seconds.

:::figure the-savings-goal-ring

### What the target date does

It enforces nothing. It buys two figures: how many whole calendar months lie between this month and the target month — the day of the month is ignored — and what is still missing divided by that count, which is the per-month amount on the row. Leave the date empty and both are gone.

The month printed at the end of a row is one of two different things, and the row says which: *expected* before where your measured pace would land you, *target* before the date you set. The date you set stands there when there is no pace, and there is none until Balance has seen the account through one whole calendar month, from its first day to its last: a pace from a few days is no ground for naming a month. With no date set, the row then shows no month at all.

### What "on track" tests

:::key The badge reads a pace, and the pace counts both your corrections and money arriving

Balance measures how fast an account is filling from two sources: **upward corrections to its balance that you make yourself**, and **money arriving on it** — a standing order into savings, a transfer from your checking account, interest paid in by the bank. It averages them over the whole calendar months it has seen the account, six at most — a month counts once it has ended and the account was there on its 1st — so an account opened in July that saves $500 a month reads $500. Before one whole month there is no pace. A downward correction is ignored, and so is money leaving: the pace counts what came in, not where the balance ended up.

:::

**Behind schedule** appears only when three things hold at once: a target date in a later month, a balance short of the target, and an average over at least one whole month below what the date needs — including an account on which nothing arrived in those months. **Reached** appears once the balance is within half a percent of the target, which is where the rounded percentage reaches 100. **On track** needs the pace to have been measured and to be enough.

Everything else — every goal where the pace could not be measured at all — shows a **dash**, and that is the useful case. A goal with no target date has no pace to measure. So does one whose target month is this month or already behind you, because there are no whole months left to divide by. So does an account seen for less than one whole calendar month. None of them reads on track, because a dash means *not measured* and never means fine.

The same rule distorts the other way. One retyped balance is spread over six months no matter when the money actually arrived, so correcting a savings balance upward by $3,000 after a quiet year reads as $500 a month, from the month after for six months. The corrections it counts are the ones you make on the account itself: retyping a manual account's balance, or applying the adjustment the balance check offers on a synced one. See [Balances](balances.md) for what retyping a balance means.

**The dashboard's at-risk alert reads the same pace.** It warns only when the pace was measured and falls short of what the target date needs. Where the row shows a dash, there is no alert either, nor where nothing arrived at all: the row reads behind, but there is no pace to quote. See [Notifications](notifications.md).

### When there are no goals

The card does not hide itself. It says what would make it appear:

> A goal gives your savings a destination, and this card a reason.

**Set a goal** opens the accounts panel on the dashboard, and the line adds what is currently sitting on your accounts when there is anything to add.

## Income has no target of its own

Budgets and targets are set on spending. There is nowhere in Balance to state what you expect to earn in a month and have something measure against it.

The **Set budgets…** dialog takes one monthly amount per top-level *expense* category, and that word does its work in both halves. Income is itself a top-level category and is struck off the list because it is income; Salary and Other Income hang under Income, and subcategories are not listed at all. The envelope board is narrower still — it draws a category only once that category carries a monthly amount, and nothing puts one on an income category.

**One line on the budgets screen does state both halves**, under the four gauges: what this month costs, and what you can expect to come in. The cost is every target's full monthly ask added up, before any of it is assigned — the *Cost to Be Me* figure, and it answers *what kind of month is this* rather than *how am I doing*, which is why it is a sentence and not a fifth gauge. The income beside it is an average of the three months before this one, and the sentence says so out loud: it is an estimate, and after a change of job it will be wrong for a while and then right itself. When the income falls short of the cost the sentence turns around and names the gap. The second half drops away entirely when there is nothing to average from — three months with no transactions in them, or money that came in in a currency Balance has no rate for, which makes an average unanswerable rather than smaller. It also waits until Balance has seen all three of those months from their first day, so a new ledger shows the cost alone for a while: a month before your first transaction is not a month in which nothing came in, and two months of salary divided by three would promise a third less than you earn.

What stands in for a target is measurement rather than a promise. **Ready to assign** does not ask what you meant to earn: its income term is all the money that came in this month, whatever it turned out to be. The end-of-month projection takes the forward half of the question and estimates the rest of the month from the categories that have paid you in at least three of the last six months and come out net positive across them — any category can qualify, because the test is the money rather than where the category sits in the tree. You can replace that guess with a list of your own under **Forecast: income categories**, in **Settings → Salary cycle** — see [What is coming](forecast-and-subscriptions.md).

The [copilot](copilot.md) holds the same line. Ask it for a budget on Salary, on Income or on anything under it and confirm what it proposes, and nothing is written: it says why in a sentence. A subcategory is refused the same way, with the parent category as the place for its budget. Neither the dialog, the **+ Envelope** picker nor the copilot puts a budget on an income category, and Balance refuses one sent any other way.

If your question is how much an account should be *holding* rather than how much should arrive, that is a savings goal, further down this page.

## When you counted, and what you found

Telling Balance what an account really holds is not a payment, so it is not in your transactions:
a balance here is something you state, and correcting it changes that statement rather than moving
money. What it does do is get written down. Open an account on the dashboard and, under *why the
balance moved*, it says when someone last restated it:

| 3 Sep | counted balance restated · $5,500 → $6,000 |
|---|---|

Both figures, so you can see what it was as well as what it became.
Most accounts never show this block at all — a synced account is restated only by a reconcile, and
a hand-kept one only when its owner counts.

## On a phone

Everything on this page can be read on a phone. None of it can be set there.

The dashboard carries a **Budgets** card holding your three most-spent budgeted categories — what you spent, the ceiling and a bar for each — with the same two totals in the corner that a large screen prints at the top of its card: what you have spent in budgeted categories, and what those ceilings come to. Both count a ceiling with its sign: an envelope you took more back from than you assigned lowers the total rather than counting as nothing, and when the ceilings come to nothing above zero the corner is left empty, as the large screen leaves its answer out. There is no card menu, no hover panel and no drawer for a group's subcategories. There is no empty state either: with nothing budgeted the card is not drawn at all, so the **Set budgets…** dialog and the button that opens it have no route on a phone, and neither does the copilot, which does not run there. The bar changes color at 80% of the ceiling rather than at 90%.

The envelope board keeps its place under **Settings → Envelopes** on a phone rather than taking a tab of its own, and there it reports rather than works: three totals — budgeted, spent, available — over a table of category, budget and spent. Opening, Available and Target are not in the rows, and Ready to assign, the suggestion and the target field are not on the screen. Moving money between envelopes is a large-screen act.

Savings goals appear as the top three: a ring, the name, the balance against the target, and one word — **Reached**, **Behind**, **On track**, or a dash where the pace could not be measured. The same four states as the large screen, decided the same way: reaching the target wins over whatever the pace says.

**Settings → Manual accounts** shows each account's balance, its goal and a progress bar, and lets you delete an account. The goal is only shown there: setting or changing one, and its date, is on a larger screen.

## Where the money for them comes from

Envelopes divide up income. [Safe to spend](safe-to-spend.md) answers a different question — what is left in the account once the bills that are already coming are set aside. The two do not have to agree, and when they disagree it is usually because a bill is due that no envelope was filled for.
