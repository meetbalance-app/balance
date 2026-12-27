"use client";

import { useEffect } from "react";
import { AnimatePresence, motion } from "framer-motion";
import { CheckCircle2, Loader2, RefreshCw, XCircle } from "lucide-react";
import { useOverlaySurfaceRef } from "@/components/ui/overlay-surface";
import { useCategories, useCategorizationExplain, useCategoryName } from "@/hooks/use-api";
import { cn, formatDate } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import type { DecisionTraceStep } from "@/lib/types";
import { panelIn, panelUit, vlak } from "@/lib/motion";

interface DecisionExplainDrawerProps {
  open: boolean;
  transactionId: string;
  /* THE ROW WAITS, AND THE DECISION DOES NOT SAY SO (#1313). The engine records an answer for
     every row and files it only where the step is trusted (#1310); a held row carries no source
     and sits in Uncategorised, while its decision still names the step that answered — which read
     here as a filing, "Hard rule". The row is what knows, so the caller says it. */
  waiting?: boolean;
  onClose: () => void;
}

/* ONE LABEL PER STAGE, IN THE READER'S WORDS (#1313). The drawer printed "Bank MCC code" for a
   stage the engine no longer runs and the raw name for three that it does. Where the list's
   source badge already has the word, the drawer says the same word; a stage this map does not
   know is "another step", never its internal name. */
const STAGE_KEYS: Record<string, string> = {
  internal_transfer: "decisionExplain.stage.internalTransfer",
  rule: "transactions.catSource.rule",
  memory: "decisionExplain.stage.memory",
  dictionary: "transactions.catSource.dictionary",
  description: "decisionExplain.stage.description",
  ml: "transactions.catSource.model",
  // The bank's own hints, under the one word the source badge gives them; `mcc` and `ob_hint`
  // survive only in decisions recorded before those stages went.
  txn_code: "transactions.catSource.bank",
  mcc: "transactions.catSource.bank",
  ob_hint: "transactions.catSource.bank",
  fallback: "decisionExplain.stage.fallback",
};

/* Why a step did not answer. A reason this map does not know says nothing, rather than its code
   with the underscores taken out. */
const REASON_KEYS: Record<string, string> = {
  no_rule_match: "decisionExplain.reason.noRule",
  no_counterparty_memory: "decisionExplain.reason.noMemory",
  no_dictionary_match: "decisionExplain.reason.noDictionary",
  no_description_hint: "decisionExplain.reason.noDescription",
  no_txn_code_hint: "decisionExplain.reason.noBankCode",
  no_mcc_hint: "decisionExplain.reason.noBankCode",
  no_ob_hint: "decisionExplain.reason.noBankCode",
  stage_not_evaluated: "decisionExplain.reason.notChecked",
  stage_disabled: "decisionExplain.reason.notChecked",
  payment_channel_without_party: "decisionExplain.reason.paymentService",
  no_ml_suggestions: "decisionExplain.reason.noModelAnswer",
  below_threshold: "decisionExplain.reason.belowThreshold",
  is_internal_transfer: "decisionExplain.reason.isTransfer",
  not_internal_transfer: "decisionExplain.reason.notTransfer",
};

function decisionKind(step: DecisionTraceStep): "match" | "suggestion" | "skipped" {
  if (!step.matched) {
    return "skipped";
  }
  if (step.source === "ml") {
    return "suggestion";
  }
  return "match";
}

function detailHintKey(step: DecisionTraceStep): string | null {
  const raw = step.detail;
  if (!raw || typeof raw !== "object") {
    return null;
  }
  // A rule's number is an id, nothing a reader can look up; one Balance ships is Balance's (#1925).
  if (typeof raw.rule_id === "number") {
    return typeof raw.shipped === "string"
      ? "decisionExplain.reason.shippedRuleMatched"
      : "decisionExplain.reason.ruleMatched";
  }
  return typeof raw.reason === "string" ? (REASON_KEYS[raw.reason] ?? null) : null;
}

export function DecisionExplainDrawer({
  open,
  transactionId,
  waiting = false,
  onClose,
}: DecisionExplainDrawerProps) {
  const t = useT();
  const explain = useCategorizationExplain(transactionId, open);
  const { data: categories } = useCategories();
  const catName = useCategoryName();
  const stageLabel = (stage: string) => t(STAGE_KEYS[stage] ?? "decisionExplain.stage.other");
  /* A category by its name in the reader's language: a custom one has no dictionary entry and
     answers with its own name, and an id nothing resolves is a dash — never the id itself. */
  const categoryLabel = (id: string | null) =>
    id ? catName(id, categories?.find((c) => c.id === id)?.name ?? "—") : "—";
  // The drawer panel is the surface a confirmation belongs on — see overlay-surface.ts.
  const surface = useOverlaySurfaceRef<HTMLElement>();

  /* A READING surface (category A): a click beside it closes, and so does Escape. It had the first
     and not the second — the only ways out were the cross and a click, so a keyboard reader was
     stuck in a panel that explains a decision. */
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !surface.isTopmost()) return;
      onClose();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [open, onClose, surface]);

  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={vlak}
            className="fixed inset-0 z-[var(--z-panel)] bg-[color:var(--scrim)]"
            /* pointerdown, not click: a click fires on the common ancestor of press and release, so
               a drag that starts in the panel and ends on the scrim closed it. */
            onPointerDown={onClose}
          />

          <motion.aside
            ref={surface.ref}
            initial={{ x: "100%" }}
            animate={{ x: 0 }}
            exit={{ x: "100%", transition: panelUit }}
            transition={panelIn}
            className="fixed right-0 top-0 z-[var(--z-panel-raised)] h-[100dvh] w-full max-w-xl border-l border-border bg-bg-base pt-[max(env(safe-area-inset-top),0px)] shadow-2xl"
          >
            <div className="flex h-full flex-col">
              <header className="flex items-center justify-between border-b border-border px-5 py-4">
                <h3 className="text-base font-semibold text-text-primary">
                  {t("decisionExplain.title")}
                </h3>
                <button
                  type="button"
                  onClick={onClose}
                  className="hidden rounded-input border border-border px-2 py-1 text-xs text-text-secondary hover:bg-bg-elevated sm:inline-flex"
                >
                  {t("common.close")}
                </button>
              </header>

              <div className="flex-1 overflow-y-auto p-5">
                {explain.isLoading && (
                  <div className="inline-flex items-center gap-1.5 text-sm text-text-muted">
                    <Loader2 size={14} className="animate-spin" />
                    {t("common.loading")}
                  </div>
                )}

                {explain.isError && (
                  <div className="space-y-2 rounded-input border border-expense/30 bg-expense-soft px-3 py-2 text-sm text-expense">
                    <p>{t("decisionExplain.loadError")}</p>
                    <button
                      type="button"
                      onClick={() => explain.refetch()}
                      className="inline-flex items-center gap-1 rounded-input border border-expense/40 px-2 py-1 text-xs hover:bg-bg-elevated"
                    >
                      <RefreshCw size={12} />
                      {t("common.retry")}
                    </button>
                  </div>
                )}

                {explain.data && (
                  <div className="space-y-4">
                    {(() => {
                      const selected =
                        explain.data.stage_trace.find((step) => step.matched) ?? null;
                      const selectedKind = waiting
                        ? "waiting"
                        : selected
                          ? decisionKind(selected)
                          : "skipped";

                      return (
                        <div className="rounded-xl border border-border bg-bg-surface p-3 text-sm">
                          <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                            <div>
                              <p className="label-micro">{t("decisionExplain.selectedStage")}</p>
                              <p className="font-semibold text-text-primary">
                                {stageLabel(explain.data.selected_stage)}
                              </p>
                            </div>
                            <span
                              className={cn(
                                "inline-flex items-center rounded-full px-2 py-0.5 text-[11.5px] font-medium",
                                selectedKind === "match" && "bg-income-soft text-income",
                                selectedKind === "suggestion" && "bg-accent/15 text-accent",
                                (selectedKind === "skipped" || selectedKind === "waiting") &&
                                  "bg-bg-elevated text-text-muted",
                              )}
                            >
                              {selectedKind === "match" && t("decisionExplain.badgeMatch")}
                              {selectedKind === "waiting" && t("decisionExplain.badgeWaiting")}
                              {selectedKind === "suggestion" &&
                                t("decisionExplain.badgeSuggestion")}
                              {selectedKind === "skipped" && t("decisionExplain.badgeNoMatch")}
                            </span>
                          </div>
                          {/* NO PERCENTAGE AND NO ID (#1313). A confidence said how sure one step
                              was, and since #1326 the model decides no filing at all; the ids were
                              ours, not the reader's. What stays is what a reader can use: the
                              category by its name, and when it was decided. A held row's category
                              is Balance's proposal, not where the row sits, so it says so. */}
                          <div className="grid gap-2 md:grid-cols-2">
                            <div>
                              <p className="label-micro">
                                {t(
                                  waiting
                                    ? "decisionExplain.proposedCategory"
                                    : "decisionExplain.category",
                                )}
                              </p>
                              <p className="font-semibold text-text-primary">
                                {categoryLabel(explain.data.category_id)}
                              </p>
                            </div>
                            <div>
                              {/* NO POLICY VERSION (#1590). "v1-default" is the engine's own
                                  bookkeeping, and no screen has changed the policy since 21
                                  September 2026: a label the reader can do nothing with. */}
                              <p className="text-xs text-text-muted">
                                {t("decisionExplain.decidedAt", {
                                  date: formatDate(explain.data.decided_at),
                                })}
                              </p>
                            </div>
                          </div>
                        </div>
                      );
                    })()}

                    <div className="space-y-2">
                      <h4 className="text-sm font-semibold text-text-primary">
                        {t("decisionExplain.stageTrace")}
                      </h4>
                      {explain.data.stage_trace.length === 0 && (
                        <p className="text-xs text-text-muted">
                          {t("decisionExplain.emptyStageTrace")}
                        </p>
                      )}

                      {explain.data.stage_trace.map((step, index) => (
                        <div
                          key={`${step.stage}-${index}`}
                          className="rounded-input border border-border bg-bg-surface px-3 py-2"
                        >
                          <div className="mb-1 flex items-center justify-between gap-2">
                            <div className="font-medium text-text-primary">
                              {stageLabel(step.stage)}
                            </div>
                            <span
                              className={cn(
                                "inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11.5px] font-medium",
                                decisionKind(step) === "match" && "bg-income-soft text-income",
                                decisionKind(step) === "suggestion" && "bg-accent/15 text-accent",
                                decisionKind(step) === "skipped" &&
                                  "bg-bg-elevated text-text-muted",
                              )}
                            >
                              {step.matched ? <CheckCircle2 size={12} /> : <XCircle size={12} />}
                              {decisionKind(step) === "match" && t("decisionExplain.badgeMatch")}
                              {decisionKind(step) === "suggestion" &&
                                t("decisionExplain.badgeSuggestion")}
                              {decisionKind(step) === "skipped" &&
                                t("decisionExplain.badgeSkipped")}
                            </span>
                          </div>

                          {step.category_id && (
                            <div className="text-xs text-text-secondary">
                              {t("decisionExplain.categoryValue", {
                                value: categoryLabel(step.category_id),
                              })}
                            </div>
                          )}

                          {detailHintKey(step) && (
                            <p className="mt-1 text-[11.5px] text-text-muted">
                              {t(detailHintKey(step) ?? "")}
                            </p>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </div>

              <div className="border-t border-border px-5 py-3 pb-[max(env(safe-area-inset-bottom),0.75rem)] sm:hidden">
                <button
                  type="button"
                  onClick={onClose}
                  className="h-10 w-full rounded-input bg-bg-elevated text-sm font-medium text-text-secondary transition-colors hover:text-text-primary"
                >
                  {t("common.close")}
                </button>
              </div>
            </div>
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}
