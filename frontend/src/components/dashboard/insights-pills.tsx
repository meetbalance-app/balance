"use client";

import { memo, useCallback, useMemo, useState } from "react";
import { useRouter } from "next/navigation";
import { motion, AnimatePresence } from "framer-motion";
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  Info,
  PiggyBank,
  TrendingDown,
  TrendingUp,
  Calendar,
  CalendarCheck,
  CalendarClock,
  Zap,
  Repeat,
  Copy,
  HardDrive,
  DatabaseBackup,
  ShieldAlert,
  CloudOff,
  KeyRound,
  CalendarOff,
  CreditCard,
  Files,
  ArrowLeftRight,
  ArrowRight,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import {
  useAcknowledgeDashboardAlert,
  useAccounts,
  useCategoryName,
  useDashboardAlerts,
  useQuestionsStrip,
  useDashboardInsights,
  useSafeToSpend,
  usePatchTransaction,
} from "@/hooks/use-api";
import { stroke16 } from "@/lib/icon-stroke";
import { cn, formatEur, formatDate, formatDecimal } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useOpenAccountsPanel } from "@/components/dashboard/accounts-panel-door";
import { SettlementAccountDialog } from "@/components/settings/sections/settlement-account-dialog";
import { DuplicateSuspectsDialog } from "@/components/dashboard/duplicate-suspects-dialog";
import { CardDetail } from "@/components/ui/card-detail";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { HEADER_PANEL_DROP } from "@/components/layout/header-portal";
import type { DashboardAlert, DashboardInsight, InsightSeverity, InsightType } from "@/lib/types";
import { vlak } from "@/lib/motion";

const TYPE_ICON: Record<InsightType, LucideIcon> = {
  avg_deviation: TrendingDown,
  salary_delay: Calendar,
  large_debit: AlertTriangle,
  positive_month: CheckCircle2,
  merchant_spike: TrendingUp,
  price_creep: TrendingUp,
  new_recurring: Repeat,
  dormant_recurring: TrendingDown,
  subscription_creep: Repeat,
  duplicate_charge: Copy,
};

const ALERT_ICON: Record<DashboardAlert["kind"], LucideIcon> = {
  budget_overrun: Zap,
  budget_pace: TrendingUp,
  // Not an alarm and not a calendar: nothing is broken and nothing is late — a figure is being
  // counted twice until the reader says which account pays this card. So it takes the card.
  card_settlement_unknown: CreditCard,
  // The same card, for the same reason: nothing is broken, a figure is being withheld until the
  // reader says what this account is.
  card_sign_unestablished: CreditCard,
  duplicate_charge: Copy,
  low_balance: AlertTriangle,
  sync_error: AlertTriangle,
  goal_risk: PiggyBank,
  subscription_anomaly: TrendingDown,
  subscription_notice: Calendar,
  low_disk: HardDrive,
  upcoming_bill: Calendar,
  backup_stale: DatabaseBackup,
  backup_unverified: ShieldAlert,
  backup_offsite_missing: CloudOff,
  // No key to open the copies with, away from this server (#2081).
  backup_recovery_key_missing: KeyRound,
  // A hole in the record and a month that never closed: both are about the past being incomplete,
  // so both take the calendar rather than an alarm.
  history_gap: CalendarOff,
  month_unclosed: CalendarClock,
  months_closed: CalendarCheck,
  // Two sheets of the same statement: nothing is broken, a set of rows is being counted twice
  // until the reader presses the one button that hides the second copies (#847).
  double_import: Files,
  // A move between own accounts with one leg missing: the arrows of a transfer (#603).
  transfer_leg_loose: ArrowLeftRight,
};

type NotificationSeverity = InsightSeverity | "critical";

type UnifiedNotification = {
  id: string;
  severity: NotificationSeverity;
  label: string;
  /** Counterparty/merchant name occurring inside `label` — bolded in the inline
   *  (visible) notification only, never in the popover rows. */
  entity?: string | null;
  detail: string | null;
  icon: LucideIcon;
  source: "alert" | "insight" | "upcoming";
  acknowledgeable: boolean;
  alertId?: string;
  alertFingerprint?: string;
  /** The card whose settlement account is missing — the notification's way through to the one
   *  place that fact can be supplied. Null for every other kind (#413). */
  settlementAccountId?: string | null;
  /** The card whose balance sign nobody established, which is withholding the net worth — the
   *  notification's way to the accounts panel where the type is set (#1182). */
  signAccountId?: string | null;
  /** A statement imported twice: the notification's way to the duplicates screen, where the one
   *  button that hides the second copies lives (#847). */
  opensDuplicates?: boolean;
  /** A transfer leg standing alone (#603): the leg itself, and its unmarked other half when the
   *  server found exactly one look-alike on the resolved target account. */
  looseLeg?: { transactionId: string; counterpartId: string | null } | null;
};

/**
 * R19 — THE WHOLE INSIGHT ZONE IS BRONZE. Her ruling, and the reason is that the zone is one
 * thing with one identity: four marks that change colour per row make a traffic light out of it,
 * and a traffic light of four lamps tells you nothing. There is a hard reason underneath it too —
 * the notification dot sits in the CHROME, and a red dot there would be the only filled colour in
 * the header bar, which is exactly the boundary R17b guards.
 *
 * Severity still shows, but INSIDE the row: on the text or the badge. One coloured word per line,
 * not four coloured shapes around it.
 */
const ZONE_ICON = "text-[color:rgb(var(--accent2))]";
const ZONE_DOT = "bg-[color:rgb(var(--accent2))]";
/** The one place severity may still speak: the sentence itself. */
const SEVERITY_TEXT: Record<NotificationSeverity, string> = {
  critical: "text-danger",
  positive: "text-income",
  warning: "text-warn",
  info: "text-text-primary",
};

function NotificationInline({
  notification,
  className,
}: {
  notification: UnifiedNotification;
  className?: string;
}) {
  // Bold the counterparty/merchant name inside the visible notification (only here —
  // the popover rows keep the plain label).
  const { label, entity } = notification;
  const entityAt = entity ? label.indexOf(entity) : -1;
  const labelNode =
    entityAt >= 0 && entity ? (
      <>
        {label.slice(0, entityAt)}
        {/* 600 — G9. */}
        <strong className="text-text-primary [font-weight:600] [letter-spacing:0.01em]">
          {entity}
        </strong>
        {label.slice(entityAt + entity.length)}
      </>
    ) : (
      label
    );

  return (
    <span
      className={cn(
        "inline-flex min-w-0 items-center gap-2 leading-normal text-text-secondary",
        className,
      )}
      title={notification.label}
    >
      {/* NO GLYPH. Her header v2 draws the sentence alone: "Hypotheek is 60% duurder dan vorig
        jaar" with the name in ink at 600 and the rest in the softer ink. An icon in front made it
        a badge, and a badge asks to be clicked.

        13px, not the 12.5 her first kopregel document specified: 12.5 is not on her eight-rung
        ladder, and the same document counted zero sizes off it. She corrected both in v4.18 —
        this line and the title — so the count is true for the first time. */}
      <span className="truncate whitespace-nowrap text-[13px] font-normal">{labelNode}</span>
    </span>
  );
}

function NotificationPopoverRow({
  notification,
  onAcknowledge,
  acknowledgeLabel,
  acknowledgeDisabled,
  onResolveSettlement,
  onOpenDuplicates,
  onLooseLeg,
}: {
  notification: UnifiedNotification;
  onAcknowledge: (notification: UnifiedNotification) => void;
  acknowledgeLabel: string;
  acknowledgeDisabled: boolean;
  onResolveSettlement?: (accountId: string) => void;
  onOpenDuplicates?: () => void;
  /** #603: set or clear the internal-transfer mark on one row. */
  onLooseLeg?: (transactionId: string, internal: boolean) => void;
}) {
  const t = useT();
  const Icon = notification.icon;
  // Null off the board (the phone's sheet): the sentence stands without its door (#1182).
  const openAccountsPanel = useOpenAccountsPanel();

  return (
    /* Her notification row: 11/18 padding, a 6px unread dot, the kind's own icon, then the
      sentence over its detail, with the acknowledge button pinned at the end. Dot AND icon,
      because they say different things — the dot says this one is new, the icon says what
      kind of thing it is. */
    <div className="flex items-start gap-[10px] px-[18px] py-[11px]">
      <span
        className={cn("mt-[6px] inline-block h-[6px] w-[6px] flex-none rounded-full", ZONE_DOT)}
        aria-hidden="true"
      />
      <Icon
        size={14}
        strokeWidth={1.35}
        className={cn(ZONE_ICON, "mt-[2px] flex-none")}
        aria-hidden="true"
      />
      <div className="min-w-0 flex-1">
        {/* Severity lives HERE now, on the sentence — one coloured word per line rather than four
          coloured shapes around it. */}
        <p
          className={cn(
            // 13, not 12.5 — G3. Her notification title is the 12.5 with line-height 1.4,
            // one of the seven she counts as off-ladder leftovers in her own drawing.
            "min-w-0 whitespace-normal break-words text-[13px] leading-[1.4]",
            SEVERITY_TEXT[notification.severity],
          )}
        >
          {notification.label}
        </p>
        {notification.detail && (
          <p className="mt-[2px] whitespace-normal break-words text-[11.5px] leading-[1.4] text-text-muted">
            {notification.detail}
          </p>
        )}
        {notification.settlementAccountId && onResolveSettlement && (
          /* The reason this notification exists is to bring the reader to the one place the fact
             can be supplied — the SAME dialog the account row opens, not a second form. Quiet, and
             under the sentence rather than beside the acknowledge control: acknowledging dismisses
             the warning, this answers it, and they must not read as two equal buttons. */
          <button
            type="button"
            onClick={() => onResolveSettlement(notification.settlementAccountId as string)}
            className="mt-[3px] text-[11.5px] leading-[1.4] text-text-muted underline-offset-2 hover:underline"
          >
            {tr(t, "alerts.cardSettlementUnknownAction", "Set the settlement account")}
          </button>
        )}
        {notification.signAccountId && openAccountsPanel && (
          /* The cure is on the account card — the type picker, or the stand — and the card lives
             in the accounts panel. Same quiet door, same reason (#1182). */
          <button
            type="button"
            onClick={openAccountsPanel}
            className="mt-[3px] text-[11.5px] leading-[1.4] text-text-muted underline-offset-2 hover:underline"
          >
            {tr(t, "alerts.cardSignUnestablishedAction", "Open the account")}
          </button>
        )}
        {notification.looseLeg && onLooseLeg && (
          /* TWO HANDLINGS, her form (#603): mark the other leg — only when the server found exactly
             one look-alike — or say this is not a transfer, which takes the mark off this leg. Both
             are the ordinary PATCH the row's own panel uses; neither is a second form. */
          <span className="mt-[3px] flex flex-wrap gap-x-[12px] gap-y-[2px]">
            {notification.looseLeg.counterpartId && (
              <button
                type="button"
                data-loose-leg-action="mark"
                onClick={() => onLooseLeg(notification.looseLeg!.counterpartId as string, true)}
                className="text-[11.5px] leading-[1.4] text-text-muted underline-offset-2 hover:underline"
              >
                {t("alerts.transferLegLooseMark")}
              </button>
            )}
            <button
              type="button"
              data-loose-leg-action="unmark"
              onClick={() => onLooseLeg(notification.looseLeg!.transactionId, false)}
              className="text-[11.5px] leading-[1.4] text-text-muted underline-offset-2 hover:underline"
            >
              {t("alerts.transferLegLooseNotATransfer")}
            </button>
          </span>
        )}
        {notification.opensDuplicates && onOpenDuplicates && (
          /* The cure is one button on the duplicates screen; same quiet door (#847). */
          <button
            type="button"
            onClick={onOpenDuplicates}
            className="mt-[3px] text-[11.5px] leading-[1.4] text-text-muted underline-offset-2 hover:underline"
          >
            {tr(t, "alerts.doubleImportAction", "Open the duplicates")}
          </button>
        )}
      </div>
      {notification.acknowledgeable && (
        <button
          type="button"
          onClick={() => onAcknowledge(notification)}
          disabled={acknowledgeDisabled}
          title={acknowledgeLabel}
          aria-label={acknowledgeLabel}
          className="inline-flex h-[29px] w-[29px] flex-none items-center justify-center rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg text-text-secondary transition-colors hover:text-income disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
        >
          {/* 13px AND 1.30 PAINTED, the same as the star in the counter beside it. It stood at
            12 with a raw 1.6 — which lucide draws at 1.07 on its 24-unit grid — so the two marks
            that sit closest together in this bar were the only pair in it wearing two different
            weights. Her complete header of 9 September names exactly that: "op je afdruk zijn dat
            nog twee verschillende diktes". */}
          <Check size={13} strokeWidth={stroke16(1.3)} />
        </button>
      )}
    </div>
  );
}

/** The alerts that are about the machine rather than the money: their own row, not this line. */
const BOX_ALERT_KINDS = new Set<string>([
  "low_disk",
  "backup_stale",
  "backup_unverified",
  "backup_offsite_missing",
  "backup_recovery_key_missing",
]);

/**
 * THE BOX'S OWN ROW — #765 §5. Disk space and backup health, drawn under the page head and only
 * while there is something to say: one muted sentence per notice, the kind's glyph in front (a
 * glyph is allowed here — this row is not her "one sentence about your money"), and the same
 * "mark as seen" the money line offers where the alert carries a fingerprint. No row when there
 * is nothing: the money line is the one that stays and says why it is empty; this one is a notice.
 */
export function BoxNotices() {
  const t = useT();
  const catName = useCategoryName();
  const { data: alertsData } = useDashboardAlerts();
  const acknowledgeAlertMutation = useAcknowledgeDashboardAlert();
  const notices = useMemo(
    () =>
      (alertsData ?? [])
        .filter((a) => BOX_ALERT_KINDS.has(a.kind))
        .map((alert) => mapAlertToNotification(alert, t, catName)),
    [alertsData, t, catName],
  );
  if (notices.length === 0) return null;
  const acknowledgeLabel = tr(t, "alerts.markSeen", "Mark as seen");
  return (
    <div
      role="list"
      aria-label={t("alerts.title")}
      data-box-notices=""
      className="flex flex-col gap-[4px]"
    >
      {notices.map((notice) => {
        const Icon = notice.icon;
        const { alertId, alertFingerprint } = notice;
        return (
          <div
            key={notice.id}
            role="listitem"
            className="flex min-w-0 items-center gap-[8px]"
            data-box-notice={notice.severity}
          >
            <Icon
              size={13}
              strokeWidth={stroke16(1.3)}
              className={cn("flex-none", SEVERITY_TEXT[notice.severity])}
              aria-hidden="true"
            />
            <NotificationInline notification={notice} className="min-w-0 flex-1" />
            {notice.acknowledgeable && alertId && alertFingerprint && (
              <button
                type="button"
                onClick={() =>
                  acknowledgeAlertMutation.mutate({ alertId, fingerprint: alertFingerprint })
                }
                disabled={acknowledgeAlertMutation.isPending}
                title={acknowledgeLabel}
                aria-label={acknowledgeLabel}
                className="inline-flex h-[24px] w-[24px] flex-none items-center justify-center rounded-full text-text-muted hover:text-text-primary"
              >
                <Check size={13} strokeWidth={stroke16(1.3)} />
              </button>
            )}
          </div>
        );
      })}
    </div>
  );
}

export const InsightsPills = memo(function InsightsPills() {
  const t = useT();
  /* THE RESOLVER, THREADED. `alertText` and `insightLabel` are plain functions, not components, so
     the hook is declared here and handed down — the same shape `figure-steps.ts` takes. Without it
     a budget alert reads "Groceries 34% over budget" under Dutch chrome, because `alert.label` is
     the DATABASE name and the database is seeded in English. */
  const catName = useCategoryName();
  const { data: alertsData } = useDashboardAlerts();
  const { data: questionsStrip } = useQuestionsStrip();
  const questionCount = questionsStrip?.open_with_impact ?? 0;
  const router = useRouter();
  // The SAME dialog the account row in Settings opens — two doors into one place, which is the
  // whole of her A14 the right way round. Rendering a second form here would be two forms.
  const [settlementAccountId, setSettlementAccountId] = useState<string | null>(null);
  // The duplicates screen, opened from the notice — the same dialog the table's own button opens.
  const [duplicatesOpen, setDuplicatesOpen] = useState(false);
  const { data: accountsForSettlement } = useAccounts();
  const settlementAccount =
    (accountsForSettlement ?? []).find((a) => a.id === settlementAccountId) ?? null;
  const { data: insightsData } = useDashboardInsights();
  /* HER THIRD SOURCE. Her Meldingen panel is mostly EXPECTATIONS — "Zilveren Kruis verwacht op
     31 jul 2026 · ~€ 42,00" — where ours held only observations about what already happened.
     Both belong there: an alert says something went wrong, an insight says something is odd, and
     an upcoming charge says what is about to leave. Only the third answers "what should I keep
     in the account this week", which is the question the bell gets opened for.

     No new endpoint: these are the same bills the Veilig card already holds back. */
  const { data: safeData } = useSafeToSpend();
  const acknowledgeAlertMutation = useAcknowledgeDashboardAlert();
  // #603: the two handlings on a loose transfer leg are the row's own PATCH.
  const patchTransaction = usePatchTransaction();
  const [popoverOpen, setPopoverOpen] = useState(false);

  const acknowledgeLabel = tr(t, "alerts.markSeen", "Mark as seen");
  const acknowledgeAllLabel = tr(t, "alerts.markAllSeen", "Mark all as seen");

  const acknowledgeAlert = useCallback(
    (notification: UnifiedNotification) => {
      if (
        !notification.acknowledgeable ||
        !notification.alertId ||
        !notification.alertFingerprint
      ) {
        return;
      }
      acknowledgeAlertMutation.mutate({
        alertId: notification.alertId,
        fingerprint: notification.alertFingerprint,
      });
    },
    [acknowledgeAlertMutation],
  );

  const notifications = useMemo(() => {
    /* THE BOX IS NOT THE MONEY (#765 §5, the owner's decision of 20 September 2026). Disk space
       and backup health come out of `shutil.disk_usage()` and the backup log, not out of the
       ledger, and this line is the place the design reserves for one thing about your money — on
       a full disk the first sentence a new reader saw was "Low disk space". They go to their own
       row (`BoxNotices`, under the page head); here they are left out. */
    const alerts = (alertsData ?? []).filter((a) => !BOX_ALERT_KINDS.has(a.kind));
    const insights = insightsData ?? [];

    /* Her panel lists the coming charges in DATE order and stops at five: past that it stops
       being "what is about to happen" and becomes the recurring card. A row its card covers is no
       bill (#3065): it is kept at zero only to carry the reader's answer, in Safe to spend's list. */
    const upcoming = (safeData?.bills ?? []).filter((bill) => !bill.covered_by_card).slice(0, 5);

    /* Both come out of the same recurring detection — the alert fires three days ahead (short on
       purpose: it also drives a push notification, and a wide window would buzz the phone every
       day it stays true), the bills list runs to month end. So when the bills are loaded they
       OWN this row: same charge, further ahead, with the date and the amount her rows carry. */
    const dedupe = upcoming.length > 0 ? alerts.filter((a) => a.kind !== "upcoming_bill") : alerts;

    return [
      ...dedupe.map((alert) => mapAlertToNotification(alert, t, catName)),
      ...insights.map((insight) => mapInsightToNotification(insight, t, catName)),
      ...upcoming.map((bill) => mapUpcomingToNotification(bill, t)),
    ];
    /* `catName` closes over the active locale, so it belongs in this array: left out, the list
       keeps the names it built on first render and a language switch redraws it in the old one. */
  }, [alertsData, insightsData, safeData, t, catName]);

  const primaryNotification = notifications[0] ?? null;
  const acknowledgeable = notifications.filter((n) => n.acknowledgeable);
  const remainingNotifications = notifications.slice(1);
  const hiddenCount = remainingNotifications.length;

  /* HER RULE, from `lege kaarten`: Meldingen is `wacht`, and its sentence is the reassurance
     itself — since her answer A13 (#2181) only "Niets dat je aandacht vraagt." A row that
     DISAPPEARS cannot say that. It also makes the zone jump: the whole
     KPI block moved up by a line whenever the last alert was cleared, so the reader lost the
     place they were reading. The row stays, and says why it is empty. */

  return (
    <AnimatePresence>
      <motion.div
        /* OPACITY ALONE — her rule 3: never height and travel on the same face. This
           faded AND slid 4px, which is the second movement that makes a transition feel
           gluey rather than the first one being too slow. */
        initial={{ opacity: 0 }}
        animate={{ opacity: 1 }}
        exit={{ opacity: 0 }}
        transition={vlak}
        className="flex w-full min-w-0 items-center gap-[14px]"
      >
        {/* R31 — REST TAKES DETAIL AWAY, NEVER A CONTROL. The sentence carries `data-detail` and
          folds in Zen; the check and the counter below do not, because this is the only place
          they exist and a mode that hides a control is a trap rather than rest. */}
        <CardDetail className="min-w-0 flex-1 overflow-hidden">
          <div role="list" aria-label={t("alerts.title")} className="min-w-0 overflow-hidden">
            {primaryNotification ? (
              <span role="listitem" className="inline-flex min-w-0 max-w-full">
                <NotificationInline notification={primaryNotification} className="max-w-full" />
              </span>
            ) : (
              <span className="block truncate text-[11.5px] leading-normal text-text-muted">
                {t("alerts.emptyLine")}
              </span>
            )}
          </div>
        </CardDetail>

        <div className="flex shrink-0 items-center gap-[7px]">
          {/* HER BUTTON IS "ALL READ", not "mark this one". It used to appear only when the top
            notification happened to carry a fingerprint, so the row's shape changed depending on
            which alert had floated to the top — and clearing one left the next one behind, which
            is not what a reader means by clearing the line. Now it takes everything that CAN be
            acknowledged, and it is absent only when nothing can. */}
          {acknowledgeable.length > 0 && (
            <button
              type="button"
              onClick={() => acknowledgeable.forEach(acknowledgeAlert)}
              disabled={acknowledgeAlertMutation.isPending}
              title={acknowledgeAllLabel}
              aria-label={acknowledgeAllLabel}
              className="inline-flex h-[24px] w-[24px] items-center justify-center rounded-full text-text-muted hover:text-text-primary"
            >
              {/* The row's size and the row's weight: 13px, and `stroke16` because lucide draws
                on 24. It stood at 12/1.6, which paints 0.80px — thinner than the star beside it
                and thinner than everything in the chrome row below. */}
              <Check size={13} strokeWidth={stroke16(1.3)} />
            </button>
          )}

          {hiddenCount > 0 && (
            <Popover open={popoverOpen} onOpenChange={setPopoverOpen}>
              <PopoverTrigger asChild>
                <button
                  type="button"
                  onMouseEnter={() => setPopoverOpen(true)}
                  className="inline-flex h-[24px] items-center gap-[5px] rounded-full px-[2px] text-[13px] text-text-muted hover:text-text-primary"
                  aria-label={`${t("alerts.title")} +${hiddenCount}`}
                >
                  {/* Her sparkle is ONE four-pointed star on a 1.3 stroke. Lucide's `Sparkles`
                    draws a cluster of four marks at stroke 2, which at 11px reads as a smudge
                    next to a counter — three glyphs where the design has one.
                    13px, AND THE REASON IS NO LONGER "the size of every glyph in the row under
                    it" — that one expired when the row moved. Her ruling of 9 September: a glyph
                    standing ALONE is 16 in a box of 24, and a glyph beside a word or a number
                    takes that neighbour's size. This one has `+{hiddenCount}` beside it, so it is
                    never the 16; it is whatever the counter is, and it moves when the counter
                    moves.

                    HER REASON RESTED ON A NUMBER THAT WAS NOT THIS TREE'S, and the measurement
                    went back to her rather than being guessed at. She wrote "dat getal is 13",
                    and the counter beside this star rendered at 11.5 while the pill labels in the
                    same row were 13. Under her own rule the pair has to be one number, and which
                    of the two moves is a drawing question. She answered it on 10 September: *"De
                    teller is de afwijking. De knop gaat naar 13."* Her reason is the row: 11.5 is
                    the ladder's secondary text — the sentence under an answer — and a `+14` in a
                    pill is not secondary text, it is the figure the pill exists for. So the button
                    carries 13, the star keeps 13, and the star still takes its neighbour's size
                    because its neighbour is now on the size of its own row.

                    The ochre stays, because here it means "new" and that is a signal rather than
                    chrome. */}
                  <svg
                    width="13"
                    height="13"
                    viewBox="0 0 16 16"
                    fill="none"
                    stroke="currentColor"
                    strokeWidth="1.3"
                    strokeLinejoin="round"
                    className="flex-none"
                    style={{ color: "rgb(var(--accent2))" }}
                    aria-hidden="true"
                  >
                    <path d="M8 1.8l1.7 4.5 4.5 1.7-4.5 1.7L8 14.2l-1.7-4.5L1.8 8l4.5-1.7z" />
                  </svg>
                  <span>{`+${hiddenCount}`}</span>
                </button>
              </PopoverTrigger>
              {/* Her panel: 520px, the title on its own with a rule under it, then the rows,
                each closed by a rule of its own so the last one has an edge to end on. The
                horizontal padding lives in the ROWS rather than here, so a row's hover and its
                rule both run the full width of the panel instead of stopping 12px short. */}
              <PopoverContent
                align="end"
                sideOffset={HEADER_PANEL_DROP}
                className="w-[min(97vw,520px)] p-0 pb-[6px] pt-[15px]"
                onMouseEnter={() => setPopoverOpen(true)}
                onMouseLeave={() => setPopoverOpen(false)}
              >
                <p className="border-b border-border-soft px-[18px] pb-[12px] text-[13px] font-semibold text-text-primary">
                  {t("alerts.title")}
                </p>
                {/* THE QUESTIONS, COUNTED AS QUESTIONS (#1310, her answer of 23 September 2026):
                    "{n} questions about your spending", not a number of transactions, and the
                    whole line goes to the question screen — one of its three doors. The count is
                    the strip's own, so the drawer and the dashboard cannot disagree about it. */}
                {questionCount > 0 && (
                  <button
                    type="button"
                    onClick={() => {
                      setPopoverOpen(false);
                      router.push("/questions");
                    }}
                    className="flex w-full items-center justify-between gap-3 border-b border-border-soft px-[18px] py-[12px] text-left transition-colors hover:bg-bg-elevated/40"
                  >
                    <span className="text-[13px] text-text-secondary">
                      {t("alerts.questionsLine", { count: questionCount })}
                    </span>
                    <ArrowRight size={12} className="flex-none text-text-muted" />
                  </button>
                )}
                <div className="max-h-80 overflow-y-auto overflow-x-hidden">
                  {notifications.length === 0 && !questionCount ? (
                    /* Her empty panel: one centred line that says the mechanism, not "0 items". */
                    <p className="px-[18px] py-[22px] text-center text-[13px] text-text-muted">
                      {t("alerts.emptyPanel")}
                    </p>
                  ) : (
                    notifications.map((notification) => (
                      <div key={notification.id} className="border-b border-border-soft">
                        <NotificationPopoverRow
                          notification={notification}
                          onAcknowledge={acknowledgeAlert}
                          acknowledgeLabel={acknowledgeLabel}
                          acknowledgeDisabled={acknowledgeAlertMutation.isPending}
                          onResolveSettlement={(id) => {
                            setPopoverOpen(false);
                            setSettlementAccountId(id);
                          }}
                          onOpenDuplicates={() => {
                            setPopoverOpen(false);
                            setDuplicatesOpen(true);
                          }}
                          onLooseLeg={(transactionId, internal) =>
                            patchTransaction.mutate({
                              id: transactionId,
                              body: { is_internal_transfer: internal },
                            })
                          }
                        />
                      </div>
                    ))
                  )}
                </div>
              </PopoverContent>
            </Popover>
          )}
        </div>
      </motion.div>
      {settlementAccount && (
        <SettlementAccountDialog
          account={settlementAccount}
          onClose={() => setSettlementAccountId(null)}
        />
      )}
      {duplicatesOpen && <DuplicateSuspectsDialog onClose={() => setDuplicatesOpen(false)} />}
    </AnimatePresence>
  );
});

function formatMonthName(year: number, month: number): string {
  return new Intl.DateTimeFormat(getActiveBcp47(), { month: "long", year: "numeric" }).format(
    new Date(year, month - 1, 1),
  );
}

function tr(
  t: ReturnType<typeof useT>,
  key: string,
  fallback: string,
  vars?: Record<string, string | number>,
): string {
  const translated = t(key, vars);
  if (translated === key) {
    return interpolateFallback(fallback, vars);
  }
  return translated;
}

function interpolateFallback(template: string, vars?: Record<string, string | number>): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name) => {
    if (name in vars) return String(vars[name]);
    return match;
  });
}

/**
 * A charge that has not happened yet — her row shape: the name, when it is expected, and roughly
 * what for.
 *
 * `~` on the amount is not decoration: a recurring charge is an ESTIMATE from the last ones seen,
 * and printing it as an exact figure claims a precision the detection does not have. Her own
 * panel writes it that way ("~€ 42,00") and her uncertain-item rules say the same thing twice.
 */
function mapUpcomingToNotification(
  // `amount` may be absent: a charge billed in a currency with no rate is still coming, and the
  // pill still names it and dates it — formatEur prints the dash where the estimate would be.
  bill: { label: string; amount: number | null; expected_date: string },
  t: ReturnType<typeof useT>,
): UnifiedNotification {
  return {
    id: `upcoming:${bill.expected_date}:${bill.label}`,
    severity: "info",
    label: tr(t, "alerts.upcomingBill", "{name} expected {date}", {
      name: bill.label,
      date: formatDate(bill.expected_date),
    }),
    entity: bill.label,
    /* No sign, and not because the gate is easier that way: her own row reads "~EUR 42,00", and
       the backend sends these already positive (`projected_amount = abs(...)`) exactly like the
       `upcoming_bill` alert two functions down. Everything in this list leaves the account; a
       minus in front of every line would be noise, and the `~` is the thing that carries meaning
       here — the amount is an estimate from the charges seen before, not a booked figure. */
    detail: tr(t, "alerts.upcomingBillDetail", "~{amount}", {
      amount: formatEur(bill.amount, "row"),
    }),
    icon: CalendarClock,
    source: "upcoming",
    acknowledgeable: false,
  };
}

/**
 * The second line of an insight row: the two figures the headline compares.
 *
 * Her Meldingen rows are two-line without exception — "Odido: 61% onder het gemiddelde" over
 * "€ 18,25 tegen de gebruikelijke € 47,20". Ours carried the headline and nothing under it, so
 * the row said how far off the month was without ever saying off WHAT. The numbers were already
 * on the wire; only the line was missing.
 *
 * Silent where the type has no pair to show — a delayed salary has one date, not two amounts, and
 * inventing a second figure there would be worse than the blank.
 */
function insightDetail(insight: DashboardInsight, t: ReturnType<typeof useT>): string | null {
  const p = insight.params ?? {};
  const current = typeof p.current === "number" ? p.current : null;
  const avg = typeof p.avg === "number" ? p.avg : null;
  if (current != null && avg != null) {
    return tr(t, "alerts.insightVersus", "{current} against the usual {average}", {
      current: formatEur(current, "row"),
      average: formatEur(avg, "row"),
    });
  }
  return null;
}

function mapInsightToNotification(
  insight: DashboardInsight,
  t: ReturnType<typeof useT>,
  catName: (id: string, fallback: string) => string,
): UnifiedNotification {
  return {
    id: `insight:${insight.id}`,
    severity: insight.severity,
    label: insightLabel(insight, t, catName),
    entity: insight.params?.name != null ? String(insight.params.name) : null,
    detail: insightDetail(insight, t),
    icon: TYPE_ICON[insight.type] ?? Info,
    source: "insight",
    acknowledgeable: false,
  };
}

/** Alert kinds whose `label` is a counterparty/merchant name that appears verbatim in
 *  the rendered label (so it can be bolded in the visible notification, like insights). */
const COUNTERPARTY_ALERT_KINDS = new Set<DashboardAlert["kind"]>([
  "subscription_anomaly",
  "subscription_notice",
  "duplicate_charge",
]);

function mapAlertToNotification(
  alert: DashboardAlert,
  t: ReturnType<typeof useT>,
  catName: (id: string, fallback: string) => string,
): UnifiedNotification {
  const text = alertText(alert, t, catName);
  const fingerprint = alert.fingerprint ?? undefined;
  return {
    id: `alert:${alert.id}`,
    severity: alert.severity,
    label: text.label,
    entity: COUNTERPARTY_ALERT_KINDS.has(alert.kind) ? alert.label || null : null,
    detail: text.detail,
    icon: ALERT_ICON[alert.kind] ?? AlertCircle,
    source: "alert",
    // The account a reader can ACT on from here. Only for the kinds where the notification has
    // somewhere to send them: a warning that says your spending counts twice and then does not
    // say where to fix it is half a door (#413).
    settlementAccountId:
      alert.kind === "card_settlement_unknown" ? (alert.account_id ?? null) : null,
    signAccountId: alert.kind === "card_sign_unestablished" ? (alert.account_id ?? null) : null,
    opensDuplicates: alert.kind === "double_import",
    looseLeg:
      alert.kind === "transfer_leg_loose" && alert.transaction_id
        ? { transactionId: alert.transaction_id, counterpartId: alert.counterpart_id ?? null }
        : null,
    acknowledgeable: fingerprint !== undefined,
    alertId: alert.id,
    alertFingerprint: fingerprint,
  };
}

function resolveSyncText(
  value: string | null | undefined,
  t: ReturnType<typeof useT>,
): string | null {
  if (!value) return null;
  if (value === "alert.msg.tokenExpired") {
    return t("header.statusTokenExpired");
  }
  if (value === "alert.msg.tokenExpiringSoon") {
    return t("header.statusTokenExpiring", { days: "..." });
  }
  const expiringDaysPrefix = "alert.msg.tokenExpiringDays:";
  if (value.startsWith(expiringDaysPrefix)) {
    const days = Number(value.slice(expiringDaysPrefix.length));
    if (Number.isFinite(days)) {
      return t("header.statusTokenExpiring", { days });
    }
    return t("header.statusTokenExpiring", { days: 0 });
  }
  if (value === "alert.label.bankConnection" || value === "alert.label.sync") {
    return t("header.sync");
  }
  return value;
}

export function alertText(
  alert: DashboardAlert,
  t: ReturnType<typeof useT>,
  catName: (id: string, fallback: string) => string,
): { label: string; detail: string | null } {
  switch (alert.kind) {
    case "budget_overrun":
      return {
        label: t("alerts.budgetOverrun", {
          category: alert.category_id ? catName(alert.category_id, alert.label) : alert.label,
          pct: Math.round(alert.pct ?? 0),
        }),
        detail:
          alert.amount != null && alert.limit != null
            ? t("alerts.amountOfLimit", {
                amount: formatEur(alert.amount, "row"),
                limit: formatEur(alert.limit, "row"),
              })
            : null,
      };
    case "budget_pace": {
      const paceVars = {
        category: alert.category_id ? catName(alert.category_id, alert.label) : alert.label,
        pct: Math.round(alert.pct ?? 0),
      };
      // No projection where a planned payment has no price (#1984): `pct` is then the least.
      if (alert.amount == null) {
        return {
          label: tr(
            t,
            "alerts.budgetPaceAtLeast",
            "{category} on pace for at least {pct}% of budget",
            paceVars,
          ),
          detail: tr(
            t,
            "alerts.budgetPaceUnpriced",
            "A planned payment has no exchange rate, so it is not in this figure",
            {},
          ),
        };
      }
      return {
        label: tr(t, "alerts.budgetPace", "{category} on pace for {pct}% of budget", paceVars),
        detail:
          alert.limit != null
            ? tr(t, "alerts.budgetPaceDetail", "Projected {amount} of {limit} this month", {
                amount: formatEur(alert.amount, "row"),
                limit: formatEur(alert.limit, "row"),
              })
            : null,
      };
    }
    case "card_settlement_unknown":
      return {
        label: tr(t, "alerts.cardSettlementUnknown", "{account} — settlement account unknown", {
          account: alert.label,
        }),
        // No amount, deliberately: the figures are overstated by a number nobody can state until
        // the reader answers, and inventing one here would be the very mistake being reported.
        detail: tr(
          t,
          "alerts.cardSettlementUnknownDetail",
          "Spending on this card is counted twice — set the IBAN you pay it at",
          {},
        ),
      };
    case "card_sign_unestablished":
      return {
        label: tr(t, "alerts.cardSignUnestablished", "{account} — card balance without a sign", {
          account: alert.label,
        }),
        // No amount, again deliberately: the bank sent a positive figure on a card and no sign,
        // so the app refuses to add it up — and it must not print it here either.
        detail: tr(
          t,
          "alerts.cardSignUnestablishedDetail",
          "Your net worth is withheld until this is settled. Set the type to a payment account if this is not a credit card, or enter what the card owes.",
          {},
        ),
      };
    case "duplicate_charge":
      return {
        label: tr(t, "alerts.duplicateCharge", "Possible double charge at {merchant}", {
          merchant: alert.label,
        }),
        detail:
          alert.amount != null
            ? tr(
                t,
                "alerts.duplicateChargeDetail",
                "{amount} charged twice — verify it isn't a duplicate",
                {
                  amount: formatEur(alert.amount, "row"),
                },
              )
            : null,
      };
    case "low_balance":
      return {
        label: t("alerts.lowBalance", { account: alert.label }),
        detail:
          alert.amount != null && alert.limit != null
            ? t("alerts.balanceUnder", {
                balance: formatEur(alert.amount, "row"),
                limit: formatEur(alert.limit, "row"),
              })
            : null,
      };
    case "sync_error":
      return {
        label: t("header.sync"),
        detail: resolveSyncText(alert.message, t) ?? resolveSyncText(alert.label, t),
      };
    case "low_disk":
      return {
        label: tr(t, "alerts.lowDisk", "Low disk space ({pct}% used)", {
          pct: Math.round(alert.pct ?? 0),
        }),
        detail: alert.message,
      };
    // The backup trio carries its explanation in the label; the backend `message` stays the
    // detail line, matching low_disk. Each has its own key rather than one parameterised
    // string, because what the reader must DO differs: restart a job, distrust a file, set
    // up an off-host copy.
    case "backup_stale":
      return {
        label: tr(t, "alerts.backupStale", "Backup is {days} day(s) out of date", {
          days: Math.round(alert.amount ?? 0),
        }),
        detail: alert.message,
      };
    case "backup_unverified":
      return {
        label: tr(t, "alerts.backupUnverified", "Backup not verified"),
        detail: alert.message,
      };
    // Both carry their whole explanation in the backend `message` — what was lost, or what
    // waiting costs — because neither is a figure the front end can recompute. The label names
    // the condition; the detail says what it means for this install.
    case "history_gap":
      return {
        label: tr(t, "alerts.historyGap", "{days} day(s) of net-worth history missing", {
          days: Math.round(alert.amount ?? 0),
        }),
        detail: alert.message,
      };
    // One notice for every open month, counted (#2186); the line on Budgets says why, per month.
    case "month_unclosed": {
      const count = Math.round(alert.amount ?? 1);
      return {
        label: tr(t, "alerts.monthUnclosed", "{count} past months are still open", { count }),
        detail: tr(
          t,
          "alerts.monthUnclosedDetail",
          "Balance closes them by itself after its next start, or says why above your envelopes",
          { count },
        ),
      };
    }
    case "months_closed": {
      const count = Math.round(alert.amount ?? 1);
      return {
        label: tr(t, "alerts.monthsClosed", "Balance closed {count} past months", { count }),
        detail: tr(
          t,
          "alerts.monthsClosedDetail",
          "It made a copy of your data first. Your envelopes and Ready to assign stay as they were.",
        ),
      };
    }
    // Her line of 20 September 2026, per account: the largest loose leg and how many more (#603).
    case "transfer_leg_loose": {
      const more = (alert.count ?? 1) - 1;
      // "sum": a sum in whole euros, spelled out — a loose € 40,000 is not a row figure to abbreviate.
      const head = t("alerts.transferLegLoose", {
        amount: formatEur(alert.amount, "sum"),
        account: alert.label,
      });
      return {
        label: more > 0 ? `${head} ${t("alerts.transferLegLooseMore", { count: more })}` : head,
        detail: alert.counterpart_id
          ? t("alerts.transferLegLooseDetailFound")
          : t("alerts.transferLegLooseDetail"),
      };
    }
    // The count is the backend's stored figure — rows a repair would hide — and the sentence is
    // built here so it reads in the reader's language; the backend `message` is English (#847).
    case "double_import":
      return {
        label: tr(
          t,
          "alerts.doubleImport",
          "A statement looks imported twice: {count} transactions appear a second time",
          { count: Math.round(alert.amount ?? 0) },
        ),
        detail: tr(
          t,
          "alerts.doubleImportDetail",
          "The duplicates screen hides the second copies in one go — nothing is deleted.",
        ),
      };
    case "backup_offsite_missing":
      return {
        label: tr(t, "alerts.backupOffsiteMissing", "No off-site backup"),
        detail: alert.message,
      };
    // The box row shows the label alone, so it says what to do; the detail what waiting costs.
    case "backup_recovery_key_missing":
      return {
        label: tr(t, "alerts.recoveryKeyMissing", "Make a recovery key for your backups"),
        detail: tr(
          t,
          "alerts.recoveryKeyMissingDetail",
          "Until there is one, a copy opens only with this server's .env.",
        ),
      };
    case "goal_risk":
      return {
        label: `${alert.label} - ${t("savingsGoals.behind")}`,
        detail:
          alert.amount != null && alert.limit != null
            ? t("alerts.amountOfLimit", {
                amount: formatEur(alert.amount, "row"),
                limit: formatEur(alert.limit, "row"),
              })
            : null,
      };
    case "subscription_notice": {
      const date = alert.deadline ? formatDate(alert.deadline) : "";
      return {
        label: tr(t, "alerts.subscriptionNotice", "Cancel {name} before {date} or it renews", {
          name: alert.label,
          date,
        }),
        detail:
          alert.amount != null
            ? tr(t, "alerts.subscriptionNoticeDetail", "{amount}/yr if it renews", {
                amount: formatEur(alert.amount, "row"),
              })
            : null,
      };
    }
    case "upcoming_bill": {
      const date = alert.deadline ? formatDate(alert.deadline) : "";
      return {
        label: tr(t, "alerts.upcomingBill", "{name} expected {date}", {
          name: alert.label,
          date,
        }),
        detail:
          alert.amount != null
            ? tr(t, "alerts.upcomingBillDetail", "~{amount}", {
                amount: formatEur(alert.amount, "row"),
              })
            : null,
      };
    }
    case "subscription_anomaly": {
      const pct = alert.pct ?? 0;
      const absPct = Math.round(Math.abs(pct));
      const direction = pct >= 0 ? "above" : "below";
      return {
        label: tr(
          t,
          `alerts.subscriptionAnomaly_${direction}`,
          `{name}: charge {pct}% ${direction} average`,
          {
            name: alert.label,
            pct: absPct,
          },
        ),
        detail:
          alert.amount != null && alert.limit != null
            ? tr(t, "alerts.subscriptionAnomalyDetail", "{amount} vs usual {limit}", {
                amount: formatEur(alert.amount, "row"),
                limit: formatEur(alert.limit, "row"),
              })
            : null,
      };
    }
    default:
      return {
        label: alert.category_id ? catName(alert.category_id, alert.label) : alert.label,
        detail: alert.message,
      };
  }
}

/**
 * Amounts here are "row", not "exact": these labels render in the one-line insight strip and
 * in the popover list and the phone's bell sheet, next to `alertText`'s figures — never as a
 * card's answer. That holds even for the single-charge ones (large debit, duplicate charge),
 * because cents beside an abbreviated neighbour would put two notations in one column.
 */
export function insightLabel(
  insight: DashboardInsight,
  t: ReturnType<typeof useT>,
  catName: (id: string, fallback: string) => string,
): string {
  const p = insight.params;
  if (!p) return insight.text;
  switch (insight.type) {
    case "positive_month":
      return t("insights.pill_positive_month", {
        month: formatMonthName(Number(p.year), Number(p.month)),
        amount: formatEur(Number(p.amount), "row"),
      });
    case "avg_deviation": {
      /* RESOLVED BEFORE THE SENTENCE, not inside it. `check-amount-tabular.mjs` exempts an amount
         that is an argument to a translation call by looking eight lines back for it, so three
         extra lines in this object pushed `avg:` out of that window and a correct prose figure
         reported as an unprotected column. Keeping the object one line per key keeps the gate
         reading what it was written to read. */
      const category = p.category_id
        ? catName(String(p.category_id), String(p.category))
        : String(p.category);
      return t("insights.pill_avg_deviation", {
        category,
        pct: String(Math.round(Number(p.pct))),
        current: formatEur(Number(p.current), "row"),
        avg: formatEur(Number(p.avg), "row"),
      });
    }
    case "large_debit":
      return t("insights.pill_large_debit", {
        amount: formatEur(Number(p.amount), "row"),
        name: String(p.name),
      });
    case "merchant_spike":
      return t("insights.pill_merchant_spike", {
        ratio: formatDecimal(Number(p.ratio)),
        name: String(p.name),
        current: formatEur(Number(p.current), "row"),
        avg: formatEur(Number(p.avg), "row"),
      });
    case "salary_delay":
      return t("insights.pill_salary_delay", { days: String(p.days) });
    case "price_creep":
      return t("insights.pill_price_creep", {
        name: String(p.name),
        pct: String(Math.round(Number(p.pct))),
        annual: formatEur(Number(p.annual), "row"),
      });
    case "new_recurring":
      return t("insights.pill_new_recurring", {
        name: String(p.name),
        monthly: formatEur(Number(p.monthly), "row"),
      });
    case "dormant_recurring":
      return t("insights.pill_dormant_recurring", {
        name: String(p.name),
        monthly: formatEur(Number(p.monthly), "row"),
      });
    case "subscription_creep":
      return t("insights.pill_subscription_creep", {
        count: String(p.count),
        monthly: formatEur(Number(p.monthly), "row"),
      });
    case "duplicate_charge":
      return t("insights.pill_duplicate_charge", {
        name: String(p.name),
        amount: formatEur(Number(p.amount), "row"),
      });
    default:
      return insight.text;
  }
}
