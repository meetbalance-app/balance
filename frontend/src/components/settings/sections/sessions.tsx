"use client";

import { useState } from "react";
import { MonitorSmartphone } from "lucide-react";

import { useRevokeSession, useSessions } from "@/hooks/use-api";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { StepUpPanel } from "@/components/auth/step-up-panel";
import { HelpLink } from "@/components/help/help-link";
import { authApi } from "@/lib/api";
import { useAuth } from "@/lib/auth/context";
import { disableAppLock } from "@/lib/security/app-lock";
import { useT } from "@/lib/i18n/context";
import { cn, formatDate, formatRelativeTime } from "@/lib/utils";
import { SectionCard, SettingsIntroBand } from "../section-card";
import { SETTINGS_TOPIC_HELP } from "../registry";
import { groupSessions } from "./session-rows";

/**
 * DEVICES AND SESSIONS — #1087 (F36), her answer of 20 September 2026, rebuilt on her build
 * letter of the 21st: A ROW IS A DEVICE, NOT A SIGN-IN.
 *
 * Which devices are signed in, one row each; sign one out; sign out everywhere. Her ruling put
 * "Overal uitloggen" in the account menu for as long as there was no devices list — and said that
 * the day the list came it would get "een beveiligingspaneel in de instellingen", the button would
 * move there, and the account menu would keep a route to it. This is that panel; the header's
 * account group carries the route.
 *
 * WHAT SHE MEASURED ON THE FIRST BUILD, and what each rule here answers: sixty-three rows saying
 * the same unknown thing (every sign-in a row) — sign-ins from one device are a count on ONE row
 * (`session-rows.ts`), and every nameless sign-in falls into one row "Unknown browser"; an
 * address as the second line — the place stands there (local network, unknown network; the
 * address is not in the row); two clocks in one row — one, last seen, on her F7 ladder; this
 * device not to be found — it is the first row, on the tint, with the pill and no sign-out
 * button (the account menu has Sign out); a nameless × for an act that shuts somebody out —
 * the word, "Sign out", with a dialog that names the device; a help mark beside the title —
 * the entrance stands in the foot (one panel, one foot); zebra and a filled column head — hair
 * lines. The count stands under the title as a micro, not floating at the right.
 *
 * "SIGN OUT EVERYWHERE" IS INK, NOT RED (her A6): the danger is stated in the dialog, which says
 * the one thing the reader does not expect — this device too — and after it you land on the
 * sign-in screen.
 */
export function SessionsSection() {
  const t = useT();
  const sessions = useSessions();
  const revoke = useRevokeSession();
  const confirm = useConfirm();
  const { logout } = useAuth();
  const [stepUpOpen, setStepUpOpen] = useState(false);
  const rows = groupSessions(sessions.data ?? []);
  const signIns = sessions.data?.length ?? 0;
  const help = SETTINGS_TOPIC_HELP.sessions;

  async function signOutRow(ids: number[], device: string) {
    const ok = await confirm({
      title: t("settingsSessions.signOutDeviceTitle", { device }),
      message: t("settingsSessions.signOutGroup", { device }),
      confirmLabel: t("settingsSessions.signOut"),
      tone: "danger",
    });
    if (!ok) return;
    for (const id of ids) await revoke.mutateAsync(id);
  }

  /* THE PASSWORD AND THE CODE AFTER THE DIALOG (#1759): the dialog says what goes, the step-up
     panel asks the two factors and signs out everywhere. */
  async function signOutEverywhere() {
    const ok = await confirm({
      title: t("settingsSessions.everywhereTitle"),
      message: t("settingsSessions.everywhereMessage"),
      confirmLabel: t("settingsSessions.everywhere"),
      tone: "danger",
    });
    if (ok) setStepUpOpen(true);
  }

  /* A failure ends nothing (#2016): the panel stays open and says so, and this device signs out
     only after the server's 204 — the lost device is still signed in. */
  function everywhereFailed() {
    return t("settingsSessions.everywhereFailed");
  }

  return (
    <SectionCard
      bare
      icon={MonitorSmartphone}
      title={t("settingsSessions.title")}
      description={t("settingsSessions.description")}
      action={
        /* Her house rule B of 17 September: a settings button row carries words. Ink, not red. */
        <button
          type="button"
          onClick={() => void signOutEverywhere()}
          className="btn-ghost text-sm"
          data-sign-out-everywhere=""
        >
          {t("settingsSessions.everywhere")}
        </button>
      }
    >
      <section className="card overflow-hidden p-0" data-sessions="">
        <SettingsIntroBand />
        {/* The count under the title, as a micro — where it belongs, not floating at the right. */}
        {!sessions.isLoading && rows.length > 0 && (
          <p className="label-micro px-[22px] pt-[14px] text-text-subtle" data-sessions-count="">
            {t("settingsSessions.devicesCount", { count: rows.length })}
            {" · "}
            {t("settingsSessions.signInsCount", { count: signIns })}
          </p>
        )}
        <div className="grid grid-cols-[minmax(0,1.4fr)_168px_88px] items-center gap-4 border-b border-border px-[22px] py-[9px]">
          <span className="label-micro-9">{t("settingsSessions.colDevice")}</span>
          <span className="label-micro-9">{t("settingsSessions.colLastSeen")}</span>
          <span />
        </div>

        {sessions.isLoading ? (
          <div className="space-y-2 p-5">
            {[0, 1].map((i) => (
              <div key={i} className="skeleton h-10 w-full" />
            ))}
          </div>
        ) : (
          /* No empty state: this device is always here, so there is nothing to draw for none. */
          <div className="divide-y divide-border-soft">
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
                  data-sign-ins={row.ids.length}
                  title={row.userAgent ?? undefined}
                  className={cn(
                    "grid grid-cols-[minmax(0,1.4fr)_168px_88px] items-center gap-4 px-[22px] py-[11px]",
                    row.current && "bg-bg-tint",
                  )}
                >
                  <span className="flex min-w-0 items-center gap-1.5">
                    <span className="flex min-w-0 flex-col gap-[3px]">
                      <span className="truncate text-[13px] text-text-primary">{name}</span>
                      {/* The place and the count under the name, muted: what the browser knows,
                          and not the address, which is no name. This device says since when. */}
                      <span className="truncate text-[11.5px] text-text-muted">
                        {place}
                        {" · "}
                        {row.current
                          ? t("settingsSessions.sinceDate", { date: formatDate(row.since) })
                          : t("settingsSessions.signInsCount", { count: row.ids.length })}
                      </span>
                    </span>
                    {row.current && (
                      <span className="shrink-0 rounded-full bg-income-soft px-2 py-0.5 text-[10.5px] font-semibold text-income">
                        {t("settingsSessions.thisDevice")}
                      </span>
                    )}
                  </span>
                  {/* One clock per row, her F7 ladder: "just now", hours, days, then the date. */}
                  <span className="text-[11.5px] text-text-muted">
                    {formatRelativeTime(row.lastSeen)}
                  </span>
                  {/* An act that shuts somebody out carries its word. Not on this device's row:
                      the account menu has Sign out for that. */}
                  {row.current ? (
                    <span />
                  ) : (
                    <button
                      type="button"
                      onClick={() => void signOutRow(row.ids, name)}
                      disabled={revoke.isPending}
                      className="justify-self-end text-[11.5px] font-semibold text-text-muted transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
                    >
                      {t("settingsSessions.signOut")}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
        {/* One panel, one foot: the one line of explanation and the way into the help. */}
        <p className="border-t border-border px-[22px] py-[12px] text-[11.5px] leading-[1.45] text-text-muted">
          {t("settingsSessions.footLine")}{" "}
          <HelpLink
            inline
            page={help.page}
            section={help.section}
            label={t("settingsSessions.whatIsASession")}
          />
        </p>
      </section>
      <StepUpPanel
        open={stepUpOpen}
        onClose={() => setStepUpOpen(false)}
        eyebrow={t("settingsSessions.title")}
        title={t("settingsSessions.everywhereTitle")}
        what={t("settingsSessions.everywhereStepUp")}
        act={t("settingsSessions.everywhere")}
        acting={t("settingsSessions.everywhereSigningOut")}
        onConfirm={async ({ currentPassword, totpCode }) => {
          await authApi.logoutAll(currentPassword, totpCode);
          // Every passkey went with it, this browser's too, so its app lock goes off (#2103).
          disableAppLock();
          setStepUpOpen(false);
          await logout({ endedOnServer: true });
        }}
        onFailed={everywhereFailed}
      />
    </SectionCard>
  );
}
