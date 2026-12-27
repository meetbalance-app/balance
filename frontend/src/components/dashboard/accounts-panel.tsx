"use client";

import { useState } from "react";
import Link from "next/link";
import {
  Plus,
  Trash2,
  Link2Off,
  MoreVertical,
  RefreshCw,
  RotateCcw,
  ExternalLink,
  Info,
  AlertCircle,
  Link2,
} from "lucide-react";
import {
  useAccounts,
  useAccountsSummary,
  useSyncSessions,
  useDisconnectSession,
  useForceResync,
  useSimpleFinStatus,
} from "@/hooks/use-api";
import { CardStale, CardUnconverted } from "@/components/dashboard/card-states";
import { ErrorState } from "@/components/dashboard/error-state";
import { useStaleFallback } from "@/hooks/use-stale-fallback";
import { RequestId } from "@/components/help/request-id";
import {
  cn,
  daysUntil,
  formatDate,
  formatEur,
  groupIban,
  NOT_MEASURED,
  utcStamp,
} from "@/lib/utils";
import { CONSENT_WARNING_DAYS } from "@/lib/consent";
import { startBankReconnect } from "@/lib/reconnect-bank";
import { useT } from "@/lib/i18n/context";
import { useFirstScreenSettled } from "./defer-until-near";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import type { AccountRead, BankRoute, LinkedAccount } from "@/lib/types";
import { DateInput } from "@/components/ui/date-input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { ConnectBankDialog } from "@/components/connect-bank-dialog";
import { HelpForError } from "@/components/help/help-for-error";
import { ProviderReason } from "@/components/help/provider-reason";
import { BankRouteNotice } from "@/components/bank-route-notice";
import { bankLinkHref, useBankRoute } from "@/lib/bank-route";
import { instantIsoDate } from "@/lib/dates";
import { PanelSection, SidePanel } from "@/components/ui/side-panel";
import { countsToday } from "@/lib/account-counts";
import { byAccountOrder } from "@/lib/account-order";
import { AccountsInOrder } from "./accounts/accounts-in-order";
import { AddAccountDialog } from "./accounts/add-account-dialog";
import { HiddenAccountsSection } from "./accounts/hidden-accounts-section";
import { stroke16 } from "@/lib/icon-stroke";
import { BankLogo, isAbnAmro, normalizeBankName } from "@/components/ui/bank-logo";

// ── Bank logo ──────────────────────────────────────────────────────────────

// ── Single session card ────────────────────────────────────────────────────

type SessionEntry = NonNullable<ReturnType<typeof useSyncSessions>["data"]>["sessions"][number];

interface SessionGroup {
  key: string;
  bankName: string;
  bankLogoName: string | null;
  bankCountry: string | null;
  sessions: SessionEntry[];
}

function statusFlags(session: SessionEntry): {
  isDbOnly: boolean;
  noBankAccounts: boolean;
  needsAttention: boolean;
} {
  const isDbOnly = session.source === "database_only";
  const noBankAccounts = session.no_accounts_from_bank === true;
  return {
    isDbOnly,
    noBankAccounts,
    needsAttention: isDbOnly || noBankAccounts || session.reconnect_required === true,
  };
}

function SessionStatusBadge({
  label,
  tone,
  hint,
}: {
  label: string;
  tone: "warn" | "ok";
  hint?: string;
}) {
  const className = cn(
    "badge text-[10.5px] inline-flex items-center gap-1",
    tone === "warn" ? "text-warn bg-warn/10" : "text-income bg-income/10",
  );

  if (!hint) return <span className={className}>{label}</span>;

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          title={hint}
          className={cn(className, "hover:bg-warn/20 transition-colors")}
        >
          {label}
          <Info size={10} />
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 p-3">
        <p className="text-[11.5px] leading-relaxed text-text-secondary">{hint}</p>
      </PopoverContent>
    </Popover>
  );
}

function sessionGroups(
  sessions: SessionEntry[],
  localLabel: string,
  unknownLabel: string,
): SessionGroup[] {
  const groups = new Map<string, SessionGroup>();

  for (const session of sessions) {
    const isDbOnly = session.source === "database_only";
    const normalizedBank = normalizeBankName(session.aspsp_name);
    const bankName = isDbOnly ? localLabel : (normalizedBank ?? unknownLabel);
    const bankCountry = isDbOnly
      ? null
      : isAbnAmro(session.aspsp_name)
        ? "NL"
        : (session.aspsp_country ?? null);
    const bankLogoName = isDbOnly ? null : (normalizedBank ?? session.aspsp_name ?? null);
    const key = `${(bankCountry ?? "xx").toLowerCase()}::${bankName.toLowerCase()}`;

    const existing = groups.get(key);
    if (existing) {
      existing.sessions.push(session);
      continue;
    }

    groups.set(key, {
      key,
      bankName,
      bankLogoName,
      bankCountry,
      sessions: [session],
    });
  }

  return Array.from(groups.values()).sort((a, b) =>
    a.bankName.localeCompare(b.bankName, getActiveBcp47()),
  );
}

/**
 * THE NAME THE READER KNOWS, for one linked account.
 *
 * Lifted out of the row (#474) because the unlink dialog has to name the same accounts the table
 * under it names. The bank returns the ACCOUNT HOLDER, so three of four rows come back as
 * "J J DE VRIES"; the name the reader gave it lives on the stored account, and the two are matched
 * by IBAN. A dialog listing the mandate names would ask the reader to recognise accounts by a
 * string that is identical on all of them, which is the same as naming none of them.
 */
/* THE STORED ROW BEHIND A LINKED ENTRY. By the local id the backend resolved when it has one —
   an account without an IBAN (PayPal) has nothing else to match on, and its entry read "never
   synced" beside a row that synced this morning (#1179) — else by IBAN or the bank's own
   identification, as before. An answer that is not a list is no stored rows (#1792): `find` on it
   threw as soon as a bank session was there to draw. */
function storedAccountFor(
  account: LinkedAccount,
  answered: AccountRead[] | undefined,
): AccountRead | undefined {
  const storedAccounts = Array.isArray(answered) ? answered : undefined;
  if (account.account_id) {
    const byId = storedAccounts?.find((a) => a.id === account.account_id);
    if (byId) return byId;
  }
  const iban = account.iban ?? account.identification;
  return iban ? storedAccounts?.find((a) => a.iban === iban) : undefined;
}

function linkedAccountLabel(
  account: LinkedAccount,
  storedAccounts: AccountRead[] | undefined,
): string {
  const stored = storedAccountFor(account, storedAccounts);
  return stored?.name || account.name || account.iban || account.identification || account.uid;
}

// ── Force resync row (per account within a session) ───────────────────────

function AccountForceResyncRow({
  sessionId,
  account,
  sessionAccountNames,
  validUntil,
  onDisconnect,
  onReconnect,
  needsAttention,
  canDisconnect = true,
}: {
  sessionId: string;
  account: LinkedAccount;
  /** Every account under this consent, by name — the dialog has to say what unlinking removes. */
  sessionAccountNames: string[];
  validUntil?: string | null;
  /** Her D4: the consent id is technique and moves into the row menu, with its own actions. */
  onDisconnect?: (sessionId: string) => void;
  onReconnect?: () => void;
  needsAttention?: boolean;
  canDisconnect?: boolean;
}) {
  const t = useT();
  const confirm = useConfirm();
  const { data: storedAccounts } = useAccounts();
  /* WHEN WE LAST FETCHED, and it is not on the account the bank returns — it is on the one we
     store, so the two are matched by IBAN. A linked account without a stored counterpart has
     never been synced, and says so rather than showing an empty cell. */
  /* THE NAME THE READER GAVE IT, not the name on the mandate. The bank returns the ACCOUNT
     HOLDER, so three of four rows read "J J DE VRIES" — in the table where you choose which one to
     unlink. The name the reader knows ("Boodschappen", "Vaste Lasten", "Kinderen") is four blocks
     higher in this same panel, on the stored account, and the two are already matched by IBAN one
     line down for the sync date. Falls back to what the bank sent when we have no stored
     counterpart: a linked account we have never stored has no other name to offer. */
  const storedForRow = storedAccountFor(account, storedAccounts);
  const rowName = linkedAccountLabel(account, storedAccounts);
  const lastSyncLabel = (() => {
    const stored = storedForRow;
    /* A WORD AND NOT A DASH, and she is right to have asked. The dash is her F9 shape for a
       number that could not be measured, and this cell means something else — not "we do not
       know" but "this has never been fetched", which is a state rather than an absence. Both
       meanings CAN meet on this screen: an account balance renders the same dash when it is not
       finite, one block up. Two meanings in one glyph on one screen is a distinction the reader
       cannot make, so this one says the word. It fits: five letters against four words. */
    /* THE READER'S DAY, NOT THE UTC ONE (#1534). `last_synced` arrives naive UTC, so its first
       ten characters are the UTC day: a sync at 00:30 in Amsterdam read as the day before until
       02:00 in summer, 01:00 in winter. Read as UTC, dated off the installation's clock (#1799). */
    return stored?.last_synced
      ? formatDate(instantIsoDate(new Date(utcStamp(stored.last_synced))))
      : t("accountsPanel.neverSynced");
  })();
  const [open, setOpen] = useState(false);
  const [fromDate, setFromDate] = useState("");
  const [confirmReset, setConfirmReset] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  // The failure behind the error sentence, kept for its request id (#2071).
  const [failure, setFailure] = useState<unknown>(null);
  const { mutate: forceSync, isPending } = useForceResync();

  function handleReload() {
    setSuccessMsg(null);
    setFailure(null);
    forceSync(
      {
        sessionId,
        accountUid: account.uid,
        clear: false,
        fromDate: fromDate || undefined,
      },
      {
        onSuccess: () => {
          /* THE PANEL STAYS OPEN. `successMsg` renders inside the `{open && …}` block below, so
             closing here unmounted the sentence in the same tick it was written — a result nobody
             could read, on the one action on this panel that takes minutes. The reader closes it. */
          setSuccessMsg(t("accountsPanel.forceResyncSuccess"));
          setFailure(null);
        },
        onError: (error) => {
          setSuccessMsg(t("accountsPanel.forceResyncError"));
          setFailure(error);
        },
      },
    );
  }

  function handleReset() {
    setSuccessMsg(null);
    setFailure(null);
    forceSync(
      {
        sessionId,
        accountUid: account.uid,
        clear: true,
        fromDate: fromDate || undefined,
      },
      {
        onSuccess: (result) => {
          // A reset that deleted nothing (#2148: the bank's listing could not say which stored
          // rows it replaces) says so, not "Reload complete".
          setSuccessMsg(
            t(
              result.cleared === false
                ? "accountsPanel.forceResetNothingDeleted"
                : "accountsPanel.forceResyncSuccess",
            ),
          );
          setFailure(null);
          // The confirmation collapses, the panel does not: the question is answered, the result
          // is not yet read.
          setConfirmReset(false);
        },
        onError: (error) => {
          setSuccessMsg(t("accountsPanel.forceResyncError"));
          setFailure(error);
          setConfirmReset(false);
        },
      },
    );
  }

  const days = validUntil ? daysUntil(validUntil) : null;
  /* The shared number, not a copy of it. This line said 30 while the settings screen and
     the backend said 35, so this card started warning five days later about the same
     consent — each screen internally consistent, and nothing reading both (#473). */
  const expiring = days != null && days <= CONSENT_WARNING_DAYS;

  return (
    <div className="border-b border-border-soft/70 last:border-b-0">
      <div className="grid grid-cols-[1fr_minmax(0,132px)_minmax(0,96px)_34px] items-center gap-[12px] pt-[11px]">
        <span className="min-w-0 truncate text-[13px] text-text-primary">{rowName}</span>
        {/* Two clauses, never one sentence built from words (R8): the date says when to put it
          in a calendar, the count says whether to act now. */}
        <span
          className={cn(
            "flex items-center gap-1.5 text-[11.5px]",
            expiring ? "font-semibold text-warn" : "text-text-secondary",
          )}
        >
          {expiring && <AlertCircle size={11} className="flex-none" />}
          {validUntil
            ? t("accountsPanel.accessUntil", { date: formatDate(validUntil) })
            : t("accountsPanel.accessOpen")}
        </span>
        <span className="text-[11.5px] text-text-muted">{lastSyncLabel}</span>
        {/* HER ROW MENU — 26px, ink3, round — and it is where the CONSENT went. Every account
          under one authorisation used to sit in its own block titled "Enable Banking-koppeling
          e2492a06": a vendor's name the reader has no relationship with, plus a hash where a name
          belongs, three times over for one bank. Her ruling: one card per bank, one table, and the
          id into the row menu — useful when something breaks, never a heading. */}
        <Popover open={menuOpen} onOpenChange={setMenuOpen}>
          <PopoverTrigger asChild>
            <button
              className="grid h-[26px] w-[26px] place-items-center justify-self-end rounded-full text-text-muted transition-colors hover:text-text-primary"
              title={t("accountsPanel.rowMenu")}
              aria-label={t("accountsPanel.rowMenu")}
            >
              <MoreVertical size={13} strokeWidth={stroke16(1.3)} />
            </button>
          </PopoverTrigger>
          <PopoverContent align="end" className="w-[236px] p-[6px]">
            {/* No reload for a closed account: no sync reads it (#1078). */}
            {!storedForRow?.closed_on && (
              <button
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  setOpen(true);
                  setSuccessMsg(null);
                  setFailure(null);
                  setConfirmReset(false);
                }}
                className="flex w-full items-center gap-[8px] rounded-input px-[9px] py-[7px] text-left text-[11.5px] text-text-primary hover:bg-bg-elevated"
              >
                <RotateCcw size={12} strokeWidth={stroke16(1.3)} />
                {t("accountsPanel.forceResync")}
              </button>
            )}
            {onReconnect && (
              <button
                type="button"
                onClick={() => {
                  setMenuOpen(false);
                  onReconnect();
                }}
                className={cn(
                  "flex w-full items-center gap-[8px] rounded-input px-[9px] py-[7px] text-left text-[11.5px] hover:bg-bg-elevated",
                  needsAttention ? "text-warn" : "text-text-primary",
                )}
              >
                <RefreshCw size={12} strokeWidth={stroke16(1.3)} />
                {needsAttention ? t("accountsPanel.restoreLink") : t("accountsPanel.refreshLink")}
              </button>
            )}
            {onDisconnect && canDisconnect && (
              <button
                type="button"
                onClick={async () => {
                  setMenuOpen(false);
                  /* UNLINK IS THE WHOLE CONSENT, and it asked nothing (#474). The row menu belongs
                     to ONE account, so the reader reasonably takes the action for that account --
                     it revokes the authorisation and every account under it. Nothing on screen
                     named the others, so they could not learn what they had lost and could not
                     find the way back either.
                     NO DANGER LINE, and that is the same ruling the account-level unlink carries
                     three files away: access goes, the data stays. Red that is always there has
                     stopped being a warning, and this dialog takes away no transaction. */
                  const ok = await confirm({
                    title: t("accountsPanel.unlinkConsentTitle"),
                    message: t("accountsPanel.unlinkConsentWhat", {
                      names: sessionAccountNames.join(", "),
                    }),
                    confirmLabel: t("accountsPanel.unlinkConsentConfirm"),
                  });
                  if (!ok) return;
                  onDisconnect(sessionId);
                }}
                className="flex w-full items-center gap-[8px] rounded-input px-[9px] py-[7px] text-left text-[11.5px] text-text-muted transition-colors hover:bg-bg-elevated hover:text-danger"
              >
                <Link2Off size={12} strokeWidth={stroke16(1.3)} />
                {t("accountsPanel.unlink")}
              </button>
            )}
            {/* The id itself, last and quiet: an internal mark that is worth having when something
              goes wrong and worth nothing in a heading. */}
            <p className="mt-[4px] border-t border-border-soft px-[9px] pt-[7px] font-mono text-[10.5px] text-text-muted">
              {sessionId.startsWith("db-only:")
                ? t("accountsPanel.localAccount")
                : sessionId.slice(0, 8)}
            </p>
          </PopoverContent>
        </Popover>
      </div>

      {/* THE IBAN BELONGS TO THE ROW, NOT TO THE NAME — her ruling of 11 August, and the fit is
        the consequence rather than the reason. Inside the first column it had that column's width
        and came fifteen pixels short, which on an identifier is the last three characters: the
        part you compare with. Under all four columns it has the 132 and the 96 as well, and it is
        where it belongs anyway — an account's number is a property of the row, not of what the
        account happens to be called. */}
      {(account.iban || account.identification) && (
        <span className="block pb-[11px] font-mono text-[10.5px] text-text-muted">
          {groupIban(account.iban ?? account.identification ?? "")}
        </span>
      )}

      {open && (
        <div className="mt-2 pl-2 border-l-2 border-border space-y-2">
          <p className="text-[10.5px] text-text-muted">{t("accountsPanel.syncSafetyNote")}</p>

          <div className="flex items-center gap-1.5 flex-wrap">
            <label className="text-[10.5px] text-text-muted flex-shrink-0">
              {t("accountsPanel.forceResyncFrom")}:
            </label>
            <DateInput
              value={fromDate}
              onChange={setFromDate}
              className="text-[10.5px] border border-border rounded px-1.5 py-0.5 bg-bg-base text-text-primary"
            />
            <button
              onClick={handleReload}
              disabled={isPending}
              className="flex items-center gap-1 px-2 py-0.5 rounded text-[10.5px] bg-accent/10 text-accent hover:bg-accent/20 transition-colors disabled:opacity-[var(--disabled-opacity)]"
            >
              <RotateCcw size={9} />
              {t("accountsPanel.forceResyncButton")}
            </button>
          </div>

          {confirmReset ? (
            <div className="space-y-1.5">
              <p className="text-[10.5px] text-danger font-medium">
                {t("accountsPanel.resetConfirmTitle")}
              </p>
              <p className="text-[10.5px] text-text-muted">{t("accountsPanel.resetConfirmBody")}</p>
              <div className="flex items-center gap-2">
                <button
                  onClick={handleReset}
                  disabled={isPending}
                  className="px-2 py-0.5 rounded text-[10.5px] bg-danger text-white hover:bg-danger/80 transition-colors disabled:opacity-[var(--disabled-opacity)]"
                >
                  {t("accountsPanel.resetConfirmButton")}
                </button>
                <button
                  onClick={() => setConfirmReset(false)}
                  className="text-[10.5px] text-text-muted hover:text-text-primary transition-colors"
                >
                  {t("common.cancel")}
                </button>
              </div>
            </div>
          ) : (
            <button
              onClick={() => setConfirmReset(true)}
              disabled={isPending}
              className="flex items-center gap-1 px-2 py-0.5 rounded text-[10.5px] border border-danger/30 text-danger hover:bg-danger/5 transition-colors disabled:opacity-[var(--disabled-opacity)]"
            >
              <Trash2 size={9} />
              {t("accountsPanel.resetAndResync")}
            </button>
          )}

          {successMsg && (
            <p
              className={cn(
                "text-[10.5px]",
                successMsg === t("accountsPanel.forceResyncError")
                  ? "text-danger"
                  : successMsg === t("accountsPanel.forceResetNothingDeleted")
                    ? "text-warn"
                    : "text-income",
              )}
            >
              {successMsg}
            </p>
          )}
          <RequestId error={failure} />
        </div>
      )}
    </div>
  );
}

// ── Consent card ─────────────────────────────────────────────────────────────

function BankSessionCard({
  group,
  onReconnect,
  onDisconnect,
}: {
  group: SessionGroup;
  onReconnect: () => void;
  onDisconnect: (id: string) => void;
}) {
  const t = useT();
  const { data: storedAccounts } = useAccounts();

  /**
   * ONE CARD PER BANK, ONE TABLE — her D4's "wordt", and the "was" it replaces was ours.
   *
   * Every consent used to be its own block, titled "Enable Banking-koppeling e2492a06": three
   * blocks under one bank, all three named after a company the reader has no relationship with,
   * each with its own Actief, its own Link vernieuwen and a table of one row. Her words for it:
   * the reader has one bank and three buttons to refresh it, and cannot see what tells them apart.
   *
   * So the SESSION stops being the unit. The rows are every account this bank returned, whichever
   * authorisation they arrived under; the consent window still belongs to the row, because the
   * question "until when can this be read" is asked about an account. The id and the actions that
   * belong to a consent go into that row's menu.
   *
   * The truncation went with it. A table of one row inside a block a third of the panel wide has
   * nowhere to put a name; a table that runs the width of the card does.
   */
  const rows = group.sessions.flatMap((session) =>
    session.accounts.map((account) => ({ account, session })),
  );
  const attention = group.sessions.filter((session) => statusFlags(session).needsAttention);
  const needsAttention = attention.length > 0;
  /** The bank's own deadline is the SOONEST of its consents: that is the day something stops. */
  const soonest = group.sessions
    .map((session) => session.valid_until)
    .filter((d): d is string => Boolean(d))
    .sort()[0];

  return (
    <div className="rounded-xl border border-border bg-bg-base p-3.5">
      <div className="flex flex-col gap-[14px]">
        <div className="flex items-start gap-3">
          <BankLogo name={group.bankLogoName} country={group.bankCountry} warn={needsAttention} />

          <div className="flex min-w-0 flex-1 items-start justify-between gap-3">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-2">
                <span className="truncate font-medium text-text-primary">{group.bankName}</span>
                <SessionStatusBadge
                  label={
                    needsAttention
                      ? t("accountsPanel.restoreRequired")
                      : t("accountsPanel.sessionActive")
                  }
                  tone={needsAttention ? "warn" : "ok"}
                />
              </div>
              {/* WHAT IT IS, not who supplies it — and her second clause, the access this bank
                still has. Enable Banking is our plumbing; the reader has bank links. */}
              <p className="mt-0.5 text-[11.5px] text-text-muted">
                {[
                  t("accountsPanel.linkedCount", { count: rows.length }),
                  soonest ? t("accountsPanel.accessUntil", { date: formatDate(soonest) }) : null,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
            </div>

            {/* ONE control for the bank, hers: refresh them all. It was three, one per consent. */}
            <button
              type="button"
              onClick={onReconnect}
              className={cn(
                "inline-flex flex-none items-center gap-[7px] rounded-full border px-[13px] py-[8px] text-[11.5px] transition-colors",
                /* ONE FILLED MAIN ACTION IN THE PANEL, and it is not this one. This button
                  wore the same ochre border as "restore all", so an action for ONE bank and an
                  action for ALL of them read as equally heavy. Grey, at every state. */
                "border-border-strong text-text-primary hover:bg-bg-tint",
              )}
            >
              <RefreshCw size={12} strokeWidth={stroke16(1.3)} />
              {/* "Link" is redundant under a card that already carries the bank's name. */}
              {needsAttention
                ? t("accountsPanel.restoreShort")
                : t("accountsPanel.refreshAllLinks")}
            </button>
          </div>
        </div>

        {rows.length > 0 && (
          <div className="flex flex-col">
            {/* Her columns, with the two fixed ones allowed to give back what they do not use.
              She sized 132 and 96 for a 596 card; in a 427 panel they hold their full width while
              the name — the only flexible column — pays for all of it, and the row that carries
              the identity ends up with 53px. `minmax(0, …)` keeps her maximum and drops her
              minimum, so a short date returns its slack to the name. */}
            <div className="grid grid-cols-[1fr_minmax(0,132px)_minmax(0,96px)_34px] items-center gap-[12px] border-b border-border-soft pb-[7px]">
              <span className="label-micro">{t("accountsPanel.colAccount")}</span>
              <span className="label-micro">{t("accountsPanel.colAccess")}</span>
              <span className="label-micro">{t("accountsPanel.colLastSync")}</span>
              <span />
            </div>
            {rows.map(({ account, session }) => (
              <AccountForceResyncRow
                key={`${session.session_id}-${account.uid}`}
                sessionId={session.session_id}
                account={account}
                sessionAccountNames={session.accounts.map((a) =>
                  linkedAccountLabel(a, storedAccounts),
                )}
                validUntil={session.valid_until}
                needsAttention={statusFlags(session).needsAttention}
                canDisconnect={session.can_disconnect !== false}
                onDisconnect={onDisconnect}
                onReconnect={onReconnect}
              />
            ))}
          </div>
        )}

        {/* The one case a table cannot state: an authorisation that returned no accounts at all
            has no row to carry it. */}
        {rows.length === 0 && (
          <p className="text-[11.5px] text-warn">
            {t("accountsPanel.noBankAccountsHint", { bank: group.bankName })}
          </p>
        )}
      </div>
    </div>
  );
}

/** Before the first sync, the way in the installation's route offers (#1932). */
const NO_ACCOUNTS_WARNING: Record<BankRoute, string> = {
  enable_banking: "accountsPanel.noAccountsWarning",
  simplefin: "accountsPanel.noAccountsWarningSimplefin",
  import: "accountsPanel.noAccountsWarningImport",
};

function SessionsSection({ accountCount, onLeave }: { accountCount: number; onLeave: () => void }) {
  const t = useT();
  const { data: sessions } = useSyncSessions();
  const { mutate: disconnect } = useDisconnectSession();
  const [connectOpen, setConnectOpen] = useState(false);
  const [connectBatch, setConnectBatch] = useState(false);
  // Adding a bank is offered where Enable Banking reaches; elsewhere the sentence says why (#1799).
  const bankRoute = useBankRoute();
  /* RENEWING IS NOT "OPEN THE ADD-A-BANK DIALOG". It used to be exactly that: this action
     re-opened the picker and asked the reader to find, in a list, the bank they had already
     chosen — and a provider that refused looked identical to a dialog that simply opened.
     `startBankReconnect` is the call the settings screen made and the phone still makes;
     what stays local is which bank is busy and which sentence to show. */
  const [renewingKey, setRenewingKey] = useState<string | null>(null);
  const [renewError, setRenewError] = useState<string | null>(null);
  // The error object beside its sentence: it carries the provider's words and the help section.
  const [renewCause, setRenewCause] = useState<unknown>(null);
  const { data: storedAccounts } = useAccounts();
  // A closed account is no link to restore: no sync reads it (#1078, #2172).
  const isOpen = (a: LinkedAccount) => !storedAccountFor(a, storedAccounts)?.closed_on;
  const listed = (sessions?.sessions ?? []).filter(
    (s) => s.source !== "database_only" || s.accounts.some(isOpen),
  );
  const grouped = sessionGroups(
    listed,
    t("accountsPanel.localAccount"),
    t("accountsPanel.unknownBank"),
  );
  /* A SIMPLEFIN INSTALLATION'S BANKS ARE NOT SESSIONS (#2169): `/sync/list-sessions` leaves out
     the accounts the bridge syncs, so the heading read "0 bank" beside every account it brought.
     There the bridge's institutions count too, the phone hub's source (#2158); unread, a dash. */
  const bridge = useSimpleFinStatus(bankRoute.route === "simplefin").data;
  const bankCount =
    bankRoute.route !== "simplefin"
      ? grouped.length
      : bridge
        ? grouped.length + (bridge.institutions ?? []).length
        : NOT_MEASURED;
  const missingLinkedCount = listed
    .filter((s) => s.source === "database_only")
    .reduce((sum, s) => sum + s.accounts.filter(isOpen).length, 0);

  function openConnect(batch: boolean) {
    setConnectBatch(batch);
    setConnectOpen(true);
  }

  /* THE SOONEST CONSENT IS THE ONE TO RENEW. A bank can hold several, and the one that ends
     the reader's access first is the one this is about — the same choice the settings screen
     made when it grouped by bank. `aspsp_name` is the provider's own name, not the display
     name: the normalised one is for reading, and sending it back would name a bank the
     provider does not have. */
  async function renewBank(group: SessionGroup) {
    setRenewError(null);
    setRenewCause(null);
    const soonest = [...group.sessions]
      .filter((s) => s.source !== "database_only")
      .sort((a, b) => (a.valid_until ?? "9999").localeCompare(b.valid_until ?? "9999"))[0];
    if (!soonest?.aspsp_name) {
      openConnect(false);
      return;
    }
    setRenewingKey(group.key);
    const result = await startBankReconnect({
      aspspName: soonest.aspsp_name,
      aspspCountry: group.bankCountry ?? soonest.aspsp_country,
      psuType: soonest.psu_type,
    });
    if (!result.ok) {
      console.error("[accounts-panel] renew failed", result.error);
      setRenewError(
        result.reason === "outdated"
          ? t("connectBank.redirectOutdated")
          : t("connectBank.startFailed"),
      );
      setRenewCause(result.error);
      /* The picker stays shut: it is a blurred modal and would hide the sentence and its
         reason. **Link account** at the foot of the panel is the way to pick a bank by hand. */
    }
    setRenewingKey(null);
  }

  return (
    <div className="mt-5">
      <ConnectBankDialog
        open={connectOpen}
        onClose={() => setConnectOpen(false)}
        batch={connectBatch}
        onLeave={onLeave}
      />
      {/* 4a · THE HEADING GETS ITS OWN LINE, the same shape as the two section heads above it:
        caps label left, a count right where those carry a subtotal. Three things had to share this
        row — that the buttons ran over the word was the overflow, but the reason they were there
        is that there was nowhere else. There is now. */}
      <div className="mb-3 flex items-center justify-between gap-[10px]">
        <p className="label-micro">{t("accountsPanel.bankLinks")}</p>
        <span className="flex-none text-[11.5px] text-text-muted">
          {t("accountsPanel.bankLinksCount", {
            banks: bankCount,
            accounts: accountCount,
          })}
        </span>
      </div>

      {/* 4b · THE EXPLANATION MOVES TO THE ACTION IT EXPLAINS. It is a how-to, not a warning,
        and it stood in ochre ink across the full width — the loudest element in the panel. One
        block: only the HEAD is ochre, because that is the state; the sentence under it is ordinary
        ink, because it is an instruction. The filled button is the panel's one main action. */}
      {missingLinkedCount > 0 && (
        <div className="mb-3 flex flex-col gap-[8px] rounded-card border border-warn/30 bg-warn/5 p-[13px]">
          <p className="flex items-center gap-[7px] text-[11.5px] font-semibold text-warn">
            <AlertCircle size={13} className="flex-none" />
            {t("accountsPanel.accountsLostLink", { count: missingLinkedCount })}
          </p>
          <p className="text-[11.5px] leading-[1.5] text-text-secondary">
            {t("accountsPanel.singleConsentHint")}
          </p>
          <button
            type="button"
            onClick={() => openConnect(true)}
            title={t("accountsPanel.restoreAllTitle")}
            className="inline-flex w-fit items-center gap-[7px] rounded-full bg-warn px-[13px] py-[8px] text-[11.5px] font-medium text-on-chrome transition-opacity hover:opacity-90"
          >
            <ExternalLink size={11} />
            {t("accountsPanel.restoreAllShort", { count: missingLinkedCount })}
          </button>
        </div>
      )}

      {renewError && (
        <div className="mb-2 rounded-card border border-danger/30 bg-danger/5 px-[13px] py-[9px] text-[11.5px] leading-[1.5] text-danger">
          <p>{renewError}</p>
          <ProviderReason error={renewCause} />
          <HelpForError error={renewCause} className="block" />
          <RequestId error={renewCause} />
        </div>
      )}

      {grouped.length > 0 ? (
        <div className="space-y-2">
          {grouped.map((group) => (
            <BankSessionCard
              key={group.key}
              group={group}
              onReconnect={() => {
                if (renewingKey === null) void renewBank(group);
              }}
              onDisconnect={disconnect}
            />
          ))}
        </div>
      ) : bankRoute.route === "import" ? null : (
        /* EACH ROUTE ITS OWN LINE (#1932): it names the control drawn below it. Where only import
           reaches, the route's sentence below says it all. */
        <p className="text-caption text-text-muted py-2">
          {t(
            bankRoute.route === "simplefin"
              ? "accountsPanel.noSessionsSimplefin"
              : "accountsPanel.noSessions",
          )}
        </p>
      )}

      {/* 4d · ADDING A BANK IS NOT A HEAD ACTION, it is something you add to the LIST — so it
        stands where the next bank will stand. Same dashed full-width shape as "+ Account". */}
      {bankRoute.route === "enable_banking" ? (
        <button
          type="button"
          onClick={() => openConnect(false)}
          className="mt-2 flex w-full items-center justify-center gap-[7px] rounded-card border border-dashed border-border px-[13px] py-[11px] text-[11.5px] text-text-muted transition-colors hover:border-text-muted hover:text-text-primary"
        >
          <ExternalLink size={11} />
          {t("accountsPanel.connectAccount")}
        </button>
      ) : (
        <>
          {/* SimpleFIN Bridge's banks are linked and listed on its own page (#1932), which the
              panel's line sends the reader to. */}
          {bankRoute.route === "simplefin" && (
            <Link
              href={bankLinkHref(bankRoute.route)}
              onClick={onLeave}
              className="mt-2 flex w-full items-center justify-center gap-[7px] rounded-card border border-dashed border-border px-[13px] py-[11px] text-[11.5px] text-text-muted transition-colors hover:border-text-muted hover:text-text-primary"
            >
              <Link2 size={11} />
              {t("settings.simplefin.title")}
            </Link>
          )}
          <BankRouteNotice answer={bankRoute} className="mt-2" />
        </>
      )}

      {accountCount === 0 && (
        <div className="mt-3 flex items-start gap-2 text-caption text-warn p-3 bg-warn/5 rounded-card border border-warn/20">
          <AlertCircle size={13} className="flex-shrink-0 mt-0.5" />
          <span>{t(NO_ACCOUNTS_WARNING[bankRoute.route])}</span>
        </div>
      )}
    </div>
  );
}

// ── Account group ──────────────────────────────────────────────────────────

function AccountGroup({
  title,
  accounts,
  subtotal,
}: {
  title: string;
  accounts: AccountRead[];
  /** The server's, in the base (#1850); the reason line lives once, on the panel total. */
  subtotal: number | null | undefined;
}) {
  /* THE SHARED SECTION, at last. This drew its own: a bare div with a micro-label above it and
    no ground, no border, no padding — which is why five of the six differences this panel
    reported were the section itself (its ground, its border, and the size, radius and ground of
    the tiles inside it). PanelSection was right the whole time; the panel simply did not import
    it. Five rows close on one import, which is the shape of every finding in this panel so far.

    The subtotal rides in the section's own action slot, where a block's single control goes. */
  return (
    <PanelSection
      plain
      label={title}
      action={
        <span className="num tabular min-w-[112px] text-right text-sm leading-none text-text-muted">
          {subtotal === undefined ? null : formatEur(subtotal, "exact")}
        </span>
      }
    >
      {/* IN THE READER'S ORDER, and each card's tile is its grip (#1078, F40). */}
      <AccountsInOrder accounts={accounts} />
    </PanelSection>
  );
}

// ── Main panel ─────────────────────────────────────────────────────────────

interface Props {
  open: boolean;
  onClose: () => void;
}

export function AccountsPanel({ open, onClose }: Props) {
  const t = useT();
  const firstScreenSettled = useFirstScreenSettled();
  const { data: accounts, isError, refetch, dataUpdatedAt } = useAccounts();
  const {
    data: summary,
    isError: summaryFailed,
    refetch: refetchSummary,
    dataUpdatedAt: summaryUpdatedAt,
  } = useAccountsSummary(open || firstScreenSettled);
  const groupTotal = (group: "linked" | "manual") =>
    summary?.groups.find((g) => g.group === group)?.total_base;
  const [showAddForm, setShowAddForm] = useState(false);
  /* AN ANSWER THAT IS NOT A LIST IS NO ACCOUNTS (#1787), and says so as a failed read does:
     spreading it threw, and this panel is mounted on four pages. */
  const unreadable = isError || (accounts !== undefined && !Array.isArray(accounts));

  const sorted = Array.isArray(accounts)
    ? [...accounts].sort((a, b) => {
        if (a.is_manual !== b.is_manual) return a.is_manual ? 1 : -1;
        // Within each group, the reader's order (#1078, F40); by name while nobody placed them.
        return byAccountOrder(a, b);
      })
    : [];

  /* A failed refresh keeps the accounts and their total, with the line that says when they were
     last true (#2087), as the dashboard's cards do; `ErrorState` only with nothing to show. */
  const listStale = useStaleFallback(unreadable, sorted.length > 0).showStale;
  const totalStale = useStaleFallback(summaryFailed, summary !== undefined).showStale;

  const bankAccounts = sorted.filter((a) => !a.is_manual);
  const manualAccounts = sorted.filter((a) => a.is_manual);
  // The total counts what counts today; a closed or left-out row stays listed beside it (#1078).
  const counted = sorted.filter(countsToday).length;
  /* SUMMED ON THE SERVER, in the base (#1850), each currency's total converted once; `converted`
     says whether anything had to be, and the note below says so when it did. */
  const hasForeign = summary?.converted ?? false;

  return (
    <SidePanel
      open={open}
      onClose={onClose}
      // Category B: it grows an inline add-account form (`showAddForm`).
      closeOnOutside={false}
      // ONE word for this screen. The menu row said "Rekeningen" and the panel head said
      // "Accounts beheren" — the same place under two names. Sharing the key is what keeps them
      // from drifting apart again, in all 22 languages at once.
      title={t("header.accounts")}
      action={
        <button
          type="button"
          onClick={() => setShowAddForm((v) => !v)}
          className="inline-flex flex-none items-center gap-[6px] rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[12px] py-[6px] text-[11.5px] font-medium text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
        >
          <Plus size={12} strokeWidth={stroke16(1.3)} />
          {t("accountsPanel.addShort")}
        </button>
      }
    >
      {/* Reading panel: no footer. The footer is where an EDIT saves, and this one does not. */}
      {/* THE TOTAL STANDS ON THE PANEL GROUND — her ruling of 23 August. It sat in a sunk box
        with a rounded corner and a wallet glyph, which is the shape of the account cards below it,
        so the largest figure in the panel read as one of the six instead of as their sum. The
        head grammar we already have replaces it: `label-group` over a serif figure, nothing under.
        The count moves INTO that line — a number of things is a caption, not a line of its own.
        AND IT STILL SAYS THAT IT CONVERTED, in the same line: the sum is right only WITH
        conversion, and a total that silently mixes currencies is a figure whose reader cannot tell
        what it is. Her grammar leaves nothing under the number, so the word rides in the label
        rather than disappearing. On an all-euro install the line is exactly the one she drew. */}
      {(listStale || totalStale) && (
        <CardStale
          lastSuccessAt={Math.min(
            listStale ? dataUpdatedAt : Infinity,
            totalStale ? summaryUpdatedAt : Infinity,
          )}
          onRetry={() => {
            void refetch();
            void refetchSummary();
          }}
        />
      )}
      {sorted.length > 0 && (
        <div className="flex flex-col gap-[7px]">
          <span className="label-group">
            {hasForeign
              ? t("accountsPanel.totalLineConverted", { count: counted })
              : t("accountsPanel.totalLine", { count: counted })}
          </span>
          {summary ? (
            <span className="num tabular text-[40px] leading-none tracking-[-0.02em] text-text-primary">
              {formatEur(summary.total_base, "exact")}
            </span>
          ) : summaryFailed ? (
            <ErrorState onRetry={() => void refetchSummary()} />
          ) : (
            <span className="text-[11.5px] text-text-muted">{t("common.loading")}</span>
          )}
        </div>
      )}
      {/* And when it could NOT convert, it says which currency — a dash on a total with no reason
        is a puzzle. Only in that case; the waiting case never reaches here. */}
      <CardUnconverted codes={summary?.unconvertible_currencies ?? []} />

      {/* D2, not a section. She draws "een rekening toevoegen" as its own 404px dialog and the
        owner ruled it goes her way; the head action above opens it. What was here was the same
        six fields inlined into this panel, which is why the component measurement compared her
        FORM against our LIST and reported thirty differences that were not differences. */}
      {showAddForm && <AddAccountDialog onClose={() => setShowAddForm(false)} />}

      {sorted.length === 0 && unreadable ? (
        <ErrorState onRetry={() => void refetch()} className="py-4" />
      ) : sorted.length === 0 ? (
        <p className="py-4 text-center text-caption text-text-muted">
          {t("accountsPanel.emptyHint")}
        </p>
      ) : (
        <>
          {bankAccounts.length > 0 && (
            <AccountGroup
              title={t("accountsPanel.sectionBank")}
              accounts={bankAccounts}
              subtotal={groupTotal("linked")}
            />
          )}
          {manualAccounts.length > 0 && (
            <AccountGroup
              title={t("accountsPanel.sectionManual")}
              accounts={manualAccounts}
              subtotal={groupTotal("manual")}
            />
          )}
        </>
      )}

      {/* WHAT THE READER HID, AND THE WAY BACK (#579). Outside the empty branch on purpose: a
          board with every account hidden must still offer them back. */}
      <HiddenAccountsSection />

      {/* Enable Banking sessions */}
      <SessionsSection accountCount={sorted.length} onLeave={onClose} />
    </SidePanel>
  );
}
