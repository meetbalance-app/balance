"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, api } from "@/lib/api";

/** A third of the server's lease, so a slow frame never drops it. */
const HEARTBEAT_MS = 15_000;

/**
 * The soft lock, on the client — her §19.
 *
 * ONE EDITS, THE REST WATCH. The watcher's report goes on moving; what they lose is the ability to
 * change it, and one button gets it back. "Overnemen kost niets, want er is geen onbewaard werk."
 *
 * THE HOLDER IS A SESSION, not a person. Balance signs in as one account, so two people in a
 * household are two windows rather than two users — and the line therefore says the report is being
 * edited elsewhere rather than naming somebody the app has no name for.
 */
export function useReportLease(templateId: string | null): {
  isEditor: boolean;
  isWatching: boolean;
  takeOver: () => void;
} {
  const holderRef = useRef<string>("");
  if (!holderRef.current) {
    /* One id per window, stable across re-renders and never persisted: a lease that survived a
       reload would keep a closed window holding the report. */
    holderRef.current = `w${Math.random().toString(36).slice(2, 10)}`;
  }

  const [isEditor, setIsEditor] = useState(true);
  const [held, setHeld] = useState(false);
  /**
   * A REPORT THAT NO LONGER EXISTS IS NOT A REPORT WHOSE LEASE FAILED.
   *
   * Measured on 3 September, driving the shelf's own delete: after a saved report is removed the
   * heartbeat kept posting to `/reports/templates/<gone>/lease` every fifteen seconds, forever. Ten
   * deleted at once gave nineteen 404s in the console before the run ended — and the run ended, so
   * nobody knows what a window left open overnight would have come to.
   *
   * IT IS A REF AND NOT STATE on purpose: the interval closes over `beat`, and the point is to
   * stop the beat that is already scheduled rather than to re-render anything.
   */
  const goneRef = useRef(false);

  const beat = useCallback(
    async (takeover = false) => {
      if (!templateId || goneRef.current) return;
      try {
        const lease = await api.reports.claimTemplateLease(templateId, {
          holder: holderRef.current,
          takeover,
        });
        setIsEditor(lease.is_you);
        setHeld(Boolean(lease.holder));
      } catch (error) {
        /* GONE MEANS STOP. Everything else keeps beating: a lease that cannot be REACHED is not a
           lock — the report saves itself, and refusing to edit because a heartbeat failed would
           cost work to protect against a collision that may not exist. */
        if (error instanceof ApiError && error.status === 404) goneRef.current = true;
        setIsEditor(true);
      }
    },
    [templateId],
  );

  useEffect(() => {
    if (!templateId) return;
    /* A NEW REPORT IS NOT THE OLD ONE. Without this a reader who deleted one report and opened
       another would carry the "gone" verdict onto it and hold no lease at all. */
    goneRef.current = false;
    void beat();
    const timer = setInterval(() => void beat(), HEARTBEAT_MS);
    return () => {
      clearInterval(timer);
      /* Leaving frees it at once, so the next window does not wait out the lease — unless the
         report is gone, in which case releasing it is one more 404 about the same absence. */
      if (!goneRef.current) {
        void api.reports
          .claimTemplateLease(templateId, { holder: holderRef.current, release: true })
          .catch(() => {});
      }
    };
  }, [templateId, beat]);

  return {
    isEditor,
    isWatching: held && !isEditor,
    takeOver: () => void beat(true),
  };
}
