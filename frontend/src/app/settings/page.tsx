import type { Metadata } from "next";
import { SettingsIndexRedirect } from "@/components/settings/settings-index-redirect";

export const metadata: Metadata = { title: "Balance — Settings" };

/**
 * The settings index is a doorway, not a page (ADR-0022). Every topic has its own route now, and
 * the sidebar is the index — so this resolves an old `#anchor` if there is one and otherwise
 * opens the first topic.
 *
 * `settings-page.tsx` still exists and still renders the whole old single page; nothing routes to
 * it any more. It goes away in the last step of the rebuild, together with the three tab wrappers,
 * so that the twenty topics can be moved over one at a time with a working surface throughout.
 */
export default function Page() {
  return <SettingsIndexRedirect />;
}
