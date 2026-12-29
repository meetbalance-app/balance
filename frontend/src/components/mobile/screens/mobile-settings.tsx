"use client";

import { useEffect, useState, useSyncExternalStore } from "react";
import { saveBlobAsFile } from "@/lib/download-blob";
import {
  ChevronRight,
  ChevronLeft,
  Sun,
  LogOut,
  KeyRound,
  Landmark,
  RefreshCw,
  CalendarClock,
  PiggyBank,
  Tags,
  Terminal,
  Wallet,
  Store,
  Cpu,
  Bell,
  Sparkles,
  Server,
  Globe,
  UploadCloud,
  Save,
  Trash2,
  Unplug,
  ExternalLink,
  CheckCircle2,
  Send,
  LockKeyhole,
  MonitorSmartphone,
  Link2,
  MapPin,
} from "lucide-react";
import type { LucideIcon } from "lucide-react";
import {
  useCategories,
  useCategoryName,
  useAccounts,
  useSyncSessions,
  useSimpleFinStatus,
  useDisconnectSession,
  useBudgetEnvelopes,
  useSystemHealth,
  useSystemVersion,
  useSystemConfig,
  useUpdateSystemConfig,
  useDownloadOnlineBackup,
  useRestartBackend,
  useStartTask,
  useTask,
  useInvalidateAfterTask,
  useSavingsGoals,
  useSystemIntegrations,
  useNotificationChannels,
  useTestNotificationChannel,
  useDeleteAccount,
  useSessions,
  useRevokeSession,
  usePasskeys,
  useDeletePasskey,
} from "@/hooks/use-api";
import { useSystemConnection } from "@/hooks/queries/system";
import { startBankReconnect } from "@/lib/reconnect-bank";
import { ConnectBankDialog } from "@/components/connect-bank-dialog";
import { authApi, isLoanInCredit } from "@/lib/api";
import { rowsOnAccount } from "@/lib/account-row-count";
import { groupSessions } from "@/components/settings/sections/session-rows";
import { EraseRequestRow } from "@/components/settings/sections/system-erase-request";
import { RecoveryKeyRow } from "@/components/settings/sections/system-recovery-key";
import { DemoLocked } from "@/components/settings/demo-locked";
import {
  findSettingsTopic,
  isTopicOffered,
  type SettingsTopicId,
} from "@/components/settings/registry";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { HelpForError } from "@/components/help/help-for-error";
import { ProviderReason } from "@/components/help/provider-reason";
import { RequestId } from "@/components/help/request-id";
import { useAuth } from "@/lib/auth/context";
import { useT } from "@/lib/i18n/context";
import {
  NOT_MEASURED,
  cn,
  formatBytes,
  formatDate,
  formatDateTime,
  formatEur,
  formatRelativeTime,
  measuredInk,
} from "@/lib/utils";
import { getBaseCurrency } from "@/lib/installation-region";
import { readList, readRecord } from "@/components/mobile/answer-shape";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";
import { categoryMarkColor } from "@/lib/category-family";
import { getCategoryIcon } from "@/lib/category-icons";
import {
  Card,
  Amount,
  Toggle,
  PrimaryButton,
  GhostButton,
  IconChip,
  LoadErrorCard,
  THUMB_AREA,
  THUMB_HEIGHT,
  TILES,
} from "@/components/mobile/mobile-ui";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { BankRouteNotice, countryName } from "@/components/bank-route-notice";
import { BankSetupGuideLink } from "@/components/help/bank-setup-guide-link";
import { useBankRoute } from "@/lib/bank-route";
import type { BankRoute } from "@/lib/types";
import { ThemeSwitcher } from "@/components/ui/theme-switcher";
import { PasskeyStepUpPanel } from "@/components/auth/passkey-step-up-panel";
import { StepUpPanel, type StepUp } from "@/components/auth/step-up-panel";
import { SignOutOtherDevicesOffer } from "@/components/auth/sign-out-other-devices";
import {
  disableAppLock,
  isAppLockSupported,
  isPasskeyAlreadyOnDevice,
  readAppLockState,
  subscribeAppLockEvents,
} from "@/lib/security/app-lock";
import { passkeyRefusedHere } from "@/lib/security/passkey-past-the-proxy";
import { useFixedSetting } from "@/components/settings/fixed-setting";

type View =
  | "hub"
  | "enable"
  | "simplefin"
  | "banks"
  | "sync"
  | "salary"
  | "manual"
  | "cats"
  | "rules"
  | "env"
  | "merchants"
  | "engine"
  | "notif"
  | "applock"
  | "memory"
  | "region"
  | "system"
  | "external"
  | "sessions";

/** Every value the `?s=` parameter may carry — anything else falls back to the hub. */
const VIEWS: View[] = [
  "hub",
  "enable",
  "simplefin",
  "banks",
  "sync",
  "salary",
  "manual",
  "cats",
  "rules",
  "env",
  "merchants",
  "engine",
  "notif",
  "applock",
  "memory",
  "region",
  "system",
  "external",
  "sessions",
];

/**
 * THE SETTINGS TOPIC EACH VIEW SHOWS (#1572), so the phone takes the demo lock from the register
 * the desktop reads (`demoLocked` in `registry.ts`) instead of keeping a list of its own. The phone
 * drew every view open on the demo instance -- the devices list and "Sign out everywhere" among
 * them -- while the desktop blurred the same topics. `manual` and `env` are no settings topic, and
 * nothing locks them.
 *
 * AND ITS NAME (#1905, the owner's decision of 2 October 2026): a view listed here is titled with
 * its topic's own label key, in the hub and in the bar over it, so a page is called the same on a
 * phone as on a larger screen, in every language. The phone's own words for these pages were a
 * second name for one page -- "Categorization engine" for Filing, "AI memory" for Assistant --
 * which her rule does not allow. A view with no topic keeps its `mobile.set.*` key.
 */
const VIEW_TOPIC: Partial<Record<View, SettingsTopicId>> = {
  enable: "enable-banking",
  simplefin: "simplefin",
  sync: "sync",
  salary: "salary-cycle",
  cats: "categories",
  rules: "rules",
  merchants: "merchants",
  engine: "categorization",
  notif: "notification-channels",
  applock: "app-lock",
  sessions: "sessions",
  memory: "assistant",
  region: "region",
  system: "system",
  external: "integrations",
};

/**
 * `banks` is the connection list the desktop keeps ON the Sync & matching page, not that page: it
 * takes the page's demo lock and keeps a name of its own (#1905), so the hub draws no second row
 * called Sync & matching.
 */
const LOCK_ONLY_TOPIC: Partial<Record<View, SettingsTopicId>> = { banks: "sync" };

/** The key a view's hub row and its bar are titled with: its topic's label, else its own. */
function viewLabelKey(view: View): string {
  const topic = VIEW_TOPIC[view];
  return (topic && findSettingsTopic(topic)?.labelKey) ?? `mobile.set.${view}`;
}

export function MobileSettings() {
  const t = useT();
  // WHICH SECTION IS OPEN LIVES IN THE URL, NOT IN STATE (#528). It was `useState`, so the device
  // Back button — the one gesture a phone reader uses without thinking — left Settings entirely
  // instead of returning to the list they came from. There was nothing to go back TO: opening a
  // section changed no history entry.
  //
  // `push` on the way in and `back()` on the way out, rather than `replace`: the section is a
  // place the reader navigated to, so it earns a history entry, and leaving it is then the
  // browser's own gesture rather than a second implementation of it.
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const param = searchParams.get("s");
  /* `/settings/<topic>` reaches this screen on a phone (#1377, #2067) and opens the view of that
     topic, as `?s=` would, rather than the hub (#2120): `/settings/sessions` is the desktop
     header's route to the devices list, `/settings/simplefin` the sync's link to its own page — a
     shared link keeps meaning the same thing. A topic with no phone view opens the hub. */
  const pathTopic = pathname.startsWith("/settings/") ? pathname.slice("/settings/".length) : "";
  const view: View = VIEWS.includes(param as View)
    ? (param as View)
    : (VIEWS.find((v) => VIEW_TOPIC[v] === pathTopic) ?? "hub");

  const open = (next: View) => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("s", next);
    router.push(`${pathname}?${params.toString()}`);
  };

  /* BACK IS THE BROWSER'S ONLY AFTER THE HUB'S `?s=` PUSH (#2158). A view an address opened has no
     hub behind it: in a fresh window, as the sync's push opens one, `back()` did nothing, and in a
     tab with history it left for whatever came before. That bar leads to the hub instead. */
  const leave = () => {
    if (param === view && window.history.length > 1) router.back();
    else router.replace("/settings");
  };

  if (view === "hub") return <Hub onOpen={open} />;
  const topic = VIEW_TOPIC[view] ?? LOCK_ONLY_TOPIC[view];
  return (
    <div className="flex flex-col gap-3.5">
      <button
        type="button"
        onClick={leave}
        className="-mx-1 -mt-1 flex items-center gap-1.5 h-11 self-start text-text-secondary text-[13px] font-semibold"
      >
        <ChevronLeft size={20} strokeWidth={2.1} />
        {t("mobile.settingsTitle")}
        <span className="ml-1 text-text-primary font-bold">· {t(viewLabelKey(view))}</span>
      </button>
      {topic && findSettingsTopic(topic)?.demoLocked ? (
        <LockedInDemo>
          <Detail view={view} />
        </LockedInDemo>
      ) : (
        <Detail view={view} />
      )}
    </div>
  );
}

/**
 * A view whose settings topic the register locks, drawn on the demo instance the way the desktop
 * draws that topic there: blurred, under the one line that says why (#1572). The auth status is
 * read here rather than in `MobileSettings`, so a view that no lock reaches does not depend on it.
 */
function LockedInDemo({ children }: { children: React.ReactNode }) {
  const { status } = useAuth();
  if (!status?.demo_instance) return <>{children}</>;
  return <DemoLocked>{children}</DemoLocked>;
}

/**
 * A bulk action that asks before it runs, in the phone's own idiom.
 *
 * The button becomes the confirmation rather than opening a sheet over it: the same shape that
 * disconnecting a bank uses on this screen, and it keeps the tap target where the thumb already
 * is. Tapping the label a second time is Cancel, so a mis-tap costs one more tap and not a
 * rewrite of four thousand rows. Deleting a manual account used this shape too until #1376; that
 * delete takes transactions nothing brings back, so it asks the shared dialog's question instead.
 */
function BulkAction({
  icon: Icon,
  label,
  busy,
  confirm,
  onAsk,
  onRun,
}: {
  icon: LucideIcon;
  label: string;
  busy: boolean;
  confirm: boolean;
  onAsk: () => void;
  onRun: () => void;
}) {
  const t = useT();
  if (!confirm) {
    return (
      <GhostButton icon={Icon} className="flex-1" disabled={busy} onClick={onAsk}>
        {label}
      </GhostButton>
    );
  }
  return (
    <div className="flex flex-1 gap-1.5">
      <button
        type="button"
        onClick={onRun}
        disabled={busy}
        className="flex-1 h-[50px] rounded-2xl bg-chrome text-on-chrome text-[13px] font-semibold disabled:opacity-[var(--disabled-opacity)]"
      >
        {label}
      </button>
      <button
        type="button"
        onClick={onAsk}
        className="h-[50px] px-3.5 rounded-2xl border border-border text-text-secondary text-[13px] font-semibold"
      >
        {t("common.cancel")}
      </button>
    </div>
  );
}

// ── Hub ───────────────────────────────────────────────────────────────────────
function Hub({ onOpen }: { onOpen: (v: View) => void }) {
  const t = useT();
  const { logout, status } = useAuth();
  /* THE DEMO HAS NO BANK SURFACE (#1117): its sync and SimpleFIN routes answer 404, and the hub
     drew a load error for them over a hub where nothing had failed (#2169). It asks neither there. */
  const demo = Boolean(status?.demo_instance);
  const catsQuery = useCategories();
  const accountsQuery = useAccounts();
  const sessionsQuery = useSyncSessions(!demo);
  const envelopesQuery = useBudgetEnvelopes();
  const channelsQuery = useNotificationChannels();
  const version = useSystemVersion().data;
  const cats = readList(catsQuery);
  const accounts = readList(accountsQuery);
  const sessions = readRecord(sessionsQuery);
  const envelopes = readRecord(envelopesQuery);
  const channels = readList(channelsQuery);

  /* A ROW WHOSE TOPIC THIS INSTALLATION IS NOT OFFERED IS LEFT OUT, as the larger screen's menu
     leaves it out (#1932): SimpleFIN Bridge outside the US and Canada. */
  const { route, country } = useBankRoute();
  const simplefinQuery = useSimpleFinStatus(route === "simplefin" && !demo);
  const simplefin = readRecord(simplefinQuery);
  const offered = (view: View) => {
    const topic = VIEW_TOPIC[view];
    const found = topic ? findSettingsTopic(topic) : undefined;
    return !found || isTopicOffered(found, route);
  };

  const manualCount = accounts.rows.filter((a) => a.is_manual).length;
  const budgeted = envelopes.value?.total_budgeted ?? 0;
  /* A FAILED READ IS NOT A ZERO (#1788). Every count on this hub fell back to 0 when its read
     failed — "0 active connections", "€0 budgeted this month" — with nothing saying a read had
     failed. A row whose read failed gives the dash instead of a count, and the hub says so. */
  const queries = [
    catsQuery,
    accountsQuery,
    ...(demo ? [] : [sessionsQuery]),
    envelopesQuery,
    channelsQuery,
    // Only where it is asked: a retry would ask it on a route that has no bridge to answer.
    ...(route === "simplefin" && !demo ? [simplefinQuery] : []),
  ];
  /* A read the hub does not ask is no failure of its own: the Banks view still asks the sessions on
     the demo, under the key this reads, and a failure Try again cannot ask again never clears. */
  const failed = [
    cats,
    accounts,
    ...(demo ? [] : [sessions]),
    ...(route === "simplefin" && !demo ? [simplefin] : []),
    envelopes,
    channels,
  ].some((read) => read.failed);

  /* BANK CONNECTIONS SPEAKS FOR THE INSTALLATION'S BANK LINK (#2158). It counted Enable Banking's
     sessions on every route, so a working SimpleFIN Bridge read "0 active connections". */
  const banksDesc = (() => {
    if (route === "import") {
      return t("mobile.setBanksDescImport", { country: countryName(country) });
    }
    if (route === "enable_banking") {
      return sessions.failed && !demo
        ? NOT_MEASURED
        : t("mobile.setBanksDesc", { count: sessions.value?.total ?? 0 });
    }
    const bridge = simplefin.value;
    if (!bridge) return NOT_MEASURED;
    if (bridge.revoked) return t("settings.simplefin.stateRefusedLine");
    if (!bridge.connected) return t("mobile.setBanksDescSimplefinOff");
    const count = (bridge.institutions ?? []).reduce((n, bank) => n + bank.accounts.length, 0);
    const held = t("settings.simplefin.stateAccounts", { count });
    return `${t("settings.simplefin.stateConnected")} · ${held}`;
  })();

  const groups: { title: string; items: { id: View; icon: LucideIcon; desc: string }[] }[] = [
    {
      title: t("mobile.setGroupBanking"),
      items: [
        { id: "enable", icon: KeyRound, desc: t("mobile.setEnableDesc") },
        { id: "simplefin", icon: Link2, desc: t("mobile.setSimplefinDesc") },
        { id: "banks", icon: Landmark, desc: banksDesc },
        { id: "sync", icon: RefreshCw, desc: t("mobile.setSyncDesc") },
      ],
    },
    {
      title: t("mobile.setGroupMoney"),
      items: [
        { id: "salary", icon: CalendarClock, desc: t("mobile.setSalaryDesc") },
        {
          id: "manual",
          icon: PiggyBank,
          desc: accounts.failed ? NOT_MEASURED : t("mobile.setManualDesc", { count: manualCount }),
        },
        {
          id: "cats",
          icon: Tags,
          desc: cats.failed ? NOT_MEASURED : t("mobile.setCatsDesc", { count: cats.rows.length }),
        },
        { id: "rules", icon: Terminal, desc: t("mobile.setRulesDesc") },
        {
          id: "env",
          icon: Wallet,
          desc: envelopes.failed
            ? NOT_MEASURED
            : t("mobile.setEnvDesc", { amount: formatEur(budgeted, "row") }),
        },
        { id: "merchants", icon: Store, desc: t("mobile.setMerchantsDesc") },
      ],
    },
    {
      title: t("mobile.setGroupSmart"),
      items: [
        { id: "engine", icon: Cpu, desc: t("mobile.setSortingDesc") },
        {
          id: "notif",
          icon: Bell,
          desc: channels.failed
            ? NOT_MEASURED
            : t("mobile.setNotifDesc", { count: channels.rows.length }),
        },
        /* APP LOCK, AND THE PHONE IS THE ONE PLACE IT WAS UNREACHABLE (#137). `AppLockGate` locks
           this shell and the state is per-device localStorage, so the promise `docs/help/security.md`
           makes — "App lock, on a phone" — was real everywhere except where you could switch it on:
           every viewport under 768px is handed to this shell, and its `View` union had no entry. */
        { id: "applock", icon: LockKeyhole, desc: t("mobile.setApplockDesc") },
        /* DEVICES AND SESSIONS, BESIDE THE LOCK (#1377). The desktop list reached a phone only as
           its fixed-column table, with no route to it. There is no security group on this hub, so
           it stands with app lock, the one other row about who can open this account. */
        { id: "sessions", icon: MonitorSmartphone, desc: t("mobile.setSessionsDesc") },
        { id: "memory", icon: Sparkles, desc: t("mobile.setMemoryDesc") },
      ],
    },
    {
      title: t("mobile.setGroupSystem"),
      items: [
        { id: "region", icon: MapPin, desc: t("mobile.setRegionDesc") },
        {
          id: "system",
          icon: Server,
          desc: t("mobile.setSystemDesc", {
            version: version?.app_version ?? "—",
            env: version?.environment ?? "",
          }),
        },
        { id: "external", icon: Globe, desc: t("mobile.setExternalDesc") },
      ],
    },
  ];
  const shown = groups.map((g) => ({ ...g, items: g.items.filter((it) => offered(it.id)) }));

  return (
    <div className="flex flex-col gap-3.5">
      <h1 className="font-display text-[23px] leading-none">{t("mobile.settingsTitle")}</h1>
      {failed && <LoadErrorCard onRetry={() => queries.forEach((query) => void query.refetch())} />}
      {shown.map((g) => (
        <div key={g.title}>
          <div className="label-micro mb-2 ml-1">{g.title}</div>
          <Card className="px-4 py-0.5">
            {g.items.map((it) => (
              <button
                key={it.id}
                type="button"
                data-settings-row={it.id}
                onClick={() => onOpen(it.id)}
                className="w-full flex items-center gap-3 py-3 border-t border-border-soft first:border-t-0 text-left"
              >
                <IconChip icon={it.icon} />
                <span className="flex-1 min-w-0">
                  <span className="block font-semibold text-[17px]">{t(viewLabelKey(it.id))}</span>
                  <span className="block text-[11.5px] text-text-muted mt-px">{it.desc}</span>
                </span>
                <ChevronRight size={17} strokeWidth={2} className="text-text-subtle shrink-0" />
              </button>
            ))}
          </Card>
        </div>
      ))}

      {/* theme + logout */}
      <Card className="px-4 py-3.5 flex items-center gap-3">
        <IconChip icon={Sun} />
        <span className="flex-1 font-semibold text-[17px]">{t("mobile.theme")}</span>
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
      </Card>
      <button
        type="button"
        onClick={() => void logout()}
        className="w-full h-[50px] rounded-2xl bg-bg-surface border border-expense/25 text-expense font-semibold text-[17px] flex items-center justify-center gap-2.5"
      >
        <LogOut size={18} strokeWidth={1.9} />
        {t("auth.logout")}
      </button>
      <div className="text-center text-[11.5px] text-text-muted mt-1">
        {t("common.brandName")} · {version?.app_version ?? "—"} · {version?.environment ?? ""}
      </div>
    </div>
  );
}

// ── Detail router ──────────────────────────────────────────────────────────────
function Detail({ view }: { view: View }) {
  switch (view) {
    case "system":
      return <SystemInfo />;
    case "salary":
      return <Salary />;
    case "manual":
      return <Manual />;
    case "cats":
      return <Categories />;
    case "env":
      return <Envelopes />;
    case "banks":
      return <Banks />;
    case "engine":
      return <Engine />;
    case "notif":
      return <Notifications />;
    case "applock":
      return <AppLock />;
    case "sessions":
      return <Sessions />;
    case "external":
      return <ExternalServices />;
    default:
      return <Generic view={view} />;
  }
}

const P = ({ children }: { children: React.ReactNode }) => (
  <p className="text-[13px] text-text-secondary leading-relaxed mb-4">{children}</p>
);

function MiniField({ label, value, dim = false }: { label: string; value: string; dim?: boolean }) {
  return (
    <div>
      <div className="label-micro mb-1.5">{label}</div>
      <div className="h-11 bg-bg-surface border border-border rounded-[11px] flex items-center px-3">
        <Amount className={`text-[17px] ${dim ? "text-text-muted" : ""}`}>{value}</Amount>
      </div>
    </div>
  );
}

// ── System ─────────────────────────────────────────────────────────────────────
function SystemInfo() {
  const t = useT();
  const health = useSystemHealth().data;
  const version = useSystemVersion().data;
  /* SAVE WHAT WAS FETCHED (#462). This was a bare `mutate()` whose result nothing consumed, so
     the whole encrypted database was downloaded and dropped — no file, no message, and a spinner
     that made it look like it had worked. `mutateAsync` plus the shared saver is what the desktop
     screen has always done; the phone simply never had it. The failure is reported now too: on a
     backup, silence is indistinguishable from success and far more expensive. */
  const { mutateAsync: backup, isPending: backingUp } = useDownloadOnlineBackup();
  const [backupFailed, setBackupFailed] = useState(false);
  const [backupSaved, setBackupSaved] = useState(false);
  /* The desktop's step-up panel asks the password and the code first (#1959). */
  const [backupStepUp, setBackupStepUp] = useState(false);

  async function doBackup(stepUp: StepUp) {
    const result = await backup(stepUp);
    setBackupStepUp(false);
    saveBlobAsFile(result.blob, result.file_name);
    /* AND SAY SO (#462). The saving was repaired before the reporting was, which left the tap
       doing the right thing invisibly: a file lands in the browser's downloads and the screen
       says nothing. On a backup that is the expensive silence — you learn it never worked on
       the day you need it. */
    setBackupSaved(true);
  }

  function backupNotMade() {
    setBackupStepUp(false);
    setBackupFailed(true);
  }
  const { mutate: restart, isPending: restarting } = useRestartBackend();
  // A cloud tenant has no restart of its own and asks for erasure here instead (#2208).
  const cloud = useSystemConfig().data?.deployment === "cloud";
  const v = health?.version ?? version;
  const disk = health?.storage;

  const facts: [string, string][] = [
    [t("mobile.sysVersion"), v?.app_version ?? "—"],
    [t("mobile.sysEnv"), v?.environment ?? "—"],
    [t("mobile.sysPython"), v?.python_version ?? "—"],
    [t("mobile.sysDb"), formatBytes(v?.db_size_bytes)],
  ];
  if (!cloud) {
    facts.push([
      t("mobile.sysMemory"),
      health?.memory?.used_pct != null ? `${Math.round(health.memory.used_pct)}%` : "—",
    ]);
  }
  if (!cloud || disk?.disk_used_pct != null) {
    facts.push([
      t("mobile.sysDisk"),
      disk?.disk_used_pct != null ? `${Math.round(disk.disk_used_pct)}%` : "—",
    ]);
  }

  return (
    <>
      <P>{t("mobile.sysIntro")}</P>
      <Card className="p-[18px] mb-1">
        <div className="grid grid-cols-2 gap-x-3.5 gap-y-[18px]">
          {facts.map(([k, val]) => (
            <div key={k}>
              <div className="label-micro mb-1">{k}</div>
              <div className="text-[17px] font-semibold">{val}</div>
            </div>
          ))}
        </div>
        {/* The key the dashboard's alert asks for, made here too (#2171): a phone had no way to. */}
        <RecoveryKeyRow cloud={cloud} />
        {cloud && <EraseRequestRow />}
      </Card>
      <div className="flex gap-2.5 mt-2">
        <GhostButton
          icon={UploadCloud}
          className="flex-1"
          disabled={backingUp}
          onClick={() => {
            setBackupFailed(false);
            setBackupSaved(false);
            setBackupStepUp(true);
          }}
        >
          {t("settings.system.backup")}
        </GhostButton>
        {!cloud && (
          <button
            type="button"
            disabled={restarting}
            onClick={() => restart()}
            className="flex-1 h-[50px] rounded-2xl bg-bg-surface border border-expense/25 text-expense font-semibold text-[13px] inline-flex items-center justify-center gap-2 disabled:opacity-[var(--disabled-opacity)]"
          >
            <RefreshCw size={16} strokeWidth={1.8} />
            {t("settings.system.restart")}
          </button>
        )}
      </div>
      {backupSaved && <p className="mt-2 text-[13px] text-income">{t("mobile.backupSaved")}</p>}
      {backupFailed && (
        /* A backup that fails silently is the defect this whole change is about, so the failure
           says so. `common.actionFailed` rather than the desktop's `tr(...)` fallback: that key
           does not exist in en.json, so the desktop message is English on every install. */
        <p className="mt-2 text-[13px] text-danger-text">{t("common.actionFailed")}</p>
      )}
      <StepUpPanel
        open={backupStepUp}
        onClose={() => setBackupStepUp(false)}
        eyebrow={t("settings.system.title")}
        title={t("settings.system.backup")}
        what={t("settings.system.backupStepUp")}
        act={t("settings.system.backup")}
        acting={t("settings.system.backingUp")}
        refusedStatus={403}
        onConfirm={doBackup}
        onFailed={backupNotMade}
      />
    </>
  );
}

// ── Salary cycle ─────────────────────────────────────────────────────────────
function Salary() {
  const t = useT();
  const config = useSystemConfig().data;
  const { mutate: save, isPending } = useUpdateSystemConfig();
  /* A setting the operator fixed in the environment (#2331) is drawn read-only and left out of the
     save, which the server would otherwise refuse whole. */
  const fixedBy = useFixedSetting();
  const enabledFixed = fixedBy("salary_cycle_enabled");
  const autoFixed = fixedBy("salary_day_auto", "salary_day");
  const dayFixed = fixedBy("salary_day");
  const [enabled, setEnabled] = useState<boolean | null>(null);
  const [auto, setAuto] = useState<boolean | null>(null);
  const [day, setDay] = useState<string | null>(null);
  const on = enabled ?? config?.salary_cycle_enabled ?? false;
  const autoOn = auto ?? config?.salary_day_auto ?? false;
  const dayVal = day ?? String(config?.salary_day ?? 25);

  // Only what the customer may set; with nothing left (every free field fixed, or the day hidden
  // behind auto-detect) there is nothing to save, and an empty save is refused with 400.
  const payload = {
    ...(enabledFixed ? {} : { salary_cycle_enabled: on }),
    ...(fixedBy("salary_day_auto") ? {} : { salary_day_auto: autoOn }),
    // 1..31, as the desktop field and the server take it: a short month folds the day to its end
    // on the server (`clamp_day`). The 28 that stood here saved the 28th for a salary on the 30th.
    ...(autoOn || dayFixed ? {} : { salary_day: Math.min(31, Math.max(1, Number(dayVal) || 25)) }),
  };

  return (
    <>
      <P>{t("mobile.salaryIntro")}</P>
      <div className="flex items-start gap-3 py-3.5 border-t border-border">
        <div className="flex-1">
          <div className="font-semibold text-[17px]">{t("mobile.salaryUseFinancial")}</div>
          <div className="text-[11.5px] text-text-muted mt-0.5 leading-snug">
            {t("mobile.salaryUseFinancialSub")}
          </div>
          {enabledFixed && (
            <div className="text-[11.5px] text-text-muted mt-0.5">{enabledFixed}</div>
          )}
        </div>
        <Toggle
          on={on}
          onChange={() => setEnabled(!on)}
          label={t("mobile.salaryUseFinancial")}
          disabled={!!enabledFixed}
        />
      </div>
      <div className="flex items-center gap-3 py-3.5 border-t border-border-soft">
        <div className="flex-1">
          <div className="font-semibold text-[17px]">{t("mobile.salaryAutoDetect")}</div>
          <div className="text-[11.5px] text-text-muted mt-0.5 leading-snug">
            {t("mobile.salaryAutoDetectSub")}
          </div>
          {autoFixed && <div className="text-[11.5px] text-text-muted mt-0.5">{autoFixed}</div>}
        </div>
        <Toggle
          on={autoOn}
          onChange={() => setAuto(!autoOn)}
          label={t("mobile.salaryAutoDetect")}
          disabled={!!autoFixed}
        />
      </div>
      {!autoOn && (
        <div className="py-3.5 border-t border-border-soft">
          <div className="text-[13px] font-semibold mb-2">{t("mobile.salaryExpectedDay")}</div>
          <input
            inputMode="numeric"
            value={dayVal}
            onChange={(e) => setDay(e.target.value.replace(/[^0-9]/g, "").slice(0, 2))}
            disabled={!!dayFixed}
            className="h-12 w-24 bg-bg-surface border border-border rounded-xl px-3.5 text-[17px] text-center"
            style={{ fontFamily: "var(--font-newsreader), Georgia, serif" }}
          />
        </div>
      )}
      <PrimaryButton
        icon={Save}
        className="w-full mt-5"
        disabled={isPending || Object.keys(payload).length === 0}
        onClick={() => save(payload)}
      >
        {t("mobile.save")}
      </PrimaryButton>
    </>
  );
}

// ── Manual accounts ─────────────────────────────────────────────────────────
function Manual() {
  const t = useT();
  const confirm = useConfirm();
  const accountsQuery = useAccounts();
  const { rows, failed } = readList(accountsQuery);
  const accounts = rows.filter((a) => a.is_manual);
  /* A GOAL IS KEPT IN THE BASE and a balance in the account's own currency, so the goal line is
     the server's, as on the Savings goals card (#2004): it converts the balance once. */
  const goals = readList(useSavingsGoals()).rows;
  const { mutate: del } = useDeleteAccount();
  /* The row whose delete the server refused, and whether a hand-kept loan was why (#2757). */
  const [refused, setRefused] = useState<{ id: string; loan: boolean } | null>(null);

  /* ASK THE ACCOUNT CARD'S QUESTION, NOT A BARE DELETE (#1376). The trash icon turned into an
     inline Delete / Cancel pair with nothing on it, and Delete sent `force: true` — which on a
     manual account takes every transaction on it along, and nothing brings them back. The one
     delete in the app that cannot be undone was asked about less on a phone than anywhere else.
     This is the manual branch of `askDelete` in `account-card.tsx`, word for word: the count is
     fetched on the tap, a count that cannot be fetched never blocks the question, and the shared
     dialog is already a bottom sheet under `sm`, so no phone form had to be invented for it. */
  async function askDelete(id: string, name: string) {
    let count: number | null;
    try {
      count = await rowsOnAccount(id);
    } catch {
      count = null;
    }
    const action = t("accountsPanel.deleteAccount");
    const ok = await confirm({
      title: action,
      detail: t("accountsPanel.deleteAccountWhat", { name }),
      message:
        count && count > 0 ? (
          <>
            <b className="font-semibold">{t("accountsPanel.deleteAccountToll", { count })}</b>{" "}
            {t("common.cannotBeUndone")}
          </>
        ) : (
          t("common.cannotBeUndone")
        ),
      confirmLabel:
        count && count > 0
          ? t("accountsPanel.actionWithCount", { action: t("common.delete"), count })
          : action,
      tone: "danger",
    });
    if (!ok) return;
    /* FORCE, AND SOMEWHERE TO PUT THE FAILURE (#471). This was `del({ id })` with no force and no
       onError, while the backend 409s for a manual account that still holds transactions — so the
       mutation rejected, nothing rendered, and the row stayed with the reader told nothing. The
       desktop has done it this way since the same defect was found there. */
    setRefused(null);
    del(
      { id, force: true },
      {
        onError: (e: unknown) => {
          // The reader gets the translated sentence; the diagnostic stays for whoever has to fix
          // it (#646/#654).
          console.error("[mobile] manual account delete failed", e);
          setRefused({ id, loan: isLoanInCredit(e) });
        },
      },
    );
  }

  return (
    <>
      <P>{t("mobile.manualIntroTargetElsewhere")}</P>
      {/* A failed read is not "no manual accounts yet" (#1788). */}
      {failed ? (
        <LoadErrorCard onRetry={() => void accountsQuery.refetch()} />
      ) : accounts.length === 0 ? (
        <Card className="p-6 text-center text-[13px] text-text-muted">
          {t("mobile.manualEmpty")}
        </Card>
      ) : (
        <div className="flex flex-col gap-3">
          {accounts.map((a) => {
            const goal = a.savings_goal ?? 0;
            // Without the server's line only a balance already in the base is measured here.
            const line = goals.find((g) => g.account_id === a.id);
            const inBase = line
              ? line.current_balance
              : (a.currency ?? getBaseCurrency()) === getBaseCurrency()
                ? a.balance
                : null;
            const pct =
              inBase !== null && goal > 0 ? Math.min(Math.round((inBase / goal) * 100), 100) : null;
            return (
              <Card key={a.id} className="!rounded-2xl p-[15px]">
                <div className="flex items-center gap-2.5 mb-3">
                  <IconChip icon={PiggyBank} size={34} />
                  <div className="flex-1 font-bold text-[17px] truncate">{a.name}</div>
                  <button
                    type="button"
                    aria-label={t("common.delete")}
                    className="-m-3.5 p-3.5"
                    onClick={() => void askDelete(a.id, a.name)}
                  >
                    <Trash2 size={17} strokeWidth={1.8} className="text-text-subtle" />
                  </button>
                </div>
                {refused?.id === a.id && (
                  /* The dialog has closed by the time the server answers, so the failure is said
                     on the row it belongs to — saying nothing is what made this silent (#471). */
                  <p className="mb-2 text-[13px] text-danger-text">
                    {refused.loan
                      ? t("txnDetail.deleteRowLoanRefused")
                      : t("settings.manualAccounts.deleteFailed")}
                  </p>
                )}
                <div className="grid grid-cols-2 gap-2.5">
                  <MiniField
                    label={t("mobile.manualBalance")}
                    value={formatEur(a.balance, "exact", a.currency)}
                  />
                  {/* A goal reads like a budget, but it shares this line with the balance. */}
                  <MiniField
                    label={t("mobile.manualGoal")}
                    value={goal ? formatEur(goal, "exact") : "—"}
                    dim={!goal}
                  />
                </div>
                {goal > 0 && (
                  <div className="mt-3">
                    <div className="h-[7px] bg-bg-elevated rounded-[5px] overflow-hidden">
                      <div
                        className="h-full bg-income rounded-[5px]"
                        style={{ width: `${pct ?? 0}%` }}
                      />
                    </div>
                    <div className="flex justify-between mt-1.5 text-[11.5px] text-text-muted tabular">
                      <span>
                        {formatEur(inBase, "row")} / {formatEur(goal, "row")}
                      </span>
                      <span className={cn("font-bold", measuredInk(pct, "text-income"))}>
                        {pct === null ? NOT_MEASURED : `${pct}%`}
                      </span>
                    </div>
                  </div>
                )}
              </Card>
            );
          })}
        </div>
      )}
    </>
  );
}

// ── Categories ────────────────────────────────────────────────────────────────
function Categories() {
  const t = useT();
  const catName = useCategoryName();
  const cats = useCategories().data ?? [];
  return (
    <>
      <P>{t("mobile.catsIntro")}</P>
      <Card className="px-4 py-0.5 mb-2">
        {cats.map((c) => {
          const Icon = getCategoryIcon(c.icon);
          return (
            <div
              key={c.id}
              className="flex items-center gap-3 py-3 border-t border-border-soft first:border-t-0"
            >
              <IconChip icon={Icon} size={34} tone="muted" />
              <div className="flex-1 min-w-0">
                <div className="font-semibold text-[13px] truncate">{catName(c.id, c.name)}</div>
                <div
                  className="text-[11.5px] text-text-muted"
                  style={{ fontFamily: "var(--font-newsreader), Georgia, serif" }}
                >
                  {c.id}
                </div>
              </div>
              <span
                className="w-[22px] h-[22px] rounded-[7px] shrink-0"
                style={{
                  /* The family's colour, as on the desktop list — this used to paint the stored
                     hex, which nothing else in the app has read since the ladder. */
                  background: categoryMarkColor(c),
                  boxShadow: CATEGORY_MARK_HAIRLINE,
                }}
              />
            </div>
          );
        })}
      </Card>
    </>
  );
}

// ── Envelopes ────────────────────────────────────────────────────────────────
/**
 * Exported because `/budgets` shows the same thing (`screens/mobile-budgets.tsx`).
 *
 * ONE VIEW, TWO WAYS IN. The desktop board moved out of Settings onto its own route, and the
 * phone's read-only summary of it is this. Copying it into a second component would be two
 * screens that agree today and drift on the first change to either.
 */
export function Envelopes() {
  const t = useT();
  const catName = useCategoryName();
  const boardQuery = useBudgetEnvelopes();
  const { value: data, failed: boardFailed } = readRecord(boardQuery);
  const { rows: list, failed: listFailed } = readList(boardQuery, (board) => board.items);
  /* A FAILED READ IS NOT A ZERO (#1788): a board that did not arrive drew "Budgeted €0" over two
     dashes, with no sentence saying the read had failed. */
  const failed = boardFailed || listFailed;
  const budgeted = data?.total_budgeted ?? 0;
  // The board withholds its spent side when a currency in the month has no rate; a zero here
  // would read as "nothing spent", which is the one wrong answer nobody questions.
  const spent = data?.total_spent ?? null;
  const available = data?.total_available ?? (spent == null ? null : budgeted - spent);
  /* NO ENVELOPE, NO TOTALS (#1538): three zeros over an empty board are sums of nothing. In their
     place, the sentence the desktop board says in the same case — once the board has answered,
     because while it loads "none yet" would be a claim of its own. */
  const noEnvelopes = data !== undefined && list.length === 0;

  return (
    <>
      <P>{t("mobile.envIntroCarriesItself")}</P>
      {failed ? (
        <LoadErrorCard onRetry={() => void boardQuery.refetch()} />
      ) : noEnvelopes ? (
        <Card className="p-6 text-center text-[13px] text-text-muted">
          {t("settingsEnvelopes.noEnvelopes")}
        </Card>
      ) : (
        <div className={`${TILES[3]} mb-2`}>
          <SummaryTile label={t("mobile.envBudgeted")} value={formatEur(budgeted, "row")} />
          {/* Spent is net since #1236: a month with more back than out reads below zero, and its
            minus belongs in the ordinary ink — the expense ink is pinned to a shortfall (R11). */}
          <SummaryTile
            label={t("mobile.envSpent")}
            value={formatEur(spent, "row")}
            tone={spent != null && spent > 0.005 ? "text-expense" : undefined}
          />
          <SummaryTile
            label={t("mobile.envAvailable")}
            value={formatEur(available, "row")}
            tone="text-income"
          />
        </div>
      )}
      {!failed && list.length > 0 && (
        <Card className="px-4 py-0.5">
          <div className="grid grid-cols-[minmax(0,1fr)_repeat(2,minmax(3.5rem,auto))] gap-x-3 label-micro pt-3 pb-2">
            <span className="truncate">{t("mobile.colCategory")}</span>
            <span className="text-right">{t("mobile.colBudget")}</span>
            <span className="text-right">{t("mobile.colSpent")}</span>
          </div>
          {list.map((e) => (
            <div
              key={e.envelope_id}
              className="grid grid-cols-[minmax(0,1fr)_repeat(2,minmax(3.5rem,auto))] gap-x-3 items-center py-2.5 border-t border-border-soft"
            >
              <span className="font-semibold text-[13px] leading-snug break-words">
                {catName(e.category_id, e.category_name)}
              </span>
              <Amount className="text-right text-[13px]">
                {formatEur(e.budgeted_amount, "row")}
              </Amount>
              <Amount
                className={cn(
                  "text-right text-[13px]",
                  e.spent_amount !== null && e.spent_amount > 0.005
                    ? "text-expense"
                    : "text-text-primary",
                )}
              >
                {formatEur(e.spent_amount, "row")}
              </Amount>
            </div>
          ))}
        </Card>
      )}
    </>
  );
}

function SummaryTile({ label, value, tone = "" }: { label: string; value: string; tone?: string }) {
  return (
    <div className="bg-bg-tint rounded-[13px] p-3">
      <div className="label-micro mb-1.5">{label}</div>
      <Amount className={`block text-[17px] font-medium ${tone}`}>{value}</Amount>
    </div>
  );
}

// ── Banks ────────────────────────────────────────────────────────────────────
/** The view's opening line, by the installation's route (#1936): Enable Banking's 90 days only
 *  where Enable Banking is the bank link. */
const BANKS_INTRO: Record<BankRoute, string> = {
  enable_banking: "mobile.banksIntro",
  simplefin: "mobile.banksIntroSimplefin",
  import: "mobile.banksIntroImport",
};

function Banks() {
  const t = useT();
  const bankRoute = useBankRoute();
  const sessions = useSyncSessions().data?.sessions ?? [];
  const { mutate: disconnect } = useDisconnectSession();
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [reconnectErr, setReconnectErr] = useState<string | null>(null);
  const [reconnectCause, setReconnectCause] = useState<unknown>(null);
  const [pickerOpen, setPickerOpen] = useState(false);

  /* THE RENEWAL ITSELF LIVES IN `lib/reconnect-bank.ts` NOW. This screen, the settings screen and
     the accounts panel each carried their own copy, and they had already drifted: only one of the
     three saved the pending-connect marker, and the panel's could not tell a refusal from a dialog
     that had merely opened. What stays here is what is local — which row is busy, and which
     sentence to show — because that is the part that differs between a phone and a desktop. */
  async function reconnect(
    name: string | null | undefined,
    country: string | null | undefined,
    id: string,
    psuType?: string | null,
  ) {
    /* NO BANK NAME TO RENEW: the server lists a linked account without a stored session (one of a
       consent the reader disconnected) as a row of its own, `aspsp_name` null. The tap did nothing
       here; the desktop's Renew opens the bank picker for exactly this case, and so does this. */
    if (!name) {
      setReconnectErr(null);
      setPickerOpen(true);
      return;
    }
    setReconnectErr(null);
    setBusyId(id);
    const result = await startBankReconnect({
      aspspName: name,
      aspspCountry: country,
      psuType,
    });
    if (!result.ok) {
      console.error("[mobile] reconnect failed", result.error);
      setReconnectErr(
        result.reason === "outdated"
          ? t("connectBank.redirectOutdated")
          : t("connectBank.startFailed"),
      );
      // The error object beside its message: the message is for reading, this decides whether
      // there is a section to offer. `HelpForError` draws nothing when there is none.
      setReconnectCause(result.error);
    }
    setBusyId(null);
  }

  return (
    <>
      <ConnectBankDialog open={pickerOpen} onClose={() => setPickerOpen(false)} />
      <P>{t(BANKS_INTRO[bankRoute.route])}</P>
      {reconnectErr && (
        <Card className="space-y-1 p-3 text-[11.5px] text-danger">
          <p>{reconnectErr}</p>
          <ProviderReason error={reconnectCause} />
          <RequestId error={reconnectCause} />
          {/* In-app first: the guide below leaves the box, and a phone on the house network may
              have no route out of it. */}
          <HelpForError error={reconnectCause} className="block" />
          {bankRoute.route === "enable_banking" && <BankSetupGuideLink />}
        </Card>
      )}
      {sessions.length === 0 ? (
        /* The list is Enable Banking's sessions; SimpleFIN's banks are on the page the intro names
           (#2120) and the import route's sentence says it all (#2158), so an empty list is no news. */
        bankRoute.route !== "enable_banking" ? null : (
          <Card className="p-6 text-center text-[13px] text-text-muted">
            {t("mobile.banksEmpty")}
          </Card>
        )
      ) : (
        <Card className="px-4 py-0.5">
          {sessions.map((s) => (
            <div key={s.session_id} className="py-3.5 border-t border-border-soft first:border-t-0">
              <div className="flex items-center gap-3">
                <IconChip icon={Landmark} />
                <div className="flex-1 min-w-0">
                  <div className="font-semibold text-[17px] truncate">
                    {s.aspsp_name || t("mobile.banksUnknown")}{" "}
                    {s.aspsp_country && (
                      <span className="text-text-muted font-medium text-[11.5px]">
                        ({s.aspsp_country})
                      </span>
                    )}
                  </div>
                  <div className="text-[11.5px] text-text-muted">
                    {t("mobile.banksAccounts", { count: s.accounts.length })}
                    {s.valid_until
                      ? ` · ${t("mobile.banksValidUntil", { date: formatDate(s.valid_until) })}`
                      : ""}
                  </div>
                </div>
              </div>
              {confirmId === s.session_id ? (
                <div className="flex items-center gap-2 mt-2.5">
                  <span className="flex-1 text-[11.5px] text-text-secondary">
                    {t("mobile.banksDisconnectConfirm")}
                  </span>
                  <button
                    type="button"
                    onClick={() => {
                      disconnect(s.session_id);
                      setConfirmId(null);
                    }}
                    className={`${THUMB_HEIGHT} h-9 px-3 rounded-full bg-expense text-bg-surface text-[11.5px] font-semibold`}
                  >
                    {t("mobile.banksDisconnect")}
                  </button>
                  <button
                    type="button"
                    onClick={() => setConfirmId(null)}
                    className={`${THUMB_HEIGHT} h-9 px-3 rounded-full border border-border text-text-secondary text-[11.5px] font-semibold`}
                  >
                    {t("common.cancel")}
                  </button>
                </div>
              ) : (
                <div className="flex gap-2 mt-2.5">
                  <button
                    type="button"
                    disabled={busyId === s.session_id}
                    onClick={() =>
                      reconnect(s.aspsp_name, s.aspsp_country, s.session_id, s.psu_type)
                    }
                    className={`${THUMB_HEIGHT} flex-1 h-9 rounded-full border border-border bg-bg-surface text-text-secondary text-[11.5px] font-semibold inline-flex items-center justify-center gap-1.5 disabled:opacity-[var(--disabled-opacity)]`}
                  >
                    <RefreshCw
                      size={14}
                      strokeWidth={1.9}
                      className={busyId === s.session_id ? "animate-spin" : ""}
                    />
                    {t("mobile.banksReconnect")}
                  </button>
                  {s.can_disconnect !== false && (
                    <button
                      type="button"
                      onClick={() => setConfirmId(s.session_id)}
                      className={`${THUMB_HEIGHT} h-9 px-3.5 rounded-full border border-expense/30 text-expense text-[11.5px] font-semibold inline-flex items-center justify-center gap-1.5`}
                    >
                      <Unplug size={14} strokeWidth={1.9} />
                      {t("mobile.banksDisconnect")}
                    </button>
                  )}
                </div>
              )}
            </div>
          ))}
        </Card>
      )}
      {/* Where Enable Banking does not reach, the sentence says what does (#1799); the row it
          names opens a "larger screen" view here, so the phone says so beside it (#1932). */}
      {bankRoute.route === "enable_banking" ? (
        <div className="mt-3 text-[11.5px] text-text-muted text-center">
          {t("mobile.banksConnectHint")}
        </div>
      ) : (
        <>
          <BankRouteNotice answer={bankRoute} className="mt-3 text-center" />
          {bankRoute.route === "simplefin" && (
            <div className="mt-1 text-[11.5px] text-text-muted text-center">
              {t("mobile.banksSimplefinHint")}
            </div>
          )}
        </>
      )}
    </>
  );
}

// ── Engine ─────────────────────────────────────────────────────────────────
function Engine() {
  const t = useT();
  const router = useRouter();
  const startTask = useStartTask();
  const task = useTask("recategorize");
  const running = task?.status === "running" || startTask.isPending;
  const [confirmBulk, setConfirmBulk] = useState(false);
  /* WHAT THE RE-SORT CHANGED, READ AGAIN ONCE IT HAS FINISHED (#2004) — the large screen's rule
     (`categorization-governance.tsx`): the questions, the lists and the board, never on a poll. */
  const invalidateAfterTask = useInvalidateAfterTask();
  const finishedAt = task?.status === "done" ? task.finished_at : null;
  useEffect(() => {
    if (finishedAt) invalidateAfterTask();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- once per finish; the function is new each render
  }, [finishedAt]);
  /* ONE BUTTON, THE SAME ONE THE LARGE SCREEN HAS (#1291, 21 September 2026). The threshold
     slider, Save and Retrain that stood here asked a reader for a model parameter and for
     maintenance; Balance decides the first and does the second itself. What is left is the job a
     reader can want: file everything again — memory, model, transfers, categories — and read what
     it did, in the phone's own idiom: the button is its own confirmation. */
  return (
    <>
      <P>{t("mobile.engineIntro")}</P>
      {/* A DOOR TO THE QUESTIONS (#1377), as the large screen's Filing section has one: nothing on
        the phone led to the question screen, and this view is where a reader who wonders how
        their transactions are sorted already stands. */}
      <PrimaryButton onClick={() => router.push("/questions")}>
        {t("header.categorize")}
      </PrimaryButton>
      {/* A row of its own: in the column the button's `flex-1` gave up its height. */}
      <div className="flex">
        <BulkAction
          icon={RefreshCw}
          label={t("settingsGovernance.simpleRecategorize")}
          busy={running}
          confirm={confirmBulk}
          onAsk={() => setConfirmBulk((open) => !open)}
          onRun={() => {
            setConfirmBulk(false);
            startTask.mutate("recategorize");
          }}
        />
      </div>
      {/* The report, under the button: a bulk rewrite that reports nothing is indistinguishable
        from one that did nothing. The same sentences the large screen prints. */}
      {task && (
        <p
          className={cn(
            "mt-2.5 text-[13px] leading-snug",
            task.status === "error" ? "text-danger-text" : "text-text-secondary",
          )}
        >
          {task.status === "running"
            ? task.phase
              ? t(`settings.tasks.phase_${task.phase}` as never)
              : t("settings.tasks.working")
            : task.status === "done"
              ? t("settings.tasks.result_recategorize", {
                  memory_rows_touched: String(task.result.memory_rows_touched ?? 0),
                  matched: String(task.result.matched ?? 0),
                  recategorized: String(task.result.recategorized ?? 0),
                })
              : (task.error ?? t("settings.tasks.failed_recategorize"))}
        </p>
      )}
    </>
  );
}

// ── Devices and sessions ───────────────────────────────────────────────────────
/**
 * DEVICES AND SESSIONS ON THE PHONE (#1377). The desktop section (#1087) is a fixed-column table,
 * and `/settings/sessions` reached a phone only as that table under the phone chrome, with no
 * route to it — so a lost laptop could not be signed out from the phone in hand. This is the same
 * list in the phone's own form: `Banks()`'s card rows, an act that shuts somebody out confirmed in
 * place. The reading is the desktop's — `groupSessions` makes a row a device — and so are the
 * words (`settingsSessions.*`), so the two surfaces cannot drift about what a device IS.
 */
function Sessions() {
  const t = useT();
  const { logout } = useAuth();
  const sessions = useSessions();
  const revoke = useRevokeSession();
  const rows = groupSessions(sessions.data ?? []);
  const [confirmKey, setConfirmKey] = useState<string | null>(null);
  const [revokeFailed, setRevokeFailed] = useState(false);
  const [confirmEverywhere, setConfirmEverywhere] = useState(false);
  const [everywhereStepUp, setEverywhereStepUp] = useState(false);

  // Every sign-in on the row: a row is a device, and signing it out ends them all.
  async function signOutRow(ids: number[]) {
    setConfirmKey(null);
    setRevokeFailed(false);
    // A refused sign-out stops the row there and says so, rather than failing in silence.
    try {
      for (const id of ids) await revoke.mutateAsync(id);
    } catch {
      setRevokeFailed(true);
    }
  }

  // The desktop's own sequence: the confirmation in place, then the step-up panel with the
  // password and the code (#1759); every session ends on the server, then this one here, which
  // lands on the sign-in screen.
  async function signOutEverywhere({ currentPassword, totpCode }: StepUp) {
    await authApi.logoutAll(currentPassword, totpCode);
    // Every passkey went with it, this phone's too, so its app lock goes off (#2103).
    disableAppLock();
    setEverywhereStepUp(false);
    await logout({ endedOnServer: true });
  }

  // A failure ends nothing (#2016): the panel stays open and says so, and this phone signs out
  // only after the server's 204 — the lost device is still signed in.
  function everywhereFailed() {
    return t("settingsSessions.everywhereFailed");
  }

  return (
    <>
      <P>{t("settingsSessions.description")}</P>
      {revokeFailed && (
        <p role="alert" className="mb-2 text-[11.5px] text-danger">
          {t("common.actionFailed")}
        </p>
      )}
      {/* "Sign out everywhere" is ink, not red (her A6): the danger is said in the confirmation,
        which names the one thing a reader does not expect — this device too. */}
      {confirmEverywhere ? (
        <Card className="p-4">
          <div className="font-semibold text-[13px]">{t("settingsSessions.everywhereTitle")}</div>
          <p className="mt-1 text-[11.5px] leading-snug text-text-secondary">
            {t("settingsSessions.everywhereMessage")}
          </p>
          <div className="flex gap-2 mt-3">
            <button
              type="button"
              onClick={() => setEverywhereStepUp(true)}
              className={`${THUMB_HEIGHT} h-9 px-3.5 rounded-full bg-expense text-bg-surface text-[11.5px] font-semibold`}
            >
              {t("settingsSessions.everywhere")}
            </button>
            <button
              type="button"
              onClick={() => setConfirmEverywhere(false)}
              className={`${THUMB_HEIGHT} h-9 px-3 rounded-full border border-border text-text-secondary text-[11.5px] font-semibold`}
            >
              {t("common.cancel")}
            </button>
          </div>
        </Card>
      ) : (
        <GhostButton icon={LogOut} onClick={() => setConfirmEverywhere(true)}>
          {t("settingsSessions.everywhere")}
        </GhostButton>
      )}
      {sessions.isLoading ? (
        <Card className="p-6 text-center text-[13px] text-text-muted">{t("common.loading")}</Card>
      ) : (
        /* No empty state: this device is always here, so there is nothing to draw for none. */
        <Card className="px-4 py-0.5">
          {rows.map((row) => {
            const name = row.device ?? t("settingsSessions.unknownBrowser");
            const place = t(
              row.place === "local"
                ? "settingsSessions.localNetwork"
                : "settingsSessions.unknownNetwork",
            );
            return (
              <div
                key={row.key}
                data-session-row={row.current ? "this-device" : ""}
                className="py-3.5 border-t border-border-soft first:border-t-0"
              >
                <div className="flex items-center gap-3">
                  <IconChip icon={MonitorSmartphone} />
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-semibold text-[17px] truncate">{name}</span>
                      {row.current && (
                        <span className="shrink-0 rounded-full bg-income-soft px-2 py-0.5 text-[10.5px] font-semibold text-income">
                          {t("settingsSessions.thisDevice")}
                        </span>
                      )}
                    </div>
                    {/* The place and the count, then the one clock — the desktop row's two
                      columns on one line, since a phone has no room for a second column. */}
                    <div className="text-[11.5px] text-text-muted">
                      {place}
                      {" · "}
                      {row.current
                        ? t("settingsSessions.sinceDate", { date: formatDate(row.since) })
                        : t("settingsSessions.signInsCount", { count: row.ids.length })}
                      {" · "}
                      {t("settingsSessions.colLastSeen")} {formatRelativeTime(row.lastSeen)}
                    </div>
                  </div>
                </div>
                {/* Not on this device's row: the account sheet has Sign out for that. */}
                {!row.current &&
                  (confirmKey === row.key ? (
                    <div className="flex items-center gap-2 mt-2.5">
                      <span className="flex-1 text-[11.5px] text-text-secondary">
                        {t("settingsSessions.signOutGroup", { device: name })}
                      </span>
                      <button
                        type="button"
                        disabled={revoke.isPending}
                        onClick={() => void signOutRow(row.ids)}
                        className={`${THUMB_HEIGHT} h-9 px-3 rounded-full bg-expense text-bg-surface text-[11.5px] font-semibold disabled:opacity-[var(--disabled-opacity)]`}
                      >
                        {t("settingsSessions.signOut")}
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmKey(null)}
                        className={`${THUMB_HEIGHT} h-9 px-3 rounded-full border border-border text-text-secondary text-[11.5px] font-semibold`}
                      >
                        {t("common.cancel")}
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmKey(row.key)}
                      className={`${THUMB_HEIGHT} mt-2.5 w-full h-9 rounded-full border border-border bg-bg-surface text-text-secondary text-[11.5px] font-semibold`}
                    >
                      {t("settingsSessions.signOut")}
                    </button>
                  ))}
              </div>
            );
          })}
        </Card>
      )}
      <div className="text-[11.5px] text-text-muted text-center">
        {t("settingsSessions.footLine")}
      </div>
      <StepUpPanel
        open={everywhereStepUp}
        onClose={() => setEverywhereStepUp(false)}
        eyebrow={t("settingsSessions.title")}
        title={t("settingsSessions.everywhereTitle")}
        what={t("settingsSessions.everywhereStepUp")}
        act={t("settingsSessions.everywhere")}
        acting={t("settingsSessions.everywhereSigningOut")}
        onConfirm={signOutEverywhere}
        onFailed={everywhereFailed}
      />
    </>
  );
}

// ── Notifications ─────────────────────────────────────────────────────────────
function Notifications() {
  const t = useT();
  const channels = useNotificationChannels().data ?? [];
  const { mutate: test } = useTestNotificationChannel();
  return (
    <>
      <P>{t("mobile.notifChannelsIntro")}</P>
      {channels.length === 0 ? (
        <Card className="p-6 text-center text-[13px] text-text-muted">
          {t("mobile.notifChannelsEmpty")}
        </Card>
      ) : (
        <Card className="px-4 py-0.5">
          {channels.map((c) => (
            <div
              key={c.id}
              className="flex items-center gap-3 py-3.5 border-t border-border-soft first:border-t-0"
            >
              <span
                className={`w-2 h-2 rounded-full shrink-0 ${c.is_active ? "bg-income" : "bg-border-strong"}`}
              />
              <div className="flex-1 min-w-0">
                <div className="font-semibold text-[13px] truncate">{c.name}</div>
                <div className="text-[11.5px] text-text-muted truncate">
                  {c.channel_type} · {c.target_masked}
                </div>
              </div>
              <button
                type="button"
                aria-label={t("mobile.notifTest")}
                onClick={() => test(c.id)}
                className={`${THUMB_AREA} shrink-0 w-9 h-9 rounded-full border border-border bg-bg-surface flex items-center justify-center text-text-secondary`}
              >
                <Send size={15} strokeWidth={1.9} />
              </button>
            </div>
          ))}
        </Card>
      )}
      <div className="mt-3 text-[11.5px] text-text-muted text-center">
        {t("mobile.notifChannelsHint")}
      </div>
    </>
  );
}

// ── External services (read-only catalog) ─────────────────────────────────────
function ExternalServices() {
  const t = useT();
  const items = useSystemIntegrations().data?.items ?? [];
  return (
    <>
      <P>{t("mobile.genericDesc.external")}</P>
      <Card className="px-4 py-0.5">
        {items.map((it) => (
          <div
            key={it.key}
            className="flex items-start gap-3 py-3.5 border-t border-border-soft first:border-t-0"
          >
            <span
              className={`mt-1.5 w-2 h-2 rounded-full shrink-0 ${it.status === "in_use" ? "bg-income" : it.status === "failing" ? "bg-danger" : it.status === "available" ? "bg-accent" : "bg-border-strong"}`}
            />
            <div className="flex-1 min-w-0">
              <div className="font-semibold text-[13px]">{it.name}</div>
              <div className="text-[11.5px] text-text-muted leading-snug">{it.purpose}</div>
              <div className="text-[11.5px] text-text-muted mt-0.5 truncate">
                {it.hosts.join(", ")}
              </div>
            </div>
            <CheckCircle2
              size={15}
              className={it.status === "in_use" ? "text-income" : "text-text-subtle"}
            />
          </div>
        ))}
      </Card>
    </>
  );
}

// ── Generic fallback (config managed on a larger screen) ──────────────────────
/** The lock as an external store: one subscribe, two boolean snapshots. */
const subscribeLock = (onChange: () => void) =>
  subscribeAppLockEvents((event) => {
    if (event.type === "updated") onChange();
  });
const lockIsOn = () => {
  const state = readAppLockState();
  return isAppLockSupported() && state.enabled && Boolean(state.credentialId);
};
/** The credential this browser unlocks with — a string or null, so React can compare snapshots. */
const ownCredential = () => readAppLockState().credentialId;

/**
 * APP LOCK ON THE PHONE — #137, and the screen it was missing from is the only one it applies to.
 *
 * `AppLockGate` already locks this shell and the state is per-device `localStorage`, so the lock
 * worked on a phone from the day it shipped; the one thing a phone could not do was turn it on.
 * `auth-gate.tsx` hands every viewport under 768px to this shell, whose `View` union had no
 * app-lock entry — not even the "manage on a larger screen" fallback, which would at least have
 * been honest. `docs/help/security.md` promises it under the heading "App lock, on a phone".
 *
 * IT REUSES `settingsAppLock.*` RATHER THAN GROWING A SECOND VOCABULARY. The desktop section owns
 * the same five sentences, and a phone copy of them would be two places to keep one promise. What
 * IS new is the hub row's own description, because a hub row is a phone shape and has no twin.
 *
 * THE LIBRARY IS THE SHARED PART, not the component: `registerAppLockPasskey`, `disableAppLock`
 * and `readAppLockState` are what both surfaces call, so the two cannot drift about what the lock
 * IS — only about how it is drawn. Drawing it with the phone's own `Card`/`PrimaryButton` rather
 * than lifting `SectionCard` over is deliberate: that component carries desktop chrome this shell
 * does not use.
 */
function AppLock() {
  const t = useT();
  const [busy, setBusy] = useState(false);
  // `offer`: a passkey was added or deleted, so the offer to sign out everywhere follows (#2028).
  const [message, setMessage] = useState<{
    kind: "ok" | "error";
    text: string;
    offer?: boolean;
  } | null>(null);

  /* `useSyncExternalStore`, NOT AN EFFECT THAT SEEDS STATE. The desktop section reads the lock in a
     `useEffect` and calls `setState` from it — the shape `react-hooks/set-state-in-effect` parks,
     and that list only ever shrinks, so a new one may not be added to make a run pass.

     IT IS ALSO THE RIGHT TOOL RATHER THAN A WAY ROUND THE RULE. The lock IS an external store:
     `subscribeAppLockEvents` is its subscribe, `readAppLockState` its snapshot, and it can change
     from outside this component — the lock screen itself can switch it off, and a view that read
     once would keep saying "Enabled" over a lock that is gone. Both snapshots return BOOLEANS, so
     React can compare them; returning the state object would re-render forever, because
     `readAppLockState` builds a new one on every call.

     The server snapshot is `false` on purpose: this reads `window`, and during SSR the honest
     answer is "no lock", which is what the markup should hydrate from. */
  const supported = useSyncExternalStore(subscribeLock, isAppLockSupported, () => false);
  const enabled = useSyncExternalStore(subscribeLock, lockIsOn, () => false);
  /* THE PASSKEYS THIS ACCOUNT HAS, ON THE PHONE (#1377). The desktop section lists them (#1084)
     in a four-column table; the phone drew the switch and nothing else, so a passkey left on a
     lost device could not be removed from the phone in hand. The same list as card rows — device,
     added, last used, no name, the owner's decision of 20 September 2026 (B) — and the same rule
     for the one this browser unlocks with: deleting it switches the lock off here, rather than
     leave a lock that no passkey can open. */
  const ownCredentialId = useSyncExternalStore(subscribeLock, ownCredential, () => null);
  const passkeys = usePasskeys(supported);
  const deletePasskey = useDeletePasskey();
  // As on the desktop (#2083, #2166): no passkey offered where it cannot be added, nor before the
  // answer says so.
  const connection = useSystemConnection(supported);
  const refusedHere = passkeyRefusedHere(connection.data);
  const offered = !connection.isLoading && refusedHere === null;
  const [confirmPasskey, setConfirmPasskey] = useState<number | null>(null);
  /* The passkey whose deletion waits on the password and the code (#1759): the confirmation in
     place says what goes, the step-up panel asks the two factors and deletes it. */
  const [stepUpPasskey, setStepUpPasskey] = useState<{ id: number; own: boolean } | null>(null);

  const removePasskey = async (stepUp: StepUp) => {
    if (!stepUpPasskey) return;
    await deletePasskey.mutateAsync({ id: stepUpPasskey.id, ...stepUp });
    if (stepUpPasskey.own) disableAppLock();
    setStepUpPasskey(null);
    setMessage({ kind: "ok", text: t("settingsAppLock.passkeys.deleted"), offer: true });
  };

  const removeFailed = () => {
    setStepUpPasskey(null);
    setMessage({ kind: "error", text: t("settingsAppLock.passkeys.deleteFailed") });
  };

  /* THE PASSWORD AND THE CODE FIRST (#1353): Enable opens the step-up panel the desktop section
     opens, which runs the registration. No `setEnabled` on success: registering publishes an
     `updated` event, so the store above moves the badge. */
  const enrolled = () => {
    setBusy(false);
    setMessage({ kind: "ok", text: t("settingsAppLock.enabled"), offer: true });
  };

  /* ONE MESSAGE FOR BOTH FAILURES, unlike the desktop section, which separates "you cancelled"
     from "it failed". On a phone the passkey sheet is the system's own and a dismissal and a
     refusal look identical to the caller; naming the wrong one is worse than naming neither.
     A device that already holds one of the account's passkeys is the exception (#1583): the
     browser names that case unambiguously, nothing is deleted for it, and the reader is told. */
  const enrolFailed = (error: unknown) => {
    setBusy(false);
    setMessage({
      kind: "error",
      text: isPasskeyAlreadyOnDevice(error)
        ? t("settingsAppLock.alreadyOnDevice")
        : t("settingsAppLock.registrationFailed"),
    });
  };

  const disable = () => {
    disableAppLock();
    setMessage({ kind: "ok", text: t("settingsAppLock.disabled") });
  };

  return (
    <>
      <P>{t("settingsAppLock.description")}</P>
      <Card className="p-5">
        <div className="mb-4 flex items-center justify-between gap-3">
          <span className="text-[13px] text-text-secondary">{t("settingsAppLock.title")}</span>
          <span
            className={`inline-flex items-center rounded-full px-2.5 py-1 text-[11.5px] font-medium ${
              enabled ? "bg-income-soft text-income" : "bg-bg-elevated text-text-muted"
            }`}
          >
            {enabled ? t("settingsAppLock.statusEnabled") : t("settingsAppLock.statusDisabled")}
          </span>
        </div>
        {!supported ? (
          <div className="text-[13px] leading-relaxed text-text-secondary">
            {t("settingsAppLock.unsupported")}
          </div>
        ) : enabled ? (
          <GhostButton onClick={disable}>{t("settingsAppLock.disable")}</GhostButton>
        ) : !offered ? (
          refusedHere && (
            <div className="text-[13px] leading-relaxed text-text-secondary">
              {refusedHere === "cannot_add"
                ? t("settings.system.passkeyCannotAdd", {
                    name: connection.data?.passkey_name ?? "",
                    visit: connection.data?.visit_name ?? "",
                  })
                : t("settings.system.passkeyPastTheProxy")}
            </div>
          )
        ) : (
          <PrimaryButton
            onClick={() => {
              setMessage(null);
              setBusy(true);
            }}
            disabled={busy}
          >
            {busy ? t("settingsAppLock.enabling") : t("settingsAppLock.enable")}
          </PrimaryButton>
        )}
        {message && (
          <p
            className={`mt-3 text-[11.5px] ${message.kind === "ok" ? "text-success" : "text-danger"}`}
          >
            {message.text}
          </p>
        )}
        {message?.offer && <SignOutOtherDevicesOffer phone className="mt-3" />}
      </Card>
      {(passkeys.data ?? []).length > 0 && (
        <Card className="px-4 py-0.5" data-passkeys="">
          {(passkeys.data ?? []).map((row) => {
            const own = row.credential_id === ownCredentialId;
            return (
              <div
                key={row.id}
                data-passkey-row={own ? "this-device" : ""}
                className="py-3.5 border-t border-border-soft first:border-t-0"
              >
                <div className="flex items-center gap-3">
                  <IconChip icon={KeyRound} />
                  <div className="flex-1 min-w-0">
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-semibold text-[17px] truncate">
                        {t("settingsAppLock.passkeys.colDevice")}
                      </span>
                      {own && (
                        <span className="shrink-0 rounded-full bg-bg-elevated px-2 py-0.5 text-[10.5px] font-semibold text-text-muted">
                          {t("settingsAppLock.passkeys.thisDevice")}
                        </span>
                      )}
                    </div>
                    {/* Whether it goes when this device does; unknown says nothing. */}
                    {(row.device_type === "multi_device" || row.backed_up) && (
                      <div className="text-[11.5px] text-text-muted truncate">
                        {t("settingsAppLock.passkeys.synced")}
                      </div>
                    )}
                    {row.device_type === "single_device" && !row.backed_up && (
                      <div className="text-[11.5px] text-text-muted truncate">
                        {t("settingsAppLock.passkeys.single")}
                      </div>
                    )}
                    <div className="text-[11.5px] text-text-muted truncate">
                      {t("settingsAppLock.passkeys.colAdded")} {formatDateTime(row.created_at)}
                      {" · "}
                      {t("settingsAppLock.passkeys.colLastUsed")}{" "}
                      {row.last_used_at
                        ? formatRelativeTime(row.last_used_at)
                        : t("settingsAppLock.passkeys.never")}
                    </div>
                  </div>
                </div>
                {confirmPasskey === row.id ? (
                  <div className="flex items-center gap-2 mt-2.5">
                    <span className="flex-1 text-[11.5px] text-text-secondary">
                      {own
                        ? t("settingsAppLock.passkeys.deleteOwn")
                        : t("settingsAppLock.passkeys.deleteOther")}
                    </span>
                    <button
                      type="button"
                      disabled={deletePasskey.isPending}
                      onClick={() => {
                        setConfirmPasskey(null);
                        setStepUpPasskey({ id: row.id, own });
                      }}
                      className={`${THUMB_HEIGHT} h-9 px-3 rounded-full bg-expense text-bg-surface text-[11.5px] font-semibold disabled:opacity-[var(--disabled-opacity)]`}
                    >
                      {t("common.delete")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmPasskey(null)}
                      className={`${THUMB_HEIGHT} h-9 px-3 rounded-full border border-border text-text-secondary text-[11.5px] font-semibold`}
                    >
                      {t("common.cancel")}
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmPasskey(row.id)}
                    className={`${THUMB_HEIGHT} mt-2.5 w-full h-9 rounded-full border border-expense/30 text-expense text-[11.5px] font-semibold`}
                  >
                    {t("common.delete")}
                  </button>
                )}
              </div>
            );
          })}
        </Card>
      )}
      <PasskeyStepUpPanel
        open={busy}
        onClose={() => setBusy(false)}
        onEnrolled={enrolled}
        onFailed={enrolFailed}
      />
      <StepUpPanel
        open={stepUpPasskey !== null}
        onClose={() => setStepUpPasskey(null)}
        eyebrow={t("settingsAppLock.title")}
        title={t("settingsAppLock.passkeys.deleteTitle")}
        what={t("settingsAppLock.passkeys.deleteStepUp")}
        act={t("common.delete")}
        acting={t("settingsAppLock.deleteAll.deleting")}
        refused={t("settingsAppLock.stepUpRefused")}
        onConfirm={removePasskey}
        onFailed={removeFailed}
      />
    </>
  );
}

function Generic({ view }: { view: View }) {
  const t = useT();
  return (
    <>
      <P>{t(`mobile.genericDesc.${view}`)}</P>
      <Card className="p-5 flex items-start gap-3">
        <ExternalLink size={18} strokeWidth={1.8} className="text-text-muted shrink-0 mt-0.5" />
        <div className="text-[13px] text-text-secondary leading-relaxed">
          {t("mobile.genericDesktopHint")}
        </div>
      </Card>
    </>
  );
}
