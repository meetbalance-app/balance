"use client";

import { LogOut } from "lucide-react";

import { GhostButton } from "@/components/mobile/mobile-ui";
import { useSignOutOtherDevices } from "@/hooks/queries/sessions";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

/**
 * THE OTHER DEVICES AFTER A SECOND FACTOR CHANGES (#2028, ASVS V7.4.3). A new password ends every
 * other session; a new authenticator app, a passkey added and a passkey deleted end none by
 * themselves — the reader chooses — so the screen that made the change offers it under its note.
 *
 * THE ACT IS "SIGN OUT OTHER DEVICES" (#2123, the owner's decision and the designer's words of
 * 5 October 2026), never Sign out everywhere: that one also signed this device out and took every
 * passkey, the one just added included, and every API key. This device stays signed in and its app
 * lock stays on; a failure ends nothing and says so, and the button stays for another try.
 */
export function SignOutOtherDevicesOffer({
  phone = false,
  className,
}: {
  /** The phone shell's own button; the account panel and the desktop take the ghost button. */
  phone?: boolean;
  className?: string;
}) {
  const t = useT();
  const signOut = useSignOutOtherDevices();
  const act = t("settingsSessions.signOutOthers");
  const press = () => signOut.mutate();

  return (
    <div className={cn("flex flex-col items-start gap-2", className)} data-sign-out-offer="">
      <p role="status" className="text-[11.5px] leading-[1.45] text-text-muted">
        {signOut.isSuccess
          ? t("settingsSessions.othersSignedOut")
          : t("settingsSessions.offerLine")}
      </p>
      {!signOut.isSuccess &&
        (phone ? (
          <GhostButton icon={LogOut} onClick={press} disabled={signOut.isPending}>
            {act}
          </GhostButton>
        ) : (
          <button
            type="button"
            onClick={press}
            disabled={signOut.isPending}
            className={cn("btn-ghost text-sm", signOut.isPending && "is-waiting")}
          >
            {act}
          </button>
        ))}
      {signOut.isError && (
        <p role="alert" className="text-[11.5px] leading-[1.45] text-danger">
          {t("settingsSessions.othersFailed")}
        </p>
      )}
    </div>
  );
}
