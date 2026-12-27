"use client";

import { ChevronDown, Globe, Loader2 } from "lucide-react";

import { useSystemIntegrations } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import type { IntegrationItem, IntegrationStatus } from "@/lib/types";
import { SectionCard } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingRows } from "../settings-row";
import { SettingsWorking } from "../settings-working";
import { SettingsHelp } from "../settings-help";

function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
  vars?: Record<string, string | number>,
): string {
  const value = t(key, vars);
  return value === key ? fallback : value;
}

/**
 * "Available" IS AMBER, NOT GREY — hers. Grey said the same thing as "Off", and these two states
 * are the opposite of each other: one is reachable and waiting, the other is switched off.
 * The tones are the semantic INK tokens (ADR-0017 splits those from the fills).
 */
const STATUS_STYLE: Record<IntegrationStatus, string> = {
  in_use: "bg-income-soft text-income",
  // On, and its last run failed: the Filing switch's own "Not working" (the owner, 24 September
  // 2026: one truth), in the danger ink that line wears.
  failing: "bg-danger-soft text-danger",
  available: "bg-warn-soft text-warn",
  off: "bg-bg-tint text-text-muted",
};

export function IntegrationsSection() {
  const t = useT();
  const { data, isLoading } = useSystemIntegrations();

  /* THE ORDER IS THE CATALOGUE'S — her 104. This file used to carry an order of its own, taken
     from her panel; her ruling is that there is one order, maintained in one place, and the
     catalogue is that place. What neither of us wants is the shape this had before either: sorted
     by status here, so the same page came out in a different order per box depending on whether
     the install has a crypto wallet. */
  const items: IntegrationItem[] = data?.items ?? [];

  /* HOW MUCH OF THE CATALOGUE THIS INSTANCE ACTUALLY USES — her panel 30. Counted over
     `data.items` and not over `items`, which is `[]` while the query is in flight and would
     publish "0 of 0 in use" for a moment; and the denominator is the list's own length, never a
     literal 7, so the sentence does not go stale the day an eighth service is added. */
  useSettingsTopicState(
    data
      ? {
          line: t("settingsIntegrations.stateInUse", {
            used: data.items.filter(
              (entry) => entry.status === "in_use" || entry.status === "failing",
            ).length,
            total: data.items.length,
          }),
        }
      : null,
  );

  const statusLabel = (s: IntegrationStatus): string =>
    s === "in_use"
      ? tr(t, "settingsIntegrations.statusInUse", "Active")
      : s === "failing"
        ? tr(t, "settingsIntegrations.statusFailing", "Not working")
        : s === "available"
          ? tr(t, "settingsIntegrations.statusAvailable", "Available")
          : tr(t, "settingsIntegrations.statusOff", "Off");

  /* The catalogue's `auth` is a backend Literal — "none", "jwt", "api_key" — and it was printed
     raw, so a reader saw the word "jwt" where her drawing says "JWT met je PEM-certificaat". The
     raw value stays as the fallback, so an enum nobody has mapped yet still shows something.

     SPELLED OUT RATHER THAN BUILT FROM THE ENUM. The first version composed the key
     (`"…auth" + capitalise(a)`), which works and is invisible to `check_i18n_key_usage.py` — it
     scans for quoted keys, so all three read as strings nothing renders. A key nothing can be
     seen to render is a key nobody can safely delete. */
  const authLabel = (a: string): string =>
    a === "none"
      ? tr(t, "settingsIntegrations.authNone", "None")
      : a === "jwt"
        ? tr(t, "settingsIntegrations.authJwt", "JWT with your PEM certificate")
        : a === "api_key"
          ? tr(t, "settingsIntegrations.authApiKey", "API key")
          : a === "api_key_optional"
            ? tr(
                t,
                "settingsIntegrations.authApiKeyOptional",
                "Works without a key; a key raises the rate limit",
              )
            : a === "user_configured"
              ? tr(t, "settingsIntegrations.authUserConfigured", "Your own server and login")
              : a === "vapid"
                ? tr(t, "settingsIntegrations.authVapid", "Signed with this server's VAPID key")
                : a;

  const fields = (it: IntegrationItem): [string, string][] => [
    [tr(t, "settingsIntegrations.sends", "Sends"), it.data_sent],
    [tr(t, "settingsIntegrations.when", "When"), it.trigger],
    [tr(t, "settingsIntegrations.hosts", "Host"), it.hosts.join(", ")],
    [
      tr(t, "settingsIntegrations.auth", "Auth"),
      `${authLabel(it.auth)} · ${
        it.optional
          ? tr(t, "settingsIntegrations.optional", "Optional")
          : tr(t, "settingsIntegrations.core", "Required")
      }`,
    ],
  ];

  return (
    <SectionCard
      help={<SettingsHelp topic="integrations" />}
      bare
      icon={Globe}
      title={tr(t, "settingsIntegrations.title", "External services")}
      description={tr(
        t,
        "settingsIntegrations.description",
        "Third-party APIs Balance may contact at runtime — what each is for, what data leaves your server, and whether it is active on this install.",
      )}
    >
      {isLoading ? (
        <p className="flex items-center gap-2 text-sm text-text-muted">
          <Loader2 size={14} className="animate-spin" />
          {tr(t, "settingsIntegrations.loading", "Loading external services...")}
        </p>
      ) : (
        <div className="space-y-4">
          {/* ONE CARD OF HAIRLINE ROWS, hers — seven services each in their own bordered box read
            as seven cards on a page that already has one. */}
          <SettingRows intro>
            {items.map((it) => {
              /* HER TWO ROW SHAPES, AND HER 106 SETTLES THE TEST: does anything of yours go out,
                not what the status says. The block of four lines exists to say what leaves this
                box, so a service that sends nothing of yours has nothing to report there and says
                what it has in one line — while a service that is switched OFF keeps its four
                lines (her 108), because off is a state and not a reason to hide the facts. The
                flag rides on the catalogue entry, so the one place it is maintained decides. */
              const compact = !it.sends_your_data;
              return compact ? (
                <div key={it.key} className="flex flex-wrap items-baseline gap-x-3 gap-y-1 p-5">
                  <span className="text-[13px] text-text-primary">{it.name}</span>
                  <span
                    className={cn("label-micro rounded-full px-2.5 py-1", STATUS_STYLE[it.status])}
                  >
                    {statusLabel(it.status)}
                  </span>
                  {/* THREE CLAUSES, hers: purpose · host · what leaves the box. The third was
                    missing, so the one sentence that makes a one-line row SAFE — "downloads a
                    public daily file, sends nothing" — was the one a reader could not read. It
                    is also the reason these three have one line and the other four have four. */}
                  <span className="min-w-0 text-[11.5px] text-text-muted">
                    {it.purpose} · <span className="font-mono">{it.hosts.join(", ")}</span> ·{" "}
                    {it.data_sent}
                  </span>
                  {/* And the category, which the four-line rows carry in the same place. */}
                  <span className="ml-auto shrink-0 text-[10.5px] text-text-muted">
                    {it.category}
                  </span>
                </div>
              ) : (
                <details key={it.key} className="p-5 [&[open]_.chev]:rotate-180">
                  <summary className="flex cursor-pointer select-none list-none items-center gap-3 marker:content-none">
                    <span className="text-[13px] font-medium text-text-primary">{it.name}</span>
                    <span
                      className={cn(
                        "label-micro rounded-full px-2.5 py-1",
                        STATUS_STYLE[it.status],
                      )}
                    >
                      {statusLabel(it.status)}
                    </span>
                    <span className="ml-auto shrink-0 text-[10.5px] text-text-muted">
                      {it.category}
                    </span>
                    <ChevronDown
                      size={13}
                      className="chev shrink-0 text-text-muted transition-transform"
                    />
                  </summary>
                  {/* ONE PAIR PER LINE, hers. Two pairs to a line put "Sends" and "When" in the
                    same row, so the four facts read as two — and `purpose` is gone from here: her
                    detail rows go straight from the name to the grid, and it only ever repeated
                    what the four lines say at greater length. */}
                  <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] items-baseline gap-x-[14px] gap-y-[5px]">
                    {fields(it).map(([label, value]) => (
                      <div key={label} className="contents">
                        <dt className="label-micro text-text-muted">{label}</dt>
                        <dd className="break-words text-[11.5px] text-text-secondary">{value}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              );
            })}
          </SettingRows>

          {/* HER CLOSING BLOCK, and it is the point of the whole topic: a list of what the app
            calls on its own is only trustworthy if it also says what it deliberately leaves out.
            The kicker is a child rather than `control`, because `control` draws a rule under
            itself and she puts none here. */}
          <SettingsWorking>
            <p className="label-micro text-text-muted">
              {tr(t, "settingsIntegrations.notListedTitle", "What is not on this list, and why")}
            </p>
            <p className="mt-2.5 max-w-[760px] leading-[1.55]">
              {tr(
                t,
                "settingsIntegrations.notListedBody",
                "This list names every server Balance or your browser reaches without you clicking a link. The assistant's AI provider, your browser's push service and your notification channels are one row each, because you or your browser choose the address; what each receives is stated where you switch it on. Not on it: links you open yourself, such as the source code or a place on Google Maps, and the packages that installing and updating fetch from their public registries.",
              )}{" "}
              {/* HER 110: the pointer she drew and we had not built. It names Assistant and
                Notification channels — not Notifications, which is the matrix. */}
              {tr(t, "settingsIntegrations.notListedSee", "See {assistant} and {channels}.", {
                assistant: t("settings.assistant.title"),
                channels: t("settings.notifications.title"),
              })}
            </p>
          </SettingsWorking>
        </div>
      )}
    </SectionCard>
  );
}
