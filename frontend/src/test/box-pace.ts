import { configure, getConfig } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";

/**
 * A WAIT READ AT A QUIET BOX'S SPEED (#2703).
 *
 * A `findBy…` waits a second by default. Under the full gate's load (15 to 18 on 16 cores, its other
 * stages running beside the suite) a refusal that renders well within that alone took longer, and
 * three suites went red with nothing wrong. The wait stays the same bound, read at the box's speed
 * now: a fixed piece of work that shares no code with the app is timed on the clock, and the wait
 * grows by as much as that work took longer than on a quiet box; never shorter than the bound itself.
 * Noise only lengthens the work, so the fastest of three timings counts.
 */

/** What `reference()` takes on the 16-core dev box at a load of 10, in ms: 21 to 23 over 32 timings (8 November 2026). */
const QUIET_REFERENCE_MS = 21;

// `@arg`, not `$arg`: a `$` before an interpolation reads as a hand-built currency string to the
// amount-sign check, and this text is no amount.
const TEXT = Array.from(
  { length: 4000 },
  (_, i) => `word${i % 97} "@arg${i % 13}" --flag=${i % 7};`,
).join(" ");
const PATTERN = /"@(\w+)"|--(\w+)=(\d+)|;/g;

/** The fixed work: four rounds of splitting, indexing and matching one text. */
function reference(): number {
  const started = performance.now();
  let found = 0;
  for (let round = 0; round < 4; round += 1) {
    const seen = new Map<string, number[]>();
    TEXT.split(" ").forEach((word, at) => {
      const key = word.replace(/^"|[";]+$/g, "");
      seen.set(key, [...(seen.get(key) ?? []), at]);
    });
    found += seen.size + (TEXT.match(PATTERN)?.length ?? 0);
  }
  if (found === 0) throw new Error("the reference work did nothing");
  return performance.now() - started;
}

/** `ms` at the box's speed now: as much longer as the reference work is, never shorter. */
export function atBoxPace(ms: number): number {
  const took = Math.min(reference(), reference(), reference());
  return Math.round(ms * Math.max(1, took / QUIET_REFERENCE_MS));
}

/** In each test of the `describe` that calls this, every `findBy…` and `waitFor` waits its usual time
 * at the box's speed, measured as the test starts; the usual time comes back after it. */
export function waitAtBoxPaceInEachTest(): void {
  let before = getConfig().asyncUtilTimeout;
  beforeEach(() => {
    before = getConfig().asyncUtilTimeout;
    configure({ asyncUtilTimeout: atBoxPace(before) });
  });
  afterEach(() => configure({ asyncUtilTimeout: before }));
}
