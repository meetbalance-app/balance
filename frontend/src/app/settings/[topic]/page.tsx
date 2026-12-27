import type { Metadata } from "next";
import { notFound, redirect } from "next/navigation";
import {
  SETTINGS_TOPIC_LIST,
  findSettingsTopic,
  placeForLegacyAnchor,
  topicForLegacyAnchor,
} from "@/components/settings/registry";
import { SettingsTopicPage } from "@/components/settings/settings-topic-page";

export const metadata: Metadata = { title: "Balance — Settings" };

/**
 * One route per registered topic, and the register is the only list there is — the sidebar
 * renders from the same array, so a topic cannot exist in the menu without a page or the
 * other way round.
 */
export function generateStaticParams() {
  return SETTINGS_TOPIC_LIST.map((topic) => ({ topic: topic.id }));
}

/**
 * NO `dynamicParams = false` HERE, and that is a fix rather than an omission.
 *
 * It was set, and it broke navigation between topics in a way nothing reported: opening a topic
 * by URL worked (the server renders it), but clicking any other topic in the sidebar did
 * nothing at all, and from then on NO link in the app navigated either — the router had a
 * pending transition it could never finish.
 *
 * The cause: every route in this app renders inside `AuthGate`, a client boundary, so
 * `/settings/[topic]` is server-rendered on demand (`ƒ` in the build output) and
 * `generateStaticParams` pre-renders nothing. With `dynamicParams` false, Next then refuses
 * every param on the client, so the RSC fetch for the next topic 404s and the navigation
 * silently never lands.
 *
 * The guard that actually matters is below and unaffected: an unregistered topic calls
 * `notFound()` and gets the not-found page.
 */

export default async function SettingsTopicRoute({
  params,
}: {
  // Next 15: dynamic route params are async.
  params: Promise<{ topic: string }>;
}) {
  const { topic } = await params;
  if (!findSettingsTopic(topic)) {
    /* A RETIRED TOPIC'S ADDRESS LANDS WHERE IT WENT (#1820). Investments had a route of its own
       for as long as topics have had routes, so its address lives in bookmarks and history; its
       list stands on Assets & liabilities now. The same table answers the old `#anchor` links, so
       a route and a fragment that meant the same thing still mean the same thing. */
    const moved = topicForLegacyAnchor(topic);
    if (moved) {
      const place = placeForLegacyAnchor(topic);
      redirect(`/settings/${moved}${place ? `#${place}` : ""}`);
    }
    notFound();
  }
  return <SettingsTopicPage topicId={topic} />;
}
