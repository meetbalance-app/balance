"use client";

import { useEffect } from "react";

import { useAuth } from "@/lib/auth/context";
import { adoptInstallationRegion, useInstallationRegion } from "@/hooks/queries/region";

/**
 * Fetch the installation's country and timezone once signed in, and hand them to the formatters
 * (#1799). RENDERS NOTHING and blocks nothing: the first frame is painted from the mirror
 * (`lib/installation-region.ts`), and this corrects it a moment later when the installation is not
 * where the mirror thought — every reader of `t` redraws then (`i18n/context.tsx`). It waits for
 * the session for the same reason `ReaderPreferenceSync` does: before it the read is refused.
 */
export function InstallationRegionSync() {
  const { status, loading } = useAuth();
  const { data } = useInstallationRegion(!loading && Boolean(status?.authenticated));

  useEffect(() => {
    if (data) adoptInstallationRegion(data);
  }, [data]);

  return null;
}
