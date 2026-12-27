"use client";

import { useEffect, useState } from "react";

import { ApiError } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";

/**
 * THE REQUEST ID, ON A LINE OF ITS OWN under the sentence, with a way to copy it (#2071).
 *
 * The help asks the reader to note it — to report a failure, or to find its line in the activity
 * log — and no screen drew it: the id sat on `ApiError` and only the console read it. It stays OUT
 * of the sentence, the choice of #447: it belongs to whoever is helping, not to the line the reader
 * is reading, so it is drawn quiet and monospaced like `ProviderReason` above it.
 *
 * A COPY THAT SAYS WHETHER IT WORKED. Thirty-odd characters are not for typing over, and where the
 * clipboard API is absent `copyText` can fail; the button then says so instead of nothing.
 *
 * IT DRAWS NOTHING WITHOUT AN ID. A failure that never reached the server, or an answer that named
 * no id, has nothing to quote; an empty line under an error is worse than no line.
 */
export function RequestId({ error, className }: { error: unknown; className?: string }) {
  const t = useT();
  const [copy, setCopy] = useState<"idle" | "copied" | "failed">("idle");

  /* The word for a moment, then the verb again: a timer in an effect, so an unmount mid-moment
     does not set state on a component that is gone. */
  useEffect(() => {
    if (copy === "idle") return;
    const handle = setTimeout(() => setCopy("idle"), copy === "copied" ? 1500 : 1800);
    return () => clearTimeout(handle);
  }, [copy]);

  const id = error instanceof ApiError ? error.requestId?.trim() : undefined;
  if (!id) return null;
  return (
    <p
      className={cn("font-mono text-[10.5px] leading-[1.5] break-words text-text-muted", className)}
    >
      <span className="select-all">{id}</span>{" "}
      {/* Its own name beside another Copy on the same screen, a bank address's (#2114); the
          visible word starts it, so the name still holds what is seen. */}
      <button
        type="button"
        aria-label={copy === "idle" ? t("common.copyRequestId") : undefined}
        onClick={() => void copyText(id).then((ok) => setCopy(ok ? "copied" : "failed"))}
        className={cn(
          "underline decoration-border-strong underline-offset-2 hover:decoration-current",
          "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[color:rgb(var(--focus-ring))]",
        )}
      >
        {copy === "copied"
          ? t("common.copied")
          : copy === "failed"
            ? t("common.copyFailed")
            : t("common.copy")}
      </button>
    </p>
  );
}
