"use client";

import { useCallback, useEffect, useRef, useState } from "react";

/** Her §19, in two numbers. The save is a debounce; the version is a rest. */
const AUTOSAVE_DEBOUNCE_MS = 800;
const VERSION_IDLE_MS = 90_000;

export type ReportSaveStatus =
  /** This report has never been stored. True of a blank canvas, and of nothing else. */
  | { kind: "idle" }
  | { kind: "saving" }
  | { kind: "saved"; at: number }
  | { kind: "failed" }
  | { kind: "offline" };

/**
 * A report that saves itself, and a version that waits for quiet.
 *
 * WHY THE TWO TIMERS ARE NOT ONE. The save is a debounce on the *change* — 800 ms after the last
 * keystroke the config is on the server, because her rule is that there is no moment at which work
 * can be lost. The version is a trailing timer on the *session* — ninety seconds after the last
 * change, so the snapshot holds what the session ENDED on. A leading-edge version would snapshot
 * the first keystroke of an hour's work, which is the one state nobody wants back.
 *
 * OFFLINE IS A STATE, NOT A FAILURE. `Niet bewaard` means the server said no; `Offline` means we
 * never asked. Both keep the change in memory and retry — the difference is what the reader is
 * told, and telling someone their work failed to save because their train went into a tunnel is
 * the kind of lie this project exists to stop.
 */
export function useReportAutosave({
  reportKey,
  signature,
  structural,
  enabled,
  initialSavedAt,
  save,
  closeVersion,
  lost = false,
}: {
  /** Identity of the report on the canvas. Changing it resets every timer and baseline. */
  reportKey: string;
  /** Everything a save persists — see `saveSignature`. */
  signature: string;
  /** Everything a version is about — see `structuralSignature`. */
  structural: string;
  /** False for a report that cannot be saved at all (one of Balance's own, untouched). */
  enabled: boolean;
  /** When the server last stored this report. Null for one that has never been stored. */
  initialSavedAt: number | null;
  save: () => Promise<void>;
  /** Null while the report has never been persisted: there is nothing to snapshot yet. */
  closeVersion: (() => Promise<void>) | null;
  /** True while another window holds the editing lease: the session ended, as leaving ends it. */
  lost?: boolean;
}): {
  status: ReportSaveStatus;
  retry: () => void;
  isUnsaved: (reportKey: string, signature: string) => boolean;
} {
  const [status, setStatus] = useState<ReportSaveStatus>({ kind: "idle" });

  /* The last state we know the SERVER holds. Null until this report has been seen once, which is
     what stops a mount from saving something nobody changed. */
  const savedRef = useRef<{ reportKey: string; signature: string } | null>(null);
  /* The structure of the last CLOSED version, so a text-only session closes nothing. */
  const versionedRef = useRef<string | null>(null);
  const saveRef = useRef(save);
  const closeRef = useRef(closeVersion);
  const structuralRef = useRef(structural);
  saveRef.current = save;
  /* AFTER THE COMMIT, NOT DURING THE RENDER. The leave cleanup below runs when the key changes
     from X to Y, and React runs every cleanup of a commit before any setup of it — so a ref
     written here still holds X's closer and X's LAST structure while the cleanup reads it. Written
     during the render, both were already Y's: leaving X closed a version on Y (measured 13
     September, §19 row 9), and compared X's last structure to its first, so a change younger than
     the ninety seconds never closed at all. */
  useEffect(() => {
    closeRef.current = closeVersion;
    structuralRef.current = structural;
  });

  const runSave = useCallback(async (target: string) => {
    if (typeof navigator !== "undefined" && navigator.onLine === false) {
      setStatus({ kind: "offline" });
      return;
    }
    setStatus({ kind: "saving" });
    try {
      await saveRef.current();
      savedRef.current = { reportKey: savedRef.current?.reportKey ?? "", signature: target };
      setStatus({ kind: "saved", at: Date.now() });
    } catch {
      /* The signature is NOT recorded: the next change — or a retry — tries the same save again. */
      setStatus({ kind: "failed" });
    }
  }, []);

  // A new report on the canvas: adopt its state as the baseline.
  useEffect(() => {
    const previous = savedRef.current;
    savedRef.current = { reportKey, signature };
    versionedRef.current = structural;

    /* THE FIRST SAVE CHANGES THE REPORT'S IDENTITY — creating it on the server swaps a local
       draft id for a persisted one — so without this the line would flash "Bewaard · 14:12" and
       fall straight back to the resting state, at the one moment the reader most needs to see it.
       Identical content under a new id is the same report, so the status stands. */
    if (previous?.signature === signature) return;

    setStatus(initialSavedAt ? { kind: "saved", at: initialSavedAt } : { kind: "idle" });
    // Only the identity resets this. Depending on the signature would re-adopt every keystroke.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [reportKey]);

  // The save.
  useEffect(() => {
    if (!enabled) return;
    const known = savedRef.current;
    if (!known || known.reportKey !== reportKey) return;
    if (known.signature === signature) return;

    const timer = setTimeout(() => {
      void runSave(signature);
    }, AUTOSAVE_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [enabled, reportKey, signature, runSave]);

  // The version. Only after a structural change, and only once the quiet has lasted.
  useEffect(() => {
    if (!enabled || !closeVersion) return;
    if (versionedRef.current === null || versionedRef.current === structural) return;

    const timer = setTimeout(() => {
      const target = structural;
      // A takeover may have closed this structure already; one rest, one version.
      if (versionedRef.current === target) return;
      void closeRef.current?.().then(() => {
        versionedRef.current = target;
      });
    }, VERSION_IDLE_MS);
    return () => clearTimeout(timer);
  }, [enabled, structural, closeVersion]);

  // Leaving the report closes the version too (§19: "bij het verlaten van het rapport").
  useEffect(() => {
    return () => {
      if (versionedRef.current !== null && versionedRef.current !== structuralRef.current) {
        void closeRef.current?.();
      }
    };
  }, [reportKey]);

  // A takeover ends this session too (§19: "of als iemand anders het bewerken overneemt"). Only
  // this window knows whether it changed the structure, so only this window can close it — the
  // taker's cannot, and the server would mint the text-only versions §19 forbids.
  useEffect(() => {
    if (!lost || !enabled) return;
    if (versionedRef.current === null || versionedRef.current === structural) return;
    const target = structural;
    void closeRef.current?.().then(() => {
      versionedRef.current = target;
    });
    // Only the loss fires this; `structural` is read at that moment.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lost]);

  // Back online: try the change that never left.
  useEffect(() => {
    if (typeof window === "undefined") return;
    function onOnline() {
      const known = savedRef.current;
      if (known && known.signature !== signature) void runSave(signature);
    }
    window.addEventListener("online", onOnline);
    return () => window.removeEventListener("online", onOnline);
  }, [signature, runSave]);

  const retry = useCallback(() => {
    void runSave(signature);
  }, [runSave, signature]);

  /* WHETHER THE SERVER HAS NOT STORED THIS STATE OF THIS REPORT YET (#2537). The studio asks before
     it lets the server's copy replace the report on the canvas: a refetch or a PATCH answer that
     lands while a change is unsaved holds the report as it was, and taking it dropped the change —
     and with it the difference that would have sent it. */
  const isUnsaved = useCallback((key: string, current: string) => {
    const known = savedRef.current;
    return known !== null && known.reportKey === key && known.signature !== current;
  }, []);

  return { status, retry, isUnsaved };
}
