"use client";

import { useT } from "@/lib/i18n/context";
import {
  deleteAllAppLockPasskeys,
  registerAppLockPasskey,
  type AppLockState,
} from "@/lib/security/app-lock";
import { StepUpPanel } from "./step-up-panel";

type Props = {
  open: boolean;
  onClose: () => void;
  onEnrolled: (state: AppLockState) => void;
  onFailed: (error: unknown) => void;
  /** "delete-all" asks the same two things before every passkey of the account goes (#1583);
      `onEnrolled` then reports the lock this browser is left with, which is off. */
  purpose?: "add" | "delete-all";
};

/**
 * ADDING A PASSKEY ASKS FIRST (#1353, the owner's decision of 24 September 2026). A passkey signs
 * in on its own — no password, no code — so an open session alone was enough to add a way in that
 * outlived it. The server now wants the password and the current authenticator code before it
 * hands out a registration, like a new set of recovery codes or a new authenticator.
 *
 * THE RECOVERY CODES' FORM, not a new one: the same panel, the same two fields, the same Category B
 * rule — two credentials typed, so an outside click does not close it. Whether a phone wants its
 * own shape for this is asked of the designer; until she answers, both shells open this. The panel
 * itself is `StepUpPanel` (#1759), which the other acts behind the same two fields open too.
 *
 * THE PANEL RUNS THE REGISTRATION, not its caller. A refused password or code keeps it open with
 * the sentence under the fields, because the reader can put that right here; anything after it —
 * the passkey sheet dismissed, the authenticator failing — closes it and goes to the caller, which
 * already has its own words for both.
 *
 * THE ONE OTHER ACT BEHIND THE SAME TWO FIELDS (#1583): deleting every passkey of the account, on
 * every device. `purpose="delete-all"` says what goes and runs that instead of a registration; the
 * fields, the refusal and the rule that a code works once are this panel's either way.
 */
export function PasskeyStepUpPanel({
  open,
  onClose,
  onEnrolled,
  onFailed,
  purpose = "add",
}: Props) {
  const t = useT();
  const deleteAll = purpose === "delete-all";
  const words = deleteAll
    ? {
        title: t("settingsAppLock.deleteAll.title"),
        what: t("settingsAppLock.deleteAll.what"),
        act: t("settingsAppLock.deleteAll.confirm"),
        acting: t("settingsAppLock.deleteAll.deleting"),
      }
    : {
        title: t("settingsAppLock.stepUpTitle"),
        what: t("settingsAppLock.stepUpWhat"),
        act: t("settingsAppLock.enable"),
        acting: t("settingsAppLock.enabling"),
      };

  return (
    <StepUpPanel
      open={open}
      onClose={onClose}
      eyebrow={t("settingsAppLock.title")}
      {...words}
      refused={t("settingsAppLock.stepUpRefused")}
      onConfirm={async (stepUp) => {
        const state = deleteAll
          ? await deleteAllAppLockPasskeys(stepUp)
          : await registerAppLockPasskey("balance-user", stepUp);
        onEnrolled(state);
      }}
      onFailed={onFailed}
    />
  );
}
