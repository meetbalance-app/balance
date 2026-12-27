"use client";

import { ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";

/**
 * WHAT THE OTHER SYSTEM ACTUALLY SAID, under the sentence that says what happened.
 *
 * OWNER'S RULING, 5 SEPTEMBER 2026: the real error is always shown. Three records disagreed about
 * this and the ruling settles them — `docs/help/errors.md` promises `sync.provider_error` is
 * "whatever your bank's provider said, passed through unchanged"; `check-raw-error-text.mjs` names
 * "the bank's refusal reason" as one of three repairs that were WRONG to strip; and #654 swept the
 * connect dialog into "the translated sentence, the diagnostic to the console" along with a
 * renderer's stack trace, which is a different animal.
 *
 * BOTH, NOT EITHER. The translated line stays the headline, because a Dutch reader meeting only
 * "Enable Banking API error 401 for /auth" has been handed a puzzle. This draws the provider's own
 * words UNDER it, quieter and monospaced, so it reads as a quotation from somewhere else rather
 * than as a sentence this app wrote. Without it, four causes that need four different actions —
 * a signature the provider rejects, a redirect URL it does not know, a bank that is down, no route
 * out of the house at all — arrive as one identical red line, which is what happened for a week.
 *
 * IT DRAWS NOTHING WITHOUT A REASON. Not every failure is an `ApiError`, and one that never
 * reached the provider carries no sentence worth repeating. A `NOT_MEASURED` line under an error
 * is worse than no line.
 */
export function ProviderReason({ error, className }: { error: unknown; className?: string }) {
  const reason = error instanceof ApiError ? error.message?.trim() : null;
  if (!reason) return null;
  return (
    <p
      className={cn("font-mono text-[10.5px] leading-[1.5] break-words text-text-muted", className)}
    >
      {reason}
    </p>
  );
}
