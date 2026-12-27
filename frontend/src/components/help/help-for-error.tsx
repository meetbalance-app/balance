"use client";

import Link from "next/link";

import { HELP_UI } from "@/components/help/help-ui";
import { ApiError } from "@/lib/api";
import { helpForErrorCode } from "@/lib/help/catalogue";
import { cn } from "@/lib/utils";

/**
 * A way out of an error message, when there is one to give.
 *
 * IT DRAWS NOTHING UNLESS IT CAN HELP. Not every failure is an `ApiError`, not every `ApiError`
 * carries a structured code, and not every code has a section written for it yet — so the common
 * case is that this renders null. That is the whole design: a link that lands on a page with no
 * matching section answers a question the reader did not ask and leaves theirs standing, which is
 * worse than the error alone.
 *
 * WHY IT TAKES `unknown`. Every caller has a `catch (err)` and none of them should have to know
 * what shape it is before deciding whether to offer help. The narrowing lives here, once.
 *
 * `scripts/check_help_ids.py` holds the other end of the contract: a code the backend can raise
 * with no section on the errors page fails the build, and a section naming a code nobody raises
 * fails it too. So a null here means a page still being written, never a page forgotten.
 */
export function HelpForError({ error, className }: { error: unknown; className?: string }) {
  const href = helpForErrorCode(error instanceof ApiError ? error.code : undefined);
  if (!href) return null;
  return (
    <Link
      href={href}
      className={cn(
        "text-[13px] font-medium text-accent-text underline decoration-border-strong underline-offset-2 hover:decoration-current",
        "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
        className,
      )}
    >
      {HELP_UI.whatThisMeans}
    </Link>
  );
}
