"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useRefreshOnSyncComplete, useUpdateCheck } from "@/hooks/use-api";
import { useOfflineStatus } from "@/hooks/use-offline-status";
import { cn } from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { useT } from "@/lib/i18n/context";
import { useAuth } from "@/lib/auth/context";
import { LanguageSwitcher } from "@/components/layout/language-switcher";
import { DemoHouseholdSwitch } from "@/components/layout/demo-household-switch";
import {
  ArrowUpCircle,
  Check,
  GitBranch,
  KeyRound,
  LifeBuoy,
  MonitorSmartphone,
  Landmark,
  LogOut,
  Menu,
  RefreshCw,
  Settings,
  Smartphone,
  WifiOff,
  X as XIcon,
} from "lucide-react";
import { useSystemVersion } from "@/hooks/queries/system";
import { AccountsPanel } from "@/components/dashboard/accounts-panel";
import { ChangePasswordPanel } from "@/components/auth/change-password-panel";
import { RecoveryCodesPanel } from "@/components/auth/recovery-codes-panel";
import { TotpReenrollPanel } from "@/components/auth/totp-reenroll-panel";
import { ThemeSwitcher } from "@/components/ui/theme-switcher";
import { CoverAmountsSwitch } from "@/components/ui/cover-amounts-switch";
import { BrandLockup } from "@/components/ui/brand-lockup";
import { HEADER_PANEL_DROP } from "@/components/layout/header-portal";
import { ActivityList, useActivity } from "@/components/layout/activity-row";
import { HELP_UI } from "@/components/help/help-ui";
import { HelpLink as HelpPageLink } from "@/components/help/help-link";
import { ApiError } from "@/lib/api";
import { RowBars, RowBook, RowEnvelope } from "@/components/ui/row-icons";
import { stroke16 } from "@/lib/icon-stroke";
import { useDismissable } from "@/lib/use-dismissable";

const SOURCE_HOST_NAME = "GitHub";
const SOURCE_URL = "https://github.com/meetbalance-app/balance";

/**
 * Help, as a place in the chrome row rather than a row in a menu.
 *
 * IT SITS BESIDE THE THEME AND LANGUAGE CONTROLS because it is the same kind of thing: something
 * you reach for while reading a screen, not something you go into the account menu to administer.
 * Sized and coloured like its neighbours — a 16px glyph in a 24px box, muted ink, no border, no
 * box — so the row still reads as one set of controls rather than four unrelated buttons.
 *
 * `className` exists for exactly one caller: the phone row keeps a 28px box, because the glyph
 * shrinking to the desktop's chip would take a tap target with it.
 *
 * The label is English and carries no message key, like the help itself: `HELP_UI.title` is the
 * one place that name is written. It is an `aria-label`/`title`, not visible text, so the
 * hardcoded-JSX-text rule has nothing to say about it.
 */
function HelpLink({ className }: { className?: string }) {
  return (
    <Link
      href="/help"
      title={HELP_UI.title}
      aria-label={HELP_UI.title}
      className={cn(
        // R10b — no transition on a property that resolves from a theme var; the neighbours
        // in this row all follow the same rule.
        "grid h-[28px] w-[28px] place-items-center text-text-muted hover:text-text-primary",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
        className,
      )}
    >
      {/* 16px at stroke 1.3 — the glyph is drawn on a 16 grid, so at 16px it paints 1:1 and
        nothing rounds. NOT through `stroke16()`; see row-icons. */}
      <RowBook size={18} strokeWidth={1.3} aria-hidden />
    </Link>
  );
}

/**
 * Insights, promoted out of the account menu into the chrome row. It was Reports until Insights
 * replaced that page (her brief of 25 September 2026); the place and the glyph stayed.
 *
 * IT WAS A MENU ROW AND IT IS A DESTINATION, which are different things. The account menu holds
 * what you administer — accounts, your password, signing out; Insights is a place you go to read,
 * like the dashboard and the transactions table, and burying a destination two clicks deep is how
 * it stops being visited. Same anatomy as `HelpLink`, so the row reads as one set.
 *
 * It leads the controls group — first thing right of the rule — because it is the only NAVIGATION
 * in a row that is otherwise settings. The label stays an i18n key: unlike the help, the word
 * belongs to the app's own chrome and is translated in all 22 locales.
 */
function InsightsLink() {
  const t = useT();
  return (
    <Link
      href="/insights"
      title={t("header.insights")}
      aria-label={t("header.insights")}
      className={cn(
        "grid h-[28px] w-[28px] place-items-center text-text-muted hover:text-text-primary",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
      )}
    >
      {/* Three bars and nothing around them: the sheet that used to hold them said "file", and
        what is behind this button is figures. */}
      <RowBars size={18} strokeWidth={1.3} aria-hidden />
    </Link>
  );
}

/**
 * Budgets, the second destination in the chrome row.
 *
 * SAME ARGUMENT AS INSIGHTS, one screen later. The envelope board was a settings section, and a
 * settings section is something you administer once; this is a place you go to on the day the
 * money moves. It sits directly after Insights, in the same 24px box with the same muted ink, so
 * the row still reads as one set with the navigation at its head.
 *
 * The word is `settingsEnvelopes.navTitle` — the name this screen has carried in all 22 locales
 * since it existed. A new key would be a second word for one screen.
 */
function BudgetsLink() {
  const t = useT();
  return (
    <Link
      href="/budgets"
      title={t("settingsEnvelopes.navTitle")}
      aria-label={t("settingsEnvelopes.navTitle")}
      className={cn(
        "grid h-[28px] w-[28px] place-items-center text-text-muted hover:text-text-primary",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
      )}
    >
      {/* ONE ENVELOPE, the thing the board is named after, drawn on the row's own 16 grid.
        It was a piggy bank (saving up), then lucide's `Mails` (a stack of two, which says
        "messages"), and it is now hers: "de envelop is er één in plaats van twee", from her
        complete header of 9 September. The stack also carried the row's last raw 1.3 on a
        24-unit shape, so it painted 0.87px beside neighbours at 1.30 — one change fixes the
        count and the weight together. */}
      <RowEnvelope size={18} strokeWidth={1.3} aria-hidden />
    </Link>
  );
}

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  _fallback: string,
  vars?: Record<string, string | number>,
): string {
  return t(key as never, vars as never);
}

/**
 * THE ONE STATUS SLOT — C5. At most one badge shows, in her order: offline, then update, then
 * demo. Two at once is never right, because when you are offline "an update is available" is not
 * the thing to say; the most important one is the only one that counts.
 *
 * Demo means the demo's own process, which only the auth status names (#2072): `/system/config`
 * answers 404 there, and its `demo_mode` put the pill on your own dashboard, over real figures.
 */
function StatusBadge() {
  const t = useT();
  const { status } = useAuth();
  const { data: updateInfo } = useUpdateCheck();
  const { online, staleMinutes } = useOfflineStatus();

  if (!online) {
    const hint =
      staleMinutes != null
        ? tr(t, "offline.staleHint", "Showing cached read-only data ({minutes} min old).", {
            minutes: staleMinutes,
          })
        : tr(t, "offline.staleHintNoAge", "Showing cached read-only data.");
    return (
      <span className="pill bg-warn-soft text-warn" title={hint} aria-label={hint}>
        <WifiOff size={12} />
        {tr(t, "offline.headerBadge", "Offline")}
      </span>
    );
  }
  if (updateInfo?.update_available) {
    return (
      <Link
        href="/settings/system"
        className="pill bg-income-soft text-income transition-opacity hover:opacity-80"
        title={`Update available: v${updateInfo.latest_version}`}
      >
        <ArrowUpCircle size={12} />
        {updateInfo.latest_version ?? ""}
      </Link>
    );
  }
  if (status?.demo_instance === true) {
    // The pill is the demo's menu of households (#2199).
    return <DemoHouseholdSwitch />;
  }
  return null;
}

/**
 * One menu row — v3.5 componenten §3: 12.5px label, a 15px icon on viewBox 16 at stroke 1.3,
 * gap 10, padding 8/9, radius --r2.
 *
 * `meta` is the row's own trailing note, and there is exactly one: Sync says WHEN it last ran,
 * because without that you cannot tell whether pressing it is necessary.
 */
function MenuRow({
  icon: Icon,
  label,
  meta,
  href,
  external,
  onClick,
  disabled,
  title,
  tone,
  spinning,
  progress,
  dot,
  expanded,
}: {
  icon: typeof RefreshCw;
  label: string;
  meta?: string | null;
  href?: string;
  external?: boolean;
  onClick?: () => void;
  disabled?: boolean;
  title?: string;
  tone?: "danger";
  spinning?: boolean;
  /** HER GROOVE (#1195, the owner's choice of 21 September 2026: the menu row, not a sixth glyph
   *  in the chrome). A 2px track along the row's bottom edge that fills with the fraction, 0..1;
   *  `null` draws nothing. Absolute, so the row keeps its 32px and nothing in the menu moves. */
  progress?: number | null;
  /** A failure nobody has opened yet: her danger dot on the glyph (#1454). */
  dot?: boolean;
  /** Set when the row opens a panel under itself — the activity list (#1454). */
  expanded?: boolean;
}) {
  const className = cn(
    "relative flex w-full items-center gap-[10px] rounded-pill px-[9px] py-[8px] text-left transition-colors",
    "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
    tone === "danger"
      ? "text-danger hover:bg-danger-soft"
      : "text-text-primary hover:bg-ctl-bg-hover",
    disabled && "cursor-not-allowed opacity-60",
  );
  const body = (
    <>
      <span className="relative grid h-4 w-4 flex-none place-items-center text-text-secondary">
        <Icon size={15} strokeWidth={stroke16(1.3)} className={cn(spinning && "animate-spin")} />
        {dot && (
          <span
            aria-hidden
            data-menu-dot
            className="absolute -right-0.5 -top-0.5 h-[7px] w-[7px] rounded-full bg-danger"
          />
        )}
      </span>
      {/* 12.5px, hers — the account menu is the one surface where her scale steps below 13:
        four rows and the name at 12.5, the version line at 10. Measured on her own menu file,
        which is the only reference for this surface; her board does not carry it. */}
      {/* 16px, and this is where the row's height actually comes from: 8px padding twice around
        the tallest child, and the tallest child is this label. A leading of 17 made the row 33
        against her 32 — which is why setting a height or a leading on the ROW changed nothing,
        twice. Her own span declares no line-height at all and inherits; 16 is what hers PAINTS,
        measured, so that is the number taken rather than her construction. */}
      <span className="min-w-0 flex-1 truncate text-[13px] leading-[16px]">{label}</span>
      {/* Bounded, because the sync's progress goes here and an account name is as long as the
        reader made it; the label beside it keeps its truncate and the row its 252px. */}
      {meta && (
        <span className="max-w-[120px] flex-none truncate text-[10.5px] text-text-muted">
          {meta}
        </span>
      )}
      {typeof progress === "number" && (
        /* THE TRACK AND ITS FILL, both 2px, inside the row's own 9px inset so the groove reads as
           the row's underline and not as the menu's rule. `bg-accent` is the app's one progress
           ink (task-progress, the board's insert line); her radius rule gives a full pill below
           5px of height. The fraction is on the attribute for a test, in any locale. */
        <span
          aria-hidden
          data-menu-progress={Math.round(Math.min(1, Math.max(0, progress)) * 100)}
          className="pointer-events-none absolute inset-x-[9px] bottom-0 h-[2px] rounded-full bg-border-soft"
        >
          <span
            className="block h-full rounded-full bg-accent"
            style={{ width: `${Math.min(1, Math.max(0, progress)) * 100}%` }}
          />
        </span>
      )}
    </>
  );

  if (href && external) {
    return (
      <a
        role="menuitem"
        href={href}
        title={title}
        target="_blank"
        rel="noopener noreferrer"
        className={className}
      >
        {body}
      </a>
    );
  }
  if (href) {
    /* An in-app destination travels the app router, like every other link in the chrome; the
       click also lets the caller close the menu. */
    return (
      <Link role="menuitem" href={href} title={title} onClick={onClick} className={className}>
        {body}
      </Link>
    );
  }
  return (
    <button
      role="menuitem"
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-expanded={expanded}
      title={title}
      className={className}
    >
      {body}
    </button>
  );
}

/**
 * The sync row — and since her A4 of 25 September 2026 the activity row (#1454): "de syncknop
 * wordt de activiteitknop: dezelfde plek, dezelfde groef van 2px". The same place and the same
 * groove, carrying every long job in her five states (`layout/activity-row.tsx`); at rest it says
 * what it always said, "Sync" and "updated …", the last sync that SUCCEEDED, from the ledger. A
 * click opens her list under the row, inside the menu, which stays open; "Sync now" at the foot
 * of the list does what a click on the row used to do.
 */
function SyncMenuRow() {
  const t = useT();
  const activity = useActivity();
  const [open, setOpen] = useState(false);
  // A refused start (#2251: "Enable Banking is not configured", a 429, a 409) starts no run, so the
  // activity list never shows it. The row says so in the reader's language; the one refusal the
  // reader can act on here, "not configured", links to its help section, and the backend's own
  // sentence stays in the console for whoever has to fix it.
  const [syncRefused, setSyncRefused] = useState<"not_configured" | "other" | null>(null);
  return (
    <>
      <MenuRow
        icon={activity.done ? Check : RefreshCw}
        label={syncRefused ? t("header.syncFailed") : activity.label}
        meta={activity.meta}
        onClick={() => {
          if (!open) activity.markSeen();
          setOpen((v) => !v);
        }}
        title={activity.title}
        tone={syncRefused || activity.danger ? "danger" : undefined}
        spinning={activity.syncing}
        progress={activity.groove}
        dot={activity.dot}
        expanded={open}
      />
      {open && (
        <div className="px-[9px] pb-[8px] pt-[4px]">
          <ActivityList
            activity={activity}
            onSyncNow={() => {
              setSyncRefused(null);
              activity.syncNow({
                onError: (e: unknown) => {
                  console.error("Sync now was refused", e);
                  setSyncRefused(
                    e instanceof ApiError && e.code === "sync.not_configured"
                      ? "not_configured"
                      : "other",
                  );
                },
              });
            }}
          />
          {syncRefused && (
            <p role="alert" className="break-words pt-[6px] text-[11.5px] text-danger">
              {t("header.syncFailed")}
              {syncRefused === "not_configured" && (
                <>
                  {" · "}
                  <HelpPageLink page="errors" section="sync-not-configured" inline />
                </>
              )}
            </p>
          )}
        </div>
      )}
    </>
  );
}

/**
 * The account menu — v3.5 componenten §3.
 *
 * 252px on --c-bg-overlay with no scrim (a popover hangs beside its control; the page under it
 * stays the context — besluiten §3), radius --r, padding 5, and in dark the `.op-overlay` set,
 * because there the overlay ground is LIGHTER than every card and control fills measured
 * against a card vanish on it.
 *
 * Three groups, and the middle one is the owner's answer to her open question: the two unlabelled
 * icons that used to sit beside the version line are links to the project's site and its
 * repository, so they come back as ordinary rows WITH a name — her own proposal. Grouping them
 * separately keeps the first group about this account's data and the last about the account
 * itself, with sign-out last where it belongs.
 *
 * The password form is gone from here entirely; it is a panel now (see ChangePasswordPanel).
 */
function UserMenu({
  onOpenAccounts,
  onOpenPassword,
  onOpenRecoveryCodes,
  onOpenTwoStep,
}: {
  onOpenAccounts: () => void;
  onOpenPassword: () => void;
  onOpenRecoveryCodes: () => void;
  onOpenTwoStep: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [confirmLogout, setConfirmLogout] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);
  const t = useT();
  /* A ROUTE CHANGE CLOSES THE MENU (#1387). The header is mounted once, so a link inside the menu
     that forgets its own close left it open over the next page — Settings did. Read during render
     from the path it was last seen on, which is React's pattern for state that follows a prop. */
  const pathname = usePathname();
  const [seenPath, setSeenPath] = useState(pathname);
  if (pathname !== seenPath) {
    setSeenPath(pathname);
    setOpen(false);
  }
  const { status, logout } = useAuth();
  /* Asked when the menu opens, the one place it is shown (#2673). */
  const { data: version } = useSystemVersion(open);
  /* A TASK THAT FAILED WHILE THE MENU WAS SHUT — her answer of 25 September 2026 (evening): the
     avatar carries the row's dot, and only for a failure ("Net klaar" lasts 8 seconds and nobody
     has to look for it). It goes where the row's goes: when the list has been opened, not when
     the menu has. */
  const { dot: taskFailed, failedCount } = useActivity();

  useEffect(() => {
    if (!open) {
      setConfirmLogout(false);
      return;
    }
    return;
  }, [open]);

  useDismissable({ open, onClose: () => setOpen(false), inside: [containerRef] });

  // The avatar letter is DERIVED from the name rather than typed in a second place, so it
  // cannot drift from the letter in the header — her note on the delivered component.
  const name = status?.username ?? "";
  const initial = name.trim().charAt(0).toUpperCase() || "?";
  const year = installationToday().getFullYear();
  const shortVersion = version?.app_version ? `v${version.app_version.split("+")[0]}` : "";

  const rule = <div className="mx-1 my-[5px] h-px bg-border-soft" />;

  return (
    <div ref={containerRef} className="relative">
      <button
        onClick={() => setOpen((v) => !v)}
        aria-haspopup="true"
        aria-expanded={open}
        className={cn(
          // --c-chrome, not --c-accent. R17b: sage survives as a PLACE, and the page header is
          // that place — nothing here is an amount, so there is nothing for it to be confused
          // with. The avatar is one of exactly two carriers. Without this the accent's move to
          // ink turns the avatar into a black disc.
          // 32, her measure. It was 28 against a 32px Zen circle, and two round controls four
          // pixels apart read as a mistake. Her revision of 22 August took the other one to 24
          // instead of bringing this one down: the avatar is now the ONLY element in the row
          // larger than 24, which is the point — large is for who you are, not for what is
          // switched on.
          "relative h-[36px] w-[36px] flex items-center justify-center rounded-full bg-chrome text-on-chrome text-[13px] font-medium leading-none tracking-[0.01em] transition-shadow",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
          open && "ring-2 ring-accent/40",
        )}
        title={name || t("header.account")}
        aria-label={
          taskFailed
            ? `${name || t("header.account")}, ${t("header.tasksFailed", { count: failedCount })}`
            : name || t("header.account")
        }
      >
        {initial}
        {taskFailed && (
          /* 8px in danger with a 2px ring of the floor, top right on the circle's edge: its centre
             sits 18.4px from the avatar's, which is 18. */
          <span
            aria-hidden
            data-avatar-dot
            className="absolute right-px top-px h-2 w-2 rounded-full bg-danger shadow-[0_0_0_2px_rgb(var(--c-bg-base))]"
          />
        )}
      </button>

      {open && (
        <div
          role="menu"
          aria-label={t("header.account")}
          style={{ marginTop: HEADER_PANEL_DROP }}
          className="op-overlay absolute right-0 top-full z-50 flex w-[252px] max-w-[calc(100vw-1rem)] flex-col rounded-card border border-border bg-bg-overlay p-[5px] shadow-overlay"
        >
          <div className="flex items-center gap-[10px] px-[9px] pb-[10px] pt-[9px]">
            {/* The same avatar, one level down in its own menu — still the header's avatar. */}
            <span className="grid h-8 w-8 flex-none place-items-center rounded-full bg-chrome text-[13px] font-medium text-on-chrome">
              {initial}
            </span>
            <div className="flex min-w-0 flex-1 flex-col gap-px">
              <span className="truncate text-[13px] font-semibold text-text-primary">{name}</span>
              {/* Her component takes a name AND an e-mail address. This app has neither to give
                  beyond the first: the account is a username and a TOTP secret on this box, with
                  no mail path anywhere in it. So the second line says what the account IS rather
                  than inventing an address, and the two-line identity block still stands. */}
              <span className="truncate text-[10.5px] text-text-muted">
                {t("header.localAccount")}
              </span>
            </div>
          </div>

          <div className="mx-1 mb-[5px] mt-px h-px bg-border-soft" />

          <div data-menu-group="app">
            <SyncMenuRow />
            <MenuRow
              icon={Landmark}
              label={t("header.accounts")}
              onClick={() => {
                onOpenAccounts();
                setOpen(false);
              }}
            />
            <MenuRow
              icon={Settings}
              label={t("header.settings")}
              href="/settings"
              onClick={() => setOpen(false)}
            />
          </div>

          {rule}

          {/* C6 — an operator control, so it lives in the account menu rather than in her header
            row: that row carries only what a READER uses. Renders nothing when the queue is
            empty, which is most of the time. */}
          <div data-menu-group="operator"></div>

          <div data-menu-group="links">
            {/* THE PRODUCT SITE ROW IS GONE, and Help is what replaced it. That row sent a reader
                off the box to read about the app; the help does the same job without leaving,
                which is the whole point on an install that may have no way out to the internet.
                Help itself lives in the header now — a destination, not a link in a menu.
                Proper noun, so the label is the name itself and carries no message key: the
                source host is called that in every language, and a translation run that
                "helpfully" renders a domain as a word is a bug this project has had. */}
            <MenuRow icon={GitBranch} label={SOURCE_HOST_NAME} href={SOURCE_URL} external />
          </div>

          {rule}

          <div data-menu-group="account">
            <MenuRow
              icon={KeyRound}
              label={t("header.changePassword")}
              onClick={() => {
                onOpenPassword();
                setOpen(false);
              }}
            />
            {/* Recovery codes beside the password (#1068): how many are left, and a new set. */}
            <MenuRow
              icon={LifeBuoy}
              label={t("header.recoveryCodes")}
              onClick={() => {
                onOpenRecoveryCodes();
                setOpen(false);
              }}
            />
            {/* THE ROUTE TO THE DEVICES PANEL (#1087) — her ruling of 20 September 2026: "Overal
                uitloggen" was to stand here, under a line of its own, until a devices list
                existed; the day it did, the button would move to that panel and this menu would
                keep a route to it. The panel exists (Settings → Devices and sessions), so this is
                the route, beside the two other security rows and not the button. */}
            <MenuRow
              icon={MonitorSmartphone}
              label={t("header.sessions")}
              href="/settings/sessions"
              onClick={() => setOpen(false)}
            />
            {/* A new authenticator beside the codes (#1235): a new phone without a script on the
                server. Nothing changes until the first code from the new app is right. */}
            <MenuRow
              icon={Smartphone}
              label={t("header.twoStep")}
              onClick={() => {
                onOpenTwoStep();
                setOpen(false);
              }}
            />
            {confirmLogout ? (
              <div className="flex flex-col gap-2 px-[9px] py-[8px]">
                <p className="text-[11.5px] text-text-muted">{t("auth.logoutConfirm")}</p>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => {
                      logout();
                      setOpen(false);
                      setConfirmLogout(false);
                    }}
                    className="flex-1 rounded-full bg-danger-soft px-2 py-1 text-[11.5px] font-medium text-danger transition-colors hover:brightness-95"
                  >
                    {t("auth.logoutConfirmYes")}
                  </button>
                  <button
                    onClick={() => setConfirmLogout(false)}
                    className="flex-1 rounded-full bg-ctl-bg px-2 py-1 text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover"
                  >
                    {t("common.cancel")}
                  </button>
                </div>
              </div>
            ) : (
              <MenuRow
                icon={LogOut}
                label={t("auth.logout")}
                onClick={() => setConfirmLogout(true)}
              />
            )}
          </div>

          <div className="mx-1 mt-[5px] h-px bg-border-soft" />

          <span className="px-[9px] pb-[5px] pt-[8px] text-[10.5px] tabular-nums text-text-muted">
            {shortVersion ? `${shortVersion} · ` : ""}&copy; {year}
          </span>
        </div>
      )}
    </div>
  );
}

export function Header() {
  useRefreshOnSyncComplete();
  const [panelOpen, setPanelOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const [recoveryOpen, setRecoveryOpen] = useState(false);
  const [twoStepOpen, setTwoStepOpen] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [confirmMobileLogout, setConfirmMobileLogout] = useState(false);
  const mobileMenuRef = useRef<HTMLDivElement>(null);
  const pathname = usePathname();
  const t = useT();
  const { logout } = useAuth();
  const themeLabels = useMemo(
    () => ({
      light: t("settings.theme.light"),
      dark: t("settings.theme.dark"),
      system: t("settings.theme.system"),
    }),
    [t],
  );

  useEffect(() => {
    void pathname;
    setMobileMenuOpen(false);
    setConfirmMobileLogout(false);
  }, [pathname]);

  useEffect(() => {
    if (!mobileMenuOpen) {
      setConfirmMobileLogout(false);
      return;
    }
    return;
  }, [mobileMenuOpen]);

  useDismissable({
    open: mobileMenuOpen,
    onClose: () => setMobileMenuOpen(false),
    inside: [mobileMenuRef],
  });

  /* THE PALETTE'S WAY INTO THE PANEL (#1077, F20). A savings goal is set on its account card in
     this panel, so a goal found in the command palette opens it here, on whichever screen the
     header stands on, and takes the event so the palette knows a door was there. */
  useEffect(() => {
    const open = (event: Event) => {
      event.preventDefault();
      setPanelOpen(true);
    };
    window.addEventListener("kb:openAccounts", open);
    return () => window.removeEventListener("kb:openAccounts", open);
  }, []);

  return (
    <>
      {/* STICKY, AND THAT IS THE OWNER'S CALL RATHER THAN A SIDE EFFECT. With the scrolling given
        back to the document, the brand bar would scroll away with the page — his ruling of
        11 September 2026: *"de header moet net als eerst vast staan, daar moet geen verschil in
        zijn."* `top: 0` against the window, at the z-index the bar already carried. The band
        paints the page's own ground, so it needs no fill of its own to stay readable over what
        passes under it. */}
      <header className="sticky top-0 z-50 flex-shrink-0 pt-safe safe-band">
        {/* THE BRAND BAR — band one of two, and identical on every page (her deel 1).
          The page's own ground, no fill, no shadow, and SINCE HER REVISION NO RULE UNDER IT: the
          two bands are meant to come apart on air alone. What used to live here — the page title
          and the sentence about the period — has moved down into `PageHead`, inside the page
          container.

          22 ABOVE THE MARK AND 15 BELOW IT, AND THE PAIR IS THE CONSTRUCTION. Her reason is that
          the space above must be LARGER than the space below, or the row reads as floating between
          the two bands instead of belonging to the top one. So this is not a height with some
          padding rounded off it — the two numbers hold each other up. Changing one alone breaks
          the thing they are for, and that includes "tidying" either onto a spacing token: neither
          22 nor 15 is on the ladder, which is measured and reported rather than corrected here.

          It replaced a fixed `h-14`. A height would have let the ratio drift the moment anything
          in the row changed size, because the padding would absorb it symmetrically.

          THE SIX-PIXEL CHROME INSET IS GONE, and that reverses an earlier measurement of hers.
          Her board once put the logo ink 6px inside the card column and the avatar 6px in from
          the other side, so this padding carried `px-[18px] sm:px-[30px] lg:px-[32px]` — the
          wrapper's padding plus six. Deel 1 asks for the opposite and says why: the mark, the
          eyebrow, the title and the first card must land on ONE left line. That only happens if
          this bar takes the wrapper's padding unchanged, so it does. */}
        {/* 22 ABOVE AND 15 BELOW A ROW THAT IS 32 TALL — her revision of 23 August, and the row
            height is the part that changed. It used to come from whatever child happened to be
            tallest, which is the avatar; the mark's 5px float inside it was therefore a
            consequence rather than a choice, and a smaller avatar would have moved the mark
            without anybody deciding to. Both groups state 32 now, so the row is 32 whatever is in
            it, and the float is a decision.

            WHAT THE READER SEES, ink to ink, which is what her ratio is actually about: 28px above
            the mark's ink and 50px below it — 22 of that 50 in this bar and 28 in the page head.
            The mark belongs closer to the window's edge than to the page title; that is the whole
            point of the band, and it is why the head's 28 counts toward the gap ON PURPOSE rather
            than being an accident nobody added up. Her 22/15 as PADDING described the opposite
            ratio from the one she wanted — measured on screen before it was believed, and the
            screen was already right. So nothing moved. */}
        <div className="max-w-[1300px] mx-auto px-3 sm:px-6 lg:px-[26px] relative flex items-center justify-between gap-[28px] pb-[15px] pt-[22px]">
          {/* LEFT — the mark, alone in its band. */}
          <div className="flex h-[40px] min-w-0 items-center">
            <Link
              href="/"
              aria-label={t("header.toDashboard")}
              /* CENTRE, AND THE TIGHT BOX IS WHAT MAKES THAT RIGHT — measured, after her §3 of
                11 September was built as written and the owner said the word looked low.
                Her diagnosis holds: `align-items: center` on a mark whose BOX carries 18% of empty
                room centres the room, not the mark, and the mark then sits optically high. Her fix
                has two halves — a box tight around the ink, and hanging the pair from the baseline
                — and once the first is in, the second overshoots.
                MEASURED ON THE RUNNING INSTANCE at 30px Lora: the word's ink sits 30.89..54.89
                inside an em box of 27.89..57.89 — 3.00px of air above it and 3.00px below. The ink
                is EXACTLY centred in its own em box. So centring a tight-boxed mark on that box
                centres it on the ink: both middles land on 42.89. On baseline the mark came out
                2.90px high, which is the number the owner's eye reported as "the word sits a touch
                too low".
                The mark needs no `self-*` of its own; the row's rule is the whole of it. */
              className="group flex w-fit items-center rounded-xl -m-1 p-1 transition-opacity hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]"
            >
              {/* 22px and 20px. The mark used to step back to 15/17 because a 32px page title sat
                directly under it inside one band, and two serif lines that close together read as
                two titles. With the title in its own band that reason is gone: the mark steps back
                where it stands BESIDE a title, and forward where it stands alone. Do not read the
                smaller pair as the settled one and put it back. */}
              {/* THE MARK'S BOX USED TO BE WIDER THAN ITS INK, and this row carried the fix: a
                box on the column edge put its ink 1.25px inside it — measured from the pixels at
                4x, the mark painting at 177.25 where a card's border paints at 176.00. The repair
                lived here, as a negative margin of 5.5/78.5 of the height, because the shape was
                hers and the box was not ours to touch.

                IT HAS MOVED INTO THE SHAPE, and the compensation is gone rather than reduced. Her
                controle of 11 September asked whether our 0,390 was the ink or the CSS gap; it was
                the gap, and the box was 60 wide around 49 of ink, so every caller carried 5,5
                units of nothing on each side and only this one ever undid it. `brand-mark.tsx` is
                now `viewBox="5.5 9 49 78.5"` — her instruction, *"de doos strak trekken"* — so the
                element's left edge IS the ink's left edge here and on the five surfaces that never
                compensated. The measured net movement on this row is 0,03px. */}
              {/* ONE SIZE AND NOTHING ELSE. The mark's height and the gap are derived from it by
                `BrandLockup`, because this row is exactly where they came apart: the wordmark went
                20 -> 30 on 11 September and the gap stayed at 7, since the two numbers sat on
                different lines and only one was changed. */}
              <BrandLockup size={25} />
            </Link>
          </div>

          {/* RIGHT — the chrome row, and now the only thing in this half. It used to be the
            lower of two stacked rows, with the sentence about the period above it; that sentence
            has moved to the page head's action slot, where it belongs to the page rather than to
            the app. Her point about the stacking was that it ran the wrong way round: app chrome
            sits ABOVE page content, not under it.

            Her chrome row: gap 14, muted ink, no borders and no box — and exactly ONE divider.
            That sentence used to end at "no dividers", and it was right for a row of five
            controls that all did the same kind of thing. Help is the one thing here that changes
            nothing on the page, so the rule earns its place; it is not drift and the next reader
            should not tidy it away.

            Five glyphs, one size and one weight: 16px in a 24px box, `--c-text-muted`. 16 is
            the grid the five own shapes are drawn on, so they paint 1:1. That sentence used to
            end "beside two 32px circles anything smaller disappeared"; since 22 August there is
            one such circle — the avatar — and the Zen toggle joined this box instead.

            IT JOINED IT AT THE ROW'S OWN INK. This paragraph said the opposite for two days: that
            the toggle sat at `--c-text-subtle` and was "the one place the row is not of one ink".
            She withdrew that word on 23 August on the measurement (3.35:1 against the row's 5.16
            light / 5.73 dark, and out of the row in OPPOSITE directions in the two themes), and
            the code has shipped `--c-text-muted` since. The row is of one ink at rest.

            The Zen toggle is the row's one exception when it is ON: her revision of 25 August
            gives it a gold ring and a glow, which is the only colour in the row that is not a
            token. That is stated where it is built (`dashboard/rest-mode-switch.tsx`), with the
            contrast it measures, because it was the owner's call and not an accident. */}
          <div className="hidden md:flex h-[40px] items-center gap-[16px] text-text-muted">
            {/* HELP SITS OUTSIDE THE SET, not inside it. Everything to the right of the rule
                  changes what you are looking at — the board's own tools, the theme, the
                  language, the state of the sync. Help changes where you are. Leading the row
                  and standing behind a hairline says that without a word.

                  IT LEFT THIS ROW ON 1 SEPTEMBER AND CAME STRAIGHT BACK. The argument for taking
                  it out was about the BUILDER's band — five glyphs on the right left no room for
                  five tabs on the left — and it was carried out here, in the chrome every screen
                  wears. On the dashboard nothing was competing for this row, and these two were
                  the app's only visible way into the help and its only one-click route to the
                  reports. A reason that holds on one screen is not a reason to change all of them. */}
            <HelpLink />
            {/* The rule is the whole point of the arrangement, so it is drawn to be seen:
                  `border-strong` at 22px — two short of the 24px box, so it reaches the drawing
                  rather than the edge around it — not the soft
                  hairline that reads as an accident, and NOT ochre. Ochre is an accent, and a
                  boundary has nothing to accent. The row's 14px stands on both sides of it; the
                  rule brings no margin of its own. */}
            <span aria-hidden="true" className="h-[25px] w-px flex-none bg-border-strong" />
            {/* THE PAGE'S OWN TOOL LED THIS GROUP UNTIL 11 SEPTEMBER 2026, and it is gone from
              this row — the owner's ruling, and it finally makes her own sentence about this band
              true without an exception: *"de kopbalk zelf is nu op elk scherm gelijk."*
              It never was. The cards button was portalled in here from the dashboard, so the row
              held six glyphs on the board and five everywhere else; leaving the board closed the
              links up and the whole right-hand side shifted on every navigation. The placement of
              9 September answered where it should sit in this row; his answer is that it should
              not be in this row at all. It now stands in the dashboard's own page head, one band
              lower, beside the switch whose state it belongs with — visible on the only screen it
              acts on, and absent from the chrome that every screen shares. */}
            <InsightsLink />
            <BudgetsLink />
            {/* `chip`, which is this file's own measure for the row — 24px square, the same box
                as the cards button beside it. It stood on `row` (28px tall with 8px of side air)
                and that is where the extra space around the theme glyph came from: five boxes,
                four of them one height and this one another. `row` stays for the settings row. */}
            <ThemeSwitcher
              variant="chip"
              labels={themeLabels}
              ariaLabel={t("settings.theme.aria")}
            />
            {/* THE SIXTH GLYPH (#1090, her placement of 20 September, kept on the 21st): the eye
                that covers the amounts, beside the theme — a switch, not a progress, so it
                belongs in the row that is the same on every screen. Same chip, same ink. */}
            <CoverAmountsSwitch />
            <LanguageSwitcher />
            <StatusBadge />
            <UserMenu
              onOpenAccounts={() => setPanelOpen(true)}
              onOpenPassword={() => setPasswordOpen(true)}
              onOpenRecoveryCodes={() => setRecoveryOpen(true)}
              onOpenTwoStep={() => setTwoStepOpen(true)}
            />
          </div>

          {/* Mobile actions (< md): utilities only — navigation is handled by BottomNav */}
          <div className="flex md:hidden items-center gap-1.5">
            {/* Same order and the same rule as the wide row above — help leads, then a hairline,
                then the controls. The box stays 28px here: the phone is its own surface and a
                24px tap target is still small for a thumb. */}
            <HelpLink className="h-[28px] w-[28px]" />
            <span aria-hidden="true" className="mx-0.5 h-[25px] w-px flex-none bg-border-strong" />
            <LanguageSwitcher />
            <ThemeSwitcher labels={themeLabels} ariaLabel={t("settings.theme.aria")} />
            <StatusBadge />

            {/* Hamburger — sync + accounts + logout */}
            <div ref={mobileMenuRef} className="relative">
              <button
                type="button"
                onClick={() => setMobileMenuOpen((v) => !v)}
                aria-haspopup="true"
                aria-expanded={mobileMenuOpen}
                className={cn(
                  /* R10b applies here too, though this control sits outside her drawing: colour and
                     ground both resolve from theme vars, so a transition holds the old value across a
                     switch. She flagged the exception and left the call to us; there is no reason to
                     keep one. */
                  "w-9 h-9 flex items-center justify-center rounded-input border border-border text-text-muted hover:text-text-primary hover:border-border-strong",
                  mobileMenuOpen && "border-accent text-accent bg-accent/5",
                )}
                aria-label={t("header.menu")}
              >
                {mobileMenuOpen ? <XIcon size={16} /> : <Menu size={16} />}
              </button>

              {mobileMenuOpen && (
                <div
                  style={{ marginTop: HEADER_PANEL_DROP }}
                  className="absolute right-0 top-full z-50 flex w-48 flex-col gap-0.5 card !p-1.5 shadow-lg"
                >
                  <SyncMenuRow />
                  <button
                    onClick={() => {
                      setPanelOpen(true);
                      setMobileMenuOpen(false);
                    }}
                    className="flex items-center gap-2 px-2 py-2 rounded-input text-sm text-text-secondary hover:text-text-primary hover:bg-bg-elevated transition-colors w-full text-left"
                  >
                    <Landmark size={14} />
                    {t("header.accounts")}
                  </button>
                  <div className="h-px bg-border-soft my-0.5" />
                  {confirmMobileLogout ? (
                    <div className="px-2 py-1.5 flex flex-col gap-2">
                      <p className="text-xs text-text-muted">{t("auth.logoutConfirm")}</p>
                      <div className="flex items-center gap-1.5">
                        <button
                          onClick={() => {
                            logout();
                            setMobileMenuOpen(false);
                            setConfirmMobileLogout(false);
                          }}
                          className="flex-1 rounded-input bg-danger/10 px-2 py-1 text-xs font-medium text-danger hover:bg-danger/20 transition-colors"
                        >
                          {t("auth.logoutConfirmYes")}
                        </button>
                        <button
                          onClick={() => setConfirmMobileLogout(false)}
                          className="flex-1 rounded-input bg-bg-elevated px-2 py-1 text-xs text-text-secondary hover:bg-bg-base transition-colors"
                        >
                          {t("common.cancel")}
                        </button>
                      </div>
                    </div>
                  ) : (
                    <button
                      onClick={() => setConfirmMobileLogout(true)}
                      className="flex items-center gap-2 px-2 py-2 rounded-input text-sm text-text-secondary hover:text-danger hover:bg-danger-soft transition-colors w-full text-left"
                    >
                      <LogOut size={14} />
                      {t("auth.logout")}
                    </button>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      </header>

      <AccountsPanel open={panelOpen} onClose={() => setPanelOpen(false)} />
      <ChangePasswordPanel open={passwordOpen} onClose={() => setPasswordOpen(false)} />
      <RecoveryCodesPanel open={recoveryOpen} onClose={() => setRecoveryOpen(false)} />
      <TotpReenrollPanel open={twoStepOpen} onClose={() => setTwoStepOpen(false)} />
    </>
  );
}
