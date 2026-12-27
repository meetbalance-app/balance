"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Plus, TerminalSquare, X } from "lucide-react";
import { DialogShell } from "@/components/ui/dialog-shell";
import {
  useRules,
  useCreateRule,
  useUpdateRule,
  useDeleteRule,
  useTestRule,
  useCategories,
  useArchivedCategories,
  useCategoryName,
} from "@/hooks/use-api";
import { api, ApiError } from "@/lib/api";
import { cn, currencyAffix, formatDate, formatMonthLabel } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { MoneyInput } from "@/components/ui/money-input";
import { formatCategoryLabelWithParent } from "@/lib/category-labels";
import { categoryMarkColor } from "@/lib/category-family";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";
import { SectionCard, SettingsIntroBand, Toast } from "./section-card";
import { SettingsWorking } from "./settings-working";
import { useUndoToast } from "@/components/ui/undo-toast";
import { CategoryPickerButton } from "@/components/dashboard/category-picker";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import type { RuleMatchField, RuleRead, RuleTestResult, RuleWriteResult } from "@/lib/types";
import { SettingsHelp } from "./settings-help";
import { RevealOnMount } from "./reveal-on-mount";
import { formatNumberInput, parseMoney } from "@/lib/money-input";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";

// ── Rules CRUD ─────────────────────────────────────────────────────────────────

const MATCH_FIELDS: RuleMatchField[] = ["description", "counterparty_name", "counterparty_iban"];

/* HER ROW OF 18 SEPTEMBER 2026: the field as a word, the pattern at full width, the category.
   132px for the field name (her 112 wraps "COUNTERPARTY IBAN" in English), 196 for the category;
   below `sm` the field name folds away — it is
   the one cell the pattern beside it already implies. */
const ROW_GRID =
  "grid grid-cols-[minmax(0,1fr)_150px] items-center gap-4 " +
  "sm:grid-cols-[132px_minmax(0,1fr)_196px]";

/* 100, NOT 0 — hers. A new rule at 0 loses to every rule that exists; the middle band is the
   answer that is right most often. */
const EMPTY_DRAFT = {
  pattern: "",
  match_field: "description" as RuleMatchField,
  category_id: "",
  priority: 100,
  amount_min: "",
  amount_max: "",
};

/** A labelled control in the form: her micro-label over the control. */
function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-[5px]">
      <span className="label-micro">{label}</span>
      {children}
    </div>
  );
}

/** What a row hands the form when a rule is made from it (#773 point 3): the same five values the
 *  `/settings/rules?rule_*` address used to carry, now without the document load. */
export interface RulePrefill {
  pattern: string;
  field: RuleMatchField;
  category: string;
  altPattern?: string | null;
  altField?: RuleMatchField | null;
}

/**
 * The rules screen — and, since #773 point 3, the rule form on its own in a dialog.
 *
 * `dialog` set: no list, no strip, no URL reading — the form opens prefilled from the row that
 * asked, inside a `DialogShell` over whichever screen the reader is on (the transactions page,
 * the dashboard), and Save or Escape hands control back through `onClose`. One component and one
 * state for both stands, so the test preview, the two candidates with their counts and the
 * "N rows filed" answer are the same code on both; what differs is the frame. Until now "Make a
 * rule" on a row was an `<a href>` to `/settings/rules?rule_pattern=…` — a full document load
 * that lost the list's scroll, its filters and its page (the issue's title).
 */
export function RulesSection({
  dialog,
}: {
  dialog?: { prefill: RulePrefill; onClose: (applied?: string) => void };
} = {}) {
  const t = useT();
  const baseSign = { currency: currencyAffix().symbol };
  const catName = useCategoryName();
  const { data: rules } = useRules();
  const { data: cats } = useCategories();
  const categoryById = useMemo(
    () => new Map((cats ?? []).map((category) => [category.id, category])),
    [cats],
  );
  /* A RULE TO AN ARCHIVED CATEGORY STAYS, MARKED (#1968): it files no new row until the category
     comes back, and its form asks for another one, since the server refuses an archived one. */
  const { data: archivedCats } = useArchivedCategories();
  const archivedById = useMemo(
    () => new Map((archivedCats ?? []).map((category) => [category.id, category])),
    [archivedCats],
  );
  const categoryLabel = (categoryId: string | null | undefined): string => {
    if (!categoryId) return "—";
    const category = categoryById.get(categoryId);
    if (!category) return categoryId;
    return formatCategoryLabelWithParent(category, categoryById, catName);
  };
  const create = useCreateRule();
  const update = useUpdateRule();
  const del = useDeleteRule();
  const test = useTestRule();
  const showUndo = useUndoToast();
  const sectionRef = useRef<HTMLDivElement>(null);
  const [draft, setDraft] = useState<{
    pattern: string;
    match_field: RuleMatchField;
    category_id: string;
    priority: number;
    amount_min: string;
    amount_max: string;
  }>(() =>
    dialog
      ? {
          ...EMPTY_DRAFT,
          pattern: dialog.prefill.pattern,
          match_field: dialog.prefill.field,
          category_id: dialog.prefill.category,
        }
      : EMPTY_DRAFT,
  );
  /* THE FORM IS CLOSED UNTIL ASKED FOR — hers: it stood permanently open beside the list, a
     third of the page to show empty fields, while a button in the head could open it. `null`
     is closed, `"new"` is the block at the top of the list, an id is the rule's own row turned
     into the form (panel 35: reading and editing are two stands). */
  const [open, setOpen] = useState<"new" | number | null>(dialog ? "new" : null);
  const [error, setError] = useState<string | null>(null);
  /* WHAT THE SAVE DID, because a rule write is no longer inert on the history already in the
     ledger. The tester corrected a rule and watched nothing happen; the rows do follow now, so
     the card has to say so — including the honest zero, which means "they were already filed
     there", not "the save failed". */
  const [applied, setApplied] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<RuleTestResult | null>(null);
  /* WHY THE PREVIEW HAS NO ANSWER, when a try failed (#1391). It stands where this form's errors
     stand, and the idle line gives way to it: "nothing tried yet" is false about a pattern that
     was just tried. */
  const [testError, setTestError] = useState<string | null>(null);
  const [prefilled, setPrefilled] = useState(Boolean(dialog));
  /* TWO CANDIDATES, EACH WITH ITS OWN COUNT — because guessing which field a person meant is the
     one thing this screen can measure instead. "Everything from this counterparty" is right for
     98.5% of rows, so it stays selected on arrival; but where the counterparty is a PERSON it is
     almost never the intent, and a tester only found the right field (the pocket-money words in
     the description, 182 hits on his ledger) by pressing Test himself. So the choice is shown with both numbers on it, and nothing is
     switched behind his back. */
  const [candidates, setCandidates] = useState<
    { pattern: string; field: RuleMatchField; count: number | null }[]
  >(() =>
    dialog && dialog.prefill.altPattern && dialog.prefill.altField
      ? [
          { pattern: dialog.prefill.pattern, field: dialog.prefill.field, count: null },
          { pattern: dialog.prefill.altPattern, field: dialog.prefill.altField, count: null },
        ]
      : [],
  );
  const savePending = create.isPending || update.isPending;
  /* AN UNREADABLE BOUND IS NOT "NO BOUND" — her answer B1 of 24 September 2026. Read as null it
     saved the rule wider than typed, with no word; now it is refused under its field. */
  const [refusedBounds, setRefusedBounds] = useState({ min: false, max: false });
  const boundRefusalId = useId();
  const editingId = typeof open === "number" ? open : null;

  // Pre-fill the draft from the URL params — the address a bookmark or an older link still
  // carries; the row menu itself opens the dialog form now (#773 point 3).
  useEffect(() => {
    if (typeof window === "undefined" || dialog) return;
    const params = new URLSearchParams(window.location.search);
    const rulePattern = params.get("rule_pattern");
    if (!rulePattern) return;
    const ruleField = params.get("rule_field") as RuleMatchField | null;
    const ruleCategory = params.get("rule_category") ?? "";
    setDraft((d) => ({
      ...d,
      pattern: rulePattern,
      match_field: ruleField ?? "counterparty_name",
      category_id: ruleCategory,
    }));
    setPrefilled(true);
    setOpen("new");
    const altPattern = params.get("rule_alt_pattern");
    const altField = params.get("rule_alt_field") as RuleMatchField | null;
    if (altPattern && altField) {
      setCandidates([
        { pattern: rulePattern, field: ruleField ?? "counterparty_name", count: null },
        { pattern: altPattern, field: altField, count: null },
      ]);
    }
    // Remove params from the URL so a refresh doesn't pre-fill again.
    const url = new URL(window.location.href);
    url.searchParams.delete("rule_pattern");
    url.searchParams.delete("rule_field");
    url.searchParams.delete("rule_category");
    url.searchParams.delete("rule_alt_pattern");
    url.searchParams.delete("rule_alt_field");
    window.history.replaceState({}, "", url.toString());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* THE ADDRESS OF ONE RULE, `?rule=<id>` (#1889): the activity log's line for a shipped rule
     Balance put back leads here, and the rule opens as its form, where Delete takes it away. */
  const [linkedRule] = useState<number | null>(() => {
    if (typeof window === "undefined" || dialog) return null;
    const id = Number(new URLSearchParams(window.location.search).get("rule"));
    return Number.isInteger(id) && id > 0 ? id : null;
  });
  const linkedOpened = useRef(false);
  useEffect(() => {
    if (linkedRule == null || !rules || linkedOpened.current) return;
    linkedOpened.current = true;
    const rule = rules.find((r) => r.id === linkedRule);
    if (rule) startEdit(rule);
    const url = new URL(window.location.href);
    url.searchParams.delete("rule");
    window.history.replaceState({}, "", url.toString());
    requestAnimationFrame(() =>
      document
        .querySelector(`[data-rule-form="${linkedRule}"]`)
        ?.scrollIntoView({ behavior: "smooth", block: "center" }),
    );
  }, [linkedRule, rules]);

  // After the pre-fill: scroll to the section and run the test straight away
  useEffect(() => {
    if (!prefilled || dialog) return;
    sectionRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefilled]);

  /* ESCAPE CLOSES WITHOUT SAVING — hers, and the same key on all three screens of this round.
     In the dialog the shell's own Escape does this (it calls `onClose`), so no second listener. */
  useEffect(() => {
    if (open == null || dialog) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      /* An open dropdown takes the Escape for itself: closing the whole form because a reader
         backed out of the category list would throw the pattern they typed away. The key is
         read where it lands — the focus sits in the open list — and in the capture phase,
         because the list is gone from the tree by the time a bubbling listener looks for it. */
      const target = e.target as HTMLElement | null;
      if (target?.closest?.('[role="listbox"]')) return;
      closeForm();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open]);

  /* EACH CANDIDATE IS COUNTED BEFORE THE READER CHOOSES. The endpoint that answers this already
     runs on this screen — it is the Test button — so the choice costs two calls and no new API.
     A count that fails to arrive stays null and the option simply shows no number rather than a
     zero it did not measure. */
  const candidateKey = candidates.map((c) => `${c.field}:${c.pattern}`).join("|");
  useEffect(() => {
    if (!candidateKey) return;
    let cancelled = false;
    const pending = candidateKey.split("|").map((key) => {
      const separator = key.indexOf(":");
      const field = key.slice(0, separator) as RuleMatchField;
      const pattern = key.slice(separator + 1);
      return api.rules
        .test({ pattern, match_field: field, limit: 1 })
        .then((r) => r.match_count)
        .catch(() => null);
    });
    void Promise.all(pending).then((counts) => {
      if (cancelled) return;
      setCandidates((prev) => prev.map((c, i) => ({ ...c, count: counts[i] ?? null })));
    });
    return () => {
      cancelled = true;
    };
  }, [candidateKey]);

  /* THE LIVE PREVIEW NOW REACHES THE SCREEN. The debounce has always fired, but `mutate` was
     called without a success handler and the only writer of the displayed state was the Test
     button — so the block sat on the previous answer while the pattern under it changed. Her
     panel 11 reads the proof as the point of the screen ("een regex zonder proef is een gok"),
     and a proof that is one edit behind is worse than none.

     The cancelled flag is what keeps the two writers apart: a slow response for a pattern the
     reader has already changed must not land on top of a fresh one. */
  const draftPattern = draft.pattern;
  const draftField = draft.match_field;
  /* THE RANGE IS PART OF THE RULE, so it is part of the proof — and the preview has to re-run when
     it changes, or the count on screen belongs to a rule the reader has already edited. */
  // A bound of only spaces is no bound, as it was before (her answer B1 refuses the unreadable).
  const draftMin = draft.amount_min.trim();
  const draftMax = draft.amount_max.trim();
  const draftCategoryId = draft.category_id;
  useEffect(() => {
    if (open == null || draftPattern.length < 2) {
      setTestResult(null);
      setTestError(null);
      return;
    }
    const min = draftMin !== "" ? parseMoney(draftMin, getActiveBcp47()) : null;
    const max = draftMax !== "" ? parseMoney(draftMax, getActiveBcp47()) : null;
    /* A bound that cannot be read is not "no bound" (her answer B1): counting the wider rule would
       prove a rule nobody typed, so there is no count until it can be read. */
    if ((draftMin !== "" && min === null) || (draftMax !== "" && max === null)) {
      setTestResult(null);
      return;
    }
    let cancelled = false;
    const id = window.setTimeout(() => {
      test.mutate(
        {
          pattern: draftPattern,
          match_field: draftField,
          limit: 1,
          amount_min: min,
          amount_max: max,
          // The engine's direction rule rides along (#1018): a rule aimed at an income category
          // never files a payment out, so the count must not include them either.
          category_id: draftCategoryId || null,
        },
        {
          onSuccess: (result) => {
            if (cancelled) return;
            setTestResult(result);
            setTestError(null);
          },
          onError: (err) => {
            if (!cancelled) failTest(err);
          },
        },
      );
    }, 400);
    return () => {
      cancelled = true;
      window.clearTimeout(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftPattern, draftField, draftMin, draftMax, draftCategoryId, open]);

  function closeForm(applied?: string) {
    if (dialog) {
      dialog.onClose(applied);
      return;
    }
    setOpen(null);
    setDraft(EMPTY_DRAFT);
    setTestResult(null);
    setTestError(null);
    setPrefilled(false);
    setCandidates([]);
    setError(null);
    setRefusedBounds({ min: false, max: false });
  }

  /* Out of time is not "nothing moved" (#2025): nothing was counted, and the next sync files them. */
  function sayWritten(written: RuleWriteResult): string {
    if (written.timed_out) return t("settings.rules.reappliedLater");
    return written.recategorized > 0
      ? t("settings.rules.reapplied", { count: written.recategorized })
      : t("settings.rules.reappliedNone");
  }

  async function saveRuleDraft() {
    setError(null);
    setApplied(null);
    const payload = {
      pattern: draft.pattern,
      match_field: draft.match_field,
      category_id: draft.category_id || null,
      priority: draft.priority,
      amount_min:
        draft.amount_min.trim() !== "" ? parseMoney(draft.amount_min, getActiveBcp47()) : null,
      amount_max:
        draft.amount_max.trim() !== "" ? parseMoney(draft.amount_max, getActiveBcp47()) : null,
    };
    const refused = {
      min: draft.amount_min.trim() !== "" && payload.amount_min === null,
      max: draft.amount_max.trim() !== "" && payload.amount_max === null,
    };
    if (refused.min || refused.max) {
      setRefusedBounds(refused);
      return;
    }

    try {
      const written =
        editingId === null
          ? await create.mutateAsync(payload)
          : await update.mutateAsync({ id: editingId, body: payload });
      const said = sayWritten(written);
      setApplied(said);
      // In the dialog the answer travels out with the close: the frame is gone a frame later.
      closeForm(said);
    } catch (err) {
      setError(
        err instanceof ApiError && err.code === "rules.nested_repeat"
          ? t("settings.rules.nestedRepeat")
          : t("common.actionFailed"),
      );
    }
  }

  function startEdit(rule: RuleRead) {
    setError(null);
    setApplied(null);
    // Another rule's preview, or its failure, is not this rule's answer (#1391).
    setTestResult(null);
    setTestError(null);
    setPrefilled(false);
    setCandidates([]);
    setOpen(rule.id);
    setRefusedBounds({ min: false, max: false });
    setDraft({
      pattern: rule.pattern,
      match_field: rule.match_field,
      category_id: rule.category_id ?? "",
      priority: rule.priority,
      amount_min: formatNumberInput(rule.amount_min),
      amount_max: formatNumberInput(rule.amount_max),
    });
  }

  function startNew() {
    setError(null);
    setApplied(null);
    setPrefilled(false);
    setCandidates([]);
    setDraft(EMPTY_DRAFT);
    setTestResult(null);
    setTestError(null);
    setRefusedBounds({ min: false, max: false });
    setOpen("new");
  }

  /* A PREVIEW THAT FAILED HAS NO COUNT (#1391): the last one belonged to another pattern. The
     sentence says which failure it was — out of time, a repeat inside a repeat, or a pattern that
     does not parse, all three 422 — by the code the server puts on it. */
  function failTest(err: unknown) {
    setTestResult(null);
    setTestError(
      err instanceof ApiError && err.code === "rules.test_timed_out"
        ? t("settings.rules.testTimedOut")
        : err instanceof ApiError && err.code === "rules.nested_repeat"
          ? t("settings.rules.nestedRepeat")
          : // The schema's other 422 is a pattern over its 500 characters, which parses fine.
            err instanceof ApiError && err.status === 422 && draft.pattern.length <= 500
            ? t("settings.rules.testInvalidPattern")
            : t("common.actionFailed"),
    );
  }

  async function testRule() {
    setError(null);
    setTestError(null);
    const min =
      draft.amount_min.trim() !== "" ? parseMoney(draft.amount_min, getActiveBcp47()) : null;
    const max =
      draft.amount_max.trim() !== "" ? parseMoney(draft.amount_max, getActiveBcp47()) : null;
    const refused = {
      min: draft.amount_min.trim() !== "" && min === null,
      max: draft.amount_max.trim() !== "" && max === null,
    };
    if (refused.min || refused.max) {
      setRefusedBounds(refused);
      return;
    }
    try {
      const result = await test.mutateAsync({
        pattern: draft.pattern,
        match_field: draft.match_field,
        limit: 1,
        amount_min: min,
        amount_max: max,
        // The live preview's direction rule too (#1018): without it the button and the preview
        // gave two different counts for one draft.
        category_id: draft.category_id || null,
      });
      setTestResult(result);
    } catch (err) {
      failTest(err);
    }
  }

  function toggle(rule: RuleRead) {
    /* THE SWITCH MOVES TRANSACTIONS, and it used to do it in silence. Every rule write re-applies
       the change to the ledger and answers with what it moved — that is why the endpoint returns
       `RuleWriteResult` rather than the row — and Save says so. The switch threw the same number
       away, so the one control with the largest blast radius on this screen was the one that
       reported nothing at all. Same words as Save, because it is the same event. */
    setError(null);
    update.mutate(
      { id: rule.id, body: { is_active: !rule.is_active } },
      {
        onSuccess: (written) => setApplied(sayWritten(written)),
        onError: () => setError(t("common.actionFailed")),
      },
    );
  }

  /**
   * R14: an undo, not a dialog. api.rules.create takes every field RuleRead exposes, so the
   * captured row IS the rollback — which is why the inline Yes/No two-step is gone.
   * One caveat drives the copy: the re-created rule gets a NEW id, and ids break priority
   * TIES, so a restored rule can land on the other side of an equal-priority sibling. Undo
   * gives the rule back, not its exact place in the queue — so the copy stays narrow and
   * claims nothing about ordering.
   */
  function removeRule(rule: RuleRead) {
    // Capture before deleting — the row is gone from the cache afterwards.
    const gone = {
      pattern: rule.pattern,
      match_field: rule.match_field,
      category_id: rule.category_id,
      priority: rule.priority,
      is_active: rule.is_active,
      amount_min: rule.amount_min,
      amount_max: rule.amount_max,
    };
    /* THE UNDO IS OFFERED ON SUCCESS, not on the press. It used to be shown unconditionally, so a
       DELETE that failed still printed "Rule removed" with an Undo beside it — and pressing that
       Undo would have created a SECOND copy of a rule that never went away. */
    del.mutate(rule.id, {
      onSuccess: (removed) =>
        showUndo({
          message: removed.timed_out
            ? t("settings.rules.ruleRemovedTimedOut")
            : removed.recategorized > 0
              ? t("settings.rules.ruleRemovedMoved", { count: removed.recategorized })
              : t("settings.rules.ruleRemovedNone"),
          onUndo: () => create.mutate(gone, { onError: () => setError(t("common.actionFailed")) }),
        }),
      onError: () => setError(t("common.actionFailed")),
    });
    if (editingId === rule.id) closeForm();
  }

  /* A COPY BEFORE SORTING. `sort` is in place, and the array here is the one TanStack Query
     handed out — sorting it re-orders the cache under every other reader of `useRules`. */
  const ordered = [...(rules ?? [])].sort(
    (a, b) =>
      // The engine's order (ADR-0026, #1925): every rule of the reader's before one Balance ships.
      Number(Boolean(a.shipped)) - Number(Boolean(b.shipped)) ||
      b.priority - a.priority ||
      a.id - b.id,
  );
  /* THE BANDS — hers: eighteen rules carried eighteen figures with four distinct values, and
     within a band the order is arbitrary. A flat list hides that, because it looks like a
     ranking of eighteen; four bands show it. */
  const bands: { priority: number; shipped: boolean; rules: RuleRead[] }[] = [];
  for (const rule of ordered) {
    const last = bands[bands.length - 1];
    const shipped = Boolean(rule.shipped);
    if (last && last.priority === rule.priority && last.shipped === shipped) last.rules.push(rule);
    else bands.push({ priority: rule.priority, shipped, rules: [rule] });
  }
  const editing = editingId === null ? null : (ordered.find((r) => r.id === editingId) ?? null);
  const draftCategory = draft.category_id ? categoryById.get(draft.category_id) : undefined;

  /* THE TWELVE BARS. The tallest month is the reference, so the shape of the distribution is
     what is read rather than an absolute height nobody could calibrate. A month with no matches
     still draws a 3% stub: a gap in a row of bars is a month, and a bar that is simply absent
     reads as a missing month instead of an empty one. */
  const months = testResult?.months ?? [];
  const peakMonth = months.length ? Math.max(...months) : 0;
  const monthsStart = testResult?.months_start ?? null;
  const monthsCaption = monthsStart
    ? (() => {
        const start = new Date(`${monthsStart}T00:00:00`);
        const end = new Date(start.getFullYear(), start.getMonth() + months.length - 1, 1);
        const iso = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
        return t("settings.rules.monthsCaption", {
          from: formatMonthLabel(iso(start), "short"),
          to: formatMonthLabel(iso(end), "short"),
        });
      })()
    : null;

  /* THE READING LINE UNDER THE ANSWER, and it is assembled rather than one key: the three clauses
     answer different questions and any can be absent. Nothing is claimed about rows that were
     filed by hand when there are none, no date is printed when nothing matched, and the rows the
     engine refuses for their direction are named only when there are some. */
  const readingLine = testResult
    ? [
        testResult.already_categorized > 0
          ? t("settings.rules.testAlreadyFiled", { count: testResult.already_categorized })
          : null,
        testResult.refused_by_direction > 0
          ? t("settings.rules.testRefusedByDirection", { count: testResult.refused_by_direction })
          : null,
        testResult.oldest_match
          ? t("settings.rules.testOldest", { date: formatDate(testResult.oldest_match) })
          : null,
      ]
        .filter(Boolean)
        .join(" ")
    : "";

  const fieldClass =
    "h-9 w-full rounded-pill border border-border bg-bg-surface px-[11px] text-[13px] text-text-primary";

  /**
   * THE FORM — her 1b: at the top of the list for a new rule, on its own row for an existing
   * one, with the list still visible under it, "want je wilt zien wat er al is terwijl je een
   * nieuwe regel typt". Two grid rows, the proof under them, the buttons on the second row's
   * end: Test on the app's radius, Save as the only filled button.
   */
  function renderForm() {
    return (
      <div
        data-rule-form={editing ? editing.id : "new"}
        className="flex flex-col gap-[14px] border-b border-border bg-bg-elevated px-5 py-[18px]"
      >
        <RevealOnMount />
        <div className="flex flex-wrap items-baseline justify-between gap-4">
          <span className="font-serif text-[19px] leading-none text-text-primary">
            {editing
              ? t("settings.rules.ruleSummary", {
                  pattern: draft.pattern,
                  category: draftCategory
                    ? catName(draftCategory.id, draftCategory.name)
                    : t("settings.rules.categoryPlaceholder"),
                })
              : t("settings.rules.newTitle")}
          </span>
          <span className="flex items-center gap-3 text-[11.5px] text-text-muted">
            {editing ? (
              <button
                type="button"
                onClick={() => toggle(editing)}
                className={cn(
                  "label-micro rounded-round px-2.5 py-1",
                  editing.is_active ? "bg-income-soft text-income" : "bg-bg-tint text-text-subtle",
                )}
              >
                {editing.is_active ? t("settings.rules.on") : t("settings.rules.off")}
              </button>
            ) : null}
            <span>{t("settings.rules.escapeHint")}</span>
          </span>
        </div>

        {prefilled ? (
          <span className="self-start rounded-input bg-accent/10 px-1.5 py-0.5 text-[10.5px] text-accent">
            {t("settings.rules.fromTransaction")}
          </span>
        ) : null}

        {/* THE CHOICE THE APP USED TO MAKE SILENTLY. Both fields the transaction offers, each
          with how many transactions it actually reaches — which is the only thing that settles
          which one the reader meant. */}
        {candidates.length > 1 ? (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-[10.5px] text-text-muted">{t("settings.rules.matchOn")}</span>
            {candidates.map((candidate) => {
              const selected =
                draft.pattern === candidate.pattern && draft.match_field === candidate.field;
              return (
                <button
                  key={`${candidate.field}:${candidate.pattern}`}
                  type="button"
                  onClick={() =>
                    setDraft((d) => ({
                      ...d,
                      pattern: candidate.pattern,
                      match_field: candidate.field,
                    }))
                  }
                  aria-pressed={selected}
                  className={cn(
                    "rounded-full border px-2.5 py-1 text-[11.5px] transition-colors",
                    selected
                      ? "border-transparent bg-text-primary text-on-accent"
                      : "border-border text-text-secondary hover:text-text-primary",
                  )}
                >
                  {t(`settings.rules.field_${candidate.field}`)}
                  {candidate.count !== null && (
                    <span className="ml-1.5 tabular-nums opacity-70">{candidate.count}</span>
                  )}
                </button>
              );
            })}
          </div>
        ) : null}

        <div className="grid grid-cols-2 gap-[10px] sm:grid-cols-[150px_minmax(0,1fr)_120px_120px]">
          <Field label={t("settings.rules.matchOn")}>
            <Select
              value={draft.match_field}
              onValueChange={(value) =>
                setDraft((d) => ({ ...d, match_field: value as RuleMatchField }))
              }
            >
              <SelectTrigger className={fieldClass} aria-label={t("settings.rules.matchOn")}>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {MATCH_FIELDS.map((f) => (
                  <SelectItem key={f} value={f}>
                    {t(`settings.rules.field_${f}`)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </Field>
          <div className="col-span-2 sm:col-span-1">
            <Field label={t("settings.rules.patternLabel")}>
              {/* PLAIN WORDS ON THE FORM (#1313, the owner's decision of 24 September 2026): a
                pattern, not a regex. The word lives on in the field's own explanation, for the
                reader who knows it and for her settings search, which reads this namespace and
                must still bring "regex" here (her ruling of 22 September 2026). */}
              <input
                type="text"
                placeholder={t("settings.rules.patternPlaceholder")}
                title={t("settings.rules.patternHint")}
                value={draft.pattern}
                onChange={(e) => setDraft((d) => ({ ...d, pattern: e.target.value }))}
                aria-label={t("settings.rules.patternLabel")}
                className={cn(fieldClass, "font-mono text-[13px]")}
              />
            </Field>
          </div>
          <Field label={t("settings.rules.amountMinIn", baseSign)}>
            <MoneyInput
              value={draft.amount_min}
              onValueChange={(raw) => {
                setDraft((d) => ({ ...d, amount_min: raw }));
                setRefusedBounds((r) => ({ ...r, min: false }));
              }}
              aria-label={t("settings.rules.amountMinIn", baseSign)}
              aria-invalid={refusedBounds.min || undefined}
              aria-describedby={refusedBounds.min ? `${boundRefusalId}-min` : undefined}
              placeholder={t("settings.rules.amountNone")}
              className={cn(fieldClass, "tabular", refusedBounds.min && REFUSED_RING)}
            />
            {refusedBounds.min && (
              <FieldRefusal id={`${boundRefusalId}-min`}>
                {t("common.amountUnreadable")}
              </FieldRefusal>
            )}
          </Field>
          <Field label={t("settings.rules.amountMaxIn", baseSign)}>
            <MoneyInput
              value={draft.amount_max}
              onValueChange={(raw) => {
                setDraft((d) => ({ ...d, amount_max: raw }));
                setRefusedBounds((r) => ({ ...r, max: false }));
              }}
              aria-label={t("settings.rules.amountMaxIn", baseSign)}
              aria-invalid={refusedBounds.max || undefined}
              aria-describedby={refusedBounds.max ? `${boundRefusalId}-max` : undefined}
              placeholder={t("settings.rules.amountNone")}
              className={cn(fieldClass, "tabular", refusedBounds.max && REFUSED_RING)}
            />
            {refusedBounds.max && (
              <FieldRefusal id={`${boundRefusalId}-max`}>
                {t("common.amountUnreadable")}
              </FieldRefusal>
            )}
          </Field>
        </div>
        {/* THE SIGN IS THE WHOLE TRAP, and it is said only once a bound is typed. The engine
          compares `tx.amount` as it is stored, and money out is stored negative — so a rule
          written for a €9–12 lunch with 9 and 12 in these boxes matches nothing at all. */}
        {draft.amount_min.trim() !== "" || draft.amount_max.trim() !== "" ? (
          <p className="text-[11.5px] leading-[1.5] text-text-muted">
            {t("settings.rules.amountSignHint")}
          </p>
        ) : null}

        <div className="grid grid-cols-2 items-end gap-[10px] sm:grid-cols-[minmax(0,1fr)_120px_auto]">
          <div className="col-span-2 sm:col-span-1">
            <Field label={t("settings.rules.columnCategory")}>
              {/* HER C2, HERE TOO (#1388) — the owner's wish of 23 September 2026: wherever a
                category is chosen, the same designed list. This was the Radix list with no search
                field, and the rule form is where the owner met a second picker. The two system
                categories stay out because the picker leaves them out, as `sortedCats` did here.
                The old "— category —" entry needs no stand-in: all it did was put the form back
                where Save is disabled, which an empty trigger already says. */}
              <CategoryPickerButton
                categories={cats ?? []}
                value={draft.category_id}
                onChange={(id) => setDraft((d) => ({ ...d, category_id: id }))}
                placeholder={t("settings.rules.categoryPlaceholder")}
                className={cn(
                  fieldClass,
                  "flex items-center justify-between gap-2 outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
                )}
              />
            </Field>
          </div>
          <Field label={t("settings.rules.priority")}>
            <input
              type="number"
              min={0}
              value={draft.priority}
              onChange={(e) =>
                setDraft((d) => ({ ...d, priority: Number.parseInt(e.target.value || "0", 10) }))
              }
              aria-label={t("settings.rules.priority")}
              className={cn(fieldClass, "tabular")}
            />
          </Field>
          <div className="flex items-center gap-[9px]">
            <button
              type="button"
              onClick={testRule}
              disabled={!draft.pattern || test.isPending}
              className={cn(
                "inline-flex h-9 items-center rounded-round border border-border bg-bg-surface px-[15px] text-[13px] text-text-secondary transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]",
                test.isPending && "is-waiting",
              )}
            >
              {t("settings.rules.test")}
            </button>
            <button
              type="button"
              onClick={saveRuleDraft}
              disabled={
                !draft.pattern ||
                !draft.category_id ||
                archivedById.has(draft.category_id) ||
                savePending
              }
              className={cn(
                "btn-primary h-9 px-4 py-0 text-[13px] disabled:opacity-[var(--disabled-opacity)]",
                savePending && "is-waiting",
              )}
            >
              {t("common.save")}
            </button>
            {editing ? (
              <button
                type="button"
                onClick={() => removeRule(editing)}
                className="inline-flex h-9 items-center rounded-round border border-border bg-bg-surface px-[15px] text-[13px] text-expense transition-colors hover:bg-expense-soft"
              >
                {t("settings.delete")}
              </button>
            ) : null}
          </div>
        </div>

        {/* THE PROOF, AS THE UITWERKING — and before there is one, her sentence that says so.
          `rules.py` collects misses only when nothing matched at all, so the two states below
          are the same block's two outcomes rather than two blocks. After a try that failed her
          sentence is not true, so it gives way to the error under the form (#1391). */}
        {testResult === null ? (
          <p className="max-w-[700px] text-[11.5px] leading-[1.5] text-text-muted">
            {/* After a failed try "nothing tried yet" is false; what Save does is still true. */}
            {testError ? null : `${t("settings.rules.testIdle")} `}
            {t("settings.rules.saveHint")}
          </p>
        ) : testResult.match_count === 0 ? (
          <SettingsWorking control={<p className="label-micro">{t("settings.workingTitle")}</p>}>
            <p className="label-micro">{t("settings.rules.missesTitle")}</p>
            <div className="mt-2 font-mono text-[11.5px] leading-[1.6] text-text-muted">
              {testResult.unmatched_samples.map((value, i) => (
                <p key={i}>{value}</p>
              ))}
            </div>
            <p className="mt-2">{t("settings.rules.missesHint")}</p>
          </SettingsWorking>
        ) : (
          <SettingsWorking
            control={<p className="label-micro">{t("settings.workingTitle")}</p>}
            answer={
              <span className="tabular">
                {t("settings.rules.testAnswer", {
                  count: testResult.match_count,
                  total: testResult.total_scanned,
                })}
              </span>
            }
          >
            {readingLine ? <p>{readingLine}</p> : null}
            {peakMonth > 0 ? (
              <>
                <div className="mt-3 flex h-[26px] items-end gap-[2px]" aria-hidden="true">
                  {months.map((count, i) => (
                    <span
                      key={i}
                      className={cn(
                        "flex-1 rounded-[2px]",
                        count === peakMonth
                          ? "bg-[color:rgb(var(--c-text-muted)/0.75)]"
                          : "bg-border-strong",
                      )}
                      style={{ height: `${Math.max(3, (count / peakMonth) * 100)}%` }}
                    />
                  ))}
                </div>
                {monthsCaption ? (
                  <span className="label-micro-9 mt-2 block">{monthsCaption}</span>
                ) : null}
              </>
            ) : null}
            <p className="mt-2">{t("settings.rules.saveHint")}</p>
          </SettingsWorking>
        )}

        {error || testError ? <Toast kind="error">{error ?? testError}</Toast> : null}
      </div>
    );
  }

  /**
   * ONE RULE AS A ROW — her 1a, and 2a for a rule on an IBAN: the party first, in the reading
   * ink, and the number behind it in mono, smaller. Four cases for that number. One name on the
   * ledger's transactions with it: shown. Several spellings: the most recent. No transaction
   * with the number yet: the number leads and one quiet line says Balance looked. A pattern that
   * is more than one number: the pattern, as on the other two fields, and nothing said — the
   * reader typed it and can see it.
   */
  function renderRow(rule: RuleRead) {
    const category = rule.category_id ? categoryById.get(rule.category_id) : undefined;
    const archived = rule.category_id && !category ? archivedById.get(rule.category_id) : undefined;
    const shown = category ?? archived;
    const hasRange = rule.amount_min != null || rule.amount_max != null;
    const off = !rule.is_active;
    const skipped = rule.pattern_skipped === true;
    const ibanName =
      rule.match_field === "counterparty_iban" && rule.single_iban ? rule.counterparty_name : null;
    const ibanUnseen =
      rule.match_field === "counterparty_iban" && rule.single_iban && !rule.counterparty_name;
    return (
      <button
        key={rule.id}
        type="button"
        onClick={() => startEdit(rule)}
        data-rule-row={rule.id}
        className={cn(
          ROW_GRID,
          "w-full border-t border-border-soft px-[18px] py-2 text-left transition-colors hover:bg-bg-tint/60",
          /* THE RULE THAT IS OFF takes the wallet's shape: the whole row one step down on the
             subtle ink, and the pill "Uit". Grey alone reads as a formatting slip. */
          off || archived || skipped ? "text-text-subtle" : "text-text-primary",
        )}
      >
        <span
          className={cn(
            "label-micro hidden sm:block",
            (off || archived || skipped) && "text-text-subtle",
          )}
        >
          {t(`settings.rules.field_${rule.match_field}`)}
        </span>
        <span className="flex min-w-0 items-baseline gap-3">
          {ibanName ? (
            <>
              <span className="min-w-0 truncate text-[13px]">{ibanName}</span>
              <span className="flex-none font-mono text-[11.5px] text-text-muted">
                {rule.pattern}
              </span>
            </>
          ) : (
            <>
              <code className="min-w-0 truncate font-mono text-[13px]" title={rule.pattern}>
                {rule.pattern}
              </code>
              {ibanUnseen ? (
                <span className="flex-none text-[11.5px] text-text-subtle">
                  {t("settings.rules.ibanUnseen")}
                </span>
              ) : null}
            </>
          )}
        </span>
        <span className="flex min-w-0 items-center justify-between gap-[9px] text-[13px]">
          <span className="flex min-w-0 items-center gap-[9px]">
            {shown ? (
              <span
                aria-hidden
                className="h-[9px] w-[9px] shrink-0 rounded-[3px]"
                style={{
                  background: categoryMarkColor(shown),
                  boxShadow: CATEGORY_MARK_HAIRLINE,
                }}
              />
            ) : null}
            <span className="truncate">
              {shown ? catName(shown.id, shown.name) : categoryLabel(rule.category_id)}
            </span>
            {hasRange ? (
              <span className="shrink-0 whitespace-nowrap font-mono text-[10.5px] text-text-muted">
                {rule.amount_min != null ? `≥${rule.amount_min}` : ""}
                {rule.amount_min != null && rule.amount_max != null ? " " : ""}
                {rule.amount_max != null ? `≤${rule.amount_max}` : ""}
              </span>
            ) : null}
          </span>
          {archived || skipped || off ? (
            <span className="label-micro flex-none rounded-round bg-bg-elevated px-[9px] py-[3px] text-text-muted">
              {t(
                archived
                  ? "settings.rules.categoryArchived"
                  : skipped
                    ? "settings.rules.patternSkipped"
                    : "settings.rules.off",
              )}
            </span>
          ) : null}
        </span>
      </button>
    );
  }

  if (dialog) {
    return (
      <DialogShell
        onClose={() => closeForm()}
        ariaLabel={t("settings.rules.newTitle")}
        size="form"
        closeOnBackdrop={false}
      >
        {/* The form's own head names it; the shell adds only the close. */}
        <div className="flex items-center justify-end px-[22px] pt-[14px]">
          <button
            type="button"
            onClick={() => closeForm()}
            aria-label={t("common.close")}
            className="p-1 rounded-input hover:bg-bg-elevated"
          >
            <X size={16} />
          </button>
        </div>
        {renderForm()}
      </DialogShell>
    );
  }

  return (
    <div ref={sectionRef} id="rules-section" className="scroll-mt-8 space-y-4">
      <SectionCard
        bare
        help={<SettingsHelp topic="rules" />}
        icon={TerminalSquare}
        title={t("settings.rules.title")}
        description={t("settings.rules.description")}
      >
        {applied && !error ? <Toast kind="ok">{applied}</Toast> : null}
        {/* A delete closes its form before the answer comes, so a failed one is said here (#2056). */}
        {error && open === null ? <Toast kind="error">{error}</Toast> : null}

        {/* HER DRAWING KEPT THE SPREAD for the pattern's sake — `(?i)zorgverzekering|cz|vgz|…`
          is real content longer than its column — and the owner ruled the column anyway, on
          19 September 2026: one width for every topic. The pattern keeps about 570px here, and
          the longest one in the fixture measures 312. What did not belong was the form, standing
          open beside the list at a third of the page. */}
        <section className="card overflow-hidden p-0">
          <SettingsIntroBand divided />
          {/* THE STRIP: the way in on the left, and the reading instruction on the right — it
            is a reading instruction, and those belong before the reading, not in a foot. */}
          <div className="flex flex-wrap items-center justify-between gap-4 border-b border-t border-border bg-bg-surface px-[18px] py-[14px]">
            <button
              type="button"
              onClick={startNew}
              aria-expanded={open === "new"}
              className="inline-flex items-center gap-[10px] text-[13px] text-text-muted transition-colors hover:text-text-primary"
            >
              <Plus size={13} strokeWidth={2} aria-hidden="true" />
              {t("settings.rules.newTitle")}
            </button>
            <span className="text-[11.5px] text-text-muted">{t("settings.rules.sortHint")}</span>
          </div>

          {open === "new" ? renderForm() : null}

          {bands.map((band, index) => {
            const opensShipped = band.shipped && !bands[index - 1]?.shipped;
            const divided = index > 0 && "mt-[6px] border-t border-border";
            return (
              <div
                key={`${band.shipped}:${band.priority}`}
                data-rule-band={band.priority}
                data-rule-band-shipped={band.shipped || undefined}
              >
                {opensShipped ? (
                  <p className={cn("px-[18px] pt-[14px] text-[11.5px] text-text-muted", divided)}>
                    {t("settings.rules.shippedHeading")}
                  </p>
                ) : null}
                <div
                  className={cn(
                    "flex items-center gap-3 px-[18px] pb-2 pt-[14px]",
                    !opensShipped && divided,
                  )}
                >
                  <span className="font-serif text-[19px] leading-none text-text-primary">
                    {band.priority}
                  </span>
                  <span className="text-[11.5px] text-text-muted">
                    {index === 0 ? `${t("settings.rules.bandTop")} · ` : ""}
                    {t("settings.rules.bandCount", { count: band.rules.length })}
                  </span>
                </div>
                {band.rules.map((rule) =>
                  open === rule.id ? <div key={rule.id}>{renderForm()}</div> : renderRow(rule),
                )}
              </div>
            );
          })}

          {rules && rules.length === 0 ? (
            <p className="px-[18px] py-[13px] text-sm text-text-muted">
              {t("settings.rules.empty")}
            </p>
          ) : null}
        </section>
      </SectionCard>
    </div>
  );
}
