"use client";

import { useCallback, useRef, useState } from "react";

/**
 * "Opslaan wordt nooit uitgeschakeld" — her `paneel.opslaanKnop` and `paneel.bijPoging`, as one
 * mechanism.
 *
 * THE RULE. A panel may not disable its Save button because a field is invalid. Do it, or say
 * what is in the way. A grey button that does not say why is more hostile than one that tells you
 * what is wrong and puts the cursor there — the same reasoning as R14, one level down: the
 * refusal has to be said out loud rather than mimed.
 *
 * WHY BOTH HALVES ARE HERE. Removing `disabled` on its own makes a panel WORSE: a button that
 * does nothing replaces a button that is visibly grey, and the reader learns less than before. So
 * the summary is not a nicety attached to the rule, it is the rule's other half, and shipping one
 * without the other is the failure mode this hook exists to prevent.
 *
 * WHAT IT DOES. `attempt` runs the checks. All of them, every time — not the first that fails:
 * being told about one problem, fixing it, and being told about the next is three round trips
 * where one would do. If any check fails it returns false, the summary becomes readable, and the
 * FIRST failing field takes focus, because "say what is wrong" and "take me there" are the same
 * sentence for someone using a keyboard.
 *
 * WHAT IT DELIBERATELY DOES NOT COVER. `disabled={!dirty}` and `disabled={isPending}` stay. She
 * forbids disabling on VALIDITY; a button that is off because there is nothing to save, or
 * because the request it started is still in flight, is not refusing to explain itself.
 */
export interface AttemptCheck {
  /** True when this field is fine. */
  ok: boolean;
  /** What is wrong with it, in the reader's language — a sentence, never "invalid". */
  message: string;
  /** Focused when this is the first failing check. */
  ref?: React.RefObject<HTMLElement | null>;
}

export function useAttemptSave() {
  const [failures, setFailures] = useState<string[]>([]);
  // Cleared on the next attempt rather than on every keystroke: a summary that vanishes while you
  // are still reading it is worse than one that waits for you to try again.
  const attempted = useRef(false);

  const attempt = useCallback((checks: AttemptCheck[]) => {
    attempted.current = true;
    const bad = checks.filter((c) => !c.ok);
    setFailures(bad.map((c) => c.message));
    if (bad.length === 0) return true;
    bad[0]?.ref?.current?.focus();
    return false;
  }, []);

  /** Wipe the summary — after a successful save, or when the panel closes. */
  const reset = useCallback(() => {
    attempted.current = false;
    setFailures([]);
  }, []);

  return { failures, attempt, reset, attempted: attempted.current };
}
