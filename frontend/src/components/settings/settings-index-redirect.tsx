"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { DEFAULT_SETTINGS_TOPIC, placeForLegacyAnchor, topicForLegacyAnchor } from "./registry";

/**
 * `/settings` has no overview page and does not need one: on the seventeen narrow topics the
 * sidebar is on screen, so the way back would say what the sidebar already says. It sends the
 * reader to the first topic instead — Enable Banking, which is the first task of the whole app.
 *
 * THE HASH HAS TO BE READ HERE, ON THE CLIENT. A fragment is never sent to the server, so
 * `/settings#investments` cannot be resolved by a redirect in `next.config` or by middleware —
 * it only exists in the browser. Those anchors are live in the tree today (the header links
 * `#system`, the ML badge `#categorization`, the assistant panel `#assistant`, the KPI hero
 * `#assets`), so they get mapped before the fallback.
 *
 * `replace`, not `push`: the reader never chose /settings as a destination, and leaving it in the
 * history would make Back bounce them straight through it again.
 */
export function SettingsIndexRedirect() {
  const router = useRouter();

  useEffect(() => {
    const anchor = window.location.hash.slice(1);
    const topic = (anchor && topicForLegacyAnchor(anchor)) || DEFAULT_SETTINGS_TOPIC;
    /* AND SO DOES A PLACE ON THE PAGE (#1820): `#investments` addressed a list, and the holdings
       are rows of the one list on Assets & liabilities now — not a topic, and not a list of their
       own. That list carries the id; it is the page's first card, so the place and the top of the
       page are the same today, and the fragment keeps the old link aimed at the list all the same. */
    const place = anchor ? placeForLegacyAnchor(anchor) : undefined;
    /* THE QUERY TRAVELS WITH THE READER. `/settings?rule_pattern=…#rules-section` is what a
       transaction's "make a rule" wrote until 19 September 2026, and this redirect threw the
       query away on the way to the topic — so the form opened empty, or not at all. */
    router.replace(`/settings/${topic}${window.location.search}${place ? `#${place}` : ""}`);
  }, [router]);

  return null;
}
