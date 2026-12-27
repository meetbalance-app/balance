"use client";

import { HelpLink } from "@/components/help/help-link";
import { SETTINGS_TOPIC_HELP, type SettingsTopicId } from "./registry";

/**
 * A topic's way into the section of the help written for it.
 *
 * ONE TABLE, TWENTY CALL SITES. The page and the anchor live in `SETTINGS_TOPIC_HELP`, which is
 * the typed form of what `scripts/check_help_surfaces.py --list` prints; a section names its own
 * topic and nothing else. Writing the pair at each call site is how three of the four marks that
 * existed before came to point at the top of a long page instead of at their own section, and how
 * the fourth came to open a different topic altogether.
 *
 * The `SettingsTopicId` type is what makes the table a build gate: a topic added to the register
 * without a help pair does not compile, which is the same shape as the id -> component map beside
 * the route.
 */
export function SettingsHelp({ topic }: { topic: SettingsTopicId }) {
  const { page, section } = SETTINGS_TOPIC_HELP[topic];
  return <HelpLink page={page} section={section} />;
}
