"use client";

import { useEffect, useState } from "react";
import { BrainCircuit, ChevronRight } from "lucide-react";
import Link from "next/link";
import {
  useCategorizationMetrics,
  useStartTask,
  useTask,
  useInvalidateAfterTask,
} from "@/hooks/use-api";
import { cn, formatCount } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useAuth } from "@/lib/auth/context";
import { useConfirm } from "@/components/ui/confirm-dialog";
import type { TaskRead } from "@/lib/types";
import { SectionCard } from "../section-card";
import { SettingRow, SettingRows } from "../settings-row";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingsHelp } from "../settings-help";
import { ModelProposalsRow } from "../model-proposals-row";

/* HER ANSWER ON #1291 (21 September 2026, `ANTWOORD-categorisering-overzicht-21-september.md`):
   one sentence, one bar. "Balance sorted 1,164 of your 1,238 transactions by itself" in serif 30
   — counts, never a percentage, because a percentage is a figure about the engine and two counts
   are a figure about the reader's rows. One 10px track with the micro labels SORTED and WAITING
   FOR YOU, and under a soft line the waiting count with the ink button Categorize beside it. The
   six bars that split what Balance knew from what it learned are gone: that is a question about
   the engine, and no button belongs to it.

   ZERO DRAWS THE BAR; NOTHING TO MEASURE DOES NOT. An empty track with its hairline is what tells
   a zero from a broken bar. With no transactions at all and an engine that has never run there is
   no bar, no foot and no button — only the sentence that says there is nothing to sort yet.

   Then, in her order: your rules (a row with a count), Re-sort (a plain maintenance row with its
   progress under it, no dialog — it can be run again), a dividing line, and Start over — the last
   thing on the page, the danger in the word and in the count, never in a red box.

   START OVER IS ONE COLLAPSED ROW OVER TWO, her answer of 22 September 2026. Both ways of
   clearing live under it — forget what it learned (level 1 of #1289) and clear all filing (level
   2) — and the collapse IS the ranking treatment: *"gevaar is bereikbaar, niet prominent"*. It
   opens closed every time, because a disclosure that remembers it was open is not a step any
   more. And with nothing to measure it is not there at all: there is nothing to clear. */

function ProgressBar({ done, total }: { done: number; total: number }) {
  const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
  return (
    <div className="h-[6px] w-full overflow-hidden rounded-full bg-bg-elevated shadow-[inset_0_0_0_1px_var(--hair)]">
      <div className="h-full rounded-full bg-accent" style={{ width: `${pct}%` }} />
    </div>
  );
}

/** A maintenance row: name, one line, an outlined button — and while it runs, the line becomes the
 *  count and a 6px bar drops under the row; when it is over, the line says what it did. */
function TaskRow({
  label,
  line,
  button,
  task,
  disabled,
  onStart,
  resultLine,
  failedLine,
  border,
}: {
  label: string;
  line: string;
  button: string;
  task: TaskRead | undefined;
  disabled: boolean;
  onStart: () => void;
  resultLine: (result: Record<string, number>) => string;
  failedLine: string;
  border?: "strong";
}) {
  const t = useT();
  const running = task?.status === "running";
  const counted = running && task.total !== null && task.total > 0;
  let hint: string = line;
  if (running) {
    hint = counted
      ? t("settingsGovernance.resortProgress", {
          done: formatCount(task.done),
          total: formatCount(task.total as number),
        })
      : task.phase
        ? t(`settings.tasks.phase_${task.phase}` as never)
        : t("settings.tasks.working");
  } else if (task?.status === "done") {
    hint = resultLine(task.result);
  } else if (task?.status === "error") {
    hint = `${failedLine} ${task.error ?? ""}`.trim();
  }
  return (
    <SettingRow
      label={label}
      hint={<span className={cn(task?.status === "error" && "text-danger")}>{hint}</span>}
      control={
        <button
          type="button"
          onClick={onStart}
          disabled={disabled}
          className={cn(
            "btn-ghost text-[13px]",
            border === "strong" && "border-border-strong",
            running && "is-waiting",
          )}
        >
          {running ? t("settingsGovernance.resortBusy") : button}
        </button>
      }
    >
      {counted ? <ProgressBar done={task.done} total={task.total as number} /> : null}
    </SettingRow>
  );
}

export function CategorizationGovernanceSection() {
  const t = useT();
  const confirm = useConfirm();
  const startTask = useStartTask();
  const recategorizeTask = useTask("recategorize");
  const forgetTask = useTask("reset_learning");
  const startOverTask = useTask("reset_all");
  /* NO COPY IN THE DEMO, SO NO PROMISE OF ONE (#2121): its task runs with `copy_first` off. */
  const { status: authStatus } = useAuth();
  const copyFirst = authStatus?.demo_instance ? "" : ` ${t("settingsGovernance.copyFirst")}`;
  const anyRunning =
    startTask.isPending ||
    [recategorizeTask, forgetTask, startOverTask].some((task) => task?.status === "running");

  /* WHAT THE JOB CHANGED, INVALIDATED ONCE — never on every poll. Any of the three rewrites
     categories across the whole ledger, so the dashboard and the lists are stale afterwards. */
  const invalidateAfterTask = useInvalidateAfterTask();
  const finishedAt = [recategorizeTask, forgetTask, startOverTask]
    .map((task) => (task?.status === "done" ? task.finished_at : null))
    .filter(Boolean)
    .sort()
    .pop();
  useEffect(() => {
    if (finishedAt) invalidateAfterTask();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [finishedAt]);

  /* CLOSED ON ARRIVAL, EVERY TIME — her wording: *"De stand wordt niet onthouden."* So this is
     component state and deliberately not `localStorage`: the extra click is the whole of the
     ranking treatment, and remembering it away would give the danger back its prominence. */
  const [startOverOpen, setStartOverOpen] = useState(false);

  const metricsQuery = useCategorizationMetrics(30);
  const overview = metricsQuery.data?.overview;
  // HER BOUNDARY: zero once the denominator exists — one transaction is enough. Nothing to measure
  // only with a denominator of zero AND an engine that never ran.
  const nothingToMeasure = !!overview && overview.transactions === 0 && !overview.engine_ran;
  const sorted = overview?.sorted_by_balance ?? 0;
  const total = overview?.transactions ?? 0;
  const fillPct = total > 0 ? Math.round((sorted / total) * 100) : 0;

  useSettingsTopicState(
    overview && !nothingToMeasure
      ? { value: formatCount(sorted), line: t("settingsGovernance.stateAutoSorted") }
      : null,
  );

  /* START OVER (#1289): a backup, a question that names the count, then the work — in the dialog
     the other destructive actions use. Her R14: the danger is in the word and in the number, and
     the confirming button carries the number too. */
  async function startOver() {
    if (!overview) return;
    const ok = await confirm({
      title: t("settingsGovernance.resetDialogTitle"),
      message:
        t("settingsGovernance.resetDialogBody", {
          total: formatCount(overview.transactions + overview.hand_filed),
          hand: formatCount(overview.hand_filed),
        }) + copyFirst,
      confirmLabel: t("settingsGovernance.resetDialogConfirm", {
        total: formatCount(overview.transactions + overview.hand_filed),
      }),
      tone: "danger",
    });
    if (ok) startTask.mutate("reset_all");
  }
  async function forget() {
    if (!overview) return;
    const ok = await confirm({
      title: t("settingsGovernance.forgetDialogTitle"),
      message:
        t("settingsGovernance.forgetDialogBody", { count: formatCount(overview.learned) }) +
        copyFirst,
      confirmLabel: t("settingsGovernance.forgetDialogConfirm", {
        count: formatCount(overview.learned),
      }),
      tone: "danger",
    });
    if (ok) startTask.mutate("reset_learning");
  }

  const rulesLine = !overview
    ? ""
    : overview.rules === 0
      ? t("settingsGovernance.rulesLine_zero")
      : overview.rules === 1
        ? t("settingsGovernance.rulesLine_one")
        : t("settingsGovernance.rulesLine", { count: formatCount(overview.rules) });

  return (
    <SectionCard
      help={<SettingsHelp topic="categorization" />}
      icon={BrainCircuit}
      title={t("settingsGovernance.title")}
      description={t("settingsGovernance.description")}
    >
      {/* THE SENTENCE AND THE BAR — her §1 and §2. */}
      {overview && (
        <div className="mb-[18px]">
          <p className="max-w-[640px] font-serif text-[30px] leading-[1.15] text-text-primary">
            {nothingToMeasure
              ? t("settingsGovernance.overviewEmpty")
              : sorted === 0
                ? t("settingsGovernance.overviewSentenceNone", { total: formatCount(total) })
                : t("settingsGovernance.overviewSentence", {
                    n: formatCount(sorted),
                    total: formatCount(total),
                  })}
          </p>
          {nothingToMeasure ? (
            <p className="mt-2 text-[11.5px] leading-[1.45] text-text-muted">
              {t("settingsGovernance.overviewEmptyHint")}
            </p>
          ) : (
            <>
              {/* One track, 10px, the hairline inset so an empty track is visibly a track. */}
              <div className="mt-4 h-[10px] w-full overflow-hidden rounded-full bg-bg-elevated shadow-[inset_0_0_0_1px_var(--hair)]">
                <div className="h-full rounded-full bg-accent" style={{ width: `${fillPct}%` }} />
              </div>
              <div className="mt-1.5 flex justify-between">
                <span className="label-micro">{t("settingsGovernance.barSorted")}</span>
                <span className="label-micro">{t("settingsGovernance.barWaiting")}</span>
              </div>
              <div className="mt-3 flex flex-col gap-3 border-t border-border-soft pt-3 sm:flex-row sm:items-center sm:justify-between">
                <p className="text-[13px] text-text-secondary">
                  <span className="font-semibold text-text-primary">
                    {formatCount(overview.waiting)}
                  </span>{" "}
                  {t("settingsGovernance.waitingLineTail")}
                </p>
                {/* One of the question screen's three doors (#1310, her answer §1). */}
                <Link href="/questions" className="btn-primary text-[13px]">
                  {t("header.categorize")}
                </Link>
              </div>
            </>
          )}
        </div>
      )}

      {/* YOUR RULES, RE-SORT — her §3 and §4, rows in the stack. */}
      <SettingRows>
        <SettingRow
          label={t("settingsGovernance.rulesTitle")}
          hint={rulesLine}
          control={
            <Link href="/settings/rules" className="btn-ghost text-[13px]">
              {t("settingsGovernance.rulesButton")}
            </Link>
          }
        />
        <ModelProposalsRow />
        <TaskRow
          label={t("settingsGovernance.simpleRecategorize")}
          line={t("settingsGovernance.simpleRecategorizeHint")}
          button={t("settingsGovernance.simpleRecategorize")}
          task={recategorizeTask}
          disabled={anyRunning}
          onStart={() => startTask.mutate("recategorize")}
          resultLine={(result) =>
            t("settings.tasks.result_recategorize", {
              memory_rows_touched: formatCount(result.memory_rows_touched ?? 0),
              matched: formatCount(result.matched ?? 0),
              recategorized: formatCount(result.recategorized ?? 0),
            })
          }
          failedLine={t("settings.tasks.failed_recategorize")}
        />
      </SettingRows>

      {/* START OVER — behind a line, collapsed, the last thing on the page; gone when there is
        nothing to clear. */}
      {overview && !nothingToMeasure ? (
        <div className="mt-6 border-t border-border pt-2">
          <SettingRows>
            {/* THE ROW IS THE BUTTON — her answer of 22 September, and she reversed her own
                drawing to get here. A chevron on its own has no accessible name, and the fix for
                that is not a word beside it but a bigger button: the row itself is the control,
                "Start over" inside it is the name a screen reader says, and the chevron is
                decoration that tilts along. The hit area is the full width instead of 44x44.

                Every other maintenance row on this page has a button on the right that says what
                it does; this row IS that button, so its name sits on the left where the other
                rows carry theirs. */}
            <button
              type="button"
              onClick={() => setStartOverOpen((open) => !open)}
              aria-expanded={startOverOpen}
              aria-controls="start-over-rows"
              className="group w-full p-5 text-left transition-colors hover:bg-bg-elevated/40"
            >
              <span className="flex items-center justify-between gap-6">
                <span className="min-w-0">
                  <span className="block text-sm text-text-primary">
                    {t("settingsGovernance.startOverTitle")}
                  </span>
                  <span className="mt-0.5 block text-[11.5px] leading-[1.45] text-text-muted">
                    {t("settingsGovernance.startOverLine")}
                  </span>
                </span>
                <ChevronRight
                  size={15}
                  aria-hidden="true"
                  className={cn(
                    /* Her wording: the same 240ms the drawer uses. That rung has a name —
                       `--t-lade` — and the ladder wants the name, not the number. */
                    "flex-none text-text-muted transition-transform duration-[var(--t-lade)]",
                    startOverOpen && "rotate-90",
                  )}
                />
              </span>
            </button>
            {/* NOT `hidden`, NOT `max-height: 0` — off the page entirely while it is closed. A
              destructive control that is in the document and merely invisible is still reachable
              by a keyboard tab and by a find-in-page, which is the opposite of what the extra
              click is for. */}
            {startOverOpen ? (
              <div id="start-over-rows" className="contents">
                <TaskRow
                  label={t("settingsGovernance.forgetTitle")}
                  /* No count in the line any more — her wording says what stays, not how much
                     goes. The number moved to the dialog and to the confirming button, which is
                     where her §6 puts it: the size of what you are throwing away, at the moment
                     you throw it. */
                  line={t("settingsGovernance.forgetLine")}
                  button={t("settingsGovernance.forgetButton")}
                  task={forgetTask}
                  disabled={anyRunning}
                  onStart={() => void forget()}
                  resultLine={(result) =>
                    t("settings.tasks.result_reset_learning", {
                      aliases_removed: formatCount(result.aliases_removed ?? 0),
                      memory_removed: formatCount(result.memory_removed ?? 0),
                    })
                  }
                  failedLine={t("settings.tasks.failed_reset_learning")}
                  border="strong"
                />
                <TaskRow
                  label={t("settingsGovernance.resetTitle")}
                  line={t("settingsGovernance.resetLine") + copyFirst}
                  button={t("settingsGovernance.resetButton")}
                  task={startOverTask}
                  disabled={anyRunning}
                  onStart={() => void startOver()}
                  resultLine={(result) =>
                    t("settings.tasks.result_reset_all", {
                      rules_removed: formatCount(result.rules_removed ?? 0),
                      transactions_reset: formatCount(result.transactions_reset ?? 0),
                      matched: formatCount(result.matched ?? 0),
                      // What the matcher KEPT, beside what it newly found (#1300): a level-2 reset leaves
                      // the internal-transfer flags standing, so "0 found" beside 3,902 kept is the whole
                      // truth and "0 transfers matched" alone read as a failure.
                      transfers_kept: formatCount(result.transfers_kept ?? 0),
                      recategorized: formatCount(result.recategorized ?? 0),
                    })
                  }
                  failedLine={t("settings.tasks.failed_reset_all")}
                  border="strong"
                />
              </div>
            ) : null}
          </SettingRows>
        </div>
      ) : null}
    </SectionCard>
  );
}
