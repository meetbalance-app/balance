"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { Loader2, Trash2 } from "lucide-react";
import { DateInput } from "@/components/ui/date-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useDeleteSubscriptionProfile, useUpsertSubscriptionProfile } from "@/hooks/use-api";
import { useAttemptSave } from "@/hooks/use-attempt-save";
import { installationToday } from "@/lib/dates";
import { useT } from "@/lib/i18n/context";
import { useUndoToast } from "@/components/ui/undo-toast";
import { cn, formatEur } from "@/lib/utils";
import type { RecurringExpense, SubscriptionBillingCycle, SubscriptionStatus } from "@/lib/types";
import {
  PanelDestructiveButton,
  PanelFooter,
  PanelPrimaryButton,
  PanelSecondaryButton,
  PanelSection,
  PanelAttemptSummary,
  SidePanel,
} from "@/components/ui/side-panel";

interface SubscriptionProfileDrawerProps {
  open: boolean;
  item: RecurringExpense | null;
  onClose: () => void;
}

export function SubscriptionProfileDrawer({ open, item, onClose }: SubscriptionProfileDrawerProps) {
  const t = useT();
  const upsertMutation = useUpsertSubscriptionProfile();
  const deleteMutation = useDeleteSubscriptionProfile();
  const showUndo = useUndoToast();

  const [status, setStatus] = useState<SubscriptionStatus>("active");
  const [billingCycle, setBillingCycle] = useState<SubscriptionBillingCycle | "__none__">(
    "__none__",
  );
  const [contractEndDate, setContractEndDate] = useState<string>("");
  const [noticePeriodInput, setNoticePeriodInput] = useState<string>("");

  // The one local class left: a field control. Everything else — the eyebrow, the labels, the
  // three button kinds — now comes from the panel shell, which is the point of having one.
  const fieldControlClass =
    "h-10 rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] text-[13px] text-text-primary";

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
    if (!open || !item) {
      return;
    }
    setStatus(item.subscription_status ?? "active");
    setBillingCycle(item.subscription_billing_cycle ?? "__none__");
    setContractEndDate(item.contract_end_date ?? "");
    setNoticePeriodInput(item.notice_period_days != null ? String(item.notice_period_days) : "");
  }, [open, item]);

  const { failures, attempt } = useAttemptSave();
  const noticeRef = useRef<HTMLInputElement>(null);

  const noticePeriodValue = noticePeriodInput.trim() === "" ? null : Number(noticePeriodInput);

  const noticePeriodInvalid =
    noticePeriodInput.trim() !== "" &&
    (!Number.isInteger(noticePeriodValue) ||
      Number(noticePeriodValue) < 0 ||
      Number(noticePeriodValue) > 3650);

  const daysToContractEnd = useMemo(() => {
    if (!contractEndDate) {
      return null;
    }
    const end = new Date(`${contractEndDate}T00:00:00`);
    if (Number.isNaN(end.getTime())) {
      return null;
    }
    const now = installationToday();
    return Math.floor((end.getTime() - now.getTime()) / 86_400_000);
  }, [contractEndDate]);

  const noticeWindowWarning =
    daysToContractEnd != null &&
    noticePeriodValue != null &&
    Number.isFinite(noticePeriodValue) &&
    daysToContractEnd >= 0 &&
    daysToContractEnd <= noticePeriodValue;

  async function handleSave() {
    if (!item) return;
    /* Her `paneel.opslaanKnop`: never disabled on validity — say what is in the way instead. The
       silent `if (invalid) return;` was the same defect wearing the other coat: the button looked
       live, did nothing, and explained nothing. */
    if (
      !attempt([
        {
          ok: !noticePeriodInvalid,
          message: t("subscriptions.profileNoticePeriodInvalid"),
          ref: noticeRef,
        },
      ])
    ) {
      return;
    }
    const cycle = billingCycle === "__none__" ? null : billingCycle;
    await upsertMutation.mutateAsync({
      keyKind: item.key_kind,
      keyValue: item.key_value,
      // No start date, and the cycle only when the reader changed it: the sync fills both, and
      // this panel's copy can be older than the row (#2167). Left out, the server keeps it.
      body: {
        contract_end_date: contractEndDate || null,
        notice_period_days: noticePeriodValue,
        ...(cycle !== (item.subscription_billing_cycle ?? null) && { billing_cycle: cycle }),
        status,
      },
    });
    onClose();
  }

  // R14 — an UNDO, not a dialog: the delete drops one metadata row, and the upsert writes back
  // exactly the five fields it held and whose the cycle was (#2167), so the rollback is the row
  // again rather than something resembling it. Capture them BEFORE the call — the panel closes and
  // the recurring list is refetched, so `item` is gone by the time the undo can be pressed.
  async function handleDelete() {
    if (!item) {
      return;
    }
    const gone = {
      keyKind: item.key_kind,
      keyValue: item.key_value,
      label: item.label,
      body: {
        start_date: item.subscription_start_date ?? null,
        contract_end_date: item.contract_end_date,
        notice_period_days: item.notice_period_days,
        billing_cycle: item.subscription_billing_cycle,
        billing_cycle_by_reader: item.subscription_billing_cycle_by_reader,
        status: item.subscription_status ?? "active",
      },
    };
    await deleteMutation.mutateAsync({ keyKind: gone.keyKind, keyValue: gone.keyValue });
    onClose();
    showUndo({
      message: t("subscriptions.profileMetadataRemoved", { label: gone.label }),
      onUndo: () =>
        upsertMutation.mutate({
          keyKind: gone.keyKind,
          keyValue: gone.keyValue,
          body: gone.body,
        }),
    });
  }

  const saving = upsertMutation.isPending || deleteMutation.isPending;

  const cadenceLabels: Record<string, string> = {
    weekly: t("txnDetail.subscriptionBillingWeekly"),
    monthly: t("txnDetail.subscriptionBillingMonthly"),
    quarterly: t("txnDetail.subscriptionBillingQuarterly"),
    yearly: t("txnDetail.subscriptionBillingYearly"),
    unknown: t("txnDetail.subscriptionBillingUnknown"),
  };
  const cadenceText = item ? (cadenceLabels[item.cadence] ?? item.cadence) : "";

  return (
    <SidePanel
      open={open && !!item}
      onClose={onClose}
      // Category B: contract fields are edited in place.
      closeOnOutside={false}
      // Her `abonnement` case: an eyebrow naming the KIND, the subject as the title, and the
      // cadence + amount as the meta line — not a second figure beside the title, because the
      // panel is about the contract rather than about the amount.
      eyebrow={t("subscriptions.profileDetailHeader")}
      title={item?.label ?? ""}
      meta={
        item
          ? [
              `${formatEur(item.monthly_equivalent, "row")}${t("subscriptions.perMonth")}`,
              cadenceText,
            ].join(" · ")
          : undefined
      }
      closeDisabled={saving}
      summary={<PanelAttemptSummary failures={failures} />}
      footer={
        <PanelFooter
          destructive={
            <PanelDestructiveButton
              onClick={() => void handleDelete()}
              disabled={saving}
              className={cn(deleteMutation.isPending && "is-waiting")}
            >
              <Trash2 size={12} />
              {t("subscriptions.profileRemoveMetadata")}
            </PanelDestructiveButton>
          }
          secondary={
            <PanelSecondaryButton onClick={onClose} disabled={saving}>
              {t("common.close")}
            </PanelSecondaryButton>
          }
          primary={
            <PanelPrimaryButton onClick={() => void handleSave()} disabled={saving}>
              {/* The spinner stays — it says a request is in flight. The diskette went: the label
                already says what the button does, and it was the only icon in the foot. */}
              {upsertMutation.isPending && <Loader2 size={12} className="animate-spin" />}
              {t("subscriptions.profileSave")}
            </PanelPrimaryButton>
          }
        />
      }
    >
      {/* What the panel holds now — the status selected, the date entered — and only an active
        subscription, as the dashboard alert (#2060). */}
      {item && status === "active" && noticeWindowWarning && (
        <div className="rounded-card border border-warn/30 bg-warn-soft px-4 py-3 text-warn">
          <p className="text-[13px] font-semibold">{t("subscriptions.profileNoticePeriodOpen")}</p>
          <p className="mt-0.5 text-[11.5px]">
            {t("subscriptions.profileDaysLeft", { count: daysToContractEnd })}
          </p>
        </div>
      )}

      <PanelSection>
        <div className="flex flex-col gap-[6px]">
          <label className="label-micro">{t("subscriptions.profileStatus")}</label>
          <Select value={status} onValueChange={(value) => setStatus(value as SubscriptionStatus)}>
            <SelectTrigger className={fieldControlClass}>
              <SelectValue placeholder={t("subscriptions.profileStatusPlaceholder")} />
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

        <div className="flex flex-col gap-[6px]">
          <label className="label-micro">{t("subscriptions.profileBillingCycleOverride")}</label>
          <Select
            value={billingCycle}
            onValueChange={(value) =>
              setBillingCycle(value as SubscriptionBillingCycle | "__none__")
            }
          >
            <SelectTrigger className={fieldControlClass}>
              <SelectValue placeholder={t("subscriptions.profileBillingAutoDetection")} />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="__none__">
                {t("subscriptions.profileBillingAutoDetection")}
              </SelectItem>
              {billingOptions.map((option) => (
                <SelectItem key={option.value} value={option.value}>
                  {option.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <p className="text-[11.5px] text-text-muted">
            {t("subscriptions.profileDetectedCadence")}: {cadenceText}
          </p>
        </div>

        <div className="flex flex-col gap-[6px]">
          <label className="label-micro">{t("subscriptions.profileContractEndDate")}</label>
          <div className="flex items-center gap-[7px]">
            <DateInput
              value={contractEndDate}
              onChange={setContractEndDate}
              mode="day"
              className={cn("w-full", fieldControlClass)}
            />
            <PanelSecondaryButton
              onClick={() => setContractEndDate("")}
              className="shrink-0 px-[15px] py-[9px]"
            >
              {t("common.clear")}
            </PanelSecondaryButton>
          </div>
        </div>

        <div className="flex w-[130px] flex-col gap-[6px]">
          <label className="label-micro" htmlFor="notice-period">
            {t("subscriptions.profileNoticePeriodLabel")}
          </label>
          <input
            ref={noticeRef}
            id="notice-period"
            type="number"
            min={0}
            max={3650}
            step={1}
            value={noticePeriodInput}
            onChange={(event) => setNoticePeriodInput(event.target.value)}
            placeholder={t("subscriptions.profileNoticePeriodPlaceholder")}
            className={cn(
              "w-full outline-none transition-colors focus:border-accent focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
              fieldControlClass,
            )}
          />
          {noticePeriodInvalid && (
            <p className="text-[11.5px] text-expense">
              {t("subscriptions.profileNoticePeriodInvalid")}
            </p>
          )}
        </div>
      </PanelSection>
    </SidePanel>
  );
}
