/**
 * Starting a bank renewal, once, for every surface that offers one.
 *
 * THREE COPIES OF THIS EXISTED — the settings screen, the phone's bank list, and (in a weaker
 * form) the accounts panel, which did not renew at all but re-opened the "add a bank" dialog and
 * let the reader pick their own bank out of a list again. They drifted exactly as three copies do:
 * two saved a pending-connect marker and one did not, two mapped `sync.redirect_url_outdated` to
 * its own sentence and one showed nothing, and the panel's version could not tell a refusal from a
 * dialog that had simply opened.
 *
 * THE BLANK TAB IS OPENED SYNCHRONOUSLY, inside the click, before anything is awaited. iOS Safari
 * closes a tab opened after an await — it is no longer attributable to the gesture — and the URL is
 * filled in once the backend answers. It also means `window.close()` works on the callback page,
 * because the tab was opened by a script, in or out of PWA mode.
 */

import { ApiError, api } from "@/lib/api";

/** Why a renewal did not start. `outdated` is the one worth its own sentence. */
type ReconnectFailure = "outdated" | "failed";

export type ReconnectResult =
  { ok: true } | { ok: false; reason: ReconnectFailure; error: unknown };

export async function startBankReconnect(params: {
  aspspName: string | null | undefined;
  aspspCountry?: string | null;
  psuType?: string | null;
}): Promise<ReconnectResult> {
  const { aspspName } = params;
  if (!aspspName) return { ok: false, reason: "failed", error: new Error("no bank named") };

  const country = params.aspspCountry ?? "NL";
  const psuType = params.psuType ?? "personal";
  const win = typeof window !== "undefined" ? window.open("about:blank", "_blank") : null;

  try {
    const { auth_url } = await api.sync.connect(aspspName, country, false, psuType);
    try {
      localStorage.setItem(
        "balance_pending_connect",
        JSON.stringify({ aspsp: aspspName, country, psuType, startedAt: Date.now() }),
      );
    } catch {
      // localStorage unavailable (private window, blocked site data) — not critical, and the
      // renewal itself does not depend on it.
    }
    if (win) {
      win.location.href = auth_url;
    } else {
      window.location.href = auth_url;
    }
    return { ok: true };
  } catch (error) {
    win?.close();
    const reason: ReconnectFailure =
      error instanceof ApiError && error.code === "sync.redirect_url_outdated"
        ? "outdated"
        : "failed";
    return { ok: false, reason, error };
  }
}
