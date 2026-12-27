"use client";

import { useMemo } from "react";
import { WifiOff } from "lucide-react";
import { useOfflineStatus } from "@/hooks/use-offline-status";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  _fallback: string,
  vars?: Record<string, string | number>,
): string {
  return t(key as never, vars as never);
}

export function OfflineIndicator() {
  const t = useT();
  const { online, lastLiveReadAt, staleMinutes } = useOfflineStatus();

  const staleTimeLabel = useMemo(() => {
    if (lastLiveReadAt == null) {
      return null;
    }
    return new Date(lastLiveReadAt).toLocaleTimeString(getActiveBcp47(), {
      hour: "2-digit",
      minute: "2-digit",
    });
  }, [lastLiveReadAt]);

  if (online) return null;

  const staleHint =
    staleMinutes != null
      ? tr(t, "offline.staleHint", "Showing cached read-only data ({minutes} min old).", {
          minutes: staleMinutes,
        })
      : tr(t, "offline.staleHintNoAge", "Showing cached read-only data.");

  return (
    <div
      role="status"
      aria-live="polite"
      className="fixed top-0 left-0 right-0 z-[200] flex items-center justify-center gap-2 py-2 px-4 text-sm font-medium transition-colors duration-[var(--t-vinger)] bg-bg-base text-text-primary border-b border-border"
    >
      <div className="flex flex-col items-center gap-0.5 text-center">
        <span className="flex items-center gap-2">
          <WifiOff size={14} className="flex-shrink-0" />
          {t("offline.banner")}
        </span>
        <span className="text-[11.5px] opacity-80">
          {staleHint}
          {staleTimeLabel ? ` • ${staleTimeLabel}` : ""}
        </span>
      </div>
    </div>
  );
}
