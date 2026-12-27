"use client";

import { useState } from "react";
import { AlertCircle, Check, Link2 } from "lucide-react";
import {
  useConnectSimpleFin,
  useDisconnectSimpleFin,
  useLinkSimpleFinAccount,
  useSimpleFinStatus,
  useSyncSimpleFin,
} from "@/hooks/use-api";
import { ErrorState } from "@/components/dashboard/error-state";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import { useSettingsTopicIntro, useSettingsTopicState } from "../settings-chrome";
import { SettingsWorking } from "../settings-working";
import { SettingsHelp } from "../settings-help";
import { RowAction, StepNumber } from "./enable-banking";
import { ApiError } from "@/lib/api";
import { useT } from "@/lib/i18n/context";
import type { SimpleFinStatus } from "@/lib/types";
import { cn, formatDate, formatDateTime, formatMonthLabel, formatRelativeTime } from "@/lib/utils";

/**
 * SIMPLEFIN BRIDGE (#1795) — the bank connection for the United States and Canada, with the
 * reader's own setup token. Balance holds no SimpleFIN account; the reader brings their own
 * subscription, and Balance keeps only the access the token is exchanged for, encrypted.
 *
 * NO NEW DRAWING. It is the Enable Banking topic's shape, piece for piece: numbered steps in one
 * card while it is being set up (her 2a), ticked lines once it stands (her 2b), and the working
 * block under it for what the connection is doing — the last sync, "Sync now", and a refusal.
 * Whether it is offered at all is `simplefinOffered` (the register's `offeredOnly`).
 */

/** SimpleFIN Bridge itself: sign up, add banks, revoke an app. Not translated: an address.
 * @internal Test seam (#1560): simplefin.test.tsx pins the address.
 */
export const SIMPLEFIN_BRIDGE_URL = "https://beta-bridge.simplefin.org/";
/** Where a setup token is made (the protocol's `/create`; the bridge sends it on).
 * @internal Test seam (#1560): simplefin.test.tsx pins the address.
 */
export const SIMPLEFIN_CREATE_URL = "https://bridge.simplefin.org/simplefin/create";

/** Why a connect was refused, per the code the server puts beside its English sentence. */
const CONNECT_REFUSALS: Record<string, string> = {
  "simplefin.token_invalid": "settings.simplefin.refused.tokenInvalid",
  "simplefin.token_claimed": "settings.simplefin.refused.tokenClaimed",
  "simplefin.destination_refused": "settings.simplefin.refused.destination",
  "simplefin.unreachable": "settings.simplefin.refused.unreachable",
  "simplefin.provider_error": "settings.simplefin.refused.provider",
  "simplefin.already_connected": "settings.simplefin.refused.alreadyConnected",
};

/** Why "Sync now" did not start. */
const SYNC_REFUSALS: Record<string, string> = {
  "simplefin.busy": "settings.simplefin.syncRefused.busy",
  "simplefin.budget_spent": "settings.simplefin.syncRefused.budget",
  "simplefin.access_revoked": "settings.simplefin.syncRefused.revoked",
};

/** Why a link was refused: the one a reader can act on is a sync that runs (#1838). */
const LINK_REFUSALS: Record<string, string> = {
  "simplefin.busy": "settings.simplefin.syncRefused.busy",
};

type SyncedAccount = SimpleFinStatus["institutions"][number]["accounts"][number];
type ManualAccount = SyncedAccount["link_candidates"][number];

function refusalKey(error: unknown, table: Record<string, string>, fallback: string): string {
  return (error instanceof ApiError && error.code ? table[error.code] : undefined) ?? fallback;
}

function ExternalLink({ href, children }: { href: string; children: string }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="text-text-secondary underline decoration-border-strong underline-offset-[3px] hover:text-text-primary"
    >
      {children}
    </a>
  );
}

export function SimpleFinSection() {
  const t = useT();
  const confirm = useConfirm();
  const { data: status, isLoading, isError, refetch } = useSimpleFinStatus();
  const connect = useConnectSimpleFin();
  const syncNow = useSyncSimpleFin();
  const disconnect = useDisconnectSimpleFin();
  const link = useLinkSimpleFinAccount();
  const [token, setToken] = useState("");
  /* THE LIST UNDER ONE ROW (#1838): which account's list is open, and the manual account chosen
     in it. One at a time, as one confirmation follows it. */
  const [linking, setLinking] = useState<string | null>(null);
  const [choice, setChoice] = useState<string | null>(null);
  const [connectError, setConnectError] = useState<unknown>(null);
  const [msg, setMsg] = useState<{ kind: "ok" | "warn" | "error"; text: string } | null>(null);

  const connected = Boolean(status?.connected);
  const accountCount = (status?.institutions ?? []).reduce(
    (count, institution) => count + institution.accounts.length,
    0,
  );

  /* WHERE THIS TOPIC STANDS, above the early return like every hook: a refusal, a connection
     with its accounts, or nothing at all — the steps are then the whole story. */
  useSettingsTopicState(
    status?.revoked
      ? {
          badge: t("settings.simplefin.stateRefused"),
          line: t("settings.simplefin.stateRefusedLine"),
          tone: "error",
        }
      : connected
        ? {
            badge: t("settings.simplefin.stateConnected"),
            line: t("settings.simplefin.stateAccounts", { count: accountCount }),
          }
        : null,
  );
  useSettingsTopicIntro(connected ? null : t("settings.simplefin.descriptionSetup"));

  if (isError && !status) {
    return (
      <SectionCard icon={Link2} title={t("settings.simplefin.title")}>
        <ErrorState onRetry={() => void refetch()} />
      </SectionCard>
    );
  }
  if (isLoading || !status) {
    return (
      <SectionCard icon={Link2} title={t("settings.simplefin.title")}>
        <div className="text-sm text-text-muted">{t("settings.loading")}</div>
      </SectionCard>
    );
  }

  async function submit() {
    setConnectError(null);
    setMsg(null);
    try {
      await connect.mutateAsync(token.trim());
      setToken("");
      setMsg({ kind: "ok", text: t("settings.simplefin.connected") });
    } catch (e) {
      console.error("[settings] SimpleFIN connect failed", e);
      setConnectError(e);
    }
  }

  async function startSync() {
    setMsg(null);
    try {
      await syncNow.mutateAsync();
      setMsg({ kind: "ok", text: t("settings.simplefin.syncStarted") });
    } catch (e) {
      console.error("[settings] SimpleFIN sync did not start", e);
      if (e instanceof ApiError && e.code === "simplefin.budget_spent") {
        // The cached status can predate the spent budget, so the time comes from a fresh one (#2053).
        const result = await refetch();
        const again = result?.data?.next_request_at ?? status?.next_request_at;
        if (again) {
          setMsg({
            kind: "error",
            text: t("settings.simplefin.syncRefused.budgetAt", { when: formatDateTime(again) }),
          });
          return;
        }
      }
      setMsg({
        kind: "error",
        text: t(refusalKey(e, SYNC_REFUSALS, "settings.simplefin.syncRefused.other")),
      });
    }
  }

  async function forget() {
    const ok = await confirm({
      title: t("settings.simplefin.disconnectTitle"),
      message: t("settings.simplefin.disconnectMessage"),
      confirmLabel: t("settings.simplefin.disconnect"),
    });
    if (!ok) return;
    setMsg(null);
    try {
      await disconnect.mutateAsync();
      setMsg({ kind: "ok", text: t("settings.simplefin.disconnected") });
    } catch (e) {
      console.error("[settings] SimpleFIN disconnect failed", e);
      setMsg({ kind: "error", text: t("settings.simplefin.disconnectFailed") });
    }
  }

  function toggleList(accountId: string) {
    setChoice(null);
    setLinking((open) => (open === accountId ? null : accountId));
  }

  async function linkTo(account: SyncedAccount, manual: ManualAccount) {
    const ok = await confirm({
      title: t("settings.simplefin.link.confirmTitle", { manual: manual.name }),
      message: t("settings.simplefin.link.confirmMessage", {
        simplefin: account.name,
        count: manual.transactions,
        manual: manual.name,
      }),
      confirmLabel: t("settings.simplefin.link.confirm"),
    });
    if (!ok) return;
    setMsg(null);
    try {
      await link.mutateAsync({ accountId: account.account_id, manualAccountId: manual.account_id });
      setLinking(null);
      setChoice(null);
    } catch (e) {
      console.error("[settings] SimpleFIN link failed", e);
      setMsg({
        kind: "error",
        text: t(refusalKey(e, LINK_REFUSALS, "settings.simplefin.link.failed")),
      });
    }
  }

  /** "312 transactions · Jan 2025 – Sep 2026": the second line of a choice row. */
  function manualLine(manual: ManualAccount): string {
    const count = t("settings.simplefin.link.transactions", { count: manual.transactions });
    if (!manual.first_booking || !manual.last_booking) return count;
    const from = formatMonthLabel(manual.first_booking.slice(0, 7), "short");
    const to = formatMonthLabel(manual.last_booking.slice(0, 7), "short");
    return `${count} · ${from} – ${to}`;
  }

  /* AN ACCOUNT IMPORTED BEFORE THE CONNECTION (#1838), her answer of 1 October 2026: no drawing,
     the working block's own rows. Per account SimpleFIN brought, at the right of its row: the text
     button while a manual account in its currency is there to take over, the ticked line once it
     took one over, one line in the second ink when the manual accounts are all in another
     currency — and no row at all when there is no manual account. */
  const accounts = status.institutions.flatMap((institution) => institution.accounts);
  const linkRows = accounts.filter(
    (account) =>
      account.linked !== null || account.link_candidates.length > 0 || status.has_manual_accounts,
  );
  const lastSynced = formatRelativeTime(status.last_sync_at);

  return (
    <SectionCard
      bare
      icon={Link2}
      title={t("settings.simplefin.title")}
      description={
        connected ? t("settings.simplefin.description") : t("settings.simplefin.descriptionSetup")
      }
      help={<SettingsHelp topic="simplefin" />}
    >
      <div className="space-y-4">
        <section className="card space-y-0 overflow-hidden p-0">
          <SettingsIntroBand />
          {!connected ? (
            <ol className="divide-y divide-border">
              <li className="flex gap-4 p-5">
                <StepNumber n={1} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <p className="text-[13px] font-semibold text-text-primary">
                    {t("settings.simplefin.step1")}
                  </p>
                  <p className="text-[11.5px] leading-[1.45] text-text-muted">
                    {t("settings.simplefin.step1Hint")}{" "}
                    <ExternalLink href={SIMPLEFIN_BRIDGE_URL}>
                      {t("settings.simplefin.openBridge")}
                    </ExternalLink>
                  </p>
                </div>
              </li>
              <li className="flex gap-4 p-5">
                <StepNumber n={2} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <p className="text-[13px] font-semibold text-text-primary">
                    {t("settings.simplefin.step2")}
                  </p>
                  <p className="text-[11.5px] leading-[1.45] text-text-muted">
                    {t("settings.simplefin.step2Hint")}{" "}
                    <ExternalLink href={SIMPLEFIN_CREATE_URL}>
                      {t("settings.simplefin.createToken")}
                    </ExternalLink>
                  </p>
                </div>
              </li>
              <li className="flex gap-4 p-5">
                <StepNumber n={3} />
                <div className="min-w-0 flex-1 space-y-1.5">
                  <label
                    htmlFor="simplefin-token"
                    className="block text-[13px] font-semibold text-text-primary"
                  >
                    {t("settings.simplefin.step3")}
                  </label>
                  <input
                    id="simplefin-token"
                    type="password"
                    value={token}
                    onChange={(e) => setToken(e.target.value)}
                    autoComplete="off"
                    spellCheck={false}
                    className="input-base w-full font-mono text-[13px]"
                  />
                  <p className="text-[11.5px] leading-[1.45] text-text-muted">
                    {t("settings.simplefin.step3Hint")}
                  </p>
                </div>
              </li>
            </ol>
          ) : (
            <ol className="divide-y divide-border">
              {status.institutions.length === 0 ? (
                <li className="px-5 py-3.5 text-[13px] text-text-muted">
                  {t("settings.simplefin.noAccountsYet")}
                </li>
              ) : (
                status.institutions.map((institution) => (
                  <li key={institution.name} className="flex items-center gap-4 px-5 py-3.5">
                    <Check size={16} className="flex-none text-income" aria-hidden="true" />
                    <span className="min-w-0 flex-1 text-[13px] font-medium text-text-primary">
                      {institution.name}
                    </span>
                    <span
                      className="min-w-0 max-w-[55%] truncate text-[13px] text-text-muted"
                      title={institution.accounts.map((account) => account.name).join(" · ")}
                    >
                      {institution.accounts.map((account) => account.name).join(" · ")}
                    </span>
                  </li>
                ))
              )}
              <li className="flex items-center gap-4 px-5 py-3.5">
                <span className="min-w-0 flex-1 text-[11.5px] leading-[1.45] text-text-muted">
                  {t("settings.simplefin.disconnectHint")}{" "}
                  <ExternalLink href={SIMPLEFIN_BRIDGE_URL}>
                    {t("settings.simplefin.openBridge")}
                  </ExternalLink>
                </span>
                <RowAction onClick={() => void forget()} waiting={disconnect.isPending}>
                  {t("settings.simplefin.disconnect")}
                </RowAction>
              </li>
            </ol>
          )}
        </section>

        {connected && status.revoked ? (
          <SettingsWorking role="alert">
            <p className="flex items-start gap-2 text-[13px] font-semibold text-expense">
              <AlertCircle size={14} className="mt-[2px] flex-none" aria-hidden="true" />
              <span>{t("settings.simplefin.revokedTitle")}</span>
            </p>
            <p className="mt-1 pl-[22px]">{t("settings.simplefin.revokedLine")}</p>
          </SettingsWorking>
        ) : connected ? (
          <SettingsWorking
            control={
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div className="min-w-0 flex-1">
                  <p className="text-[13px] font-semibold text-text-primary">
                    {lastSynced
                      ? t("settings.simplefin.lastSynced", { when: lastSynced })
                      : t("settings.simplefin.notSyncedYet")}
                  </p>
                  <p className="mt-0.5 text-[11.5px] leading-[1.45] text-text-muted">
                    {t("settings.simplefin.requests", {
                      used: status.requests_last_day,
                      budget: status.request_budget,
                    })}
                    {status.next_request_at
                      ? ` · ${t("settings.simplefin.nextRequest", { when: formatDateTime(status.next_request_at) })}`
                      : ""}
                    {status.next_sync_at
                      ? ` · ${t("settings.simplefin.nextSync", { when: formatDateTime(status.next_sync_at) })}`
                      : ""}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => void startSync()}
                  disabled={syncNow.isPending}
                  className={cn(
                    "btn-ghost shrink-0 disabled:opacity-[var(--disabled-opacity)]",
                    syncNow.isPending && "is-waiting",
                  )}
                >
                  {t("settings.simplefin.syncNow")}
                </button>
              </div>
            }
          >
            {status.errors.length > 0 || status.last_error ? (
              <ul className="space-y-1.5">
                {status.last_error ? (
                  <li className="flex items-start gap-2 text-[11.5px] leading-[1.45] text-text-secondary">
                    <span
                      aria-hidden="true"
                      className="mt-[5px] h-[6px] w-[6px] flex-none rounded-full bg-warn"
                    />
                    <span>{status.last_error}</span>
                  </li>
                ) : null}
                {status.errors.map((entry) => (
                  <li
                    key={`${entry.code}:${entry.institution ?? ""}:${entry.account_name ?? ""}:${entry.message}`}
                    className="flex items-start gap-2 text-[11.5px] leading-[1.45] text-text-secondary"
                  >
                    <span
                      aria-hidden="true"
                      className="mt-[5px] h-[6px] w-[6px] flex-none rounded-full bg-warn"
                    />
                    <span>
                      {entry.institution ?? entry.account_name ?? t("settings.simplefin.bridge")}
                      {": "}
                      <span className="font-mono">{entry.message}</span>
                    </span>
                  </li>
                ))}
              </ul>
            ) : null}
            {linkRows.length > 0 ? (
              <ul className="divide-y divide-border [&:not(:first-child)]:mt-3">
                {linkRows.map((account) => (
                  <li key={account.account_id} className="py-2.5 first:pt-0 last:pb-0">
                    <div className="flex flex-wrap items-center gap-x-4 gap-y-1">
                      <span className="min-w-0 flex-1 truncate text-[13px] text-text-primary">
                        {account.name}
                      </span>
                      {account.linked ? (
                        <span className="flex items-center gap-1.5 text-[11.5px] text-text-muted">
                          <Check size={14} className="flex-none text-income" aria-hidden="true" />
                          {t("settings.simplefin.link.linked", {
                            name: account.linked.name,
                            date: formatDate(account.linked.history_from),
                          })}
                        </span>
                      ) : account.link_candidates.length > 0 ? (
                        <RowAction onClick={() => toggleList(account.account_id)}>
                          {t("settings.simplefin.link.open")}
                        </RowAction>
                      ) : (
                        <span className="text-[11.5px] text-text-secondary">
                          {t("settings.simplefin.link.none", { currency: account.currency })}
                        </span>
                      )}
                    </div>
                    {linking === account.account_id && !account.linked ? (
                      <div className="mt-2.5 space-y-2.5">
                        {/* Her choice rows: the kind picker's, one per manual account. */}
                        <div
                          role="radiogroup"
                          aria-label={t("settings.simplefin.link.open")}
                          className="overflow-hidden rounded-[10px] border border-[color:var(--ctl-line)] bg-ctl-bg"
                        >
                          {account.link_candidates.map((manual, index) => {
                            const chosen = manual.account_id === choice;
                            return (
                              <button
                                key={manual.account_id}
                                type="button"
                                role="radio"
                                aria-checked={chosen}
                                onClick={() => setChoice(manual.account_id)}
                                className={cn(
                                  "flex w-full items-start gap-[10px] px-[13px] py-[10px] text-left transition-colors",
                                  index > 0 && "border-t border-border-soft",
                                  chosen ? "bg-bg-elevated" : "hover:bg-bg-elevated/40",
                                )}
                              >
                                <span
                                  aria-hidden
                                  className={cn(
                                    "mt-[1px] flex h-[18px] w-[18px] flex-none items-center justify-center rounded-full border",
                                    chosen
                                      ? "border-text-primary bg-text-primary"
                                      : "border-border-strong",
                                  )}
                                >
                                  {chosen && (
                                    <Check
                                      size={12}
                                      strokeWidth={2.6}
                                      className="text-bg-surface"
                                    />
                                  )}
                                </span>
                                <span className="min-w-0 flex-1">
                                  <span
                                    className={cn(
                                      "block text-[13px] leading-[20px]",
                                      chosen
                                        ? "font-semibold text-text-primary"
                                        : "text-text-secondary",
                                    )}
                                  >
                                    {manual.name}
                                  </span>
                                  <span className="block text-[11.5px] leading-[1.35] text-text-muted">
                                    {manualLine(manual)}
                                  </span>
                                </span>
                              </button>
                            );
                          })}
                        </div>
                        <div className="flex justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => toggleList(account.account_id)}
                            className="btn-ghost"
                          >
                            {t("common.cancel")}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              const manual = account.link_candidates.find(
                                (candidate) => candidate.account_id === choice,
                              );
                              if (manual) void linkTo(account, manual);
                            }}
                            disabled={choice === null || link.isPending}
                            className={cn(
                              "btn-primary disabled:opacity-[var(--disabled-opacity)]",
                              link.isPending && "is-waiting",
                            )}
                          >
                            {t("settings.simplefin.link.confirm")}
                          </button>
                        </div>
                      </div>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : null}
          </SettingsWorking>
        ) : null}

        {!connected && connectError ? (
          <SettingsWorking role="alert">
            <p className="flex items-start gap-2 text-[13px] font-semibold text-expense">
              <AlertCircle size={14} className="mt-[2px] flex-none" aria-hidden="true" />
              <span>
                {t(refusalKey(connectError, CONNECT_REFUSALS, "settings.simplefin.refused.other"))}
              </span>
            </p>
          </SettingsWorking>
        ) : null}

        {msg && <Toast kind={msg.kind}>{msg.text}</Toast>}

        {!connected ? (
          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => void submit()}
              disabled={token.trim() === "" || connect.isPending}
              className={cn(
                "btn-primary w-full text-sm disabled:opacity-[var(--disabled-opacity)] sm:w-auto",
                connect.isPending && "is-waiting",
              )}
            >
              {t("settings.simplefin.connect")}
            </button>
          </div>
        ) : null}
      </div>
    </SectionCard>
  );
}
