"use client";

import { useMemo, useState } from "react";

import { useConfirm } from "@/components/ui/confirm-dialog";
import { AFTER_PAGE_HEAD, PageHead } from "@/components/ui/page-head";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  useCategories,
  useCategoryName,
  useNewTesterSample,
  useSetTesterChoice,
  useTesterSample,
} from "@/hooks/use-api";
import { api } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import type { CategoryRead, TesterRow } from "@/lib/types";
import { cn, formatDate, formatMoney } from "@/lib/utils";

/** The tester's own answer that a row cannot be told: a choice, never the same as no choice. */
const DONT_KNOW = "dont_know";

type Family = { head: CategoryRead; children: CategoryRead[] };

/**
 * The tester's label screen (#1563) and the two files beside it (#1562). Reached by its address
 * alone — no menu links here — and behind the login like every screen.
 *
 * BLIND. The rows carry nothing of what Balance chose (the server sends no field for it), and every
 * row's list is the same: the categories, heads with their children under them, and "I don't
 * know" first. It opens on "Choose a category", and a choice is sent the moment it is made.
 *
 * The phone gets nothing of its own: its shell draws this page as it is, one row under the other.
 */
export function TesterPage() {
  const t = useT();
  const confirm = useConfirm();
  const sample = useTesterSample();
  const newSample = useNewTesterSample();
  const categories = useCategories();
  // Every row whose save failed, not only the last one: a save on another row clears nothing here.
  const [failed, setFailed] = useState<ReadonlySet<string>>(new Set());

  const families = useMemo<Family[]>(() => {
    const live = (categories.data ?? []).filter(
      (c) => !c.is_archived && c.id !== "cat_uncategorized",
    );
    const ids = new Set(live.map((c) => c.id));
    return live
      .filter((c) => !c.parent_id || !ids.has(c.parent_id))
      .map((head) => ({ head, children: live.filter((c) => c.parent_id === head.id) }));
  }, [categories.data]);

  const rows = sample.data?.rows ?? [];
  const answered = sample.data?.answered ?? 0;

  const drawAgain = async () => {
    if (answered > 0) {
      const ok = await confirm({
        title: t("tester.newSampleTitle"),
        message: t("tester.newSampleMessage", { count: answered }),
        confirmLabel: t("tester.newSample"),
      });
      if (!ok) return;
    }
    newSample.mutate();
  };

  return (
    <div className="mx-auto flex w-full max-w-[964px] flex-col">
      <PageHead title={t("tester.title")} sub={t("tester.lead")} />
      <div className={cn(AFTER_PAGE_HEAD, "flex flex-col gap-4")}>
        <section className="card flex flex-col gap-3 px-[24px] py-[20px]">
          <p className="text-[13px] leading-[1.5] text-text-secondary">{t("tester.howItWorks")}</p>
          <p className="text-[13px] tabular-nums text-text-primary">
            {t("tester.progress", { answered, total: rows.length })}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <a href={api.tester.labelsUrl()} className="btn-primary text-[13px]">
              {t("tester.writeOut")}
            </a>
            <a href={api.tester.exportUrl()} className="btn-ghost text-[13px]">
              {t("tester.export")}
            </a>
            <button
              type="button"
              className="btn-ghost text-[13px]"
              disabled={newSample.isPending}
              onClick={() => void drawAgain()}
            >
              {t("tester.newSample")}
            </button>
          </div>
          <p className="text-[11.5px] leading-[1.5] text-text-muted">{t("tester.reviewNote")}</p>
        </section>

        {!sample.data ? (
          <div className="card h-48 animate-pulse" />
        ) : rows.length === 0 ? (
          <p className="card px-[24px] py-[20px] text-[13px] text-text-secondary">
            {t("tester.empty")}
          </p>
        ) : (
          <ul className="card flex flex-col px-[24px] py-[4px]">
            {rows.map((row) => (
              <LabelRow
                key={row.id}
                row={row}
                families={families}
                failed={failed.has(row.id)}
                onSaved={() =>
                  setFailed((ids) => {
                    const next = new Set(ids);
                    next.delete(row.id);
                    return next;
                  })
                }
                onFailed={() => setFailed((ids) => new Set(ids).add(row.id))}
              />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}

function LabelRow({
  row,
  families,
  failed,
  onSaved,
  onFailed,
}: {
  row: TesterRow;
  families: Family[];
  failed: boolean;
  onSaved: () => void;
  onFailed: () => void;
}) {
  const t = useT();
  const nameOf = useCategoryName();
  const choose = useSetTesterChoice();
  const catName = (category: CategoryRead) => nameOf(category.id, category.name);

  return (
    <li
      data-tester-row={row.id}
      className="grid grid-cols-1 gap-2 border-b border-border-soft py-3 last:border-b-0 md:grid-cols-[84px_minmax(0,1fr)_136px_240px] md:items-start md:gap-4"
    >
      <span className="text-[13px] tabular-nums text-text-muted">
        {formatDate(row.date, "row")}
      </span>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="text-[13px] font-semibold text-text-primary [overflow-wrap:anywhere]">
          {row.merchant || "\u2014"}
        </span>
        {row.description ? (
          <span className="text-[11.5px] leading-[1.4] text-text-muted [overflow-wrap:anywhere]">
            {row.description}
          </span>
        ) : null}
      </span>
      <span className="flex flex-col md:items-end">
        <span className="text-[13px] tabular-nums text-text-primary">
          {formatMoney(row.amount, row.currency)}
        </span>
        <span className="text-[11.5px] text-text-muted">
          {row.direction === "in" ? t("counterparty.received") : t("counterparty.paid")}
        </span>
      </span>
      <span className="flex flex-col gap-1">
        <Select
          value={row.choice ?? ""}
          onValueChange={(choice) =>
            choose.mutate({ id: row.id, choice }, { onSuccess: onSaved, onError: onFailed })
          }
        >
          <SelectTrigger
            className="h-9 text-[13px]"
            aria-label={t("tester.chooseFor", { merchant: row.merchant || row.description })}
            aria-describedby={failed ? `${row.id}-not-saved` : undefined}
          >
            <SelectValue placeholder={t("categorize.pickerTitle")} />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={DONT_KNOW}>{t("questions.dontKnow")}</SelectItem>
            {families.map(({ head, children }) =>
              children.length === 0 ? (
                <SelectItem key={head.id} value={head.id}>
                  {catName(head)}
                </SelectItem>
              ) : (
                <SelectGroup key={head.id}>
                  <SelectLabel>{catName(head)}</SelectLabel>
                  <SelectItem value={head.id}>{catName(head)}</SelectItem>
                  {children.map((child) => (
                    <SelectItem key={child.id} value={child.id}>
                      {catName(child)}
                    </SelectItem>
                  ))}
                </SelectGroup>
              ),
            )}
          </SelectContent>
        </Select>
        {failed ? (
          <span id={`${row.id}-not-saved`} role="alert" className="text-[11.5px] text-warn">
            {t("tester.notSaved")}
          </span>
        ) : null}
      </span>
    </li>
  );
}
