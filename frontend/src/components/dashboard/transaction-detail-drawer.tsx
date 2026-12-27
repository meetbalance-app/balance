"use client";

import { useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { createPortal } from "react-dom";
import Image from "next/image";
import {
  Brain,
  ChevronDown,
  Copy,
  ExternalLink,
  FileText,
  Loader2,
  Lock,
  Paperclip,
  Tag,
  Trash2,
  Undo2,
  Upload,
  X,
} from "lucide-react";
import { DateInput } from "@/components/ui/date-input";
import {
  ManualRowFields,
  changesOf,
  draftOf,
  isManualRow,
  type ManualRowDraft,
} from "@/components/dashboard/manual-row-fields";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { api, isLoanInCredit } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { cn, formatBytes, formatDate, formatEur, toIsoDate } from "@/lib/utils";
import { installationToday, todayIso } from "@/lib/dates";
import { getBaseCurrency } from "@/lib/installation-region";
import { useAttemptSave } from "@/hooks/use-attempt-save";
import { useT } from "@/lib/i18n/context";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useBodyScrollLock } from "@/lib/use-body-scroll-lock";
import {
  useCategories,
  useDeleteTransactionSubscriptionProfile,
  useDeleteAttachment,
  usePatchTransaction,
  useDeleteManualTransaction,
  useTransactionSubscriptionProfile,
  useTransactionAttachments,
  useUpsertTransactionSubscriptionProfile,
  useUnlinkAttachment,
  useUploadAttachment,
} from "@/hooks/use-api";
import { useCategoryName } from "@/hooks/queries/categories";
import { CategoryPickerButton } from "@/components/dashboard/category-picker";
import { usePinRecurring, useDeleteRecurringOverride } from "@/hooks/queries/dashboard";
import type {
  AccountRead,
  SubscriptionBillingCycle,
  SubscriptionStatus,
  TransactionRead,
} from "@/lib/types";
import { CatSourceBadge, importSourceMeta } from "./transaction-cells";
import { parseTxnDetails, parseTxnDisplay, translateBadge } from "./transaction-parsing";
import { DecisionExplainDrawer } from "./decision-explain-drawer";
import { TransactionSplitEditor } from "./transaction-split-editor";
import { TransactionMapPopover } from "./transaction-map-popover";
import { TransferPartner } from "./transfer-partner";
import {
  PanelFooter,
  PanelPrimaryButton,
  PanelSecondaryButton,
  PanelSection,
  PanelAttemptSummary,
  SidePanel,
} from "@/components/ui/side-panel";
import { stroke16 } from "@/lib/icon-stroke";

/**
 * The raw bank description, with the parts that already stand above it removed.
 *
 * A SEPA description repeats the counterparty IBAN, the mandate reference and the creditor ID
 * verbatim — and this panel already shows each of those as its own labelled field. So the block
 * printed the same three identifiers twice, which is what makes a wall of text look like it
 * contains more than it does.
 *
 * Only values ALREADY ON SCREEN are removed, and only when they are long enough to be
 * identifiers rather than words (an 8-character mandate reference could otherwise match a
 * substring of a merchant's name). If nothing survives, the block does not render at all.
 */
function describeOnce(
  description: string | null | undefined,
  shown: Array<string | null | undefined>,
): string | null {
  if (!description) return null;

  /* THE BANK WRITES IN LABELLED SEGMENTS, so drop them BY LABEL rather than by value.
     A2 · matching on the value alone was not enough in practice: the reference field on screen
     joins two parts ("…0108" + "704007036792") while the raw line carries them separately, so
     "Kenmerk: 00DL…0108" survived and the reader met their own reference twice — once as a field
     and once inside a paragraph. The line is "SEPA Incasso algemeen doorlopend | Incassant: … |
     Naam: … | Machtiging: … | IBAN: … | Kenmerk: …": every one of those labels has a field of its
     own three rows up, so the segment goes and what is left is what only this line says. */
  // allow-dutch: these are the BANK's own segment labels, matched verbatim against what a Dutch
  // ASPSP writes into the remittance line. They are data, not UI language — the words on screen
  // all come from the message files.
  const OWN_FIELD =
    /^(incassant|crediteur(en)?(-?id)?|creditor|naam|name|machtiging|mandaat|mandate|iban|rekening|account|kenmerk|referentie|reference|eref|end-?to-?end)\b/i; // allow-dutch: bank field labels

  const segments = description
    .split(/\s*\|\s*/)
    .map((part) => part.trim())
    .filter((part) => part.length > 0)
    .filter((part) => {
      const labelled = /^([^:]{2,40}):\s*(.*)$/.exec(part);
      if (!labelled) {
        /* A bare identifier that is PART of a value already on screen. The bank splits a long
           reference across two segments, so the tail arrived label-less and survived both passes
           — a twelve-digit number standing alone at the end of the sentence, already visible in
           the reference field one row up. */
        const bare = part.replace(/\s+/g, "");
        if (bare.length >= 8 && !/[a-z]{4}/i.test(bare)) {
          return !shown.some((value) => value && value.replace(/\s+/g, "").includes(bare));
        }
        return true;
      }
      // A labelled segment survives only when its label is NOT one the panel already shows,
      // and when it actually carries something after the colon.
      if (OWN_FIELD.test(labelled[1]!.trim())) return false;
      return labelled[2]!.trim().length > 0;
    });

  let text = segments.join(" · ");

  // The value pass stays as a second net, for banks that write a bare value with no label.
  for (const value of shown) {
    if (!value || value.length < 8) continue;
    const escaped = value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    text = text.replace(new RegExp(`(?:[\\p{L}-]+\\s+)?${escaped}`, "giu"), "");
  }

  // Collapse the separators the removals left behind.
  text = text
    .replace(/\s*[·|]\s*(?=[·|]|$)/g, "")
    .replace(/^[\s·|,-]+|[\s·|,-]+$/g, "")
    .replace(/\s{2,}/g, " ")
    .trim();
  return text.length > 2 ? text : null;
}

function sanitizeMerchantName(value: string | null | undefined): string | null {
  if (!value) {
    return null;
  }

  const segments = value
    .split("|")
    .map((segment) => segment.trim())
    .filter(Boolean);

  const cleanedSegments = segments
    .map((segment) =>
      segment
        .replace(/^(BEA|GEA),\s*/i, "")
        .replace(/^SEPA\s+/i, "")
        .replace(/\b(APPLE PAY|GOOGLE PAY|BETAALPAS|DEBIT CARD|CREDIT CARD)\b/gi, "")
        .replace(/\bPAS(?:NR)?[:\s-]*\d+\b/gi, "")
        .replace(/^[A-Z]{2,6}\*/g, "")
        .replace(/\s{2,}/g, " ")
        .replace(/^[,\s-]+|[,\s-]+$/g, "")
        .trim(),
    )
    .filter(Boolean)
    .filter((segment) => !/^(NR:|KENMERK:|MACHTIGING:|INCASSANT:)/i.test(segment));

  const bestMatch = cleanedSegments.find((segment) => /[A-Za-zÀ-ÖØ-öø-ÿ]{3,}/.test(segment));
  return bestMatch ?? null;
}

type AttachmentPreviewState = {
  src: string;
  filename: string;
  top: number;
  left: number;
  size: number;
};

interface TransactionDetailDrawerProps {
  open: boolean;
  transaction: TransactionRead | null;
  accounts: AccountRead[];
  onClose: () => void;
}

export function TransactionDetailDrawer({
  open,
  transaction,
  accounts,
  onClose,
}: TransactionDetailDrawerProps) {
  const t = useT();
  useBodyScrollLock(open);
  /* Hooks live here, above every early return in this file — `if (!description) return null;`
     sits two hundred lines down and React counts hooks per render, not per branch. */
  const { failures, attempt } = useAttemptSave();
  const noticeRef = useRef<HTMLInputElement>(null);
  const confirm = useConfirm();
  const showUndo = useUndoToast();
  const catName = useCategoryName();
  const { data: categories = [] } = useCategories();
  const { mutate: patch, isPending: saving } = usePatchTransaction();
  const { mutate: deleteManual, isPending: deletingManual } = useDeleteManualTransaction();
  const { mutate: pinMutate, isPending: pinning } = usePinRecurring();
  const { mutate: unpinMutate, isPending: unpinning } = useDeleteRecurringOverride();
  const [typeOverrideMsg, setTypeOverrideMsg] = useState<{
    kind: "ok" | "error";
    text: string;
  } | null>(null);
  // Optimistic local state so chips respond instantly while the server refreshes flags.
  const [optimisticTab, setOptimisticTab] = useState<"subscriptions" | "fixed" | "none" | null>(
    null,
  );
  /* The reader's own leave-out, until the row the panel was handed catches up. The phone hands
     this panel a copy of the row that no refetch replaces, so without it the button would go on
     offering what was just done. Keyed on the id, so it never follows the panel to another row. */
  const [leftOutNow, setLeftOutNow] = useState<{ id: string; value: boolean } | null>(null);
  // The reader's recurring mark (#2059), held the same way for the same reason.
  const [recurringNow, setRecurringNow] = useState<{ id: string; value: boolean | null } | null>(
    null,
  );

  const [notes, setNotes] = useState(transaction?.notes ?? "");
  const [label, setLabel] = useState(transaction?.counterparty_label ?? "");
  /* The five fields a hand-typed row may change (#1066), drafted here so the panel keeps its one
     Save. Drafted for every row and READ only for a manual one (`manualRow` below), so the reset
     effect need not depend on the accounts list — a refetch of it must not wipe a draft. */
  const [manualDraft, setManualDraft] = useState<ManualRowDraft | null>(null);
  const [tags, setTags] = useState<string[]>(transaction?.tags ?? []);
  const [tagInput, setTagInput] = useState("");
  const [copied, setCopied] = useState(false);
  const [copiedRaw, setCopiedRaw] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [copyRawFailed, setCopyRawFailed] = useState(false);
  const [explainOpen, setExplainOpen] = useState(false);
  const [isClient, setIsClient] = useState(false);
  const [attachmentPreview, setAttachmentPreview] = useState<AttachmentPreviewState | null>(null);
  const [subscriptionStatus, setSubscriptionStatus] = useState<SubscriptionStatus>("active");
  const [subscriptionBillingCycle, setSubscriptionBillingCycle] = useState<
    SubscriptionBillingCycle | "__none__"
  >("__none__");
  const [subscriptionStartDate, setSubscriptionStartDate] = useState("");
  const [subscriptionContractEndDate, setSubscriptionContractEndDate] = useState("");
  const [subscriptionNoticePeriodInput, setSubscriptionNoticePeriodInput] = useState("");

  // The field grid's own two sizes, from her `transactie` case: a 10.5px label over a 12.5px
  // tabular value. Section heads, buttons and the shell come from the panel components.
  const fieldLabelClass = "text-[10.5px] text-text-muted";
  const fieldValueClass = "mt-[3px] text-[13px] tabular text-text-primary break-words";
  /* P2 · A FIELD LABEL, not a section head. These five stood in capitals with the label-micro
     tracking while every other label in the panel — Geboekt, Tegenpartij, Mandaat — is 10.5px in
     ordinary setting, so one panel carried two systems. Capitals belong to DETAILS, ACTIES,
     BIJLAGEN and nothing else. */
  const formLabelClass = "mb-[6px] block text-[10.5px] text-text-muted";
  const fieldControlClass =
    "h-9 rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] text-[13px] text-text-primary";

  const fileInputRef = useRef<HTMLInputElement>(null);

  const showSubscriptionEditor = (transaction?.amount ?? 0) < 0;
  /* Whether there IS a contract to show fields for. `contractOpen` is the reader saying "there is
     one, let me fill it in" — it is not a second way to mark the type, which the chip row above
     owns; it decides whether this block shows a sentence or a form. */
  const [contractOpen, setContractOpen] = useState(false);

  const { data: attachments } = useTransactionAttachments(
    transaction?.id ?? "",
    open && !!transaction?.id,
  );
  const {
    data: subscriptionProfile,
    isLoading: subscriptionLoading,
    isError: subscriptionError,
  } = useTransactionSubscriptionProfile(transaction?.id ?? "", showSubscriptionEditor && open);
  const { mutate: upsertSubscriptionProfile, isPending: savingSubscriptionProfile } =
    useUpsertTransactionSubscriptionProfile();
  const { mutate: deleteSubscriptionProfile, isPending: deletingSubscriptionProfile } =
    useDeleteTransactionSubscriptionProfile();
  const { mutate: upload, isPending: uploading } = useUploadAttachment();
  const { mutate: removeAttachment } = useDeleteAttachment();
  const { mutate: unlinkAttachment } = useUnlinkAttachment();

  const statusOptions = useMemo<Array<{ value: SubscriptionStatus; label: string }>>(
    () => [
      { value: "active", label: t("txnDetail.subscriptionStatusActive") },
      { value: "pending_cancel", label: t("txnDetail.subscriptionStatusPendingCancel") },
      { value: "paused", label: t("txnDetail.subscriptionStatusPaused") },
      { value: "canceled", label: t("txnDetail.subscriptionStatusCanceled") },
    ],
    [t],
  );

  const billingOptions = useMemo<Array<{ value: SubscriptionBillingCycle; label: string }>>(
    () => [
      { value: "weekly", label: t("txnDetail.subscriptionBillingWeekly") },
      { value: "monthly", label: t("txnDetail.subscriptionBillingMonthly") },
      { value: "quarterly", label: t("txnDetail.subscriptionBillingQuarterly") },
      { value: "yearly", label: t("txnDetail.subscriptionBillingYearly") },
      { value: "unknown", label: t("txnDetail.subscriptionBillingUnknown") },
    ],
    [t],
  );

  useEffect(() => {
    if (!open || !transaction) {
      return;
    }
    setNotes(transaction.notes ?? "");
    setLabel(transaction.counterparty_label ?? "");
    setTags(transaction.tags ?? []);
    setManualDraft(draftOf(transaction));
    setTagInput("");
    setCopied(false);
    setExplainOpen(false);
    setAttachmentPreview(null);
  }, [open, transaction]);

  useEffect(() => {
    setIsClient(true);
  }, []);

  useEffect(() => {
    if (!open || !showSubscriptionEditor) {
      return;
    }
    setSubscriptionStatus(subscriptionProfile?.status ?? "active");
    setSubscriptionBillingCycle(subscriptionProfile?.billing_cycle ?? "__none__");
    setSubscriptionStartDate(subscriptionProfile?.start_date ?? "");
    setSubscriptionContractEndDate(subscriptionProfile?.contract_end_date ?? "");
    setSubscriptionNoticePeriodInput(
      subscriptionProfile?.notice_period_days != null
        ? String(subscriptionProfile.notice_period_days)
        : "",
    );
  }, [
    open,
    showSubscriptionEditor,
    subscriptionProfile?.status,
    subscriptionProfile?.billing_cycle,
    subscriptionProfile?.start_date,
    subscriptionProfile?.contract_end_date,
    subscriptionProfile?.notice_period_days,
  ]);

  /* NO Escape listener here. `SidePanel` already has one, and it is guarded on `closeDisabled`
     — this second, ungated copy meant Escape closed the panel in the middle of a save, which is
     precisely what that guard exists to prevent. One surface, one dismiss handler. */

  if (!transaction) {
    return null;
  }

  const dirty =
    notes !== (transaction.notes ?? "") ||
    label.trim() !== (transaction.counterparty_label ?? "") ||
    JSON.stringify(tags) !== JSON.stringify(transaction.tags ?? []);
  const manualRow = isManualRow(transaction, accounts);
  const manualChanges = manualRow && manualDraft ? changesOf(transaction, manualDraft) : {};
  const manualDirty = manualChanges !== null && Object.keys(manualChanges).length > 0;
  const manualInvalid = manualRow && manualDraft !== null && manualChanges === null;

  const noticePeriodValue =
    subscriptionNoticePeriodInput.trim() === "" ? null : Number(subscriptionNoticePeriodInput);
  const noticePeriodInvalid =
    subscriptionNoticePeriodInput.trim() !== "" &&
    (!Number.isInteger(noticePeriodValue) ||
      Number(noticePeriodValue) < 0 ||
      Number(noticePeriodValue) > 3650);
  const effectiveBillingCycle =
    subscriptionBillingCycle === "__none__" ? null : subscriptionBillingCycle;
  const subscriptionDirty =
    showSubscriptionEditor &&
    ((subscriptionStartDate || null) !== (subscriptionProfile?.start_date ?? null) ||
      (subscriptionContractEndDate || null) !== (subscriptionProfile?.contract_end_date ?? null) ||
      noticePeriodValue !== (subscriptionProfile?.notice_period_days ?? null) ||
      effectiveBillingCycle !== (subscriptionProfile?.billing_cycle ?? null) ||
      subscriptionStatus !== (subscriptionProfile?.status ?? "active"));
  const subscriptionSaving = savingSubscriptionProfile || deletingSubscriptionProfile;
  const canEditSubscriptionProfile =
    !!subscriptionProfile?.key_kind && !!subscriptionProfile?.key_value;

  const account = accounts.find((a) => a.id === transaction.account_id);
  const isTransfer = transaction.is_internal_transfer || transaction.category_id === "cat_internal";
  const extras = parseTxnDetails(transaction);
  const { displayName, paymentBadge } = parseTxnDisplay(transaction);
  const headerTitle =
    sanitizeMerchantName(transaction.merchant_clean_name) ??
    sanitizeMerchantName(transaction.counterparty_name) ??
    sanitizeMerchantName(displayName) ??
    t("common.unknown");

  const categoryLabel = transaction.category_id
    ? catName(transaction.category_id, t("transactions.noCategory"))
    : t("transactions.noCategory");
  const isCategoryLocked = !!transaction.is_manual_override || !!transaction.is_locked_by_user;
  const leftOut =
    leftOutNow?.id === transaction.id
      ? leftOutNow.value
      : transaction.excluded_from_reports === true;
  // The table's rule: a row whose whole category is out of the totals carries no badge of its own.
  const categoryLeftOut = categories.some(
    (c) => c.id === transaction.category_id && c.is_excluded_from_cashflow,
  );
  /* ONE BOOKING OUT OF THE TOTALS, FROM THE PANEL (#1377). The row menu's action (#604) opens on
     hover, so the phone — which opens this panel and no menu — could neither leave a booking out
     nor count it again, and the panel showed no badge for one that was. The same PATCH, words and
     undo bar as the menu, so the two routes cannot disagree about what it does; no confirmation,
     because nothing disappears. */
  const toggleLeftOut = () => {
    const id = transaction.id;
    const next = !leftOut;
    // A failure goes back to what the panel showed before the click, not to the prop: on the
    // phone that prop is the stale copy the list handed in.
    const before = leftOut;
    setLeftOutNow({ id, value: next });
    patch(
      { id, body: { excluded_from_reports: next } },
      {
        onSuccess: () =>
          showUndo({
            message: next ? t("transactions.leftOutDone") : t("transactions.countedAgainDone"),
            onUndo: () => {
              setLeftOutNow({ id, value: !next });
              patch({ id, body: { excluded_from_reports: !next } });
            },
          }),
        onError: () => setLeftOutNow({ id, value: before }),
      },
    );
  };
  const recurringMark =
    recurringNow?.id === transaction.id
      ? recurringNow.value
      : (transaction.is_recurring_override ?? null);
  // The detector reads a payment of the last 400 days, none dated ahead (`lookback_days` in
  // recurring_expenses.py): a mark outside that changes nothing, so it is neither offered nor shown.
  const windowStart = installationToday();
  windowStart.setDate(windowStart.getDate() - 400);
  const inDetectorWindow =
    transaction.booking_date >= toIsoDate(windowStart) && transaction.booking_date <= todayIso();
  const notRecurring = recurringMark === false && inDetectorWindow;
  // A marked payment lights neither chip, also when a tab pin keeps its stored flag on.
  const subscriptionChipOn =
    !notRecurring &&
    (optimisticTab === "subscriptions" ||
      (optimisticTab === null && !!transaction.is_subscription));
  const fixedChipOn =
    !notRecurring &&
    (optimisticTab === "fixed" || (optimisticTab === null && !!transaction.is_fixed_cost));
  /* NOT RECURRING (#2059, the owner's decision of 5 October 2026). The mark sits on this payment
     and takes its counterparty out of the recurring list, the forecast and Safe to spend's bills.
     Offered where Balance counts the payment as recurring and the detector reads it, so not on a
     row out of the totals, a hidden duplicate or one outside its window. It asks first, as the act
     takes a charge off three screens; the way back does not, and both leave an undo. */
  const offerNotRecurring =
    inDetectorWindow &&
    (transaction.amount ?? 0) < 0 &&
    !transaction.duplicate_of_id &&
    !leftOut &&
    !categoryLeftOut &&
    (subscriptionChipOn || fixedChipOn);
  const setRecurringMark = (value: boolean | null, done: string) => {
    const id = transaction.id;
    const before = recurringMark;
    setRecurringNow({ id, value });
    patch(
      { id, body: { is_recurring_override: value } },
      {
        onSuccess: () =>
          showUndo({
            message: done,
            onUndo: () => {
              setRecurringNow({ id, value: before });
              patch({ id, body: { is_recurring_override: before } });
            },
          }),
        onError: () => setRecurringNow({ id, value: before }),
      },
    );
  };
  const markNotRecurring = async () => {
    const ok = await confirm({
      title: t("txnDetail.notRecurringTitle"),
      message: t("txnDetail.notRecurringConfirm", { name: headerTitle }),
      confirmLabel: t("txnDetail.notRecurring"),
    });
    if (ok) setRecurringMark(false, t("txnDetail.notRecurringDone"));
  };
  const showValueDate =
    !!transaction.value_date && transaction.value_date !== transaction.booking_date;
  const descriptionOnce = describeOnce(transaction.description, [
    transaction.counterparty_iban,
    extras.machtiging,
    extras.incassant,
    extras.kenmerk,
  ]);
  /* The bank's own line, as it arrived. `original_description` is written once on the first sync
     and never overwritten, so it is the honest copy; the working `description` is the fallback for
     rows that predate it. Shown only when it says MORE than the field above already does. */
  const rawBankText = transaction.original_description ?? transaction.description ?? null;
  const cardMethodValue = extras.cardMethod
    ? extras.cardMethod + (extras.pasNr ? ` · ${extras.pasNr}` : "")
    : null;

  const addTag = () => {
    const value = tagInput.trim();
    if (value && !tags.includes(value)) setTags([...tags, value]);
    setTagInput("");
  };

  const save = () => {
    patch({
      id: transaction.id,
      body: { notes: notes.trim() || null, tags, counterparty_label: label.trim() || null },
    });
  };

  /**
   * The panel's ONE save. It writes whichever of the two edit surfaces is dirty — the notes and
   * tags, and the subscription contract — so the footer button means "commit this panel" rather
   * than "commit the block I happen to be standing in".
   */
  const anythingDirty = dirty || subscriptionDirty || manualDirty;
  const saveAll = () => {
    /* Say it, do not mime it — her `paneel.bijPoging`. The button used to go grey on an invalid
       notice period and `saveSubscriptionMetadata` had a second, silent `return` behind it, so a
       reader could press a live-looking button and have nothing happen at all. */
    if (
      !attempt([
        {
          ok: !noticePeriodInvalid,
          message: t("subscriptions.profileNoticePeriodInvalid"),
          ref: noticeRef,
        },
        {
          ok: !manualInvalid,
          message: t("transactions.manualErrorAmount"),
        },
      ])
    ) {
      return;
    }
    if (dirty) save();
    if (subscriptionDirty) saveSubscriptionMetadata();
    // The five fields of a hand-typed row go in the same PATCH the notes take (#1066).
    if (manualDirty && manualChanges) patch({ id: transaction.id, body: manualChanges });
  };

  /* Deleting a hand-typed row (#1065): the question carries the amount and the account, the
     balance gets the amount back on the server, and the panel closes on success. */
  const askDeleteManual = async () => {
    const account = accounts.find((row) => row.id === transaction.account_id);
    const ok = await confirm({
      title: t("txnDetail.deleteRow"),
      detail: t("txnDetail.deleteRowWhat", {
        amount: formatEur(transaction.amount, "exact", transaction.currency, true),
        account: account?.name ?? "",
      }),
      message: t("common.cannotBeUndone"),
      confirmLabel: t("common.delete"),
      tone: "danger",
    });
    if (!ok) return;
    deleteManual(transaction.id, {
      onSuccess: () => onClose(),
      /* A DELETE THE SERVER REFUSES SAYS SO (#1574): the panel stays open on the row, and the bar
         says why — a hand-kept loan it would take above zero, or the generic sentence. */
      onError: (error) =>
        showUndo({
          message: isLoanInCredit(error)
            ? t("txnDetail.deleteRowLoanRefused")
            : t("common.actionFailed"),
        }),
    });
  };

  const isRecognisedSubscription = Boolean(
    subscriptionProfile?.is_subscription || transaction?.is_subscription,
  );

  const saveSubscriptionMetadata = () => {
    if (!canEditSubscriptionProfile || noticePeriodInvalid) {
      return;
    }
    // The start date and the cycle only when the reader changed them (#2167): the sync fills
    // both, the profile this panel holds can be older than the row, and the server keeps a field
    // left out.
    const startDate = subscriptionStartDate || null;
    const cycle = effectiveBillingCycle;
    upsertSubscriptionProfile({
      id: transaction.id,
      body: {
        ...(startDate !== (subscriptionProfile?.start_date ?? null) && { start_date: startDate }),
        contract_end_date: subscriptionContractEndDate || null,
        notice_period_days: noticePeriodValue,
        ...(cycle !== (subscriptionProfile?.billing_cycle ?? null) && { billing_cycle: cycle }),
        status: subscriptionStatus,
      },
    });
  };

  // R14 — an UNDO, not a dialog: the delete drops the contract row, and the upsert above writes
  // back exactly the five fields it held and whose the cycle was (#2167), so the rollback is that
  // row again. Read them BEFORE the call — the profile query is invalidated the moment the delete
  // succeeds.
  const clearSubscriptionMetadata = () => {
    if (!canEditSubscriptionProfile) {
      return;
    }
    const id = transaction.id;
    const gone = {
      start_date: subscriptionProfile?.start_date ?? null,
      contract_end_date: subscriptionProfile?.contract_end_date ?? null,
      notice_period_days: subscriptionProfile?.notice_period_days ?? null,
      billing_cycle: subscriptionProfile?.billing_cycle ?? null,
      billing_cycle_by_reader: subscriptionProfile?.billing_cycle_by_reader ?? false,
      status: subscriptionProfile?.status ?? "active",
    };
    deleteSubscriptionProfile(
      { id },
      {
        onSuccess: () =>
          showUndo({
            message: t("txnDetail.subscriptionContractRemoved"),
            onUndo: () => upsertSubscriptionProfile({ id, body: gone }),
          }),
      },
    );
  };

  /**
   * R14 — a DIALOG, and deliberately not an undo. Removing the override deletes the whole
   * counterparty row, but the only write-back is a plain tab pin: it cannot say whether the
   * entry was forced into the list, nor under which label. An undo would hand back a weaker
   * override wearing the same name, so the guard has to come first instead.
   */
  /**
   * R14 — and here it has to be the DIALOG rather than the undo bar, for the same reason the
   * type-override does: the backend drops the row AND the file on disk, so there is nothing left
   * to hand back. An undo that cannot restore the file would be a promise the code cannot keep.
   *
   * It used to delete on the first click with no guard at all — while `confirm` and `showUndo`
   * were already in scope in this very component and already used two blocks up, and while the
   * same deletion asks first everywhere else in the tree.
   */
  const deleteAttachment = async (attachmentId: number) => {
    const ok = await confirm({
      title: t("txnDetail.attachmentDeleteTitle"),
      message: t("txnDetail.attachmentDeleteConfirm"),
      confirmLabel: t("common.delete"),
      tone: "danger",
    });
    if (!ok) return;
    removeAttachment(
      { id: transaction.id, attachmentId },
      // A receipt, not an undo: the bar states what happened and offers nothing to take back,
      // which is the honest shape when the file is gone.
      { onSuccess: () => showUndo({ message: t("txnDetail.attachmentDeleted") }) },
    );
  };

  const removeTypeOverride = async () => {
    const key_kind = transaction.counterparty_iban ? "iban" : "name";
    const key_value = transaction.counterparty_iban ?? transaction.counterparty_name ?? "";
    if (!key_value) return;

    const ok = await confirm({
      title: t("txnDetail.typeOverrideRemoveTitle"),
      message: t("txnDetail.typeOverrideRemoveConfirm"),
      confirmLabel: t("txnDetail.typeOverrideRemove"),
      tone: "danger",
    });
    if (!ok) return;

    setTypeOverrideMsg(null);
    setOptimisticTab("none");
    unpinMutate(
      { keyKind: key_kind, keyValue: key_value },
      {
        onSuccess: () => {
          setOptimisticTab(null);
          setTypeOverrideMsg({ kind: "ok", text: t("txnDetail.typeOverrideRemoved") });
        },
        onError: () => {
          setOptimisticTab(null);
          setTypeOverrideMsg({ kind: "error", text: t("txnDetail.typeOverrideError") });
        },
      },
    );
  };

  // Through `copyText` (#1379): over plain http on the LAN the Clipboard API does not exist,
  // and these two icons stayed icons after a copy that never happened.
  const copyRef = () => {
    void copyText(transaction.id).then((ok) => {
      if (ok) {
        setCopied(true);
        setTimeout(() => setCopied(false), 1500);
      } else {
        setCopyFailed(true);
        setTimeout(() => setCopyFailed(false), 1800);
      }
    });
  };

  const copyRaw = () => {
    if (!rawBankText) return;
    void copyText(rawBankText).then((ok) => {
      if (ok) {
        setCopiedRaw(true);
        setTimeout(() => setCopiedRaw(false), 1500);
      } else {
        setCopyRawFailed(true);
        setTimeout(() => setCopyRawFailed(false), 1800);
      }
    });
  };

  const hideAttachmentPreview = () => {
    setAttachmentPreview(null);
  };

  const showAttachmentPreview = (
    event: MouseEvent<HTMLImageElement>,
    attachmentId: number,
    filename: string,
  ) => {
    if (typeof window === "undefined") {
      return;
    }

    const rect = event.currentTarget.getBoundingClientRect();
    const margin = 16;
    const size = Math.max(260, Math.round(window.innerHeight * 0.5));

    let top = rect.top + rect.height / 2 - size / 2;
    top = Math.max(margin, Math.min(top, window.innerHeight - size - margin));

    let left = rect.left - size - margin;
    if (left < margin) {
      left = rect.right + margin;
    }
    left = Math.max(margin, Math.min(left, window.innerWidth - size - margin));

    setAttachmentPreview({
      src: api.transactions.attachmentFileUrlById(attachmentId),
      filename,
      top,
      left,
      size,
    });
  };

  // Compact key/value cell for the details grid.
  const field = (label: string, value: ReactNode, opts?: { wide?: boolean; mono?: boolean }) => (
    <div className={cn(opts?.wide && "col-span-2 sm:col-span-3")}>
      <dt className={fieldLabelClass}>{label}</dt>
      <dd
        className={cn(
          fieldValueClass,
          // `tabular` again, in the line that renders: fieldValueClass carries it, but the
          // digit-width guarantee belongs where the value is actually written — and a reader
          // (human or gate) following one hop to a const is a reader who might not.
          "tabular",
          /* B4 · NO MONOSPACE HERE. An IBAN, a mandate and a creditor id are identifiers a
            reader compares, and tabular figures already line them up; monospace turns them into
            code. It survives in exactly two places, both genuinely technical: the transaction id
            and the raw bank line behind the disclosure. */
          opts?.mono && "font-normal text-text-secondary",
        )}
      >
        {value}
      </dd>
    </div>
  );

  return (
    <>
      <SidePanel
        open={open}
        onClose={onClose}
        // Category B: category, notes, splits and attachments are all edited in here.
        closeOnOutside={false}
        // Her `transactie` case is the wide one: a three-column field grid does not fit 460px.
        wide
        title={headerTitle}
        // The ANSWER slot — the figure the panel is about, beside the title at the same 20px.
        // It is the only figure in the head; the date, the account and the category are the
        // reading line under it, because a second number there competes with this one.
        answer={formatEur(transaction.amount, "exact", transaction.currency, true)}
        /* `isTransfer` was computed two hundred lines up and never reached here, so a transfer
           read as an expense in the one place the reader opens to check what it was. */
        answerTone={isTransfer ? "transfer" : transaction.amount >= 0 ? "income" : "expense"}
        meta={[formatDate(transaction.booking_date), account?.name, categoryLabel]
          .filter(Boolean)
          .join(" · ")}
        closeDisabled={saving || subscriptionSaving}
        // ONE place to save. The delivered panel had a Save inside Notes and another inside the
        // subscription block, next to a third route out through the footer — so "did that save?"
        // had three different answers depending on which button you happened to reach.
        summary={<PanelAttemptSummary failures={failures} />}
        footer={
          <PanelFooter
            secondary={
              <PanelSecondaryButton onClick={onClose} disabled={saving || subscriptionSaving}>
                {t("common.close")}
              </PanelSecondaryButton>
            }
            primary={
              <PanelPrimaryButton
                onClick={saveAll}
                /* `noticePeriodInvalid` is gone from here on purpose: her rule bans disabling on
                   VALIDITY, and the panel now says what is in the way instead. `!anythingDirty`
                   and the two in-flight flags stay — nothing to save and a request already
                   running are not refusals to explain. */
                disabled={!anythingDirty || saving || subscriptionSaving}
                className={cn((saving || subscriptionSaving) && "is-waiting")}
              >
                {/* B6 · NO DISKETTE. The label says it, and it was the only icon in the foot —
                  a picture that adds nothing to a word beside it. */}
                {t("common.save")}
              </PanelPrimaryButton>
            }
          />
        }
      >
        <>
          {/* ── Details ─────────────────────────────────────────────── */}
          <PanelSection label={t("transactions.detailSectionData")}>
            <dl className="grid grid-cols-2 gap-x-[14px] gap-y-[13px] sm:grid-cols-3">
              {field(t("transactions.detailBookingDate"), formatDate(transaction.booking_date))}
              {showValueDate &&
                transaction.value_date &&
                field(t("transactions.detailValueDate"), formatDate(transaction.value_date))}
              {/* C3 · TWO DATES THAT SAY WHICH IS WHICH. "Datum" beside "Transactiedatum" left the
                reader to guess which one the bank booked; the pair is now "Geboekt" and
                "Transactiedatum". And when they are the same day there is nothing to tell apart,
                so the second field does not appear — the same test as the categorisation
                dialog's description column. */}
              {extras.txnDate &&
                extras.txnDate !== transaction.booking_date &&
                field(t("transactions.detailTxnDate"), formatDate(extras.txnDate))}
              {field(t("transactions.detailAccount"), account?.name ?? "-")}
              {/* WHERE THE ROW CAME IN — the owner's ruling of 12 September 2026: *"de indicatie
                icon waar een transactie vandaan kwam (bijv. Psd2 sync of import) … moet verplaatst
                worden naar het details scherm van een transactie."* On the row it was a 9px glyph
                under the date with no words beside it, hidden in Zen and therefore a fact you
                could only read in one of the two states. Here it is a named field like every other
                fact about the transaction, in both states and in all 22 languages. */}
              {(() => {
                const meta = importSourceMeta(transaction.import_source);
                const Icon = meta.icon;
                return field(
                  t("transactions.detailSource"),
                  <span className="inline-flex items-center gap-[6px]">
                    <Icon
                      size={12}
                      strokeWidth={stroke16(1.3)}
                      className={cn("flex-none", meta.color)}
                      aria-hidden
                    />
                    {t(meta.labelKey)}
                  </span>,
                );
              })()}
              {field(
                t("transactions.colCategory"),
                isTransfer ? (
                  <span className="break-words">{categoryLabel}</span>
                ) : (
                  /* `max-w-full` ON THE WRAPPER, and it is the only thing that contains this.
                    The trigger already carried `max-w-full`, which was a no-op: its containing
                    block is this inline-flex, and an inline-level box is shrink-to-fit — so 100%
                    resolved against a width that came from the trigger itself. Measured on the
                    phone shell at 390px with a two-level label ("Gezondheid & Verzorging ›
                    Persoonlijke verzorging"): the cell is 154.5px and the trigger drew 348, the
                    field list gained 25px of horizontal scroll and the cell 193. With the cap
                    here the trigger lands on 154.5, the overflow is 0, and the picker's own
                    `[&>span]:truncate` finally has a width to truncate against.
                    `min-w-0` on the label was tried first and changes NOTHING on its own — the
                    constraint has to arrive from above, not from inside. */
                  <span className="inline-flex max-w-full flex-wrap items-center gap-2">
                    <CategoryPickerButton
                      categories={categories}
                      value={transaction.category_id ?? ""}
                      onChange={(catId) =>
                        patch({ id: transaction.id, body: { category_id: catId } })
                      }
                      placeholder={t("transactions.noCategory")}
                      /* C1 · ONE CONTROL, ON THE BASELINE. The class passed here REPLACES the
                        picker's own default, and the old one carried only a height and a width —
                        so the trigger lost its `flex`, the chevron dropped onto a line of its own
                        under the value, and the cell read as a value with a stray glyph beneath
                        it. Value and chevron now sit in one pill, at the field grid's own 12.5px,
                        so the row lines up with the eight values around it. */
                      className="inline-flex h-[26px] max-w-full items-center justify-between gap-[6px] rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[10px] text-[13px] text-text-primary transition-colors hover:bg-ctl-bg-hover"
                    />
                    {isCategoryLocked && (
                      <span className="inline-flex shrink-0 items-center gap-1 rounded-[6px] bg-text-primary/5 px-1.5 py-0.5 text-[10.5px] font-medium text-text-muted">
                        <Lock size={9} />
                        {t("transactions.detailManual")}
                      </span>
                    )}
                  </span>
                ),
              )}
              {paymentBadge &&
                field(t("transactions.detailPaymentMethod"), translateBadge(paymentBadge, t))}
              {cardMethodValue && field(t("transactions.detailCardMethod"), cardMethodValue)}
              {transaction.counterparty_name &&
                field(t("transactions.detailCounterparty"), transaction.counterparty_name)}
              {transaction.counterparty_iban &&
                field(
                  t("transactions.detailCounterpartyIban"),
                  <>
                    <span className="text-[13px] text-text-primary">
                      {transaction.counterparty_iban}
                    </span>
                    {transaction.counterparty_bank_name && (
                      <span className="block text-[11.5px] font-normal text-text-muted">
                        {transaction.counterparty_bank_name}
                      </span>
                    )}
                  </>,
                )}
              {transaction.currency &&
                transaction.currency !== getBaseCurrency() &&
                field(t("transactions.detailCurrency"), transaction.currency)}
              {extras.balanceAfter != null &&
                field(
                  t("transactions.detailBalanceAfter"),
                  formatEur(
                    extras.balanceAfter,
                    "exact",
                    account?.currency ?? transaction.currency,
                  ),
                )}
              {extras.location &&
                field(
                  t("transactions.detailLocation"),
                  <TransactionMapPopover city={extras.location} />,
                )}
              {extras.kenmerk &&
                field(t("transactions.detailKenmerk"), extras.kenmerk, { mono: true })}
              {extras.machtiging &&
                field(t("transactions.detailMachtiging"), extras.machtiging, {
                  mono: true,
                })}
              {extras.incassant &&
                field(t("transactions.detailIncassant"), extras.incassant, { mono: true })}
              {descriptionOnce &&
                field(
                  t("transactions.detailFullDescription"),
                  <span className="text-text-secondary">{descriptionOnce}</span>,
                  { wide: true },
                )}
              {transaction.merchant_website_url &&
                field(
                  t("transactions.detailMerchantWebsite"),
                  <a
                    href={
                      transaction.merchant_website_url.startsWith("http")
                        ? transaction.merchant_website_url
                        : `https://${transaction.merchant_website_url}`
                    }
                    target="_blank"
                    rel="noopener noreferrer"
                    className="inline-flex items-center gap-1.5 text-accent hover:underline"
                  >
                    <ExternalLink size={13} />
                    {transaction.merchant_website_url.replace(/^https?:\/\//, "")}
                  </a>,
                  { wide: true },
                )}
              <div className="col-span-2 sm:col-span-3">
                <dt className={fieldLabelClass}>{t("transactions.detailTransactionId")}</dt>
                <dd className="mt-0.5 flex items-center gap-1.5 font-mono text-[11.5px] text-text-subtle">
                  <span className="truncate">{transaction.id}</span>
                  <button
                    type="button"
                    onClick={copyRef}
                    className="shrink-0 text-text-subtle transition-colors hover:text-text-primary"
                    aria-label={t("transactions.copyRef")}
                  >
                    {copied ? (
                      <span className="text-income">✓</span>
                    ) : copyFailed ? (
                      <span className="text-warn">{t("common.copyFailed")}</span>
                    ) : (
                      <Copy size={12} />
                    )}
                  </button>
                </dd>
              </div>
            </dl>

            {/* A2 · THE RAW BANK TEXT, REACHABLE BUT NOT IN THE WAY. The field above keeps only
              what has no field of its own; the untouched line — which repeats the IBAN, the
              mandate and the reference that are already three rows up — lives behind one closed
              row. Open, it is the answer to a question you asked; open by default it was a
              paragraph you had to read past. Monospace here and on the transaction id, and
              nowhere else: those two ARE technical. */}
            {rawBankText && (
              <details className="group border-t border-border-soft pt-[12px]">
                <summary className="flex cursor-pointer list-none items-center gap-[6px] text-[11.5px] text-text-muted transition-colors hover:text-text-primary">
                  <ChevronDown
                    size={12}
                    aria-hidden
                    className="transition-transform group-open:rotate-180"
                  />
                  {t("transactions.detailRawBank")}
                </summary>
                <div className="mt-[8px] flex items-start gap-[7px]">
                  <p className="min-w-0 flex-1 whitespace-pre-wrap break-words font-mono text-[11.5px] leading-[1.6] text-text-muted">
                    {rawBankText}
                  </p>
                  <button
                    type="button"
                    onClick={copyRaw}
                    className="mt-[1px] shrink-0 text-text-subtle transition-colors hover:text-text-primary"
                    aria-label={t("transactions.copyRef")}
                  >
                    {copiedRaw ? (
                      <span className="text-income">✓</span>
                    ) : copyRawFailed ? (
                      <span className="text-warn">{t("common.copyFailed")}</span>
                    ) : (
                      <Copy size={12} />
                    )}
                  </button>
                </div>
              </details>
            )}
          </PanelSection>

          {manualRow && manualDraft && (
            <ManualRowFields
              draft={manualDraft}
              onChange={setManualDraft}
              accounts={accounts}
              onDelete={() => void askDeleteManual()}
              deleting={deletingManual}
            />
          )}

          {/* ── Notes & tags ────────────────────────────────────────── */}
          <PanelSection label={t("transactions.detailSectionNotes")}>
            {/* THE READER'S OWN NAME FOR THE COUNTERPARTY (#1234), beside the bank's text and in
                the notes' own form: an annotation, saved by the panel's one save. The bank's
                text stays what rules, the memory and the model match on. */}
            {transaction.counterparty_name && (
              <div className="mb-3 flex flex-col gap-[6px]">
                <label className="label-micro" htmlFor="txn-counterparty-label">
                  {t("txnDetail.counterpartyLabel")}
                </label>
                <input
                  id="txn-counterparty-label"
                  value={label}
                  onChange={(event) => setLabel(event.target.value)}
                  maxLength={120}
                  placeholder={transaction.counterparty_name}
                  className="w-full rounded-full border border-border bg-bg-elevated px-[13px] py-[8px] text-[13px] text-text-primary transition-colors focus:border-accent"
                />
              </div>
            )}
            <textarea
              value={notes}
              onChange={(event) => setNotes(event.target.value)}
              rows={2}
              maxLength={2000}
              placeholder={t("txnDetail.notesPlaceholder")}
              /* B5 · 44 minimum at --r2, padding 10/13 — and `resize:none`, because the
                browser's drag grip in the corner is the one diagonal ribbing in the panel and
                nothing else here can be resized by hand. */
              className="min-h-[44px] w-full resize-none rounded-pill border border-border bg-bg-elevated px-[13px] py-[10px] text-[13px] text-text-primary transition-colors focus:border-accent"
            />
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {tags.map((tag) => (
                <span
                  key={tag}
                  className="inline-flex h-7 items-center gap-1 rounded-pill bg-accent-soft px-2.5 text-[11.5px] font-medium text-accent"
                >
                  <Tag size={10} />
                  {tag}
                  <button
                    type="button"
                    onClick={() => setTags(tags.filter((x) => x !== tag))}
                    className="transition-colors hover:text-text-primary"
                    aria-label={t("common.delete")}
                  >
                    <X size={11} />
                  </button>
                </span>
              ))}
              <input
                value={tagInput}
                onChange={(event) => setTagInput(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Enter" || event.key === ",") {
                    event.preventDefault();
                    addTag();
                  }
                }}
                onBlur={addTag}
                placeholder={t("txnDetail.tagPlaceholder")}
                /* Her tag field is a PILL at 8/13, not a rounded box. */
                className="min-w-[120px] flex-1 rounded-full border border-border bg-bg-elevated px-[13px] py-[8px] text-[13px] text-text-primary transition-colors focus:border-accent"
              />
            </div>
          </PanelSection>

          {/* ── Split across categories ─────────────────────────────── */}
          <TransactionSplitEditor
            key={transaction.id}
            amount={transaction.amount}
            currency={transaction.currency}
            initialSplits={transaction.splits ?? []}
            saving={saving}
            onSave={(nextSplits) => patch({ id: transaction.id, body: { splits: nextSplits } })}
          />

          {/* ── Classification & actions ────────────────────────────── */}
          <PanelSection label={t("transactions.detailSectionActions")}>
            {transaction.categorization_source &&
              transaction.categorization_source !== "manual" && (
                <div className="mb-3 flex items-center justify-between gap-3 rounded-input bg-bg-elevated px-3 py-2.5">
                  <span className="inline-flex items-center gap-1.5 text-xs font-medium text-text-secondary">
                    <Brain size={13} />
                    {t("txnDetail.categorizationSource")}
                  </span>
                  <CatSourceBadge source={transaction.categorization_source} />
                </div>
              )}

            {/* In the totals or not: the badge the row carries, and the act. No colour — a state,
              not a severity (her answer of 24 September). Not on a row hidden as a duplicate,
              exactly as the row menu leaves it out there. */}
            {!transaction.duplicate_of_id && (
              <div className="mb-3 flex flex-wrap items-center gap-2">
                {leftOut && !categoryLeftOut && (
                  <span
                    data-testid="left-out-badge"
                    className="inline-flex rounded-full bg-bg-elevated px-[7px] py-[2px] text-[10.5px] font-semibold leading-none text-text-secondary"
                  >
                    {t("transactions.leftOutBadge")}
                  </span>
                )}
                <button
                  type="button"
                  onClick={toggleLeftOut}
                  className="inline-flex items-center rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[12px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
                >
                  {leftOut ? t("transactions.ctxCountAgain") : t("transactions.ctxLeaveOut")}
                </button>
              </div>
            )}

            {/* The transfer strip, and under it the other leg named by the reader (#1075). */}
            <TransferPartner transaction={transaction} accounts={accounts} />

            {/* Type override + contract — expenses only */}
            {(transaction.amount ?? 0) < 0 && (
              <div>
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5">
                  <span className="mr-1 text-[11.5px] text-text-secondary">
                    {t("txnDetail.typeOverrideTitle")}
                  </span>
                  <button
                    disabled={pinning || unpinning || notRecurring}
                    aria-pressed={subscriptionChipOn}
                    onClick={() => {
                      const key_value =
                        transaction.counterparty_iban ?? transaction.counterparty_name ?? "";
                      if (!key_value) {
                        setTypeOverrideMsg({
                          kind: "error",
                          text: t("txnDetail.typeOverrideNoKey"),
                        });
                        return;
                      }
                      setTypeOverrideMsg(null);
                      setOptimisticTab("subscriptions");
                      pinMutate(
                        {
                          tab: "subscriptions",
                          counterparty_iban: transaction.counterparty_iban ?? undefined,
                          counterparty_name: transaction.counterparty_name ?? undefined,
                        },
                        {
                          onSuccess: () => {
                            setOptimisticTab(null);
                            setTypeOverrideMsg({
                              kind: "ok",
                              text: t("txnDetail.typeOverrideSaved"),
                            });
                          },
                          onError: () => {
                            setOptimisticTab(null);
                            setTypeOverrideMsg({
                              kind: "error",
                              text: t("txnDetail.typeOverrideError"),
                            });
                          },
                        },
                      );
                    }}
                    className={cn(
                      "inline-flex items-center rounded-full border px-[12px] py-[5px] text-[11.5px] transition-colors disabled:opacity-[var(--disabled-opacity)]",
                      subscriptionChipOn
                        ? "border-transparent bg-selected font-semibold text-selected-text"
                        : "border-[color:var(--ctl-line)] bg-ctl-bg text-text-secondary hover:bg-ctl-bg-hover hover:text-text-primary",
                    )}
                  >
                    {t("subscriptions.sectionSubscriptions")}
                  </button>
                  <button
                    disabled={pinning || unpinning || notRecurring}
                    aria-pressed={fixedChipOn}
                    onClick={() => {
                      const key_value =
                        transaction.counterparty_iban ?? transaction.counterparty_name ?? "";
                      if (!key_value) {
                        setTypeOverrideMsg({
                          kind: "error",
                          text: t("txnDetail.typeOverrideNoKey"),
                        });
                        return;
                      }
                      setTypeOverrideMsg(null);
                      setOptimisticTab("fixed");
                      pinMutate(
                        {
                          tab: "fixed",
                          counterparty_iban: transaction.counterparty_iban ?? undefined,
                          counterparty_name: transaction.counterparty_name ?? undefined,
                        },
                        {
                          onSuccess: () => {
                            setOptimisticTab(null);
                            setTypeOverrideMsg({
                              kind: "ok",
                              text: t("txnDetail.typeOverrideSaved"),
                            });
                          },
                          onError: () => {
                            setOptimisticTab(null);
                            setTypeOverrideMsg({
                              kind: "error",
                              text: t("txnDetail.typeOverrideError"),
                            });
                          },
                        },
                      );
                    }}
                    className={cn(
                      "inline-flex items-center rounded-full border px-[12px] py-[5px] text-[11.5px] transition-colors disabled:opacity-[var(--disabled-opacity)]",
                      fixedChipOn
                        ? "border-transparent bg-selected font-semibold text-selected-text"
                        : "border-[color:var(--ctl-line)] bg-ctl-bg text-text-secondary hover:bg-ctl-bg-hover hover:text-text-primary",
                    )}
                  >
                    {t("subscriptions.sectionFixedCosts")}
                  </button>
                </div>
                {/* Leave out's shape: a badge for the state, one button for the act or its way back. */}
                {(notRecurring || offerNotRecurring) && (
                  <div className="mt-2 flex flex-wrap items-center gap-2">
                    {notRecurring && (
                      <span
                        data-testid="not-recurring-badge"
                        className="inline-flex rounded-full bg-bg-elevated px-[7px] py-[2px] text-[10.5px] font-semibold leading-none text-text-secondary"
                      >
                        {t("txnDetail.notRecurringBadge")}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={
                        notRecurring
                          ? () => setRecurringMark(null, t("txnDetail.recurringAgainDone"))
                          : () => void markNotRecurring()
                      }
                      className="inline-flex items-center rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[12px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
                    >
                      {notRecurring ? t("txnDetail.recurringAgain") : t("txnDetail.notRecurring")}
                    </button>
                  </div>
                )}
                {typeOverrideMsg && (
                  <p
                    className={cn(
                      "mt-1.5 text-xs",
                      typeOverrideMsg.kind === "ok" ? "text-income" : "text-expense",
                    )}
                  >
                    {typeOverrideMsg.text}
                  </p>
                )}

                {/* Contract details */}
                {showSubscriptionEditor && (
                  <div className="mt-4 border-t border-border-soft pt-4">
                    <p className="text-xs text-text-muted">
                      {!notRecurring &&
                      (subscriptionProfile?.is_subscription || transaction.is_subscription)
                        ? t("txnDetail.subscriptionDetected")
                        : t("txnDetail.subscriptionNotDetected")}
                    </p>

                    {subscriptionLoading ? (
                      <div className="mt-3 inline-flex items-center gap-1.5 text-xs text-text-muted">
                        <Loader2 size={12} className="animate-spin" />
                        {t("common.loading")}
                      </div>
                    ) : subscriptionError ? (
                      <p className="mt-3 text-xs text-danger">{t("common.loadError")}</p>
                    ) : !canEditSubscriptionProfile ? (
                      <p className="mt-3 text-xs text-text-muted">
                        {t("txnDetail.subscriptionNoStableKey")}
                      </p>
                    ) : !isRecognisedSubscription && !contractOpen ? (
                      /* P1 · NO FIELDS FOR A CONTRACT THAT DOES NOT EXIST. Five controls stood
                        here for a subscription the app has not recognised — four of them empty,
                        a status reading "Actief" for something that is not, and a delete button
                        with nothing to delete. That is the same rule as every other empty state
                        in this app: no zero where nothing was measured. The line says where it
                        stands, and one button opens the contract. */
                      <button
                        type="button"
                        onClick={() => setContractOpen(true)}
                        className="mt-3 inline-flex items-center gap-[6px] rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] py-[7px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
                      >
                        <Tag size={12} strokeWidth={stroke16(1.3)} aria-hidden />
                        {t("txnDetail.subscriptionMark")}
                      </button>
                    ) : (
                      <>
                        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-3">
                          <div className="w-40">
                            <label className={formLabelClass}>
                              {t("txnDetail.subscriptionStartDate")}
                            </label>
                            <DateInput
                              value={subscriptionStartDate}
                              onChange={setSubscriptionStartDate}
                              mode="day"
                              className={cn("w-full", fieldControlClass)}
                            />
                          </div>
                          <div className="w-40">
                            <label className={formLabelClass}>
                              {t("txnDetail.subscriptionEndDate")}
                            </label>
                            <DateInput
                              value={subscriptionContractEndDate}
                              onChange={setSubscriptionContractEndDate}
                              mode="day"
                              className={cn("w-full", fieldControlClass)}
                            />
                          </div>
                          <div className="w-40">
                            <label className={formLabelClass}>
                              {t("txnDetail.subscriptionStatus")}
                            </label>
                            <Select
                              value={subscriptionStatus}
                              onValueChange={(value) =>
                                setSubscriptionStatus(value as SubscriptionStatus)
                              }
                            >
                              <SelectTrigger className={fieldControlClass}>
                                <SelectValue placeholder={t("txnDetail.subscriptionStatus")} />
                              </SelectTrigger>
                              <SelectContent>
                                {statusOptions.map((option) => (
                                  <SelectItem key={option.value} value={option.value}>
                                    {option.label}
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                          </div>
                          <div className="w-52">
                            <label className={formLabelClass}>
                              {t("txnDetail.subscriptionBillingCycle")}
                            </label>
                            <Select
                              value={subscriptionBillingCycle}
                              onValueChange={(value) =>
                                setSubscriptionBillingCycle(
                                  value as SubscriptionBillingCycle | "__none__",
                                )
                              }
                            >
                              <SelectTrigger className={fieldControlClass}>
                                <SelectValue
                                  placeholder={t("txnDetail.subscriptionAutoFromDetection")}
                                />
                              </SelectTrigger>
                              <SelectContent>
                                <SelectItem value="__none__">
                                  {t("txnDetail.subscriptionAutoFromDetection")}
                                </SelectItem>
                                {billingOptions.map((option) => (
                                  <SelectItem key={option.value} value={option.value}>
                                    {option.label}
                                  </SelectItem>
                                ))}
                              </SelectContent>
                            </Select>
                          </div>
                          <div className="w-28">
                            <label className={formLabelClass}>
                              {t("txnDetail.subscriptionNoticePeriodDays")}
                            </label>
                            <input
                              ref={noticeRef}
                              type="number"
                              min={0}
                              max={3650}
                              step={1}
                              value={subscriptionNoticePeriodInput}
                              onChange={(event) =>
                                setSubscriptionNoticePeriodInput(event.target.value)
                              }
                              className={cn(
                                "w-full outline-none transition-colors focus:border-accent focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
                                fieldControlClass,
                              )}
                            />
                          </div>
                        </div>
                        {noticePeriodInvalid && (
                          <p className="mt-1.5 text-xs text-expense">
                            {t("txnDetail.subscriptionNoticePeriodInvalid")}
                          </p>
                        )}

                        {/* No Save here — the footer is the panel's one place to save.
                                    Clearing the contract is not a save, so it stays with the
                                    thing it clears. */}
                        <div className="mt-3 flex flex-wrap gap-2">
                          <PanelSecondaryButton
                            onClick={clearSubscriptionMetadata}
                            disabled={subscriptionSaving || !subscriptionProfile?.profile_exists}
                          >
                            {deletingSubscriptionProfile ? (
                              <Loader2 size={12} className="animate-spin" />
                            ) : (
                              <Trash2 size={12} />
                            )}
                            {t("common.delete")}
                          </PanelSecondaryButton>
                        </div>
                      </>
                    )}
                  </div>
                )}
              </div>
            )}

            <PanelSecondaryButton
              onClick={() => setExplainOpen(true)}
              className="w-full justify-center"
            >
              <Brain size={13} strokeWidth={stroke16(1.3)} />
              {t("txnDetail.explainCategorization")}
            </PanelSecondaryButton>

            {/* A3 · THE ONE THING HERE THAT UNDOES. It stood as bare red text between the two
              type chips, where it read as a third choice — and red at rest makes a row shout
              before anyone has reached for it. Same shape as the account card's delete: at the
              foot of the block, behind a rule, quiet in --ink3 and red only under the pointer. */}
            {(transaction.amount ?? 0) < 0 &&
              (transaction.counterparty_iban || transaction.counterparty_name) && (
                <div className="mt-[2px] border-t border-border-soft pt-[12px]">
                  <button
                    type="button"
                    disabled={pinning || unpinning}
                    onClick={() => void removeTypeOverride()}
                    className="inline-flex items-center gap-[6px] rounded-full px-[10px] py-[7px] text-[11.5px] text-text-muted transition-colors hover:text-danger disabled:opacity-[var(--disabled-opacity)]"
                  >
                    <Undo2 size={12} strokeWidth={stroke16(1.3)} aria-hidden />
                    {t("txnDetail.typeOverrideRemove")}
                  </button>
                </div>
              )}
          </PanelSection>

          {/* ── Attachments ─────────────────────────────────────────── */}
          <PanelSection label={t("txnDetail.attachments")}>
            <div className="flex flex-col gap-2">
              {(attachments ?? []).map((att) => (
                <div
                  key={att.id}
                  className="flex items-center gap-2.5 rounded-input border border-border bg-bg-elevated px-3 py-2"
                >
                  {att.file_missing ? (
                    /* NO THUMBNAIL AND NO LINK FOR A ROW WHOSE FILE IS GONE. Both would request a
                       404, and a broken image beside a dead link is how this looked before: a
                       receipt the reader could see and could not open, with nothing saying why. */
                    <FileText size={15} className="flex-shrink-0 text-text-subtle" />
                  ) : att.content_type.startsWith("image/") ? (
                    <div className="relative flex-shrink-0">
                      <Image
                        src={api.transactions.attachmentFileUrlById(att.id)}
                        alt={att.filename}
                        width={32}
                        height={32}
                        unoptimized
                        className="h-8 w-8 cursor-zoom-in rounded-[6px] border border-border-soft object-cover"
                        loading="lazy"
                        title={att.filename}
                        onMouseEnter={(event) => showAttachmentPreview(event, att.id, att.filename)}
                        onMouseMove={(event) => showAttachmentPreview(event, att.id, att.filename)}
                        onMouseLeave={hideAttachmentPreview}
                      />
                    </div>
                  ) : (
                    <FileText size={15} className="flex-shrink-0 text-text-muted" />
                  )}
                  {att.file_missing ? (
                    <span className="flex-1 truncate text-sm text-text-muted" title={att.filename}>
                      {att.filename}
                    </span>
                  ) : (
                    <a
                      href={api.transactions.attachmentFileUrlById(att.id)}
                      target="_blank"
                      rel="noreferrer"
                      className="flex-1 truncate text-sm text-accent hover:underline"
                    >
                      {att.filename}
                    </a>
                  )}
                  <span
                    className={
                      att.file_missing
                        ? "inline-flex items-center rounded-[6px] bg-danger/10 px-1.5 py-0.5 text-[10.5px] font-medium text-danger"
                        : "inline-flex items-center rounded-[6px] bg-text-primary/5 px-1.5 py-0.5 text-[10.5px] font-medium text-text-muted"
                    }
                  >
                    {att.file_missing
                      ? t("txnDetail.attachmentFileMissing")
                      : att.ocr_status.replace("_", " ")}
                  </span>
                  <span className="flex-shrink-0 text-[11.5px] tabular-nums text-text-muted">
                    {formatBytes(att.file_size)}
                  </span>
                  <button
                    type="button"
                    onClick={() => unlinkAttachment({ attachmentId: att.id })}
                    className="flex-shrink-0 text-[11.5px] text-text-subtle transition-colors hover:text-text-primary"
                    title={t("accountsPanel.unlink")}
                    aria-label={t("accountsPanel.unlink")}
                  >
                    {t("accountsPanel.unlink")}
                  </button>
                  <button
                    type="button"
                    onClick={() => void deleteAttachment(att.id)}
                    className="flex-shrink-0 text-text-subtle transition-colors hover:text-expense"
                    aria-label={t("common.delete")}
                  >
                    <Trash2 size={14} />
                  </button>
                </div>
              ))}
              {(attachments ?? []).length === 0 && (
                <p className="inline-flex items-center gap-1.5 text-xs text-text-muted">
                  <Paperclip size={12} />
                  {t("txnDetail.noAttachments")}
                </p>
              )}

              <input
                ref={fileInputRef}
                type="file"
                accept=".png,.jpg,.jpeg,.webp,.heic,.heif,.pdf,image/png,image/jpeg,image/webp,image/heic,image/heif,application/pdf"
                className="hidden"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  if (file) upload({ id: transaction.id, file });
                  if (fileInputRef.current) fileInputRef.current.value = "";
                }}
              />
              <PanelSecondaryButton
                onClick={() => fileInputRef.current?.click()}
                disabled={uploading}
                className={cn("mt-1 self-start", uploading && "cursor-wait opacity-50")}
              >
                <Upload size={13} strokeWidth={stroke16(1.3)} />
                {t("txnDetail.upload")}
              </PanelSecondaryButton>
            </div>
          </PanelSection>
        </>
      </SidePanel>

      {isClient &&
        attachmentPreview &&
        createPortal(
          <div
            className="pointer-events-none fixed z-[140] rounded-card border border-border-strong bg-bg-surface p-2 shadow-lg"
            style={{
              top: attachmentPreview.top,
              left: attachmentPreview.left,
              width: attachmentPreview.size,
            }}
          >
            <Image
              src={attachmentPreview.src}
              alt={attachmentPreview.filename}
              width={1200}
              height={1200}
              unoptimized
              className="h-[50vh] w-full rounded-lg bg-bg-surface object-contain"
              style={{ width: "100%", height: "50vh" }}
              loading="lazy"
            />
          </div>,
          document.body,
        )}

      <DecisionExplainDrawer
        open={explainOpen && open}
        transactionId={transaction.id}
        // #1358's one definition of waiting: no category, not an internal transfer, not filed by
        // the reader. A payment no stage placed keeps source `fallback`, so the source cannot say it.
        waiting={
          !transaction.is_manual_override &&
          !transaction.is_internal_transfer &&
          (!transaction.category_id || transaction.category_id === "cat_uncategorized")
        }
        onClose={() => setExplainOpen(false)}
      />
    </>
  );
}
