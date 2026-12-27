"use client";

import React, { useEffect, useState, useRef } from "react";
import { Server, ArrowUpCircle, Loader2, RotateCw } from "lucide-react";
import {
  useSystemVersion,
  useSystemHealth,
  useSystemConfig,
  useSystemConnection,
  useSyncStatus,
  useFxRates,
  useFxRefresh,
  useDownloadOnlineBackup,
  useRestartBackend,
  useRestoreBackup,
  useUpdateCheck,
  useUpdateStatus,
  useApplyUpdate,
} from "@/hooks/use-api";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { StepUpPanel, type StepUp } from "@/components/auth/step-up-panel";
import { ApiError, api } from "@/lib/api";
import { saveBlobAsFile } from "@/lib/download-blob";
import { useT } from "@/lib/i18n/context";
import { cn, formatBytes, formatDateTime } from "@/lib/utils";
import { SettingsHelp } from "../settings-help";
import { ConnectionFacts } from "./system-connection";
import { EraseRequestRow } from "./system-erase-request";
import { RecoveryKeyRow } from "./system-recovery-key";

/* The words for each stage the updater writes (#2084); one a later updater adds reads as
   "Updating". */
const UPDATE_STAGE: Record<string, string> = {
  starting: "settings.system.updateStageStarting",
  pull: "settings.system.updateStagePull",
  deps: "settings.system.updateStageDeps",
  secret_heal: "settings.system.updateStageSecretHeal",
  env_heal: "settings.system.updateStageEnvHeal",
  scalar_assets: "settings.system.updateStageScalarAssets",
  migrate: "settings.system.updateStageMigrate",
  frontend_build: "settings.system.updateStageFrontendBuild",
  landing_build: "settings.system.updateStageLandingBuild",
  harden: "settings.system.updateStageHarden",
  cleanup_legacy: "settings.system.updateStageCleanupLegacy",
  restart: "settings.system.updateStageRestart",
  smoke: "settings.system.updateStageSmoke",
};
const UPDATE_FOLLOW_MS = 60_000;
const UPDATE_SILENT_MS = 5 * 60_000;

export function SystemSection() {
  const t = useT();
  const tr = (key: string, fallback: string) => {
    const value = t(key as never);
    return value === key ? fallback : value;
  };
  const { data: version } = useSystemVersion();
  const { data: health } = useSystemHealth();
  const { data: connection } = useSystemConnection();
  /* A CLOUD TENANT (#2208): the hosting side runs the machine — its updates, restarts, proxy and
     certificate — so those leave the page (the routes answer 403) and the erase request joins it. */
  const cloud = useSystemConfig().data?.deployment === "cloud";
  const { data: syncStatus } = useSyncStatus();
  const { data: fxData } = useFxRates();
  const fxRefresh = useFxRefresh();
  const downloadOnlineBackup = useDownloadOnlineBackup();
  const restart = useRestartBackend();
  const restore = useRestoreBackup();
  const { data: updateInfo, refetch: refetchUpdateCheck } = useUpdateCheck();
  /* A failed update names the copy of the database from before it in its status, as the command
     that restores it (#1930); the card showed only its own button's reply. */
  const [followUpdate, setFollowUpdate] = useState(false);
  const { data: updateStatus, isError: updateUnanswered } = useUpdateStatus(followUpdate);
  const restoreCommand = updateStatus?.detail?.match(
    /sudo bash \S+\/restore_pre_update_snapshot\.sh \S+/,
  )?.[0];
  /* A RUNNING UPDATE ON SCREEN (#2084): its step and how long that step has run, asked again every
     few seconds. The backend restarts at the end of every update and does not answer for a moment:
     the last step stays and the note says so, the plan and not a failure. */
  const updateRunning = updateStatus?.status === "in-progress";
  const updateSeconds = updateStatus?.stage_elapsed_seconds ?? null;
  /* A RUN THAT ENDED WELL WHILE THIS PAGE FOLLOWED IT (#2170): the update check, cached for an
     hour, still offered the version just installed, and the page runs the bundle from before. The
     check is asked again and the card offers a reload. */
  const [sawUpdateRun, setSawUpdateRun] = useState(false);
  if (updateRunning && !sawUpdateRun) setSawUpdateRun(true);
  const updateDone = sawUpdateRun && updateStatus?.status === "ok";
  useEffect(() => {
    if (updateDone) void refetchUpdateCheck();
  }, [updateDone, refetchUpdateCheck]);
  /* A restart that never ends (#2170): five minutes without an answer, and the note says so and
     names the update's journal as the last answer read it for this host (#2227); an answer brings
     the plain note back. */
  const [updateSilent, setUpdateSilent] = useState(false);
  if (!updateUnanswered && updateSilent) setUpdateSilent(false);
  useEffect(() => {
    if (!updateUnanswered) return;
    const silent = setTimeout(() => setUpdateSilent(true), UPDATE_SILENT_MS);
    return () => clearTimeout(silent);
  }, [updateUnanswered]);
  useEffect(() => {
    if (!followUpdate) return;
    const stop = setTimeout(() => setFollowUpdate(false), UPDATE_FOLLOW_MS);
    return () => clearTimeout(stop);
  }, [followUpdate]);
  const applyUpdate = useApplyUpdate();
  const [updateMsg, setUpdateMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [confirm, setConfirm] = useState(false);
  const [restartMsg, setRestartMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const [pendingFile, setPendingFile] = useState<File | null>(null);
  /* A copy of another server, or the off-site copy, opens with its recovery key (#2081); a copy of
     this server needs none. */
  const [restoreKey, setRestoreKey] = useState("");
  /* The warning says what a restore does; the step-up panel then asks the password and the code
     and runs it (#1759). */
  const [restoreStepUp, setRestoreStepUp] = useState(false);
  const [restoreMsg, setRestoreMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  /* A download asks what a restore asks (#1959): the backup holds every table, the sign-in too. */
  const [backupStepUp, setBackupStepUp] = useState(false);
  const [backupMsg, setBackupMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  /* THE RATE REFRESH HAD NO ANSWER AT ALL. The endpoint returns `{updated}` and the button threw
     it away, so a press that worked and a press that reached nothing looked identical — and on a
     box whose rates were already current, the line above the button did not move either. The
     owner's report of 18 September: "Koersen vernieuwen. Als je er op klikt zie je 0 feedback."
     The count goes to the same Toast the four other actions on this page already use. */
  const [fxMsg, setFxMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  /* TWO OF THE EIGHT FACTS THIS PANEL ALREADY SHOWS — her panel 30. The size goes through
     `formatBytes`, the same call the row below makes, because a second formatter is how two
     places start disagreeing about one number.

     THE BUILD METADATA IS DROPPED HERE AND KEPT IN THE ROW. Without a tag the version reads
     `0.3.948+a195d7b6.dirty` — 22 characters, and the state column is 180px. The part before the
     `+` is the version; the rest is which build, and the row that exists to say so still says
     it in full. */
  useSettingsTopicState(
    version
      ? {
          line: t("settings.system.stateLine", {
            version: version.app_version.split("+")[0] ?? version.app_version,
            size: formatBytes(version.db_size_bytes),
          }),
        }
      : null,
  );
  const secondaryActionClass =
    "inline-flex items-center justify-center gap-2 rounded-pill border border-border bg-bg-surface px-[13px] py-[9px] text-sm text-text-secondary transition-colors hover:bg-bg-elevated disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)] whitespace-nowrap";

  async function doOnlineBackupDownload(stepUp: StepUp) {
    const result = await downloadOnlineBackup.mutateAsync(stepUp);
    setBackupStepUp(false);
    saveBlobAsFile(result.blob, result.file_name);
    setBackupMsg({
      kind: "ok",
      text: tr("settings.system.backupOnlineSuccess", "Online backup downloaded."),
    });
  }

  function onlineBackupFailed(error: unknown) {
    // The reader gets the translated sentence; the diagnostic stays for whoever has to fix it
    // (#646/#654).
    console.error("[system] online backup failed", error);
    setBackupStepUp(false);
    setBackupMsg({
      kind: "error",
      text: tr("settings.system.backupOnlineFailed", "Online backup failed."),
    });
  }

  async function doRestart() {
    setRestartMsg(null);
    try {
      await restart.mutateAsync();
      setRestartMsg({ kind: "ok", text: t("settings.system.restartSent") });
    } catch (e) {
      console.error("[system] restart failed", e);
      setRestartMsg({ kind: "error", text: t("settings.system.restartError") });
    }
    setConfirm(false);
  }

  function pickRestoreFile(e: React.ChangeEvent<HTMLInputElement>) {
    setRestoreMsg(null);
    const file = e.target.files?.[0] ?? null;
    setPendingFile(file);
  }

  async function doRestore({ currentPassword, totpCode }: StepUp) {
    if (!pendingFile) return;
    setRestoreMsg(null);
    const res = await restore.mutateAsync({
      file: pendingFile,
      currentPassword,
      totpCode,
      recoveryKey: restoreKey,
    });
    setRestoreStepUp(false);
    setRestoreMsg({ kind: "ok", text: res.detail });
    setPendingFile(null);
    setRestoreKey("");
    if (fileRef.current) fileRef.current.value = "";
  }

  function restoreFailed(e: unknown) {
    console.error("[system] restore failed", e);
    setRestoreStepUp(false);
    setRestoreMsg({
      kind: "error",
      text:
        e instanceof ApiError && e.code === "backup.copy_refused"
          ? t("settings.system.restoreCopyRefused")
          : t("settings.system.restoreError"),
    });
  }

  function cancelRestore() {
    setPendingFile(null);
    setRestoreMsg(null);
    setRestoreKey("");
    if (fileRef.current) fileRef.current.value = "";
  }

  async function doApplyUpdate() {
    setUpdateMsg(null);
    try {
      const res = await applyUpdate.mutateAsync();
      setUpdateMsg({ kind: "ok", text: res.detail });
      setFollowUpdate(true);
    } catch (e) {
      // One run at a time (#2237): a refusal for a run in flight follows that run instead.
      if (e instanceof ApiError && e.code === "update.in_progress") {
        setUpdateMsg({ kind: "error", text: t("settings.system.updateAlreadyRunning") });
        setFollowUpdate(true);
        return;
      }
      console.error("[system] apply update failed", e);
      setUpdateMsg({ kind: "error", text: t("settings.system.updateFailed") });
    }
  }

  return (
    <SectionCard
      help={<SettingsHelp topic="system" />}
      bare
      icon={Server}
      title={t("settings.system.title")}
      description={t("settings.system.description")}
    >
      {/* HER PANEL 19: the card holds what this install IS — the eight facts, the paths, the rate
        feed. What you can DO to it stands on the page beside the card, because an action is not a
        fact about the machine and a card that holds both reads as one long list. */}
      <div className="space-y-5">
        <section className="card overflow-hidden p-0">
          <SettingsIntroBand />
          <div className="p-5">
            <div className="grid grid-cols-2 gap-x-[34px] gap-y-[14px] text-sm">
              <div>
                <div className="label-micro">{t("settings.system.appVersion")}</div>
                <div className="text-sm font-medium text-text-primary mt-0.5">
                  {version?.app_version ?? "—"}
                </div>
              </div>
              <div>
                <div className="label-micro">{t("settings.system.environment")}</div>
                <div className="text-sm font-medium text-text-primary mt-0.5">
                  {version?.environment ?? "—"}
                </div>
              </div>
              <div>
                <div className="label-micro">{t("settings.system.python")}</div>
                <div className="text-sm font-medium text-text-primary mt-0.5 tabular">
                  {version?.python_version ?? "—"}
                </div>
              </div>
              <div>
                <div className="label-micro">{t("settings.system.uptime")}</div>
                <div className="text-sm font-medium text-text-primary mt-0.5 tabular">
                  {version
                    ? t("settings.system.uptimeValue", {
                        minutes: Math.floor(version.uptime_seconds / 60),
                      })
                    : "—"}
                </div>
              </div>
              <div>
                <div className="label-micro">{t("settings.system.lastSync")}</div>
                <div className="text-sm font-medium text-text-primary mt-0.5 tabular">
                  {syncStatus?.last_success_at ? formatDateTime(syncStatus.last_success_at) : "—"}
                </div>
              </div>
              <div>
                <div className="label-micro">{t("settings.system.dbSize")}</div>
                <div className="text-sm font-medium text-text-primary mt-0.5 tabular">
                  {formatBytes(version?.db_size_bytes)}
                </div>
              </div>
              {(!cloud || health?.storage.disk_used_pct != null) && (
                <div>
                  <div className="label-micro">{t("settings.system.disk")}</div>
                  <div
                    className={`text-sm font-medium mt-0.5 tabular ${
                      (health?.storage.disk_used_pct ?? 0) >=
                      (health?.disk_alert_threshold_pct ?? 90)
                        ? "text-danger"
                        : "text-text-primary"
                    }`}
                  >
                    {health?.storage.disk_used_pct != null
                      ? t("settings.system.diskValue", {
                          pct: Math.round(health.storage.disk_used_pct),
                          free: (
                            (health.storage.disk_free_bytes ?? 0) /
                            1024 /
                            1024 /
                            1024
                          ).toFixed(1),
                        })
                      : "—"}
                  </div>
                </div>
              )}
              {!cloud && (
                <div>
                  <div className="label-micro">{t("settings.system.memory")}</div>
                  <div className="text-sm font-medium text-text-primary mt-0.5 tabular">
                    {health?.memory.used_pct != null
                      ? t("settings.system.memoryValue", {
                          pct: Math.round(health.memory.used_pct),
                          total: Math.round((health.memory.total_mb ?? 0) / 1024),
                        })
                      : "—"}
                  </div>
                </div>
              )}
              {/* WHAT THIS INSTALL WILL NOT LET BALANCE WRITE — and only then.
            The service is sandboxed: it may write its `data` directory and its own `.env`, and
            nothing else. When one of those is refused, saving a setting cannot work, and until this
            block existed the reader found that out by pressing Save and meeting "Internal server
            error." Drawn only on a problem, because a row saying "yes, still writable" on every
            healthy install is noise that teaches people to stop reading this card.

            NO TRANSLATION KEY, deliberately: every word here comes from the server — the path and
            the filesystem's own reason — exactly as `ProviderReason` carries the bank's sentence.
            A label would be the only translated word on the line and would cost twenty-two files
            to say less than the path already says. */}
            </div>

            {health?.writable && !health.writable.all_ok && (
              <div className="mt-[14px] space-y-[3px] rounded-pill bg-warn-soft px-3 py-2.5 text-warn">
                {health.writable.targets
                  .filter((target) => !target.writable)
                  .map((target) => (
                    <div
                      key={target.path}
                      className="truncate font-mono text-xs"
                      title={target.path}
                    >
                      {target.reason} — {target.path}
                    </div>
                  ))}
              </div>
            )}
            {/* THE TWO PATHS ARE NOT FACTS IN A COLUMN. They are long, they are monospace and they
        truncate, so in a two-column grid they were two rows that behaved unlike the eight above
        them. Her rule separates them and they run the full width. */}
            <div className="mt-[14px] flex flex-col gap-[10px] border-t border-border-soft pt-[14px]">
              {/* A cloud tenant is not shown the container's layout (#2330). */}
              {!cloud && (
                <div className="min-w-0 overflow-hidden">
                  <div className="label-micro">{t("settings.system.dbFile")}</div>
                  <div
                    className="text-xs font-mono text-text-muted mt-0.5 truncate"
                    title={version?.db_path}
                  >
                    {version?.db_path ?? "—"}
                  </div>
                </div>
              )}
              <div className="min-w-0 overflow-hidden">
                <div className="label-micro">{t("settings.system.migrationHead")}</div>
                <div
                  className="text-xs font-mono text-text-muted mt-0.5 truncate"
                  title={version?.alembic_head ?? ""}
                >
                  {version?.alembic_head ?? "—"}
                </div>
              </div>
            </div>

            {!cloud && <ConnectionFacts data={connection} />}

            <div className="mt-[14px] flex items-center justify-between border-t border-border-soft pt-[14px] text-sm">
              <div>
                <div className="text-[11.5px] text-text-muted">{t("settings.fx.title")}</div>
                <div className="text-text-primary text-xs tabular">
                  {fxData?.rates && Object.keys(fxData.rates).length > 0
                    ? `${Object.keys(fxData.rates).length} ${t("settings.fx.currenciesLoaded")}`
                    : t("settings.fx.empty")}
                </div>
              </div>
              <button
                onClick={() => {
                  setFxMsg(null);
                  fxRefresh.mutate(undefined, {
                    onSuccess: (result) =>
                      setFxMsg({
                        kind: "ok",
                        /* `count` as a NUMBER, or `t()` never reaches the plural: it selects on
                           `typeof vars.count === "number"`. */
                        text: t("settings.fx.refreshed", { count: result.updated }),
                      }),
                    onError: () =>
                      setFxMsg({ kind: "error", text: t("settings.fx.refreshFailed") }),
                  });
                }}
                disabled={fxRefresh.isPending}
                className={cn(
                  "inline-flex items-center gap-2 rounded-pill border border-border bg-bg-surface px-[14px] py-2 text-xs text-text-secondary transition-colors hover:bg-bg-elevated disabled:opacity-[var(--disabled-opacity)]",
                  fxRefresh.isPending && "is-waiting",
                )}
              >
                {t("settings.fx.refresh")}
              </button>
            </div>

            <RecoveryKeyRow cloud={cloud} />
            {cloud && <EraseRequestRow />}
          </div>
        </section>

        {/* HER ACTIONS, on the page and not behind a rule inside the card. */}
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2">
            <button
              onClick={() => {
                setBackupMsg(null);
                setBackupStepUp(true);
              }}
              disabled={downloadOnlineBackup.isPending}
              className={cn(secondaryActionClass, downloadOnlineBackup.isPending && "is-waiting")}
            >
              {t("settings.system.backupShort")}
            </button>

            <input
              ref={fileRef}
              type="file"
              accept=".db,.sqlite,application/octet-stream"
              onChange={pickRestoreFile}
              className="hidden"
            />
            <button onClick={() => fileRef.current?.click()} className={secondaryActionClass}>
              {t("settings.system.restoreShort")}
            </button>
            <a href={api.system.exportDataUrl()} className={secondaryActionClass}>
              {t("settings.system.exportDataShort")}
            </a>
            <a
              href="/api/scalar"
              target="_blank"
              rel="noopener noreferrer"
              className={secondaryActionClass}
            >
              {t("settings.system.apiDocsShort")}
            </a>
            {!cloud && (
              <button
                onClick={() => setConfirm(true)}
                className={`${secondaryActionClass} hover:bg-warn-soft hover:text-warn`}
              >
                {t("settings.system.restartShort")}
              </button>
            )}
          </div>

          {confirm && (
            /* HER STRIP. The border was the warn colour at 40%, which put a second amber line
              around an already-amber block; hers is the neutral strong border, so the tint does
              the talking. And the sentence takes the line rather than being pushed against the
              buttons — it is what the reader has to read before pressing one. */
            <div className="flex flex-wrap items-center justify-end gap-2 rounded-pill border border-border-strong bg-warn-soft px-[14px] py-3">
              <span className="min-w-[240px] flex-1 text-xs leading-[1.45] text-warn">
                {t("settings.system.restartConfirm")}
              </span>
              <button
                onClick={doRestart}
                disabled={restart.isPending}
                className="text-sm px-3 py-1.5 rounded-input bg-expense text-white disabled:opacity-[var(--disabled-opacity)]"
              >
                {t("settings.system.restartYes")}
              </button>
              <button
                onClick={() => setConfirm(false)}
                className="text-sm px-3 py-1.5 rounded-input bg-bg-elevated"
              >
                {t("settings.cancel")}
              </button>
            </div>
          )}
        </div>
        {pendingFile && (
          <div className="mt-3 rounded-input border border-warn/40 bg-warn-soft p-3">
            <p className="text-sm font-semibold text-warn">
              {t("settings.system.restoreWarnTitle")}
            </p>
            <p className="mt-1 text-xs text-text-muted">
              {t("settings.system.restoreWarnBody", { file: pendingFile.name })}
            </p>
            <label className="mt-3 flex flex-col gap-1">
              <span className="label-micro">{t("settings.system.restoreKeyLabel")}</span>
              <input
                type="text"
                value={restoreKey}
                onChange={(e) => setRestoreKey(e.target.value)}
                autoComplete="off"
                spellCheck={false}
                aria-describedby="restore-key-hint"
                className="w-full rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg px-[13px] py-[9px] font-mono text-[13px] text-text-primary outline-none focus:border-accent"
              />
            </label>
            <p id="restore-key-hint" className="mt-1 text-xs text-text-muted">
              {t("settings.system.restoreKeyHint")}
            </p>
            <div className="mt-3 flex items-center gap-2">
              <button
                onClick={() => setRestoreStepUp(true)}
                disabled={restore.isPending}
                className={cn(
                  "text-sm px-3 py-1.5 rounded-input bg-expense text-white disabled:opacity-[var(--disabled-opacity)]",
                  restore.isPending && "is-waiting",
                )}
              >
                {t("settings.system.restoreConfirm")}
              </button>
              <button
                onClick={cancelRestore}
                className="text-sm px-3 py-1.5 rounded-input bg-bg-elevated"
              >
                {t("settings.cancel")}
              </button>
            </div>
          </div>
        )}
        {restoreMsg && (
          <div className="mt-3">
            <Toast kind={restoreMsg.kind}>{restoreMsg.text}</Toast>
          </div>
        )}
        {backupMsg && (
          <div className="mt-3">
            <Toast kind={backupMsg.kind}>{backupMsg.text}</Toast>
          </div>
        )}
        {/* A refusal answers 403 here: this route goes through the app's own request layer, where
          a 401 reads as an ended session. */}
        <StepUpPanel
          open={restoreStepUp && pendingFile !== null}
          onClose={() => setRestoreStepUp(false)}
          eyebrow={t("settings.system.title")}
          title={t("settings.system.restoreShort")}
          what={t("settings.system.restoreStepUp")}
          act={t("settings.system.restoreConfirm")}
          acting={t("settings.system.restoring")}
          refusedStatus={403}
          onConfirm={doRestore}
          onFailed={restoreFailed}
        />
        <StepUpPanel
          open={backupStepUp}
          onClose={() => setBackupStepUp(false)}
          eyebrow={t("settings.system.title")}
          title={t("settings.system.backup")}
          what={t("settings.system.backupStepUp")}
          act={t("settings.system.backup")}
          acting={t("settings.system.backingUp")}
          refusedStatus={403}
          onConfirm={doOnlineBackupDownload}
          onFailed={onlineBackupFailed}
        />
        {fxMsg && (
          <div className="mt-3">
            <Toast kind={fxMsg.kind}>{fxMsg.text}</Toast>
          </div>
        )}
        {restartMsg && (
          <div className="mt-3">
            {/* The failure used to arrive in the success green: this was the one of four toasts
              in this file that carried a bare string, so "Restart failed." was painted
              `bg-income-soft`. */}
            <Toast kind={restartMsg.kind}>{restartMsg.text}</Toast>
          </div>
        )}
        {(updateInfo?.update_available || updateRunning || updateDone) && (
          <div className="mt-4 rounded-pill border border-income/40 bg-income-soft px-[18px] py-4">
            <div className="flex items-start gap-3">
              <ArrowUpCircle size={14} className="mt-0.5 text-income shrink-0" />
              <div className="flex-1 min-w-0">
                {updateRunning ? (
                  <>
                    <p className="text-sm font-semibold text-income">
                      {t("settings.system.updateRunning")}
                    </p>
                    <p className="mt-1 flex items-center gap-2 text-sm text-text-primary">
                      <Loader2 size={14} className="animate-spin shrink-0" aria-hidden />
                      <span role="status">
                        {t(UPDATE_STAGE[updateStatus.stage] ?? "settings.system.updateStageOther")}
                      </span>
                      {updateSeconds !== null && (
                        <span className="tabular text-text-muted" aria-hidden>
                          {updateSeconds < 60
                            ? t("settings.system.updateElapsedSeconds", { seconds: updateSeconds })
                            : t("settings.system.updateElapsedMinutes", {
                                minutes: Math.floor(updateSeconds / 60),
                                seconds: updateSeconds % 60,
                              })}
                        </span>
                      )}
                    </p>
                    <p className="mt-1 text-xs text-text-muted" role="status">
                      {updateUnanswered
                        ? t(
                            updateSilent
                              ? "settings.system.updateSilent"
                              : "settings.system.updateRestarting",
                          )
                        : t("settings.system.updateRunningHint")}
                      {updateUnanswered && updateSilent && updateStatus.journal_command && (
                        <code className="mt-1 block select-all break-all font-mono">
                          {updateStatus.journal_command}
                        </code>
                      )}
                    </p>
                  </>
                ) : updateDone ? (
                  <>
                    <p className="text-sm font-semibold text-income" role="status">
                      {t("settings.system.updateDone")}
                    </p>
                    <p className="mt-0.5 text-xs text-text-muted">
                      {t("settings.system.updateDoneHint")}
                    </p>
                    <button
                      onClick={() => window.location.reload()}
                      className="mt-3 inline-flex items-center gap-2 rounded-input bg-income px-4 py-1.5 text-sm font-medium text-white"
                    >
                      <RotateCw size={14} />
                      {t("common.reloadPage")}
                    </button>
                  </>
                ) : updateInfo ? (
                  <>
                    <p className="text-sm font-semibold text-income">
                      {tr("settings.system.updateAvailable", "Update available")}{" "}
                      {updateInfo.latest_version ? `— v${updateInfo.latest_version}` : ""}
                    </p>
                    <p className="mt-0.5 text-xs text-text-muted">
                      {`${tr("settings.system.updateCurrent", "Current")}: v${updateInfo.current_version}`}
                      {updateInfo.release_url && (
                        <>
                          {" "}
                          ·{" "}
                          <a
                            href={updateInfo.release_url}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="border-b border-text-primary/30 text-text-primary"
                          >
                            {tr("settings.system.updateReleaseNotes", "Release notes")}
                          </a>
                        </>
                      )}
                    </p>
                    {updateInfo.release_notes && (
                      <pre className="mt-2 text-xs text-text-secondary whitespace-pre-wrap line-clamp-5 font-sans">
                        {updateInfo.release_notes}
                      </pre>
                    )}
                    <button
                      onClick={() => void doApplyUpdate()}
                      disabled={applyUpdate.isPending}
                      className={cn(
                        "mt-3 inline-flex items-center gap-2 rounded-input bg-income px-4 py-1.5 text-sm font-medium text-white disabled:opacity-[var(--disabled-opacity)]",
                        applyUpdate.isPending && "is-waiting",
                      )}
                    >
                      {<ArrowUpCircle size={14} />}
                      {tr("settings.system.updateApply", "Update & restart")}
                    </button>
                  </>
                ) : null}
              </div>
            </div>
          </div>
        )}
        {updateInfo?.can_check === false && !updateRunning && !updateDone && (
          <p className="mt-3 text-xs text-text-muted">{t("settings.system.updateCannotCheck")}</p>
        )}
        {updateStatus?.status === "failed" && (
          <div className="mt-3">
            <Toast kind="warn">
              {t("settings.system.updateLastFailed")}
              {restoreCommand && (
                <>
                  {" "}
                  {t("settings.system.updateRestoreCopy")}
                  <code className="mt-1 block select-all break-all font-mono">
                    {restoreCommand}
                  </code>
                </>
              )}
            </Toast>
          </div>
        )}
        {updateMsg && (
          <div className="mt-3">
            <Toast kind={updateMsg.kind}>{updateMsg.text}</Toast>
          </div>
        )}
      </div>
    </SectionCard>
  );
}
