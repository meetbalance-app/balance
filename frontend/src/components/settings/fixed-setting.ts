"use client";

import { useSystemConfig } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { SystemConfig } from "@/lib/types";

/**
 * A SETTING THE HOSTING SIDE FIXES (#2331). On a cloud tenant `GET /system/config` names the
 * settings `BALANCE_FIXED_SETTINGS` fixes, and the server refuses a save of one with 403; the
 * screen draws such a field read-only with the operator's line instead of offering a save that
 * fails.
 * Returns that line when any of the fields is fixed, `undefined` when the customer sets them.
 */
type FixedBy = (...fields: Array<FixedName>) => string | undefined;
/** The config fields, and the two place keys the region screen saves (`PUT /region`). */
type FixedName = keyof SystemConfig | "installation_country" | "installation_timezone";

export function useFixedSetting(): FixedBy {
  const fixed = useSystemConfig().data?.fixed_settings ?? [];
  const t = useT();
  return (...fields) =>
    fields.some((field) => fixed.includes(field))
      ? t("settings.trustedProxies.setByOperatorTitle")
      : undefined;
}
