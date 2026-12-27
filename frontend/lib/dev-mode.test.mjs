/**
 * Dev has to be asked for (#563).
 *
 * The decision used to be `--dev || NODE_ENV !== "production"`, so dev was the fallback. `npm run
 * start` is `node server.mjs` and declares nothing, which made the command named *start* a dev
 * server — and a Next dev server deletes the dist directory it is pointed at. Without
 * `NEXT_DIST_DIR` that is `.next`, which is what the running service serves from. It is the outage
 * that left the app answering 200 with every asset 400 for four days.
 *
 * THE FIRST ASSERTION IS THE ONE THAT MATTERS, and it is the one the old code failed: an empty
 * environment with no flag is PRODUCTION. Everything else here is the same claim from a different
 * side.
 *
 * #537 repaired the script *named* `dev`. This is the same class one level down: the danger was in
 * the default, not in the name, so the test is written against the default.
 */
import { describe, expect, it } from "vitest";

import { devRequested, nodeEnvFor } from "./dev-mode.mjs";

describe("asking for a dev server", () => {
  it("is not what an empty environment means", () => {
    // `npm run start`: no flag, nothing declared. This returned TRUE before.
    expect(devRequested([])).toBe(false);
    expect(nodeEnvFor([], {})).toBe("production");
  });

  it("is not what a development NODE_ENV means either", () => {
    // A shell that happens to carry NODE_ENV=development must not turn a server into one. It is a
    // statement about the environment, not a request for a different program.
    expect(devRequested([])).toBe(false);
    // …and what was declared is left alone: overruling an operator is its own defect.
    expect(nodeEnvFor([], { NODE_ENV: "development" })).toBeNull();
  });

  it("happens only on the command line", () => {
    expect(devRequested(["node", "server.mjs", "--dev"])).toBe(true);
    // Next sets its own environment in dev; nothing to state here.
    expect(nodeEnvFor(["--dev"], {})).toBeNull();
  });

  it("leaves a declared production environment exactly as it is", () => {
    expect(devRequested(["node", "server.mjs"])).toBe(false);
    expect(nodeEnvFor([], { NODE_ENV: "production" })).toBeNull();
  });

  it("is not triggered by an argument that merely contains the word", () => {
    // `--dev-tools` or a path with "dev" in it is not the flag. Substring matching here would put
    // the dangerous branch back within reach of an accident, which is the whole point.
    expect(devRequested(["--devtools"])).toBe(false);
    expect(devRequested(["/home/dev/server.mjs"])).toBe(false);
  });
});
