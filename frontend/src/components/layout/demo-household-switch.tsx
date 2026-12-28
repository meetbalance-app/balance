"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check, ChevronDown, Sparkles } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";

import { HEADER_PANEL_DROP } from "@/components/layout/header-portal";
import { useInstallationRegion } from "@/hooks/queries/region";
import { abortPendingReads, authApi } from "@/lib/api";
import { purgeSignedInData } from "@/lib/auth/sign-out-purge";
import { useT } from "@/lib/i18n/context";
import { useDismissable } from "@/lib/use-dismissable";
import { cn } from "@/lib/utils";

type Household = "nl" | "us";

/**
 * The Demo pill, and the demo's choice of household (#2199): Dutch in euros, American in dollars.
 *
 * The pill opens a menu with both households, the one on screen checked. The visitor names the
 * household; nothing is inferred, because what this read before (the installation's country, to
 * offer "the other one") came out of the cache the previous household left in the browser, and
 * a switch then signed in where the visitor already was and reloaded the same page.
 *
 * THE SWITCH, IN ITS ORDER. The demo frontend sends a visitor's `/api/*` to one household's backend
 * by `?household=` or its cookie (`lib/demo-household.mjs`), and the session one backend gave is no
 * session at the other.
 *   1. Every read in flight is aborted and the queries cancelled: a read that went out under the old
 *      household and came back under the new session answered 401, and the app showed its sign-in.
 *   2. The demo's open sign-in at the other backend, `?household=` routing that one call; its
 *      session replaces the first one in the same cookie.
 *   3. The previous household's figures leave the browser, exactly as at a sign-out
 *      (`purgeSignedInData`): the persisted query cache would otherwise draw the old household on
 *      the new page until each query went stale.
 *   4. The page loads with `?household=`, which writes the household cookie.
 * Should the sign-in fail, the page loads all the same and the demo's sign-in screen is one click.
 *
 * Rendered only where the caller has established the demo (`demo_instance`).
 */
export function DemoHouseholdSwitch({
  load = (url: string) => window.location.assign(url),
}: {
  /** Loads the page; a test hands in its own, since jsdom cannot leave the document. */
  load?: (url: string) => void;
} = {}) {
  const t = useT();
  const queryClient = useQueryClient();
  const { data: region } = useInstallationRegion();
  // The recorded demo on the website has a third household, which is neither of these two
  // (`scripts/static_demo/stand-in.js`): nothing is checked there and both can be chosen.
  const current: Household | null =
    region && !document.documentElement.dataset.recordedHousehold
      ? region.country === "US"
        ? "us"
        : "nl"
      : null;
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const menuRef = useRef<HTMLDivElement>(null);
  // A portal at fixed coordinates, as the language menu beside it: the header row clips.
  const [pos, setPos] = useState<{ top: number; right: number } | null>(null);

  const place = useCallback(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    setPos({ top: r.bottom + HEADER_PANEL_DROP, right: Math.max(8, window.innerWidth - r.right) });
  }, []);

  useEffect(() => {
    if (!open) return;
    place();
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  useDismissable({ open, onClose: () => setOpen(false), inside: [ref, menuRef] });

  async function switchTo(target: Household) {
    setOpen(false);
    if (target === current) return;
    setBusy(true);
    abortPendingReads();
    await queryClient.cancelQueries();
    try {
      await authApi.demoLogin(target);
    } catch {
      // The page below still loads; the sign-in screen covers a failed sign-in.
    }
    await purgeSignedInData(queryClient);
    load(`${process.env.BALANCE_BASE_PATH ?? ""}/?household=${target}`);
  }

  const households: Array<{ id: Household; label: string }> = [
    { id: "nl", label: t("header.demoSwitchToNl") },
    { id: "us", label: t("header.demoSwitchToUs") },
  ];

  return (
    <div className="relative" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        disabled={busy}
        aria-haspopup="menu"
        aria-expanded={open}
        title={t("header.demoBadgeHint")}
        data-testid="demo-household-switch"
        className="pill bg-accent-soft text-accent transition-opacity hover:opacity-80 disabled:opacity-60"
      >
        <Sparkles size={12} />
        {t("header.demoBadge")}
        <ChevronDown size={12} aria-hidden />
      </button>

      {open &&
        pos &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={menuRef}
            role="menu"
            aria-label={t("header.demoSwitchHint")}
            style={{ position: "fixed", top: pos.top, right: pos.right }}
            className="op-overlay z-50 min-w-[190px] max-w-[calc(100vw-1rem)] rounded-card border border-border bg-bg-overlay py-1 shadow-overlay"
          >
            {households.map(({ id, label }) => (
              <button
                key={id}
                type="button"
                role="menuitemradio"
                aria-checked={id === current}
                onClick={() => void switchTo(id)}
                className={cn(
                  "w-full flex items-center justify-between gap-3 px-3 py-1.5 text-sm transition-colors",
                  id === current
                    ? "text-text-primary font-medium"
                    : "text-text-secondary hover:bg-bg-elevated",
                )}
              >
                {label}
                {id === current && <Check size={13} className="text-brand" />}
              </button>
            ))}
          </div>,
          document.body,
        )}
    </div>
  );
}
