/**
 * A design gate with nothing to read on this box says NOT RUN, and the runner lists it as that —
 * neither a pass nor a failure (#1592). CI runs `design:check` since that issue, and a runner has
 * neither `harness/design/local.config.json` nor her SPEC: `bronnen.mjs` crashed there, and
 * `check-verboden.mjs` printed SKIPPED and was counted as PASS.
 *
 * Every case runs in a scratch tree: stub gates for the runner, a copy of the real gate for the
 * two that read her delivery — which is how a copy sits where her files are not, on any box.
 */
import { spawnSync } from "node:child_process";
import {
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  readFileSync,
  realpathSync,
  rmSync,
  writeFileSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import { afterEach, describe, expect, it } from "vitest";

const HERE = dirname(fileURLToPath(import.meta.url));
const HARNESS = join(HERE, "..", "harness", "design");
const GATES = [
  ...readFileSync(join(HERE, "design-check.mjs"), "utf8").matchAll(/script: "([^"]+)"/g),
].map((m) => m[1]);

const scratch = [];
afterEach(() => {
  for (const dir of scratch.splice(0)) rmSync(dir, { recursive: true, force: true });
});

/** A scratch `frontend/scripts` beside an empty `frontend/harness/design`; returns the first. */
function scratchScripts() {
  const root = realpathSync(mkdtempSync(join(tmpdir(), "design-check-")));
  scratch.push(root);
  mkdirSync(join(root, "frontend", "scripts"), { recursive: true });
  mkdirSync(join(root, "frontend", "harness", "design"), { recursive: true });
  return join(root, "frontend", "scripts");
}

const node = (script) => spawnSync(process.execPath, [script], { encoding: "utf8" });

/** design-check.mjs over stub gates, each exiting with the code given for it, 0 otherwise. */
function designCheck(codes) {
  const scripts = scratchScripts();
  copyFileSync(join(HERE, "design-check.mjs"), join(scripts, "design-check.mjs"));
  for (const gate of GATES) {
    const code = codes[gate] ?? 0;
    const said = code === 66 ? 'console.log("NOT RUN — nothing to read here");\n' : "";
    writeFileSync(join(scripts, gate), `${said}process.exit(${code});\n`);
  }
  return node(join(scripts, "design-check.mjs"));
}

describe("design-check over a gate with nothing to read", () => {
  it("lists it as NOT RUN and passes the run on the gates that measured", () => {
    const run = designCheck({ "../harness/design/bronnen.mjs": 66 });
    expect(run.status).toBe(0);
    expect(run.stdout).toMatch(/NOT RUN\s+\.\.\/harness\/design\/bronnen\.mjs/);
    expect(run.stdout).toContain(`${GATES.length - 1}/${GATES.length} gate(s) passed, 1 NOT RUN`);
  });

  it("still fails the run on a gate that says no", () => {
    const run = designCheck({
      "check-amount-sign.mjs": 1,
      "../harness/design/bronnen.mjs": 66,
    });
    expect(run.status).toBe(1);
    expect(run.stdout).toMatch(/FAIL\s+check-amount-sign\.mjs/);
  });
});

describe("the two gates that read her delivery, on a box without it", () => {
  it("bronnen.mjs says NOT RUN instead of crashing on a missing local.config.json", () => {
    const harness = join(scratchScripts(), "..", "harness", "design");
    for (const file of ["bronnen.mjs", "config.mjs"]) {
      copyFileSync(join(HARNESS, file), join(harness, file));
    }
    const run = node(join(harness, "bronnen.mjs"));
    expect(run.status).toBe(66);
    expect(run.stdout).toMatch(/^NOT RUN — /m);
  });

  it("check-verboden.mjs says NOT RUN instead of passing without her SPEC", () => {
    const scripts = scratchScripts();
    copyFileSync(join(HERE, "check-verboden.mjs"), join(scripts, "check-verboden.mjs"));
    const run = node(join(scripts, "check-verboden.mjs"));
    expect(run.status).toBe(66);
    expect(run.stdout).toMatch(/^NOT RUN — /m);
  });
});
