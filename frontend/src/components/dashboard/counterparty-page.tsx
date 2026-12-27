"use client";

import { Suspense } from "react";
import { useRouter } from "next/navigation";
import { ArrowLeft, Store } from "lucide-react";

import { TransactionTable } from "@/components/dashboard/transaction-table";
import { AFTER_PAGE_HEAD, PageHead } from "@/components/ui/page-head";
import { CardTile } from "@/components/ui/card-header";
import { useCategoryName, useCounterpartyOverview } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { stroke16 } from "@/lib/icon-stroke";
import { cn, formatDate, formatEur } from "@/lib/utils";
import type { CounterpartyOverview } from "@/lib/types";

/**
 * One page per counterparty (#1082, F52): what you paid them, what they paid you, how often, where
 * it went, and the rows themselves.
 *
 * THE PARTS EXISTED IN FOUR PLACES — the row menu's "every transaction from …", the copilot's
 * answer, the builder's top-merchants block, the dashboard's income ranking — and no page put them
 * together. This one draws the figures `GET /counterparties/{name}` computes and mounts the
 * ordinary transaction list under them, filtered on the same name: the list IS the "last payments",
 * with every filter and action the reader already knows, rather than a second list of its own.
 *
 * THE FIGURES ARE THE SERVER'S. Nothing here adds two amounts: a total the server withheld (a
 * currency without a rate) reads as an em-dash, and the line under the head says which currency.
 */
function CounterpartyScreen({ name }: { name: string }) {
  const t = useT();
  const router = useRouter();
  const catName = useCategoryName();
  const overview = useCounterpartyOverview(name);

  const head = (
    <PageHead
      eyebrow={
        /* The reader's own name heads the page when the rows carry one (#1234); the bank's text
           moves up into the eyebrow, because it is still what the page is grouped on. */
        overview.data?.label ? (overview.data.name ?? name) : t("counterparty.eyebrow")
      }
      title={overview.data?.label ?? overview.data?.name ?? name}
      action={
        /* A link opened in a fresh window has nothing behind it, and `back()` did nothing there
           (#2169): it leads to the transactions instead, the phone settings' shape (#2158). */
        <button
          type="button"
          onClick={() =>
            window.history.length > 1 ? router.back() : router.replace("/transactions")
          }
          className="head-control inline-flex items-center gap-[6px] rounded-pill border border-ctl-line bg-ctl-bg px-3 text-[13px] font-semibold text-text-primary hover:border-border-strong"
        >
          <ArrowLeft size={13} strokeWidth={stroke16(1.3)} />
          {t("common.back")}
        </button>
      }
    />
  );

  if (overview.isError || overview.data === null) {
    return (
      <div>
        {head}
        <p
          className={cn(AFTER_PAGE_HEAD, "text-[13px] text-text-muted")}
          data-counterparty-empty=""
        >
          {t("counterparty.noRows", { name })}
        </p>
      </div>
    );
  }

  return (
    <div>
      {head}
      <div className={cn(AFTER_PAGE_HEAD, "flex flex-col gap-[14px]")}>
        <Figures overview={overview.data ?? undefined} catName={catName} />
        <TransactionTable drilldownCounterparty={name} />
      </div>
    </div>
  );
}

function Figures({
  overview,
  catName,
}: {
  overview: CounterpartyOverview | undefined;
  catName: (id: string, fallback: string) => string;
}) {
  const t = useT();
  const monthLabel = (key: string) =>
    new Intl.DateTimeFormat(getActiveBcp47(), { month: "short" }).format(
      new Date(Number(key.slice(0, 4)), Number(key.slice(5, 7)) - 1, 1),
    );
  const months = overview?.months ?? [];
  // The tallest single figure sets the scale — a comparison, never a sum: this page adds nothing.
  const peak = Math.max(0, ...months.flatMap((m) => [m.paid ?? 0, m.received ?? 0]));
  /* THE FOURTH FIGURE IS A NAME (her answer of 21 September 2026): the category most rows were
     filed under, in row ink — the one of the four that is no number, so no serif and no tabular
     figures. Without a clear majority (no category above half the rows) it is the top one with
     its share, "Groceries · 4 of 11", so the word "mostly" is never a claim the count does not
     make. The share is two counts the server already sent; nothing here adds money up. */
  const topShare = overview?.categories[0] ?? null;
  const topName =
    overview?.top_category_id && overview.top_category_name
      ? catName(overview.top_category_id, overview.top_category_name)
      : overview?.top_category_id === null && overview.categories.length > 0
        ? t("transactions.noCategory")
        : null;
  const majority =
    !!overview && !!topShare && topShare.transaction_count * 2 > overview.transaction_count;
  const topCategory =
    topName === null
      ? null
      : majority || !topShare
        ? topName
        : t("counterparty.topShare", {
            name: topName,
            count: topShare.transaction_count,
            total: overview?.transaction_count ?? 0,
          });

  return (
    <section className="card flex flex-col gap-[15px]" data-counterparty-figures="">
      <div className="flex items-center gap-[10px]">
        <CardTile icon={Store} />
        <div className="min-w-0">
          <p className="font-serif text-[17px] leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
            {t("counterparty.figuresTitle")}
          </p>
          <p className="mt-[2px] text-[11.5px] leading-[normal] text-text-muted">
            {overview
              ? overview.first_date && overview.last_date
                ? t("counterparty.span", {
                    count: overview.transaction_count,
                    from: formatDate(overview.first_date),
                    to: formatDate(overview.last_date),
                  })
                : t("counterparty.count", { count: overview.transaction_count })
              : "—"}
            {overview?.iban ? ` · ${overview.iban}` : ""}
          </p>
        </div>
      </div>

      {/* THE FOUR FIGURES, as the gauges are drawn: label above, figure below, no cents on a sum.
          ALWAYS ALL — and they say so (her answer of 21 September 2026): the list under them can
          be narrowed to a period, these cannot, and without the word a reader sees "€ 3.480 paid"
          above a list that filters September and takes the head for wrong. */}
      <p className="label-micro" data-counterparty-scope="">
        {t("counterparty.allTransactions")}
      </p>
      <div className="grid grid-cols-2 gap-[14px] sm:grid-cols-4">
        <Figure
          label={t("counterparty.paid")}
          value={formatEur(overview ? overview.paid_total : null, "sum")}
          tone="text-expense"
        />
        <Figure
          label={t("counterparty.received")}
          value={formatEur(overview ? overview.received_total : null, "sum")}
          tone="text-income"
        />
        <Figure
          label={t("counterparty.transactions")}
          value={overview ? String(overview.transaction_count) : "—"}
        />
        <Figure label={t("counterparty.topCategory")} value={topCategory ?? "—"} plain />
      </div>
      {overview && overview.unconvertible_currencies.length > 0 && (
        <p className="text-[11.5px] text-text-muted" data-counterparty-withheld="">
          {t("counterparty.withheld", { currencies: overview.unconvertible_currencies.join(", ") })}
        </p>
      )}

      {/* TWELVE MONTHS, oldest first: paid in expense ink beside received in income ink, each
          scaled to the tallest single figure. A month the server withheld draws a hairline. */}
      {months.length > 0 && (
        <div>
          <p className="label-micro mb-[8px]">
            {t("counterparty.lastMonths", { count: months.length })}
          </p>
          <ol className="flex items-end gap-[6px]" data-counterparty-months="">
            {months.map((m) => {
              const withheld = m.paid === null || m.received === null;
              const bar = (value: number | null) =>
                peak > 0 && value !== null ? Math.round((value / peak) * 56) : 0;
              return (
                <li
                  key={m.month}
                  className="flex min-w-0 flex-1 flex-col items-center gap-[4px]"
                  title={
                    withheld
                      ? t("counterparty.monthWithheld", { month: monthLabel(m.month) })
                      : t("counterparty.monthTitle", {
                          month: monthLabel(m.month),
                          paid: formatEur(m.paid, "row"),
                          received: formatEur(m.received, "row"),
                          count: m.transaction_count,
                        })
                  }
                >
                  <div className="flex h-[56px] w-full items-end justify-center gap-[2px]">
                    {withheld ? (
                      <div className="h-px w-[70%] max-w-[22px] bg-border-soft" />
                    ) : (
                      <>
                        <div
                          className="w-[35%] max-w-[10px] rounded-t-[2px] bg-expense"
                          style={{ height: bar(m.paid) }}
                        />
                        <div
                          className="w-[35%] max-w-[10px] rounded-t-[2px] bg-income"
                          style={{ height: bar(m.received) }}
                        />
                      </>
                    )}
                  </div>
                  <span className="label-micro truncate">{monthLabel(m.month)}</span>
                </li>
              );
            })}
          </ol>
        </div>
      )}

      {overview && overview.categories.length > 1 && (
        <div>
          <p className="label-micro mb-[6px]">{t("counterparty.categories")}</p>
          <ul className="flex flex-col gap-[4px]" data-counterparty-categories="">
            {overview.categories.map((share) => (
              <li
                key={share.category_id ?? "none"}
                className="flex items-baseline justify-between gap-[10px] text-[13px]"
              >
                <span className="min-w-0 truncate text-text-primary">
                  {share.category_id
                    ? catName(share.category_id, share.category_name ?? share.category_id)
                    : t("transactions.noCategory")}
                  <span className="ml-[6px] text-[11.5px] text-text-muted">
                    {t("counterparty.count", { count: share.transaction_count })}
                  </span>
                </span>
                <span className="num text-[13px] text-text-secondary">
                  {formatEur(share.amount, "row")}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

function Figure({
  label,
  value,
  tone,
  plain,
}: {
  label: string;
  value: string;
  tone?: string;
  /** A name, not a number: row ink at row size, no serif, no tabular figures (her fourth figure). */
  plain?: boolean;
}) {
  return (
    <div className="flex flex-col gap-[6px]">
      <span className="label-micro">{label}</span>
      <span
        className={cn(
          plain
            ? "text-[13px] leading-[1.35] text-text-primary"
            : "num text-[23px] leading-none whitespace-nowrap",
          !plain && (tone ?? "text-text-primary"),
        )}
        data-figure-plain={plain ? "" : undefined}
      >
        {value}
      </span>
    </div>
  );
}

export function CounterpartyPage({ name }: { name: string }) {
  return (
    <Suspense>
      <CounterpartyScreen name={name} />
    </Suspense>
  );
}
