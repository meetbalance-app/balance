/**
 * Configuration + the asserts that keep this harness honest.
 *
 * Paths to the delivered design and the address of the review instance are deliberately NOT
 * hardcoded: they live outside the public tree, and `scripts/check_public_tree.py` rejects both
 * private/* paths and RFC-1918 literals in committed files. Put this box's values in
 * `local.config.json` (gitignored) — see `local.config.example.json`.
 */
import { readFileSync, existsSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join, isAbsolute } from "node:path";

const HERE = dirname(fileURLToPath(import.meta.url));
const LOCAL = join(HERE, "local.config.json");

const DEFAULTS = {
  appUrl: "http://127.0.0.1:3010",
  distDir: ".next-shots",
  locale: "nl",
  monthSteps: 1,
  viewport: { width: 1400, height: 1000 },
  deviceScaleFactor: 2,
  storageState: "./e2e/.auth/state.json",
  // Injected around the reference markup so it renders standalone. The delivered dashboard
  // file styles itself from variables that live in a SEPARATE delivered file; opening it on
  // its own renders it unstyled, which looks like a broken reference rather than a missing var.
  refBodyCss:
    "body{background:var(--bg);padding:22px 26px 30px;font-family:'Instrument Sans',system-ui,sans-serif}",
};

/**
 * The five configured paths into the delivered design, with what each one is for.
 *
 * `refHtml` and `expectValue` are required by the check above; the rest are optional and are only
 * validated when local.config.json names them.
 */
const REFERENCE_PATHS = [
  ["refHtml", "the ijkpunt — the delivered board every measurement is taken against", true],
  ["refDir", "the delivered directory the component mounts are served from", true],
  ["refVars", "the fallback token block, read when the reference carries none inline", false],
  ["refComponentVars", "her light-theme component tokens", false],
  ["refComponentVarsDark", "her dark-theme component tokens", false],
];

/** Resolve a configured reference path the way its reader does: relative ones sit beside this file. */
function resolveRefPath(value) {
  const bare = value.startsWith("file://") ? fileURLToPath(value) : value;
  return isAbsolute(bare) ? bare : join(HERE, bare);
}

/**
 * Every reference path this config names that is not on disk. Pure — takes its own `exists`.
 *
 * `required` separates the two kinds. `refHtml` and `refDir` are read by every run, so their
 * absence is the end of the run. The three CSS files are FALLBACKS, read only when the reference
 * carries no inline token block — and measured on 2026-08-27, all three of them are already gone:
 * the directory they name is not on this box, and no run has ever said so. Failing on them would
 * stop a harness that works; staying silent is what let them rot. So they are
 * reported, by `absentFallbacks`, and they fail at the moment something actually reads one.
 */
export function missingReferences(cfg, exists = existsSync, { required = true } = {}) {
  const out = [];
  for (const [key, what, isRequired] of REFERENCE_PATHS) {
    if (isRequired !== required) continue;
    const value = cfg[key];
    if (!value) continue;
    const path = resolveRefPath(value);
    if (!exists(path)) out.push({ key, what, path });
  }
  return out;
}

/** The configured fallbacks that are not there — a stated absence, not a failure. */
export function absentFallbacks(cfg, exists = existsSync) {
  return missingReferences(cfg, exists, { required: false });
}

/** One readable sentence per missing reference, and one about where they live. */
export function referenceFailure(missing) {
  const lines = missing.map(({ key, what, path }) => `  ${key}  →  ${path}\n      ${what}`);
  const count =
    missing.length === 1
      ? "1 reference path named in"
      : `${missing.length} reference paths named in`;
  const verb = missing.length === 1 ? "does" : "do";
  return (
    `The delivered design is not on this box: ${count} ` +
    `${LOCAL} ${verb} not exist.\n\n${lines.join("\n")}\n\n` +
    `That directory sits OUTSIDE this repository and private/ is gitignored in full, so there is ` +
    `no copy to fall back on. Either the delivery was replaced with a different layout, or it is ` +
    `not on this machine. Repoint the key(s) above in local.config.json, or ask her for the files.`
  );
}

export function loadConfig() {
  if (!existsSync(LOCAL)) {
    throw new Error(
      `Missing ${LOCAL}. Copy local.config.example.json to local.config.json and fill in the ` +
        `paths to the delivered design files and the review instance URL.`,
    );
  }
  const cfg = { ...DEFAULTS, ...JSON.parse(readFileSync(LOCAL, "utf8")) };
  for (const key of ["refHtml", "refVars", "expectValue"]) {
    if (!cfg[key]) throw new Error(`local.config.json is missing "${key}"`);
  }

  /**
   * THE REFERENCE LIVES OUTSIDE THIS REPO AND CAN VANISH IN ONE MOVE (#585).
   *
   * All five reference paths point into `private/`, which is gitignored in full — so there is no
   * second copy and no fallback. The delivered directory is not grown but PLACED: its 614 files
   * carry one mtime, the signature of a sync or unpack target, and the next delivery can land
   * with a different layout.
   *
   * Until now that arrived as `ENOENT: no such file or directory, open '/opt/…'` from whichever
   * read happened to run first, or as `variable block not found` from `component.mjs` — a
   * stack trace that names one path and says nothing about why the harness cannot recover. This
   * reports EVERY missing reference at once, says which key in local.config.json points at it and
   * what that key is for, and says out loud that the directory is outside the repo. A tool whose
   * input has disappeared should say so in a sentence; a stack trace reads like a bug in the tool.
   */
  const missing = missingReferences(cfg);
  if (missing.length) {
    // PRINTED AND EXITED, not thrown, and that is the point of the issue: every one of the
    // seventeen entry points here is a CLI with no way to recover from a reference that is not on
    // the box, and a thrown Error reaches the operator as a stack trace whose first line is about
    // this file. One sentence, from one place, for all seventeen.
    console.error(`\n${referenceFailure(missing)}\n`);
    process.exit(1);
  }
  // A FALLBACK THAT IS GONE IS SAID OUT LOUD. All three of these were already missing when this
  // check was written, and every run had been green: the reference carries its own token block,
  // so nothing read them. An unstated absence is how the next one goes unnoticed too.
  const absent = absentFallbacks(cfg);
  if (absent.length) {
    console.error(
      `[design-config] ${absent.length} configured fallback(s) absent (nothing reads them while ` +
        `the reference carries its own tokens): ${absent.map((a) => a.key).join(", ")}`,
    );
  }
  /**
   * THE IJKPUNT IS READ-ONLY, AND ITS HASH IS CHECKED — her instruction, and the reason is a
   * whole round of this project.
   *
   * "Wijkt de hash af, dan is dat geen conflict om op te lossen maar een kopie om weg te gooien."
   * We measured for weeks against a copy that was not hers: 212,827 characters where hers has
   * 212,818, nine apart. Nobody could see it, because nothing checked.
   *
   * Her algorithm, and now her UNIT: djb2 over the BYTES. Her first `_hash.txt` gave one number
   * with a character count beside it, which is the whole story of the hash round — the "595
   * bytes" everyone hunted were units, not content. She now prints both hashes and marks which
   * one to use.
   */
  if (cfg.refHash) {
    /* Over BYTES, which is the one she says to use — her `_hash.txt` now prints both and marks
       the byte hash "gebruik deze". The two differ because the file is UTF-8 and 586 of its
       characters are multi-byte; reading the wrong one is what produced a whole round about 595
       phantom bytes. */
    const src = readFileSync(cfg.refHtml);
    let h = 5381;
    for (const byte of src) h = ((h * 33) ^ byte) >>> 0;
    const got = h.toString(16).padStart(8, "0");
    if (got !== cfg.refHash) {
      throw new Error(
        `The ijkpunt does not match its hash: ${got} where ${cfg.refHash} is expected.\n` +
          `  ${cfg.refHtml}\n` +
          "  This is not a conflict to resolve — it is a copy to throw away. Ask her for the file.",
      );
    }
  }

  cfg.refHtmlUrl = cfg.refHtml.startsWith("file://") ? cfg.refHtml : `file://${cfg.refHtml}`;
  cfg.refVarsPath = isAbsolute(cfg.refVars) ? cfg.refVars : join(HERE, cfg.refVars);

  // Balance is single-user, so the owner and this harness share one account. Rather than
  // re-provisioning (which resets the owner's login), the owner pastes their live session token
  // into local.config.json and we build Playwright's storageState from it in memory.
  //
  // This is safe for three reasons that a password or TOTP secret would not satisfy: the token
  // EXPIRES (30 days absolute, 7-day idle window), it is revocable from the owner's session list,
  // and local.config.json is gitignored so it never reaches the history. Sessions are also not
  // bound to IP or user-agent — `get_valid_session` takes only the token — and there is no token
  // rotation, so both sides using it simply keep sliding the same idle window.
  //
  // The domain MUST match the host the harness renders against: a cookie issued for the LAN
  // address is not sent to 127.0.0.1, and the resulting run looks like "not logged in" rather
  // than "wrong domain". Deriving it from appUrl removes that mismatch entirely.
  if (cfg.sessionToken) {
    cfg.storageState = {
      cookies: [
        {
          // Over https the backend reads only `__Host-balance_session` (host-only, Secure, Path=/).
          name:
            new URL(cfg.appUrl).protocol === "https:"
              ? "__Host-balance_session"
              : "balance_session",
          value: cfg.sessionToken,
          domain: new URL(cfg.appUrl).hostname,
          path: "/",
          expires: -1,
          httpOnly: true,
          secure: new URL(cfg.appUrl).protocol === "https:",
          sameSite: "Strict",
        },
      ],
      origins: [],
    };
  }

  // A DELIBERATE font substitution on the reference side, so the two sides are comparable.
  //
  // EMPTY SINCE ADR-0018, and the mechanism stays because emptying it is the point. Her tokens
  // named Instrument Sans and the app rendered Hanken Grotesk; measuring one against the other
  // reported the typeface on every geometry row and buried everything else — the same mock
  // measures 143px or 145px on the hero card by typeface alone. Now both sides render her face
  // and there is nothing to substitute.
  //
  // Substituting is not the same as pretending. It is applied to the reference's OWN variable
  // block, so it survives into the assert below (which then checks the family we actually
  // render) and is printed by every entry point, and a mapping that matches nothing THROWS —
  // a silent no-op would mean believing the sides are comparable when they are not.
  /**
   * THE VARIABLES COME FROM THE SAME FILE AS THE MARKUP.
   *
   * `refVars` used to name a hand-written CSS file, and a hand-written file goes stale silently:
   * measured, it still carried `--ink:#242018` from July while the delivered board had moved to
   * `#241E16`, so every component run reported the app's own correct ink as a difference and
   * blamed the app for the frame. Two of the four findings on the first panel measured were that.
   *
   * So her token block is lifted out of the reference HTML itself. It cannot drift from the
   * markup it styles, because it IS the markup's own block. `refVars` stays as a fallback for a
   * reference that carries no inline tokens, and which of the two was used is printed.
   */
  const inlineVars = extractTokenBlocks(readFileSync(cfg.refHtml, "utf8"));
  if (inlineVars) {
    cfg.refTokensForTheme = inlineVars.forTheme;
    cfg.refVarsCss = inlineVars.combined;
    cfg.refVarsFrom = `${cfg.refHtml} (inline token block)`;
  } else {
    cfg.refVarsCss = readFileSync(cfg.refVarsPath, "utf8");
    cfg.refVarsFrom = cfg.refVarsPath;
  }
  cfg.fontMapApplied = [];
  for (const [from, to] of Object.entries(cfg.refFontMap ?? {})) {
    const hits = (cfg.refVarsCss + cfg.refBodyCss).split(from).length - 1;
    if (!hits) {
      throw new Error(
        `refFontMap maps "${from}" but the reference never names it, so the mapping does ` +
          `nothing and the two sides are NOT being compared in the same face. Check the ` +
          `family name against ${cfg.refVars}.`,
      );
    }
    cfg.refVarsCss = cfg.refVarsCss.split(from).join(to);
    cfg.refBodyCss = cfg.refBodyCss.split(from).join(to);
    cfg.fontMapApplied.push(`${from} → ${to} (${hits}×)`);
  }
  return cfg;
}

/**
 * Her `[data-th="licht"]` / `[data-th="donker"]` blocks, verbatim.
 *
 * Matched on the ATTRIBUTE rather than on `:root`: her prototypes carry both themes in one file
 * and switch by attribute, so a `:root` block would be the wrong half or no half at all.
 */
function extractTokenBlocks(html) {
  const blocks = { licht: null, donker: null };
  const out = [];
  const re = /\[data-th\s*=\s*["']?(licht|donker)["']?\]\s*\{([^}]*)\}/g;
  let m;
  while ((m = re.exec(html))) {
    blocks[m[1]] = m[2];
    /* The LIGHT block also lands on `:root`. Her component files are mounted on their own, with
       no `data-th` anywhere above them, so an attribute-only selector matches nothing and every
       `var(--ink, #242018)` quietly falls back to the hard-coded default it was written with —
       which is an older round's ink. That is how a correct app got blamed for the frame twice on
       the first panel measured. */
    const sel = m[1] === "licht" ? `:root,[data-th="licht"]` : `[data-th="donker"]`;
    out.push(`${sel}{${m[2]}}`);
  }
  if (!out.length) return null;
  /* Per THEME as well as combined: a component frame mounts one theme at a time with no
     `data-th` above it, so the active theme's block has to land on `:root`. */
  return {
    combined: out.join("\n"),
    forTheme: (theme) => {
      const body = theme === "dark" ? blocks.donker : blocks.licht;
      return body ? `:root{${body}}` : null;
    },
  };
}

/** One line naming every deliberate substitution, for the top of any report. */
export function fontMapBanner(cfg) {
  if (!cfg.fontMapApplied?.length) return null;
  return (
    `Reference fonts remapped (deliberate): ${cfg.fontMapApplied.join(", ")}. ` +
    `The app's typeface is the settled one; her token is recorded as a deviation in ` +
    `docs/rules/design-system.md, not silently followed.`
  );
}

/**
 * ASSERT 1 — the server is serving the ISOLATED build.
 *
 * A shot instance sharing `frontend/.next` with the live service is the single most damaging
 * mistake this harness can make: a plain `npm run build` pulls the chunks out from under the
 * running server (every request 404s, the page hangs on a loading string, and every Playwright
 * locator then reports TimeoutError as if the SELECTOR were wrong), and a shot server started
 * without NODE_ENV runs in dev mode and writes dev artifacts INTO the directory the production
 * service serves — which takes the live app down and needs a manual rebuild to recover.
 *
 * So: refuse to run unless the process listening on the app port has its own NEXT_DIST_DIR.
 */
export function assertIsolatedBuild(cfg) {
  const port = new URL(cfg.appUrl).port || "80";

  // Find the server through /proc rather than shelling out to `ss`: an external binary is one
  // more thing that can be absent or change its output format, and knip rightly flags it as an
  // undeclared dependency. The review instance is always started with DASHBOARD_PORT, so its
  // own environment identifies it.
  let env;
  for (const entry of readdirSync("/proc")) {
    if (!/^\d+$/.test(entry)) continue;
    let candidate;
    try {
      candidate = readFileSync(`/proc/${entry}/environ`, "utf8").split("\0");
    } catch {
      continue; // not ours, or gone between readdir and read
    }
    if (candidate.includes(`DASHBOARD_PORT=${port}`)) {
      env = candidate;
      break;
    }
  }
  if (!env) {
    console.warn(
      `[design-harness] no process found with DASHBOARD_PORT=${port}; isolated-build assert skipped`,
    );
    return;
  }

  const get = (k) => env.find((e) => e.startsWith(`${k}=`))?.slice(k.length + 1) ?? "";
  const dist = get("NEXT_DIST_DIR");
  const nodeEnv = get("NODE_ENV");

  if (!dist || dist === ".next") {
    throw new Error(
      `The instance on port ${port} serves "${dist || ".next"}", the SAME directory as the live ` +
        `service. Restart it with NEXT_DIST_DIR=${cfg.distDir} — see README, trap 1 and 2.`,
    );
  }
  if (nodeEnv !== "production") {
    throw new Error(
      `The instance on port ${port} runs with NODE_ENV="${nodeEnv || "(unset)"}", so Next is in ` +
        `DEV mode and writes into its dist dir while serving. Restart it with NODE_ENV=production.`,
    );
  }
}

/**
 * ASSERT 1b — the server serves the build that is on disk RIGHT NOW.
 *
 * The dist-dir check above is not enough. A build replaces the directory under a server that
 * cached its manifest at startup, so the process still reports the correct NEXT_DIST_DIR while
 * serving chunks that no longer exist: every asset 400s and the app renders its error boundary.
 * That cost three runs that all looked like Playwright timeouts.
 *
 * Next writes its assets under `static/<BUILD_ID>/`, so one request settles it: a server on the
 * current build serves that path, a stale one does not.
 */
export async function assertServingCurrentBuild(cfg) {
  let buildId;
  try {
    buildId = readFileSync(join(process.cwd(), cfg.distDir, "BUILD_ID"), "utf8").trim();
  } catch {
    throw new Error(
      `Cannot read ${cfg.distDir}/BUILD_ID. Run this from frontend/ (the shell's working ` +
        `directory resets between calls) and build with NEXT_DIST_DIR=${cfg.distDir} first.`,
    );
  }
  const probe = `${cfg.appUrl.replace(/\/$/, "")}/_next/static/${buildId}/_ssgManifest.js`;
  const res = await fetch(probe).catch((e) => {
    throw new Error(`Cannot reach ${cfg.appUrl}: ${e.message}. Is the review instance running?`);
  });
  if (!res.ok) {
    throw new Error(
      `The instance on ${cfg.appUrl} is NOT serving the current build (${buildId}): its assets ` +
        `return ${res.status}. It cached a manifest at startup and the directory was rebuilt ` +
        `underneath it. RESTART the server — rebuilding again will not help.`,
    );
  }
}

/**
 * ASSERT 1c — the reference renders in the typefaces it names.
 *
 * The delivered markup asks for families by name and carries no @font-face, so a box without
 * them installed renders the whole mock in a substitute — and reports a complete, confident
 * set of measurements taken from the wrong metrics. Nothing about the page looks broken: type
 * sizes, weights, tracking and colour are all DECLARED and therefore still correct; only the
 * things the font decides are wrong, which is every height and every width.
 *
 * That is not theoretical. Re-rendering this reference with the sans swapped moved the hero
 * card between 143px and 145px with no markup change at all, and a 7.3px card-height gap was
 * chased into the app on the strength of the 143.
 *
 * Detection: a family that is not installed falls through to the generic, so its measured
 * width is IDENTICAL to that generic's for every generic. One differing width proves the
 * family resolved. No epsilon — a fallthrough is exact, and a tolerance would only turn a
 * missing font into a passing one.
 *
 * `scope`, when given, is a selector: only that element and what is inside it are checked.
 * component.mjs passes the root it measures, because a document page can name a family that only
 * the page around the component uses, and that family decides nothing the probe reads.
 */
export async function assertReferenceFonts(page, scope) {
  const substituted = await page.evaluate((sel) => {
    const GENERIC =
      /^(serif|sans-serif|monospace|cursive|fantasy|system-ui|ui-[a-z-]+|-apple-system|BlinkMacSystemFont|emoji|math|fangsong)$/i;
    const wanted = new Set();
    for (const el of document.querySelectorAll(sel ? `${sel}, ${sel} *` : "*")) {
      for (const raw of getComputedStyle(el).fontFamily.split(",")) {
        const family = raw.trim().replace(/^["']|["']$/g, "");
        if (family && !GENERIC.test(family)) wanted.add(family);
      }
    }
    const ctx = document.createElement("canvas").getContext("2d");
    const widthOf = (spec) => {
      ctx.font = `40px ${spec}`;
      return ctx.measureText("MWihgy 0123 €—").width;
    };
    return [...wanted].filter((family) =>
      ["serif", "sans-serif", "monospace"].every(
        (g) => widthOf(`"${family}", ${g}`) === widthOf(g),
      ),
    );
  }, scope);

  if (substituted.length) {
    throw new Error(
      `The reference names ${substituted.map((f) => `"${f}"`).join(", ")} but ${
        substituted.length === 1 ? "it is" : "they are"
      } not installed on this box, so it is rendering in a substitute face. Every HEIGHT and ` +
        `WIDTH measured against it belongs to that substitute, not to the design — the same ` +
        `mock measures 143px or 145px depending only on which sans it falls back to. Install ` +
        `the families (a user font directory + fc-cache is enough; the browser reads ` +
        `fontconfig) and re-run. See README, trap 5. Type size, weight, tracking and colour ` +
        `are declared in the markup and stay valid, so a font-independent comparison is still ` +
        `possible — but not from this run, because a report that mixes the two is exactly the ` +
        `plausible-looking wrong answer this harness exists to refuse.`,
    );
  }
}

/**
 * ASSERT 2 — the period pin actually moved.
 *
 * Stepping the month is the step most likely to fail SILENTLY: matching the stepper by
 * accessible name resolves to several buttons, and `.first()` can land on a chart's own
 * previous arrow, which steps a graph and leaves the period alone. The screenshot still looks
 * entirely plausible — it is simply the wrong month. Never infer success from "the click did
 * not throw"; compare the label.
 */
export function assertPeriodMoved(before, after) {
  if (before.trim() === after.trim()) {
    throw new Error(
      `Period did not move: still "${after.trim()}". The stepper click missed — see README, ` +
        `trap 3. A shot of the wrong month is worse than no shot.`,
    );
  }
}

/**
 * ASSERT 3 — the pinned period holds real data that matches the reference.
 *
 * Reviewing typography on an empty month is how a harness looks stronger than it is: a design
 * built around large figures says nothing when every value is zero. The configured value is a
 * figure that appears in BOTH the reference and the app, so it doubles as a data check and a
 * sanity check that the pin landed on the period the design was drawn for.
 */
export function assertExpectedData(bodyText, expected) {
  // Normalise the invisible spaces first. Intl puts U+00A0 after the currency symbol (and
  // U+202F in some locales), so a hand-typed expectValue with an ordinary space never matches
  // and the run fails with "not found" on a page that plainly shows the figure. An assert that
  // trips on a character nobody can see is itself one of the traps this harness exists to avoid.
  const flatten = (t) => t.replace(/[\u00a0\u202f\u2009]/g, " ");
  if (!flatten(bodyText).includes(flatten(expected))) {
    throw new Error(
      `Expected "${expected}" on the pinned period but did not find it. Either the pin landed ` +
        `on the wrong month or the dataset changed — see README, "moving the pin".`,
    );
  }
}
