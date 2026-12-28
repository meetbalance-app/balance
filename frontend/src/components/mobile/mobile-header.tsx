"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import {
  Bell,
  Check,
  RefreshCw,
  Settings as SettingsIcon,
  BookOpen,
  LogOut,
  LayoutGrid,
  TriangleAlert,
  X,
  Sparkles,
  ArrowRight,
  LifeBuoy,
  Smartphone,
  MonitorSmartphone,
} from "lucide-react";
import { HELP_UI } from "@/components/help/help-ui";
import { readList } from "@/components/mobile/answer-shape";
import { BrandLockup } from "@/components/ui/brand-lockup";
import { LanguageSwitcher } from "@/components/layout/language-switcher";
import { ThemeSwitcher } from "@/components/ui/theme-switcher";
import { useT } from "@/lib/i18n/context";
import { useAuth } from "@/lib/auth/context";
import {
  useCategoryName,
  useDashboardAlerts,
  useAcknowledgeDashboardAlert,
  useDashboardInsights,
  useQuestionsStrip,
} from "@/hooks/use-api";
import { cn } from "@/lib/utils";
import { ActivityList, useActivity } from "@/components/layout/activity-row";
import { BottomSheet, THUMB_AREA } from "@/components/mobile/mobile-ui";
import { alertText, insightLabel } from "@/components/dashboard/insights-pills";
import { RecoveryCodesPanel } from "@/components/auth/recovery-codes-panel";
import { TotpReenrollPanel } from "@/components/auth/totp-reenroll-panel";

const SEV_DOT: Record<string, string> = {
  critical: "bg-expense",
  warning: "bg-warn",
  info: "bg-accent",
  positive: "bg-income",
};

function NotificationsSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const t = useT();
  /* A BUDGET ALERT ARRIVED ON THE PHONE TITLED SIMPLY "Groceries" — not a sentence in the wrong
     language, a bare database word with no meaning attached. `alert.label` is the row's name and
     the seeded categories are English on every install. */
  const catName = useCategoryName();
  const alerts = readList(useDashboardAlerts()).rows;
  const insights = readList(useDashboardInsights()).rows;
  const { mutate: ack } = useAcknowledgeDashboardAlert();
  const router = useRouter();
  /* THE QUESTIONS, ON THE PHONE TOO (#1377). Nothing on the phone led to the question screen — not
     a tab, the dashboard or this sheet — while the desktop bell's panel opens with this very line.
     The strip's own count, so the two bells cannot disagree; and it is content, so a sheet holding
     only this line is not "all caught up". */
  const questionCount = useQuestionsStrip().data?.open_with_impact ?? 0;
  const empty = alerts.length === 0 && insights.length === 0 && questionCount === 0;
  return (
    <BottomSheet open={open} onClose={onClose} title={t("header.notificationsAria")}>
      {empty ? (
        <div className="flex flex-col items-center text-center gap-2 py-8 text-text-muted">
          <Bell size={26} strokeWidth={1.6} className="text-text-subtle" />
          <div className="text-[13px]">{t("mobile.notifEmpty")}</div>
        </div>
      ) : (
        <div className="flex flex-col gap-2 pb-1">
          {questionCount > 0 && (
            <button
              type="button"
              onClick={() => {
                onClose();
                router.push("/questions");
              }}
              className="flex items-center gap-3 bg-bg-surface border border-border rounded-[14px] p-3.5 text-left"
            >
              <span className="flex-1 min-w-0 text-[13px] text-text-secondary leading-snug">
                {t("alerts.questionsLine", { count: questionCount })}
              </span>
              <ArrowRight size={14} strokeWidth={2} className="shrink-0 text-text-muted" />
            </button>
          )}
          {alerts.map((a) => {
            /* THE DESKTOP'S SENTENCE FOR EACH KIND (#2227): the backend's label and message are
               English, and only a kind the desktop has no sentence for falls back to them. */
            const text = alertText(a, t, catName);
            return (
              <div
                key={`${a.id}:${a.fingerprint ?? ""}`}
                className="flex items-start gap-3 bg-bg-surface border border-border rounded-[14px] p-3.5"
              >
                <span
                  className={cn(
                    "mt-1.5 w-2 h-2 rounded-full shrink-0",
                    SEV_DOT[a.severity] ?? "bg-accent",
                  )}
                />
                <div className="flex-1 min-w-0">
                  <div className="font-semibold text-[13px] leading-tight">{text.label}</div>
                  {text.detail && (
                    <div className="text-[11.5px] text-text-muted mt-0.5 leading-snug">
                      {text.detail}
                    </div>
                  )}
                </div>
                {a.fingerprint && (
                  <button
                    type="button"
                    aria-label={t("common.close")}
                    onClick={() => ack({ alertId: a.id, fingerprint: a.fingerprint! })}
                    className="shrink-0 text-text-subtle hover:text-text-primary"
                  >
                    <X size={16} strokeWidth={2} />
                  </button>
                )}
              </div>
            );
          })}
          {insights.map((i) => (
            <div
              key={i.id}
              className="flex items-start gap-3 bg-bg-surface border border-border rounded-[14px] p-3.5"
            >
              <span className="mt-0.5 shrink-0 text-accent">
                <Sparkles size={14} strokeWidth={2.2} />
              </span>
              <div className="flex-1 min-w-0 text-[13px] text-text-secondary leading-snug">
                {insightLabel(i, t, catName)}
              </div>
            </div>
          ))}
        </div>
      )}
    </BottomSheet>
  );
}

/**
 * A SHEET ROW, AT MODULE SCOPE — the fix rather than a tidy-up.
 *
 * It was declared INSIDE `AccountSheet`, so every render of the sheet produced a new component
 * TYPE: React cannot match it to the previous element, so it unmounts the `<button>` and mounts
 * a fresh one. Two things a reader notices follow, and both land inside the sheet's own flow,
 * because "Sync now" is one of these rows and deliberately leaves the sheet open:
 *
 *   - the "working" shimmer restarts from zero on every re-render, and a sync re-renders this
 *     several times in its first seconds (pending, then syncing, then one per account), so the
 *     one element whose job is to say "working" keeps snapping back to its 200ms delay;
 *   - focus drops to `<body>` on each remount, and the trap then sends the next Tab to the top
 *     of the sheet instead of the next row.
 *
 * Byte-identical at every call site: the body closes over nothing but its own props and the
 * module-level `cn`.
 */
function Row({
  icon: Icon,
  label,
  detail,
  onClick,
  danger = false,
  spin = false,
  dot = false,
  progress = null,
  expanded,
}: {
  icon: typeof Bell;
  label: string;
  detail?: string | null;
  onClick: () => void;
  danger?: boolean;
  spin?: boolean;
  /** A failure nobody has opened yet: her danger dot on the glyph (#1454). */
  dot?: boolean;
  /** Her 2px groove along the row's bottom edge, 0..1; null draws nothing (#1454). */
  progress?: number | null;
  /** Set when the row opens a list under itself — the activity row (#1454). */
  expanded?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-expanded={expanded}
      className={cn(
        "relative w-full flex items-center gap-3 min-h-[50px] py-2 px-1 text-left text-[17px] font-semibold border-t border-border-soft first:border-t-0",
        danger ? "text-danger" : "text-text-primary",
        spin && "is-waiting",
      )}
    >
      <span className="relative grid shrink-0 place-items-center">
        <Icon size={19} strokeWidth={1.9} className={danger ? "text-danger" : "text-text-muted"} />
        {dot && (
          <span
            aria-hidden
            data-row-dot
            className="absolute -right-0.5 -top-0.5 h-[7px] w-[7px] rounded-full bg-danger"
          />
        )}
      </span>
      <span className="min-w-0">
        {label}
        {detail && (
          <span className="block text-[13px] font-medium leading-snug text-text-muted">
            {detail}
          </span>
        )}
      </span>
      {typeof progress === "number" && (
        <span
          aria-hidden
          data-row-progress={Math.round(progress * 100)}
          className="pointer-events-none absolute inset-x-1 bottom-0 h-[2px] rounded-full bg-border-soft"
        >
          <span
            className="block h-full rounded-full bg-accent"
            style={{ width: `${progress * 100}%` }}
          />
        </span>
      )}
    </button>
  );
}

function AccountSheet({
  open,
  onClose,
  onOpenRecoveryCodes,
  onOpenTwoStep,
}: {
  open: boolean;
  onClose: () => void;
  onOpenRecoveryCodes: () => void;
  onOpenTwoStep: () => void;
}) {
  const t = useT();
  const router = useRouter();
  const { status, logout } = useAuth();
  // The sheet's sync row is the activity row too (#1454): her five states and her list, the same
  // as the account menu's row on a larger screen (`layout/activity-row.tsx`).
  const activity = useActivity();
  const [listOpen, setListOpen] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const [syncError, setSyncError] = useState<string | null>(null);
  // A sync fails in two places and the phone reported neither: the request that starts it (the
  // rejection below) and the run itself (the activity row's failed state). Both used to end with
  // the row back at its resting label — which is also what a sync that found nothing looks like.
  const failed = !!syncError || activity.danger;

  const go = (href: string) => {
    onClose();
    router.push(href);
  };

  return (
    // No visible title on this one, so the name has to be given: a dialog announced as
    // "dialog" and nothing else tells a screen-reader user nothing about what just opened.
    <BottomSheet open={open} onClose={onClose} ariaLabel={t("header.account")}>
      <div className="flex items-center gap-3 pb-3 mb-1 border-b border-border-soft">
        <span className="w-11 h-11 rounded-full bg-chrome text-on-chrome flex items-center justify-center font-semibold text-[17px]">
          {status?.username ? status.username.slice(0, 1).toUpperCase() : "?"}
        </span>
        <div className="min-w-0">
          <div className="font-bold text-[17px] truncate">
            {status?.username || t("header.account")}
          </div>
          <div className="text-[11.5px] text-text-muted">{t("mobile.signedIn")}</div>
        </div>
      </div>
      <div className="flex items-center justify-between h-[50px] px-1 border-t border-border-soft">
        <span className="text-[17px] font-semibold">{t("mobile.theme")}</span>
        <ThemeSwitcher
          variant="row"
          className={THUMB_AREA}
          labels={{
            light: t("settings.theme.light"),
            dark: t("settings.theme.dark"),
            system: t("settings.theme.system"),
          }}
          ariaLabel={t("settings.theme.aria")}
        />
      </div>
      <Row
        icon={activity.done ? Check : RefreshCw}
        label={
          syncError
            ? t("header.syncFailed")
            : activity.syncAlone
              ? t("mobile.syncing")
              : activity.label
        }
        /* While a sync runs the second line says what it is doing — phase, account, count — the
           way the desktop row's title does (#1187); a failure takes the line afterwards. */
        detail={syncError ?? activity.detail}
        danger={failed}
        dot={failed || activity.dot}
        progress={activity.groove}
        spin={activity.syncing}
        expanded={listOpen}
        onClick={() => {
          if (!listOpen) activity.markSeen();
          setListOpen((v) => !v);
        }}
      />
      {listOpen && (
        <div className="px-1 pb-3">
          <ActivityList
            activity={activity}
            onSyncNow={() => {
              setSyncError(null);
              activity.syncNow({
                onError: (e: unknown) =>
                  // THE REASON STAYS. This is not a renderer's stack trace: a refused sync
                  // carries the BANK's own sentence ("Bank refused the request", "Consent
                  // expired"), and the row above it prints a failed run's reason verbatim for the
                  // same reason. The translated line is the fallback for a failure with no reason
                  // at all. `mobile-header.test.tsx` asserts it, and caught the repair that removed it.
                  setSyncError(
                    e instanceof Error && e.message ? e.message : t("header.syncFailed"),
                  ),
              });
            }}
          />
        </div>
      )}
      <Row icon={LayoutGrid} label={t("bottomNav.dashboard")} onClick={() => go("/")} />
      <Row icon={SettingsIcon} label={t("bottomNav.settings")} onClick={() => go("/settings")} />
      {/* The phone has no chrome row to put a help icon in — the header carries a language
          switcher, a bell and this sheet, and nothing else fits beside them. So help is a
          destination here, alongside the other three. Its label is English on purpose: the help
          it opens is English, and a Dutch word on the door would promise a Dutch room. */}
      <Row icon={BookOpen} label={HELP_UI.title} onClick={() => go("/help")} />
      {/* THE ACCOUNT'S OWN SECURITY, ON THE PHONE (#1377). The desktop account menu carries these
          three above Sign out; the phone's sheet carried none of them, so a reader with only a
          phone could not see how many recovery codes were left, move two-step verification to a
          new phone, or sign a lost device out. The two panels are the desktop's own — a
          `SidePanel` is full width on a phone — and the devices list is a Settings view, which is
          where the desktop row goes too. */}
      <Row
        icon={LifeBuoy}
        label={t("header.recoveryCodes")}
        onClick={() => {
          onClose();
          onOpenRecoveryCodes();
        }}
      />
      <Row
        icon={MonitorSmartphone}
        label={t("header.sessions")}
        onClick={() => go("/settings?s=sessions")}
      />
      <Row
        icon={Smartphone}
        label={t("header.twoStep")}
        onClick={() => {
          onClose();
          onOpenTwoStep();
        }}
      />
      {confirmLogout ? (
        <div className="flex items-center gap-2 border-t border-border-soft pt-3 mt-1">
          <TriangleAlert size={18} className="text-expense shrink-0" />
          <span className="flex-1 text-[13px] text-text-secondary">
            {t("mobile.logoutConfirm")}
          </span>
          <button
            type="button"
            onClick={() => void logout()}
            className="h-9 px-3.5 rounded-full bg-expense text-bg-surface text-[13px] font-semibold"
          >
            {t("auth.logout")}
          </button>
          <button
            type="button"
            onClick={() => setConfirmLogout(false)}
            className="h-9 px-3 rounded-full border border-border text-text-secondary text-[13px] font-semibold"
          >
            {t("common.cancel")}
          </button>
        </div>
      ) : (
        <Row icon={LogOut} label={t("auth.logout")} danger onClick={() => setConfirmLogout(true)} />
      )}
    </BottomSheet>
  );
}

export function MobileHeader({ onTitleTap }: { onTitleTap?: () => void }) {
  const t = useT();
  const { status } = useAuth();
  const [notifOpen, setNotifOpen] = useState(false);
  const [acctOpen, setAcctOpen] = useState(false);
  // Out here rather than in the sheet: the sheet closes as a panel opens, and a panel drawn inside
  // it would close with it.
  const [recoveryOpen, setRecoveryOpen] = useState(false);
  const [twoStepOpen, setTwoStepOpen] = useState(false);
  const alerts = readList(useDashboardAlerts()).rows;
  const insights = readList(useDashboardInsights()).rows;
  const questionCount = useQuestionsStrip().data?.open_with_impact ?? 0;
  const initial = status?.username ? status.username.slice(0, 1).toUpperCase() : "?";

  return (
    <header className="flex items-center justify-between gap-2 px-[18px] pt-[calc(env(safe-area-inset-top)+8px)] pb-3 shrink-0 border-b border-border-soft bg-bg-base z-20">
      <button
        type="button"
        onClick={onTitleTap}
        aria-label={t("mobile.scrollTop")}
        className="flex min-w-0 items-center"
      >
        {/* ONE SIZE. This lockup's mark stood at 1,13 of its wordmark where the landing's two
          stand at 0,85 — the widest deviation of the five, and nothing compared them. */}
        <BrandLockup size={23} />
      </button>
      <div className="flex items-center gap-1 shrink-0">
        <LanguageSwitcher />
        <button
          type="button"
          onClick={() => setNotifOpen(true)}
          aria-label={t("header.notificationsAria")}
          className="relative w-8 h-8 flex items-center justify-center rounded-full text-text-secondary"
        >
          <Bell size={16} strokeWidth={1.9} />
          {/* THE DOT COUNTS WHAT THE SHEET COUNTS (#765 §3): alerts AND insights. It counted alerts
              alone, so an install whose one notice was an insight had a sheet with content and no
              dot on the bell. The questions line is content in the sheet too (#1377). */}
          {(alerts.length > 0 || insights.length > 0 || questionCount > 0) && (
            <span className="absolute top-0.5 right-0.5 w-1.5 h-1.5 rounded-full bg-expense ring-2 ring-bg-base" />
          )}
        </button>
        <button
          type="button"
          onClick={() => setAcctOpen(true)}
          aria-label={t("header.account")}
          className="w-8 h-8 rounded-full bg-chrome text-on-chrome flex items-center justify-center font-semibold text-[11.5px]"
        >
          {initial}
        </button>
      </div>
      <NotificationsSheet open={notifOpen} onClose={() => setNotifOpen(false)} />
      <AccountSheet
        open={acctOpen}
        onClose={() => setAcctOpen(false)}
        onOpenRecoveryCodes={() => setRecoveryOpen(true)}
        onOpenTwoStep={() => setTwoStepOpen(true)}
      />
      <RecoveryCodesPanel open={recoveryOpen} onClose={() => setRecoveryOpen(false)} />
      <TotpReenrollPanel open={twoStepOpen} onClose={() => setTwoStepOpen(false)} />
    </header>
  );
}
