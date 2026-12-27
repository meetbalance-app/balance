"use client";

import { useEffect, useState } from "react";
import { coveredAccounts } from "@/components/reports/builder/cover-scope";
import { pagesOf } from "@/components/reports/builder/report-paper";
import { ReportPrintDocument } from "@/components/reports/builder/report-print-document";
import { warningsByWidget } from "@/components/reports/builder/widget-warnings";
import { useI18n } from "@/lib/i18n/context";
import { isLocale, type Locale } from "@/lib/i18n/locales";
import { AVAILABLE_LOCALES } from "@/lib/i18n/messages";
import { formatDateTime, utcStamp } from "@/lib/utils";
import { getInstallationRegion, setInstallationRegion } from "@/lib/installation-region";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

export interface RenderTemplatePayload {
  config: ReportTemplateConfig;
  resolved_widgets: ReportResolvedWidget[];
  template_name: string;
  template_description: string;
  from_date: string;
  to_date: string;
  generated_at: string | null;
  /** The zone the report is dated in (#1800): this page prints in a headless browser whose clock
   *  is the server's. Optional so a render session stashed by an older backend still opens. */
  time_zone?: string;
  /** The installation's country, whose notation the report is written in (#1799), and whether it
   *  was ever chosen. Optional so a render session stashed by an older backend still opens. */
  country?: string;
  country_chosen?: boolean;
  /** ISO 4217: the base every money cell is written in (#1928); its decimals are the page's own
   *  table's (`lib/money.ts`). Absent from an older backend's session, which reads as the euro. */
  base_currency?: string;
  locale: string;
  /** Optional so a render session stashed by an older backend still opens. */
  fx_estimate_currencies?: string[];
  /** Held currencies whose rate is out of date (#2008), for the footer beside the line above. */
  fx_stale_currencies?: string[];
  /** Her section 23: whether the report's own filter narrowed every figure (ids present). */
  filtered?: boolean;
  /** The names the filter left out, in config order — the page may fetch nothing of its own. */
  excluded_names?: string[];
  /** The planner's per-block reasons, `(widget_id=…)` at the end of each (#788 rule 65).
   *  Optional so a render session stashed by an older backend still opens. */
  warnings?: string[];
}

// Clean screen environment for the headless render (mirrors the setContent path's overrides):
// the SPA pins body position:fixed+overflow:hidden, which would clip below-fold widgets so
// recharts never sizes and the readiness gate times out. Un-pin it and constrain the report
// to the A4 content width so charts render at scale 1.
const SCREEN_OVERRIDES = `
html, body { position: static !important; overflow: visible !important; height: auto !important; min-height: 0 !important; max-height: none !important; inset: auto !important; margin: 0; padding: 0; background: #ffffff; }
#balance-screen-root { padding: 0; }
#balance-screen-root #report-builder-print-target { width: 688px !important; max-width: 688px !important; margin: 0 auto !important; background: #fff !important; border-radius: 0 !important; box-shadow: none !important; padding: 0 !important; }
#balance-screen-root .report-page-cover { display: none !important; }
#balance-screen-root .report-drilldown-panel, #balance-screen-root [role="tooltip"], #balance-screen-root .recharts-tooltip-wrapper { display: none !important; }
#balance-screen-root * { animation: none !important; transition: none !important; }
/* Hide app-shell overlays that leak in from the full layout (the offline/connection toast
   fires because the egress lock-down flickers the page offline→online). The report itself
   uses no role="status", so this never hides report content. */
body [role="status"] { display: none !important; }
#balance-screen-root [role="status"] { display: revert !important; }
`;

function adoptPayloadRegion(payload: RenderTemplatePayload): true {
  if (payload.country) {
    const current = getInstallationRegion();
    setInstallationRegion({
      ...current,
      country: payload.country,
      timeZone: payload.time_zone ?? current.timeZone,
      chosen: payload.country_chosen ?? true,
      baseCurrency: payload.base_currency ?? current.baseCurrency,
    });
  }
  return true;
}

export function ReportTemplatePrint({ payload }: { payload: RenderTemplatePayload }) {
  const { locale, setLocale, t } = useI18n();

  // The report must render in the subscriber's language (payload.locale), not the provider's
  // default `en`. Resolve the requested locale to an available one, then switch the provider to
  // it. This localizes all report content AND the cover/TOC chrome labels (data-attributes the
  // finisher scrapes), plus number/currency formatting via the synced runtime locale.
  const requested = (payload.locale || "en").slice(0, 2).toLowerCase();
  const target: Locale =
    isLocale(requested) && AVAILABLE_LOCALES.includes(requested) ? requested : "en";

  useEffect(() => {
    if (locale !== target) setLocale(target);
  }, [locale, target, setLocale]);

  /* THE INSTALLATION'S COUNTRY, ZONE AND BASE (#1799, #1928): this headless page has no session and
     no mirror, so the report's notation, day and currency come with the payload, like its language
     — taken once, before the first frame, the way the provider sets the runtime locale before its
     children render. */
  useState(() => adoptPayloadRegion(payload));

  // Hold the print target out of the DOM until the requested locale dictionary is active, so the
  // headless finisher's readiness gate (which waits for #report-builder-print-target) never
  // captures a transient English frame before the switch completes.
  const ready = locale === target;

  /* WHAT THE CANVAS SAYS ABOUT THE WHOLE REPORT, said here too — her section 23 (one line on
     page 1, one word in every footer) and her accounts line (section 4, 4 September: with a
     cover the line is on the cover). Measured 13 September: a scheduled send of a filtered report
     arrived with every figure narrowed and nothing saying so. The document is the shared
     `ReportPrintDocument`, so the three facts ride in its children slot, hidden on screen, and
     the finisher reads them off the DOM the way it reads the cover's own words. */
  const filterLine = (payload.excluded_names ?? [])
    .map((name) => t("reports.builderUi.filter.without", { name }))
    .join(" · ");
  const accounts = coveredAccounts(payload.resolved_widgets);
  const paper = payload.config.paper ?? "a4";

  return (
    <>
      <style dangerouslySetInnerHTML={{ __html: SCREEN_OVERRIDES }} />
      {/* PAPER AND COVER TRAVEL WITH THE REPORT (her §4, §13; `config.paper`, `config.cover`).
          The finisher reads both off the nearest carrier above the print target, so a scheduled
          send of a Letter report goes out on Letter — until 14 September it went out on A4 with
          a cover, whatever the reader had chosen. Absent is A4. An unanswered cover follows her
          rule the way the canvas does — "vanaf drie gecomponeerde pagina's" — counted with the
          same `pagesOf` over the same config, so a one-page report mailed without a choice goes
          out without the cover the canvas never showed it (#1136; until 21 September the route
          stamped `on` whenever the choice was missing). */}
      <main
        id="balance-screen-root"
        data-report-paper={paper}
        data-report-cover={
          (payload.config.cover ?? pagesOf(payload.config, paper).length >= 3) ? "on" : "off"
        }
      >
        {ready && (
          <ReportPrintDocument
            config={payload.config}
            resolvedWidgets={payload.resolved_widgets}
            templateName={payload.template_name}
            templateDescription={payload.template_description}
            fromDate={payload.from_date}
            toDate={payload.to_date}
            generatedAt={
              payload.generated_at
                ? formatDateTime(utcStamp(payload.generated_at), payload.time_zone)
                : null
            }
            fxEstimateCurrencies={payload.fx_estimate_currencies ?? []}
            warningsByWidgetId={warningsByWidget(payload.warnings ?? [])}
          >
            {filterLine ? (
              <p className="report-cover-filter" hidden>
                {t("reports.builderUi.filter.paperLine")} {filterLine}
              </p>
            ) : null}
            {payload.filtered ? (
              <p className="report-cover-filtered" hidden>
                {t("reports.builderUi.paper.filtered")}
              </p>
            ) : null}
            {(payload.fx_stale_currencies ?? []).length > 0 ? (
              <p className="report-cover-fx-stale" hidden data-label={t("currency.staleRate")}>
                {(payload.fx_stale_currencies ?? []).join(", ")}
              </p>
            ) : null}
            {accounts ? (
              <p
                className="report-cover-accounts"
                hidden
                data-label={t("reports.builderUi.paper.coverAccounts")}
              >
                {accounts.join(" · ")}
              </p>
            ) : null}
          </ReportPrintDocument>
        )}
      </main>
    </>
  );
}
