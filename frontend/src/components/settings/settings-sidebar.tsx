"use client";

import { useMemo } from "react";
import Link from "next/link";
import { useSystemConfig } from "@/hooks/use-api";
import { useBankRoute } from "@/lib/bank-route";
import { useI18n, useT } from "@/lib/i18n/context";
import { MESSAGES } from "@/lib/i18n/messages";
import type { Locale } from "@/lib/i18n/locales";
import { cn } from "@/lib/utils";
import {
  SETTINGS_GROUPS,
  SETTINGS_TOPIC_LIST,
  isTopicOffered,
  type SettingsTopic,
  type SettingsTopicId,
} from "./registry";

/**
 * The settings sidebar. It NAVIGATES — one route per topic — where it used to be a scrollspy
 * over one long page. Both this list and the routes come from `registry.ts`, so a topic cannot
 * appear in one and not the other.
 *
 * The group heading is `label-micro` (10.5px) and not `label-group` (9px), by her duration test
 * of 9 September 2026: a label that stands there permanently is 10.5, one that appears over the
 * work and goes away is 9. A settings sidebar is as permanent as a surface gets.
 */

/** Every string under a message subtree, flattened. */
function collectStrings(node: unknown, into: string[]): void {
  if (typeof node === "string") {
    into.push(node);
    return;
  }
  if (node && typeof node === "object") {
    for (const value of Object.values(node as Record<string, unknown>)) {
      collectStrings(value, into);
    }
  }
}

function subtree(dict: unknown, path: string): unknown {
  return path.split(".").reduce<unknown>((node, part) => {
    if (!node || typeof node !== "object") return undefined;
    return (node as Record<string, unknown>)[part];
  }, dict);
}

/**
 * What a topic can be found by: its own name and the words its surface actually renders.
 *
 * Her ruling of 17 September 2026 — filtering twenty names does not answer the question the
 * field asks. "IBAN" belongs to Rules and "quiet hours" to Channels, and neither word appears
 * in a topic's name. The register carries the namespace, so this costs one walk per locale.
 */
function buildSearchIndex(locale: Locale): Map<string, string> {
  const dict = MESSAGES[locale] ?? MESSAGES.en;
  const index = new Map<string, string>();
  for (const topic of SETTINGS_TOPIC_LIST) {
    const words: string[] = [];
    for (const namespace of topic.searchNamespaces) {
      collectStrings(subtree(dict, namespace), words);
    }
    index.set(topic.id, words.join(" ").toLocaleLowerCase());
  }
  return index;
}

export function SettingsSidebar({
  activeTopicId,
  unmatchedReceipts,
  query,
}: {
  activeTopicId: SettingsTopicId;
  /** Count behind "Receipts"; omitted while unknown rather than drawn as zero. */
  unmatchedReceipts?: number;
  /**
   * What the search field holds. The FIELD is in the page head — her panel 26 — and only the
   * filtering is here, so this column owns no state of its own.
   */
  query: string;
}) {
  const t = useT();
  const { locale } = useI18n();

  // Per locale, not per keystroke: the walk covers twenty subtrees.
  const searchIndex = useMemo(() => buildSearchIndex(locale), [locale]);

  const { route } = useBankRoute();
  const deployment = useSystemConfig().data?.deployment;
  const groups = useMemo(() => {
    const needle = query.trim().toLocaleLowerCase();
    const matches = (topic: SettingsTopic) => {
      if (needle === "") return true;
      if (t(topic.labelKey).toLocaleLowerCase().includes(needle)) return true;
      return (searchIndex.get(topic.id) ?? "").includes(needle);
    };
    return SETTINGS_GROUPS.map((group) => ({
      ...group,
      label: t(group.labelKey),
      topics: SETTINGS_TOPIC_LIST.filter(
        (topic) =>
          topic.group === group.id && isTopicOffered(topic, route, deployment) && matches(topic),
      ),
    })).filter((group) => group.topics.length > 0);
  }, [query, searchIndex, t, route, deployment]);

  const shown = groups.reduce((sum, group) => sum + group.topics.length, 0);

  return (
    <aside className="flex w-[244px] flex-none flex-col gap-4">
      <nav className="flex flex-col gap-1">
        {groups.map((group, index) => (
          <section key={group.id} data-nav-group={group.id} className="flex flex-col gap-1">
            <h3 className={cn("label-micro pl-3", index === 0 ? "mt-0" : "mt-5")}>{group.label}</h3>
            <div className="flex flex-col gap-0.5">
              {group.topics.map((topic) => {
                const isActive = topic.id === activeTopicId;
                const Icon = topic.icon;
                const badge =
                  topic.badge === "receipts-unmatched" && unmatchedReceipts
                    ? unmatchedReceipts
                    : undefined;
                return (
                  <Link
                    key={topic.id}
                    href={`/settings/${topic.id}`}
                    aria-current={isActive ? "page" : undefined}
                    className={cn(
                      "relative flex items-center gap-[11px] rounded-input px-3 py-[7px] text-[13px] text-text-secondary transition-colors hover:bg-bg-elevated/40 hover:text-text-primary",
                      /* `bg-bg-surface`, not `bg-bg-card`. The latter is the shadcn
                         `--background-card`, which dark still holds at `34 33% 8%` = #1B150E —
                         a Cognac Noir espresso, and on the dark settings screen it was the one
                         warm-brown plane left after her panel 34 cooled the fields. The selected
                         item is a small card lifted off the page, so it takes the card's ground:
                         a step up in light, a step down in dark, like every other card in this
                         theme. HER PANEL 34 DOES NOT DRAW THIS ROW — the value is her card's
                         #151A20 because that is the nearest thing she did draw. */
                      isActive && "bg-bg-surface font-medium text-text-primary",
                    )}
                  >
                    {isActive ? (
                      <span
                        aria-hidden="true"
                        className="absolute bottom-1.5 left-1.5 top-1.5 w-px rounded-full bg-border-strong"
                      />
                    ) : null}
                    <Icon size={13} className="shrink-0" />
                    <span className="min-w-0 flex-1 truncate">{t(topic.labelKey)}</span>
                    {badge ? (
                      <span className="shrink-0 rounded-full bg-bg-elevated px-1.5 text-[10.5px] tabular-nums text-text-muted">
                        {badge}
                      </span>
                    ) : null}
                  </Link>
                );
              })}
            </div>
          </section>
        ))}
      </nav>

      <p className="label-micro border-t border-border pl-3 pt-[9px]">
        {t("settings.topicCount", { count: shown })}
      </p>
    </aside>
  );
}
