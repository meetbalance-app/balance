"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronLeft, Search } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { useAuth } from "@/lib/auth/context";
import { useAttachmentInbox, useSystemConfig } from "@/hooks/use-api";
import { notFound } from "next/navigation";
import { useBankRoute } from "@/lib/bank-route";
import { useInstallationRegion } from "@/hooks/queries/region";
import { AFTER_PAGE_HEAD, PageHead } from "@/components/ui/page-head";
import { cn } from "@/lib/utils";
import {
  SETTINGS_GROUPS,
  findSettingsTopic,
  isTopicOffered,
  type SettingsTopicId,
} from "./registry";
import { SettingsSidebar } from "./settings-sidebar";
import { SettingsChromeProvider, useSettingsChromeSlot } from "./settings-chrome";
import { TOPIC_COMPONENTS } from "./topic-content";
import { DemoLocked } from "./demo-locked";

/**
 * One settings topic, on its own route. The shell — sidebar, way back, page head — is this
 * file; the topic's own card is the section component, unchanged.
 *
 * The 1300px page width and the side gutters are NOT set here: `auth-gate.tsx` already wraps
 * every route in `max-w-[1300px] mx-auto … px-3 sm:px-6 lg:px-[26px]`. A second copy would
 * spend the 26px gutter twice and shrink the content column by 52px.
 */
export function SettingsTopicPage({ topicId }: { topicId: string }) {
  const t = useT();
  const { status: authStatus } = useAuth();
  const isDemoInstance = authStatus?.demo_instance ?? false;

  const topic = findSettingsTopic(topicId);
  const isWide = topic?.width === "wide";
  /* The sentence that explains this topic goes INTO the first card — her panel 27 — so the shell
     hands it to the chrome rather than drawing it. Null on the wide topic, which has no
     card shell and keep it above the table. `findSettingsTopic` is a lookup, not a hook, so this
     can stand above the ones below. */
  const intro = topic && !isWide ? t(topic.descKey) : null;

  /* Above the early return: every hook in this component must be. */
  const { hostRef, chrome } = useSettingsChromeSlot(intro, topic?.stateWordSpacing ?? null);
  /* The field is in the head and the list it filters is in the sidebar, so the query belongs to
     neither of them. A string, not a node — see `settings-chrome.tsx` for what lifting a NODE
     through state did to the router. */
  const [query, setQuery] = useState("");

  const region = useInstallationRegion();
  const { route } = useBankRoute();
  const systemConfig = useSystemConfig();
  const deployment = systemConfig.data?.deployment;

  // The route already 404s on an unknown topic; this keeps the component total.
  if (!topic) return null;
  /* A topic offered on some installations only is judged once both answers are in: before them,
     the default route would 404 a SimpleFIN installation's page and an unknown deployment would
     show a cloud tenant a self-host screen. In is answered OR refused (`isFetched`): a refused read
     goes back to pending when the topic's own card asks again, so waiting on `isPending` took the
     page away, brought it back and asked once more, without end. */
  const gated = Boolean(topic.selfHostOnly) || topic.offeredOnly === "simplefin";
  if (gated && !(region.isFetched && systemConfig.isFetched)) return null;
  if (!isTopicOffered(topic, route, deployment)) {
    notFound();
  }

  const group = SETTINGS_GROUPS.find((candidate) => candidate.id === topic.group);
  const Section = TOPIC_COMPONENTS[topic.id as SettingsTopicId];

  return (
    <div className="settings-theme-scope relative">
      {/* THE HEAD IS IN THE FULL-WIDTH BAND, LIKE EVERY OTHER SCREEN — her panel 26.
        It sat inside the right-hand column, so the title began at x=375 where Help, Reports and
        the dashboard all begin at x=91: settings was the one screen whose masthead did not line
        up with the wordmark. Measured on the running build at 1440px before the move.

        The accessory slot follows from the same panel. On the nineteen narrow topics it carries
        the search that used to stand at the top of the sidebar — the same place and the same pill
        Help gives its search and Reports its period picker. On the wide one the sidebar is
        folded away, so there is nothing to search: the slot carries whatever action the section
        hands up instead. `PageHead` allows ONE thing there and this is why it can stay one. */}
      {/* THE WAY BACK EXISTS FOR WHEN THE SIDEBAR IS NOT THERE, so it appears only on the wide
        topic, where the sidebar folds away. On the nineteen narrow ones the sidebar is on
        screen and a second "All settings" would say the same thing twice.

        HER PANEL 31b, AND IT REPLACES A LINK THAT WAS TOO LIGHT FOR ITS JOB. It was an 11.5px
        line in the reading ink, standing above the kicker in the head's own top padding — the
        smallest text on a screen where it was the ONLY navigation, and read as a second kicker.
        A 44x44 button on the title's line has the weight the function has, costs no vertical
        space, and gives the head an anchor.

        `mt-[15px]` IS AN OPTICAL CENTRE, not a guess: the eyebrow is 10.5px at normal leading
        (~12.7) plus the 6px gap plus half of a 34px title at 1.05 (~17.9) puts the title's middle
        at ~36.6 from the top of the column, and half of 44 back off that is 14.6. Her drawing sets
        20 against her own 40px title, which is the same sum with her numbers.

        THE TITLE MOVES 60px RIGHT and no longer lines up with the wordmark. Hers, deliberately:
        these three panels are the only ones that carry the button, and she takes the anchor over
        the line. */}
      <PageHead
        eyebrow={
          group
            ? isWide
              ? `${t("settings.allSettings")} · ${t(group.labelKey)}`
              : t(group.labelKey)
            : undefined
        }
        title={t(topic.labelKey)}
        lead={
          isWide ? (
            <Link
              href="/settings"
              aria-label={t("settings.allSettings")}
              className="mt-[15px] grid h-11 w-11 flex-none place-items-center rounded-round border border-border-strong bg-bg-surface text-text-primary transition-colors hover:bg-bg-elevated"
            >
              <ChevronLeft size={17} strokeWidth={2.1} aria-hidden="true" />
            </Link>
          ) : undefined
        }
        action={
          isWide ? (
            <span ref={hostRef} className="contents" />
          ) : (
            /* Hidden with the sidebar it filters: below `lg` there is no list on screen for a
               needle to narrow, and a field that visibly does nothing is worse than no field. */
            <div className="hidden lg:block">
              <SettingsSearch value={query} onChange={setQuery} />
            </div>
          )
        }
      />

      <div className={cn(AFTER_PAGE_HEAD, "flex items-start gap-10")}>
        {isWide ? null : (
          <div className="hidden lg:block">
            <SettingsSidebarWithBadge activeTopicId={topic.id as SettingsTopicId} query={query} />
          </div>
        )}

        <div className={cn("min-w-0 flex-1", !isWide && "max-w-[964px]")}>
          {/* THE ONE SENTENCE THAT SAYS WHAT THIS TOPIC IS — and on nineteen of the twenty it is
            no longer here. Her panel 27 moves it into a tinted band at the top of the first card,
            so the screen carries it once instead of twice; `SettingsIntroBand` draws it there and
            the chrome hands it over.

            THE WIDE TOPIC KEEPS IT HERE, hers as well: Rules has no card shell to put a band in,
            so the sentence stays above the table. Categories and Receipts joined the column on
            18 September 2026 and carry the band like the rest.

            ONE LINE, ALWAYS — the owner's ruling of 17 September 2026, and the designer's §5 the
            same day. Left to wrap, this sentence ran to one, two or three lines depending on the
            topic, and the first card then started at 213, 241 or 268 on a page whose neighbours
            all start at 199.7. `truncate` still pins the line, because a translation can run past
            83 characters where the English does not, and `title` keeps it reachable when it does. */}
          {isWide ? (
            <p
              title={t(topic.descKey)}
              className="mb-[16px] max-w-[900px] truncate text-[19px] leading-[1.45] text-text-secondary"
            >
              {t(topic.descKey)}
            </p>
          ) : null}

          <SettingsChromeProvider value={chrome}>
            {topic.demoLocked && isDemoInstance ? (
              <DemoLocked>
                <Section />
              </DemoLocked>
            ) : (
              <Section />
            )}
          </SettingsChromeProvider>
        </div>
      </div>
    </div>
  );
}

/** The surface's own accessory: the same field Help puts in the same slot, at the same width. */
function SettingsSearch({ value, onChange }: { value: string; onChange: (next: string) => void }) {
  const t = useT();
  return (
    <div className="relative w-[236px]">
      <Search
        size={14}
        aria-hidden="true"
        className="pointer-events-none absolute left-[11px] top-1/2 -translate-y-1/2 text-text-subtle"
      />
      <input
        type="search"
        value={value}
        onChange={(event) => onChange(event.target.value)}
        placeholder={t("settings.searchPlaceholder")}
        aria-label={t("settings.searchPlaceholder")}
        className="head-control w-full rounded-input border border-border bg-bg-surface pl-[32px] pr-[10px] text-[13px] text-text-primary placeholder:text-text-subtle focus:border-border-strong focus:outline-none"
      />
    </div>
  );
}

/** Only the receipt topic carries a count, and only this shell knows how to fetch it. */
function SettingsSidebarWithBadge({
  activeTopicId,
  query,
}: {
  activeTopicId: SettingsTopicId;
  query: string;
}) {
  const { data: inbox } = useAttachmentInbox("unmatched", 150);
  return (
    <SettingsSidebar
      activeTopicId={activeTopicId}
      unmatchedReceipts={inbox?.length}
      query={query}
    />
  );
}
