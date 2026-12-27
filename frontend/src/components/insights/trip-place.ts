import { countryName } from "@/components/questions/question-text";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import type { InsightsTrip } from "@/lib/types";

/** The country a trip went to, in the reader's language: by the server's alpha-2 when it has one.
 *  One spelling for the note under a finding and the label in the chart, so the two never differ. */
export function tripPlace(trip: InsightsTrip): string {
  if (!trip.country2) return countryName(trip.country3);
  try {
    return (
      new Intl.DisplayNames([getActiveBcp47()], { type: "region" }).of(trip.country2) ??
      countryName(trip.country3)
    );
  } catch {
    return countryName(trip.country3);
  }
}
