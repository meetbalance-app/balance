"use client";

import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { LockKeyhole, Sparkle, X } from "lucide-react";

import { useT } from "@/lib/i18n/context";
import { cn, formatDateTime, formatRelativeTime } from "@/lib/utils";
import { useDeletePasskey, usePasskeys, useSystemConnection } from "@/hooks/use-api";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { PasskeyStepUpPanel } from "@/components/auth/passkey-step-up-panel";
import { SignOutOtherDevicesOffer } from "@/components/auth/sign-out-other-devices";
import { StepUpPanel, type StepUp } from "@/components/auth/step-up-panel";
import {
  disableAppLock,
  isAppLockSupported,
  isPasskeyAlreadyOnDevice,
  readAppLockState,
  requestAppLockNow,
  subscribeAppLockEvents,
  unlockWithAppLock,
} from "@/lib/security/app-lock";
import { passkeyRefusedHere } from "@/lib/security/passkey-past-the-proxy";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingsWorking } from "../settings-working";
import { SettingsHelp } from "../settings-help";

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
  vars?: Record<string, string | number>,
): string {
  const value = t(key, vars);
  return value === key ? fallback : value;
}

export function AppLockSection() {
  const t = useT();
  const [supported, setSupported] = useState(false);
  const [enabled, setEnabled] = useState(false);
  /* THE PASSKEYS THIS ACCOUNT HAS (#1084). The list is the server's; the one this browser
     registered is told apart by the credential id the lock state holds, so it can say "this
     device" and, when that one is deleted, switch the lock off here rather than leave a lock that
     no passkey can open. */
  const [ownCredentialId, setOwnCredentialId] = useState<string | null>(null);
  const passkeys = usePasskeys(supported);
  const deletePasskey = useDeletePasskey();
  // No passkey offered where it cannot be added (#2083, #2166), nor before the answer says so.
  const connection = useSystemConnection(supported);
  const refusedHere = passkeyRefusedHere(connection.data);
  const offered = !connection.isLoading && refusedHere === null;
  const [stepUpPasskey, setStepUpPasskey] = useState<{ id: number; own: boolean } | null>(null);
  const queryClient = useQueryClient();
  const confirm = useConfirm();
  const [busyAction, setBusyAction] = useState<
    "enable" | "disable" | "test" | "lock-now" | "reset" | null
  >(null);
  const [lastEnableFailed, setLastEnableFailed] = useState(false);
  /* `offer`: a passkey was added or deleted, so the note is followed by the offer to sign out
     everywhere (#2028); it leaves with the note. */
  const [message, setMessage] = useState<{
    kind: "ok" | "error";
    text: string;
    offer?: boolean;
  } | null>(null);

  useEffect(() => {
    const support = isAppLockSupported();
    const state = readAppLockState();
    setSupported(support);
    setEnabled(support && state.enabled && Boolean(state.credentialId));
    setOwnCredentialId(state.credentialId);

    const unsubscribe = subscribeAppLockEvents((event) => {
      if (event.type !== "updated") {
        return;
      }
      const active =
        isAppLockSupported() && event.state.enabled && Boolean(event.state.credentialId);
      setEnabled(active);
      setOwnCredentialId(event.state.credentialId);
    });

    return () => {
      unsubscribe();
    };
  }, []);

  /* ONLY THE ON STATE IS HANDED UP — her panels 28c and 30. Two reasons, and both are about not
     lying: a badge has no neutral colour, so "Off" would come out in the success green and the
     only alternative is red for a setting the reader switched off on purpose; and on a device
     that cannot do this at all the card renders nothing but its refusal, so there is no intro to
     put a state in.

     "AWAY" AND NOT "IDLE", which is the one place her Dutch is not taken verbatim. The clock
     starts when the tab is hidden and is only read when it comes back, so a tab left open and
     untouched for an hour never locks. "Na 5 minuten weg" is what the code does. */
  /* BOTH STATES CARRY A BADGE — her panel 16 names the pair, `statusEnabled`/`statusDisabled`,
     "income-soft of neutraal". Only the first was ever handed up, so the topic whose whole subject
     is whether a lock is on said nothing at all when it was off — the one state where the reader
     is most likely to be checking. The off badge takes the neutral ground by carrying no tone.
     An unsupported browser still says nothing here: that is not a state of the lock, and the card
     explains it in a sentence of its own. */
  useSettingsTopicState(
    supported
      ? enabled
        ? {
            badge: tr(t, "settingsAppLock.statusEnabled", "Enabled"),
            line: tr(t, "settingsAppLock.stateAfterAway", "after 5 minutes away"),
          }
        : {
            badge: tr(t, "settingsAppLock.statusDisabled", "Disabled"),
            line: tr(t, "settingsAppLock.stateOff", "this browser asks for your password only"),
          }
      : null,
  );

  /* THE PASSWORD AND THE CODE FIRST (#1353): the button opens the step-up panel, which runs the
     registration; what it reports back is handled here, in the words this section always had. */
  function enableLock() {
    setMessage(null);
    setLastEnableFailed(false);
    setBusyAction("enable");
  }

  function enrolled() {
    setBusyAction(null);
    requestAppLockNow();
    setMessage({
      kind: "ok",
      text: tr(
        t,
        "settingsAppLock.enabled",
        "App lock is enabled on this device. The app will now lock automatically.",
      ),
      offer: true,
    });
  }

  function enrolFailed(error: unknown) {
    setBusyAction(null);
    setLastEnableFailed(true);
    if (error instanceof DOMException && error.name === "NotAllowedError") {
      setMessage({
        kind: "error",
        text: tr(t, "settingsAppLock.registrationCancelled", "Passkey registration was canceled."),
      });
    } else if (isPasskeyAlreadyOnDevice(error)) {
      /* NOTHING IS DELETED FOR IT (#1583): the browser holds one of the account's passkeys already,
         so the reader is told that, in place of "try again", which would fail the same way. */
      setMessage({
        kind: "error",
        text: tr(
          t,
          "settingsAppLock.alreadyOnDevice",
          "This device already has a passkey for your account. Delete it under Settings → App lock, then add it again.",
        ),
      });
    } else {
      setMessage({
        kind: "error",
        text: tr(
          t,
          "settingsAppLock.registrationFailed",
          "Could not enable app lock. Please try again.",
        ),
      });
    }
  }

  /* EVERY PASSKEY, ON EVERY DEVICE, ONLY WHEN ASKED FOR (#1583). This button wiped them all on the
     session alone, and a failed registration did the same by itself. It now opens the step-up
     panel in its delete-all form, which says what goes and asks the password and the code before
     anything does. The "try again" is the add panel, opened once they are gone; it wants the next
     code, because a code works once. */
  function resetAndEnable() {
    setMessage(null);
    setBusyAction("reset");
  }

  function deletedAll() {
    setLastEnableFailed(false);
    void queryClient.invalidateQueries({ queryKey: ["passkeys"] });
    setMessage({
      kind: "ok",
      text: tr(
        t,
        "settingsAppLock.deleteAll.done",
        "Every passkey is deleted. Now add this device's again, with your password and the next code from your authenticator app.",
      ),
      offer: true,
    });
    setBusyAction("enable");
  }

  function deleteAllFailed() {
    setBusyAction(null);
    setMessage({
      kind: "error",
      text: tr(t, "settingsAppLock.deleteAll.failed", "Could not delete the passkeys."),
    });
  }

  function disableLock() {
    setBusyAction("disable");
    setMessage(null);
    disableAppLock();
    setMessage({
      kind: "ok",
      text: tr(t, "settingsAppLock.disabled", "App lock has been disabled."),
    });
    setBusyAction(null);
  }

  function lockNow() {
    setBusyAction("lock-now");
    setMessage(null);
    requestAppLockNow();
    setMessage({
      kind: "ok",
      text: tr(t, "settingsAppLock.lockedNow", "App locked. Use your passkey to continue."),
    });
    setBusyAction(null);
  }

  async function removePasskey(id: number, credentialId: string) {
    const own = credentialId === ownCredentialId;
    const ok = await confirm({
      title: tr(t, "settingsAppLock.passkeys.deleteTitle", "Delete this passkey?"),
      message: own
        ? tr(
            t,
            "settingsAppLock.passkeys.deleteOwn",
            "This is the passkey this browser unlocks with. App lock switches off here; your other passkeys stay.",
          )
        : tr(
            t,
            "settingsAppLock.passkeys.deleteOther",
            "The device that registered it can no longer unlock the app with it. Your other passkeys stay.",
          ),
      confirmLabel: t("common.delete"),
      tone: "danger",
    });
    /* THE PASSWORD AND THE CODE AFTER THE DIALOG (#1759): the dialog says what goes, the step-up
       panel asks the two factors and deletes it. */
    if (ok) setStepUpPasskey({ id, own });
  }

  async function removeStepUpPasskey(stepUp: StepUp) {
    if (!stepUpPasskey) return;
    await deletePasskey.mutateAsync({ id: stepUpPasskey.id, ...stepUp });
    if (stepUpPasskey.own) disableAppLock();
    setStepUpPasskey(null);
    setMessage({
      kind: "ok",
      text: tr(t, "settingsAppLock.passkeys.deleted", "Passkey deleted."),
      offer: true,
    });
  }

  function removeFailed() {
    setStepUpPasskey(null);
    setMessage({
      kind: "error",
      text: tr(t, "settingsAppLock.passkeys.deleteFailed", "Could not delete that passkey."),
    });
  }

  async function testUnlock() {
    setBusyAction("test");
    setMessage(null);
    try {
      const ok = await unlockWithAppLock();
      setMessage({
        kind: ok ? "ok" : "error",
        text: ok
          ? tr(t, "settingsAppLock.testSuccess", "Passkey unlock succeeded.")
          : tr(t, "settingsAppLock.testCancelled", "Passkey test was canceled."),
      });
    } catch {
      setMessage({
        kind: "error",
        text: tr(t, "settingsAppLock.testFailed", "Passkey unlock test failed."),
      });
    } finally {
      setBusyAction(null);
    }
  }

  /* HER 84 OF 17 SEPTEMBER: the uitwerking is drawn once and shown on BOTH branches — beside the
     controls when this browser can do passkeys, and under the refusal when it cannot. You read
     what the lock means before you switch it on, and the moment you cannot switch it on at all is
     exactly when you want to know what you are missing. */
  const working = (
    <SettingsWorking
      answer={tr(t, "settingsAppLock.deviceOnly", "Only this device")}
      tone={enabled ? "income" : "neutral"}
      control={<p className="label-micro">{t("settings.workingTitle")}</p>}
    >
      {tr(
        t,
        "settingsAppLock.deviceOnlyHint",
        "The lock is tied to this browser's passkey. Your other devices are not locked, and this is the only setting on the whole page that works that way.",
      )}
    </SettingsWorking>
  );

  return (
    <SectionCard
      bare
      icon={LockKeyhole}
      title={tr(t, "settingsAppLock.title", "App-vergrendeling")}
      description={tr(
        t,
        "settingsAppLock.description",
        "Houd lange sessies praktisch op mobiel door lokaal biometrisch ontgrendelen te vereisen.",
      )}
      help={
        /* BEHIND THE SENTENCE — her answer 124 of 17 September 2026. The right-hand end of the
           intro band carries the action and the state; the mark goes 8px after the sentence. */
        /* `security` runs to eleven headings and `{#setting-app-lock}` is the fourth; the mark
           used to drop the reader above all of them. */
        <SettingsHelp topic="app-lock" />
      }
    >
      {!supported ? (
        /* HER 84: the message and the uitwerking stay; what goes is the controls.

          TWO THINGS WERE WRONG WITH HOW IT SAID SO, and neither is her drawing — she does not
          draw this state at all, so both are repaired out of shapes this topic already uses.

          IT WAS NOT IN A CARD. The supported branch below puts its content in `card` +
          `SettingsIntroBand` + `p-5`; this branch put a bare `Toast` straight into a `bare`
          section, so the message rendered 964px wide hard against the card edge — measured on
          the running build — and the topic lost its own sentence and its help mark with it. The
          same shell goes round it, so an unsupported browser reads the same page as a supported
          one, minus the controls.

          AND IT WAS FILED AS A FAILURE. `kind="error"` is `.state-error`: a 2px danger border
          over a danger-soft ground, the loudest block in the system, reserved by ADR-0017 for
          something that actually went wrong. A browser without WebAuthn is a fact about the
          browser — nothing failed, nothing is broken, there is nothing to retry. `warn` is the
          rung this belongs on. (Still open, and asked rather than changed here: `Toast` puts
          `role="alert"` on everything that is not `ok`, which announces a condition that was
          true before the page loaded as an interruption. That is 24 call sites, not this one.) */
        <div className="space-y-4">
          <section className="card overflow-hidden p-0">
            <SettingsIntroBand />
            <div className="p-5">
              <Toast kind="warn">
                {tr(
                  t,
                  "settingsAppLock.unsupported",
                  "This browser does not support WebAuthn passkeys. Use a modern mobile browser or Safari/Chrome with biometrics.",
                )}
              </Toast>
            </div>
          </section>
          {working}
        </div>
      ) : (
        <div className="space-y-4">
          {/* HER PANEL 16: one card, and inside it the hint, a hairline and the buttons. The hint
            used to sit in a bordered box of its own INSIDE the card — a second frame around a
            single sentence — with nothing dividing it from the controls it introduces. */}
          <section className="card overflow-hidden p-0">
            <SettingsIntroBand />
            <div className="p-5">
              <div className="flex items-start gap-[10px]">
                <Sparkle size={13} className="mt-px shrink-0 text-accent" />
                <p className="max-w-[640px] text-[11.5px] leading-[1.45] text-text-muted [text-wrap:pretty]">
                  {tr(
                    t,
                    "settingsAppLock.hint",
                    "Session lifetime can be longer while this local lock keeps your dashboard private when reopening the app.",
                  )}
                </p>
              </div>

              {/* Soft inside the card — her house rule E of 17 September. */}
              <hr className="my-4 border-border-soft" />

              {!enabled && !offered ? (
                refusedHere && (
                  <p className="text-xs text-text-secondary">
                    {refusedHere === "cannot_add"
                      ? t("settings.system.passkeyCannotAdd", {
                          name: connection.data?.passkey_name ?? "",
                          visit: connection.data?.visit_name ?? "",
                        })
                      : t("settings.system.passkeyPastTheProxy")}
                  </p>
                )
              ) : !enabled ? (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={enableLock}
                    disabled={busyAction !== null}
                    className={cn("btn-primary", busyAction === "enable" && "is-waiting")}
                  >
                    {busyAction === "enable"
                      ? tr(t, "settingsAppLock.enabling", "Enabling...")
                      : tr(t, "settingsAppLock.enable", "Enable passkey lock")}
                  </button>
                  {lastEnableFailed && (
                    <button
                      type="button"
                      onClick={resetAndEnable}
                      disabled={busyAction !== null}
                      className={cn("btn-ghost", busyAction === "reset" && "is-waiting")}
                    >
                      {tr(t, "settingsAppLock.resetAndEnable", "Reset & try again")}
                    </button>
                  )}
                  {/* HER 82 OF 17 SEPTEMBER: the state is reported ONCE, on the band this topic
                hands up to the shell. The pill said the same word a second time on the same
                screen, and the spacer existed only to push it there. */}
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={lockNow}
                    disabled={busyAction !== null}
                    className={cn("btn-primary", busyAction === "lock-now" && "is-waiting")}
                  >
                    {tr(t, "settingsAppLock.lockNow", "Lock now")}
                  </button>

                  <button
                    type="button"
                    onClick={() => void testUnlock()}
                    disabled={busyAction !== null}
                    className={cn("btn-ghost", busyAction === "test" && "is-waiting")}
                  >
                    {tr(t, "settingsAppLock.testUnlock", "Test unlock")}
                  </button>

                  <button
                    type="button"
                    onClick={disableLock}
                    disabled={busyAction !== null}
                    className={cn(
                      "btn-ghost text-expense hover:bg-expense-soft",
                      busyAction === "disable" && "is-waiting",
                    )}
                  >
                    {tr(t, "settingsAppLock.disable", "Disable")}
                  </button>
                  {/* HER 82: the state is reported ONCE, on the band this topic hands up. */}
                </div>
              )}

              {message && <Toast kind={message.kind}>{message.text}</Toast>}
              {message?.offer && <SignOutOtherDevicesOffer className="mt-3" />}
            </div>
          </section>

          {/* EVERY PASSKEY THIS ACCOUNT HAS, one row each (#1084) — in the table form the API
            keys use: label-micro-9 column heads, a hairline between rows, a thin cross at the end
            that opens a dialog. She has not drawn this list; the owner's decision of 20 September
            2026 (B) is what the model already holds — device, added, last used — and no name
            column. "This device" is the row whose credential id this browser's lock state holds.
            The list is drawn only while there is something to list: an empty list under the
            "Enable" button would say what the button already says. */}
          {(passkeys.data ?? []).length > 0 && (
            <section className="card overflow-hidden p-0" data-passkeys="">
              <div className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_168px_40px] items-center gap-4 border-b border-border bg-bg-elevated px-[22px] py-[9px]">
                <span className="label-micro-9">
                  {tr(t, "settingsAppLock.passkeys.colDevice", "Passkey")}
                </span>
                <span className="label-micro-9">
                  {tr(t, "settingsAppLock.passkeys.colAdded", "Added")}
                </span>
                <span className="label-micro-9">
                  {tr(t, "settingsAppLock.passkeys.colLastUsed", "Last used")}
                </span>
                <span />
              </div>
              <div className="divide-y divide-border-soft">
                {(passkeys.data ?? []).map((row) => {
                  const own = row.credential_id === ownCredentialId;
                  return (
                    <div
                      key={row.id}
                      data-passkey-row={own ? "this-device" : ""}
                      className="grid grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)_168px_40px] items-center gap-4 px-[22px] py-[11px]"
                    >
                      <span className="flex min-w-0 items-center gap-1.5">
                        <span className="flex min-w-0 flex-col gap-[3px]">
                          {/* THE ONE QUESTION A READER HAS ABOUT A PASSKEY is whether it goes
                            when this device does (her answer of 21 September 2026 on #1084). So
                            the second line — where a key shows its prefix, same place, same
                            size, muted — reads "On several devices" or "Only on this device",
                            from what the authenticator reported at registration. No third
                            state: unknown says nothing. The transports are the authenticator's
                            word, not the reader's, and are not drawn. */}
                          <span className="truncate text-[13px] text-text-primary">
                            {tr(t, "settingsAppLock.passkeys.colDevice", "Passkey")}
                          </span>
                          {(row.device_type === "multi_device" || row.backed_up) && (
                            <span className="truncate text-[11.5px] text-text-muted">
                              {tr(t, "settingsAppLock.passkeys.synced", "On several devices")}
                            </span>
                          )}
                          {row.device_type === "single_device" && !row.backed_up && (
                            <span className="truncate text-[11.5px] text-text-muted">
                              {tr(t, "settingsAppLock.passkeys.single", "Only on this device")}
                            </span>
                          )}
                        </span>
                        {own && (
                          <span className="shrink-0 rounded-full bg-bg-elevated px-2 py-0.5 text-[10.5px] font-semibold text-text-muted">
                            {tr(t, "settingsAppLock.passkeys.thisDevice", "this device")}
                          </span>
                        )}
                      </span>
                      <span className="text-[11.5px] text-text-muted">
                        {formatDateTime(row.created_at)}
                      </span>
                      {/* Her F7 ladder: "just now", hours, days, then the date. */}
                      <span className="text-[11.5px] text-text-muted">
                        {row.last_used_at
                          ? formatRelativeTime(row.last_used_at)
                          : tr(t, "settingsAppLock.passkeys.never", "Never")}
                      </span>
                      <button
                        type="button"
                        onClick={() => void removePasskey(row.id, row.credential_id)}
                        disabled={deletePasskey.isPending}
                        className="justify-self-end text-text-muted transition-colors hover:text-text-primary"
                        title={tr(
                          t,
                          "settingsAppLock.passkeys.deleteTitle",
                          "Delete this passkey?",
                        )}
                        aria-label={tr(
                          t,
                          "settingsAppLock.passkeys.deleteTitle",
                          "Delete this passkey?",
                        )}
                      >
                        <X size={13} strokeWidth={1.95} />
                      </button>
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* HER SECOND BLOCK: what the lock MEANS. It is the one setting on this whole surface
            that is tied to one browser rather than to the install, and that is exactly the kind
            of thing the uitwerking exists to keep on screen. */}
          {working}
          <PasskeyStepUpPanel
            open={busyAction === "enable"}
            onClose={() => setBusyAction(null)}
            onEnrolled={enrolled}
            onFailed={enrolFailed}
          />
          <PasskeyStepUpPanel
            purpose="delete-all"
            open={busyAction === "reset"}
            onClose={() => setBusyAction(null)}
            onEnrolled={deletedAll}
            onFailed={deleteAllFailed}
          />
          <StepUpPanel
            open={stepUpPasskey !== null}
            onClose={() => setStepUpPasskey(null)}
            eyebrow={t("settingsAppLock.title")}
            title={tr(t, "settingsAppLock.passkeys.deleteTitle", "Delete this passkey?")}
            what={t("settingsAppLock.passkeys.deleteStepUp")}
            act={t("common.delete")}
            acting={t("settingsAppLock.deleteAll.deleting")}
            refused={t("settingsAppLock.stepUpRefused")}
            onConfirm={removeStepUpPasskey}
            onFailed={removeFailed}
          />
        </div>
      )}
    </SectionCard>
  );
}
