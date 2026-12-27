<!-- help
group: transactions
order: 33
summary: Insights — one month against what is normal for you, every year of your spending in one table, how your spending shifts between two years, and money in and out over twelve months.
keywords: insights, normal, what stood out, findings, over the years, all at once, where your money goes, how it shifts, prices, inflation, savings rate, net worth, in and out, trip
-->

# Insights

Insights reads your spending over time. It opens on the running month and sets it against what is normal for you; below that it goes back through every year your ledger holds. It lives on a large screen: the three-bar icon in the header opens it.

Every figure on the page is the dashboard's cash flow. A transfer between two of your own accounts is not spending, and a category you excluded from the cash flow stays out, on every section. Balance works each figure out once, on the server; the page only draws it.

## The month and the comparison {#the-month}

<!-- src: backend/app/services/insights_page.py sym: build_month -->

The head of the page names one month, and the arrows step through them. The arrows start once three whole months of your ledger lie before the shown one: before that there is nothing to compare with.

Beside the month you choose what to set it against: the month before, the same month a year earlier, or **normal**. Your normal is the average of up to twelve months before the one shown, as far as your ledger reaches, and it needs three of them. In the running month every figure counts to today, and so does what it is compared with — September to the 15th against August to the 15th, not against the whole of August.

## What stood out {#what-stood-out}

<!-- src: backend/app/services/insights_page.py sym: build_month -->

Up to three findings, each a category and a figure: the one that lay furthest above its normal by amount, the one furthest below, and a category that has run above its own normal for several months in a row. A finding opens its category in Over the years.

With *Insights with AI* switched on in Settings, each finding has a *Why?* that asks the assistant for a sentence about it. Without it the findings are the same; only the question is gone.

## Over the years {#over-the-years}

<!-- src: frontend/src/components/insights/years.tsx sym: YearsChart -->

A row of six categories stands above the chart. It starts as the six largest of the running month; a category you pick from **All** takes the place of the one that is open, and the row is remembered for you on every device.

The chart lays each year over the one before it, January to December. The shown year is drawn in full ink, the year before and the one before that fainter; only the running year stops, at this month. The gray band is the middle half of your normal months, and the dotted line marks the shown month. A trip abroad that the category paid for is named above its own month, in any of the three years drawn.

**The thin lines** are every earlier year in which the category spent something, drawn behind the three marked years. They are in the prices of the shown year: a month from 2015 is multiplied by how much prices have risen since, so a year is compared by what it bought, not by its old amounts. Point at one and it lights up, its year joins the labels on the right, and the tooltip gives its amount. The sentence under the chart says how many years there are and from when.

**All at once** shows every month of your ledger at once: a row per category and a square per month, shaded against that month's own normal. The names stay put and the squares scroll; it opens at now. The years above the squares show where you are, and a year jumps back to its January. Pointing at a square fades everything but its row and column and tells you the month, the amount, how far it lay from its normal and what the same month cost a year before. Clicking it opens that category and month in the chart. The rows are ordered by what each category cost last year, and the months before a category first spent anything stay empty: they are not months in which nothing was spent.

## Where your money goes {#where-your-money-goes}

<!-- src: backend/app/services/insights_years.py sym: build_years -->

A table of every expense category by year. It shows three views:

| View | Each cell is |
|---|---|
| **Per year** | what the category cost that year, in the base currency |
| **Per month** | what it cost in each month of one year, in the base currency |
| **Of your income** | its share of that year's income, in percent |

The seven categories that cost most in the last full year have a row each; the rest are summed in **Other**, and the link under the table lists every category. Eight years are in view: the arrows step seven years at a time, so the first year of one view is the last of the next. **Per month** steps through single years instead.

**The color compares a cell with its own row.** Per year and of your income, a cell is set against the average of the same category over the full years in view; per month, against the same month in the three years before. Within 3% a cell has no color; beyond that it takes one of two steps up or down, the second past 12%. The comparison is always made in the prices of now — so a year does not look expensive only because prices rose — whatever the figures show.

:::figure one-row-against-its-own-average

A year counts as full once it has ended and your ledger reached its 1 January. A ledger that began in June has a first year that is part of a year, and it is treated like the running one: drawn muted, never colored, left out of every average, with the month it began under its heading. The running year is drawn muted and never colored, and so is the running month. A dash means nothing was spent. With fewer than two full years nothing is colored, and the sentence under the table says so.

*In prices of 2026* changes the figures you see into today's prices; it does not change the colors, which were in today's prices all along. When the price index has not reached this month yet, the button names its last month instead, *In prices of August 2026*. It is off for **Of your income**, because a share does not change with prices. The small line at the end of each row is the category over every full year, the part in view drawn darker.

Under the table: **Out**, **In**, **Kept**, and the **Savings rate** — what was left as a share of what came in — per year or per month.

## How it shifts {#how-it-shifts}

<!-- src: backend/app/services/insights_years.py sym: build_slope -->

Each category's share of everything spent, in two years, joined by a line: which way your spending has moved. The share is of that year's spending as [Category trends](money-in-and-out.md#card-category-trend) adds it up: Uncategorized included, a transaction without any category left out. It opens on the first full year in view of the table and the last full year; click a year heading in the table to move the nearer end to it, or the end it lies beyond. The two chosen years carry a dot in the table. A first year that began part-way is never chosen for you, but you can click it; the sentence under the title then says from which month it counts, as it says up to which month the running year does. Pointing at a category in either place lights it in both.

The sentence under the slope names the category that grew the most and the one that shrank the most, over every category, not only the lines drawn.

## In and out, and net worth {#in-and-out}

**In and out** draws twelve months of income and spending, ending at the shown month; the area between the lines is what was left, and a month that fell short is shaded ochre. **Net worth** is the last value of each month, and the running month's figure as of today. Net worth is never converted to another year's prices.

## Prices of another year {#prices}

<!-- src: backend/app/services/price_index.py sym: factor -->

The prices come from the consumer price index that ships with Balance for the country of your installation: CBS for the Netherlands, the BLS for the United States, the ONS for the United Kingdom, Statistics Canada for Canada, and Eurostat for the other European countries. In the table of Where your money goes, an amount is multiplied by the latest month's index over the average index of its own year; only the thin lines of Over the years take the ratio of two years' averages. A month the index has not reached yet takes its last value, and the price button names that month when you point at it. Where Balance has no index for your country, the figures stay as they were spent, the price button is off, and the sentence under Over the years says the thin lines are as spent.

## Your own reports {#builder}

The link at the foot of the page opens the report builder, where you make reports of your own out of blocks. The table from Where your money goes is one of those blocks, drawn from the same figures, in the view you choose. See [Reports](reports.md).
