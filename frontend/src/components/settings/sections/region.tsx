"use client";

import { useMemo, useState } from "react";
import { MapPin } from "lucide-react";
import {
  useInstallationRegion,
  useRegionOptions,
  useUpdateInstallationRegion,
} from "@/hooks/queries/region";
import { useT } from "@/lib/i18n/context";
import { getActiveLanguageTag } from "@/lib/i18n/runtime";
import { cn } from "@/lib/utils";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { SectionCard, Toast } from "../section-card";
import { useFixedSetting } from "../fixed-setting";
import { SettingRow, SettingRows } from "../settings-row";
import { SettingsHelp } from "../settings-help";

/**
 * THE INSTALLATION'S COUNTRY AND TIME ZONE (#1799) — chosen at the first start, changed here.
 *
 * Two rows and Save, the shape of every settings topic (`sync-settings.tsx`): the country decides
 * the notation (dates, numbers, the first day of the week), the bank connection offered, the price
 * index Insights corrects with and the currency of a new account; the zone is the clock of every
 * day and every scheduled job. The backend refuses what it does not know (422) and moves its jobs
 * onto a new zone at once, so a save needs no restart; every screen draws again in the new
 * notation and refetches what it counted (`useUpdateInstallationRegion`).
 *
 * AND THE BASE CURRENCY (#1851), the currency every total is in: a third row, chosen from the
 * currencies the ECB quotes while the ledger is empty (a new country brings its own unless one is
 * picked here), and one read-only line once the ledger has data, when it can no longer change.
 */
export function RegionSection() {
  const t = useT();
  const { data: region } = useInstallationRegion();
  const { data: options } = useRegionOptions();
  const update = useUpdateInstallationRegion();
  const fixedBy = useFixedSetting();
  const [draft, setDraft] = useState<{ country?: string; timezone?: string; base?: string }>({});
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  const currencyName = useMemo(() => {
    let names: Intl.DisplayNames | null = null;
    try {
      names = new Intl.DisplayNames([getActiveLanguageTag()], { type: "currency" });
    } catch {
      names = null;
    }
    return (code: string) => `${names?.of(code) ?? code} (${code})`;
  }, []);

  const countries = useMemo(() => {
    const tag = getActiveLanguageTag();
    let names: Intl.DisplayNames | null = null;
    try {
      names = new Intl.DisplayNames([tag], { type: "region" });
    } catch {
      names = null;
    }
    return (options?.countries ?? [])
      .map((c) => ({ code: c.code, name: names?.of(c.code) ?? c.code }))
      .sort((a, b) => a.name.localeCompare(b.name, tag));
  }, [options]);

  if (!region || !options) return null;

  // A PLACE THE HOSTING SIDE FIXES (#2331) is drawn read-only; untouched, Save leaves it out.
  const countryFixed = fixedBy("installation_country");
  const zoneFixed = fixedBy("installation_timezone");

  const country = draft.country ?? region.country;
  const timezone = draft.timezone ?? region.timezone;
  // While the ledger is empty a new country brings its own base, unless one is picked here.
  const countryBase = options.countries.find((c) => c.code === country)?.base_currency;
  const base = draft.base ?? (draft.country && countryBase ? countryBase : region.base_currency);
  const dirty =
    country !== region.country ||
    timezone !== region.timezone ||
    (draft.base !== undefined && draft.base !== region.base_currency);
  // A BASE PICKED HERE goes along with a new country even when it is the base held: left out, the
  // new country brings its own (`follow_country` on the backend), and a reader who picked the held
  // base back would end up in the country's.
  const sendBase =
    draft.base !== undefined && (base !== region.base_currency || country !== region.country);

  async function save() {
    setMsg(null);
    try {
      await update.mutateAsync({
        ...(country !== region?.country ? { country } : {}),
        ...(timezone !== region?.timezone ? { timezone } : {}),
        ...(sendBase ? { base_currency: base } : {}),
      });
      setDraft({});
      setMsg({ kind: "ok", text: t("settings.region.saved") });
    } catch (err) {
      // The lists come from the backend, so a refusal (422) is not the reader's to fix.
      console.error("[settings] region save failed", err);
      setMsg({ kind: "error", text: t("common.actionFailed") });
    }
  }

  return (
    <SectionCard
      bare
      icon={MapPin}
      title={t("settings.region.title")}
      description={t("settings.region.description")}
      help={<SettingsHelp topic="region" />}
    >
      <div className="space-y-4">
        <SettingRows intro>
          <SettingRow
            label={t("settings.region.countryLabel")}
            hint={t("settings.region.countryHint")}
            fixed={countryFixed}
            control={
              <Select
                value={country}
                onValueChange={(value) => setDraft((d) => ({ ...d, country: value }))}
                disabled={!!countryFixed}
              >
                <SelectTrigger
                  className="h-9 w-[280px] max-w-full bg-bg-surface text-sm"
                  aria-label={t("settings.region.countryLabel")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="max-h-80">
                  {countries.map((c) => (
                    <SelectItem key={c.code} value={c.code}>
                      {c.name}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            }
          />
          <SettingRow
            label={t("settings.region.timezoneLabel")}
            hint={t("settings.region.timezoneHint")}
            fixed={zoneFixed}
            control={
              <Select
                value={timezone}
                onValueChange={(value) => setDraft((d) => ({ ...d, timezone: value }))}
                disabled={!!zoneFixed}
              >
                <SelectTrigger
                  className="h-9 w-[280px] max-w-full bg-bg-surface text-sm"
                  aria-label={t("settings.region.timezoneLabel")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="max-h-80">
                  {options.timezones.map((zone) => (
                    <SelectItem key={zone} value={zone}>
                      {zone.replaceAll("_", " ")}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            }
          />
          <SettingRow
            label={t("settings.region.baseCurrencyLabel")}
            hint={t(
              region.base_currency_fixed
                ? "settings.region.baseCurrencyFixedHint"
                : "settings.region.baseCurrencyHint",
            )}
            control={
              region.base_currency_fixed ? (
                <span className="text-sm text-text-primary">
                  {currencyName(region.base_currency)}
                </span>
              ) : (
                <Select
                  value={base}
                  onValueChange={(value) => setDraft((d) => ({ ...d, base: value }))}
                >
                  <SelectTrigger
                    className="h-9 w-[280px] max-w-full bg-bg-surface text-sm"
                    aria-label={t("settings.region.baseCurrencyLabel")}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="max-h-80">
                    {options.base_currencies.map((code) => (
                      <SelectItem key={code} value={code}>
                        {currencyName(code)}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              )
            }
          />
        </SettingRows>

        {msg && <Toast kind={msg.kind}>{msg.text}</Toast>}

        <div className="flex justify-end">
          <button
            type="button"
            onClick={save}
            disabled={!dirty || update.isPending}
            className={cn(
              "btn-primary w-full text-sm disabled:opacity-[var(--disabled-opacity)] sm:w-auto",
              update.isPending && "is-waiting",
            )}
          >
            {t("settings.save")}
          </button>
        </div>
      </div>
    </SectionCard>
  );
}
