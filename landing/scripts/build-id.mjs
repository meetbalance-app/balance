/**
 * The build id every built landing page carries (#1282).
 *
 * `vite build` stamps `<meta name="balance-build" content="<commit>">` into the <head> of each page:
 * the commit the build is handed, or else the one `git rev-parse HEAD` names (below). The prerender keeps
 * it (it captures the whole document), so it is in what the origin serves. `scripts/smoke_public.sh`
 * (repo root) reads it from each served page and goes red when landing/ differs between that commit
 * and HEAD: a box still serving an older build, which every other check of the served page passes
 * as long as the old build has its copy (#1282).
 *
 * The installer and the updater name the commit themselves, in BALANCE_LANDING_COMMIT (#2284): the
 * installer builds the landing as the service user in a repository root owns, where that user's git
 * refuses with "dubious ownership". Only a full commit id counts, 40 lowercase hex; any other value is
 * passed over, never stamped, and git is asked as before. No safe.directory is added for it (#2220).
 *
 * Where neither names the commit (no .git, or a checkout this user may not read) the build still
 * succeeds, with a warning, and the pages carry no stamp; the smoke then reports a page without a
 * build id rather than guessing one. Its own module, so a test can drive it through node without
 * vite (backend/tests/test_landing_build_id.py).
 */
import { execFileSync } from "node:child_process";

const FULL_COMMIT = /^[0-9a-f]{40}$/;

/**
 * The commit BALANCE_LANDING_COMMIT names, else the full commit id of HEAD in the repository around
 * `cwd`, or null when neither names one.
 */
function readBuildId(cwd) {
  const given = process.env.BALANCE_LANDING_COMMIT;
  if (typeof given === "string" && FULL_COMMIT.test(given)) {
    return given;
  }
  try {
    const sha = execFileSync("git", ["rev-parse", "HEAD"], {
      cwd,
      encoding: "utf8",
      // git's own reason (not a repository, dubious ownership) stays visible in the build log.
      stdio: ["ignore", "pipe", "inherit"],
    }).trim();
    return FULL_COMMIT.test(sha) ? sha : null;
  } catch {
    return null;
  }
}

/**
 * Build only: the dev server and gen-og-image.mjs stamp nothing. git runs once per build, at the
 * first page, not when the config loads (the prerender's `vite preview` loads it too).
 *
 * @param {string} cwd the landing directory
 * @returns {import("vite").Plugin}
 */
export function buildIdPlugin(cwd) {
  let id;
  return {
    name: "balance-build-id",
    apply: "build",
    transformIndexHtml() {
      if (id === undefined) {
        id = readBuildId(cwd);
        if (!id) {
          console.warn(
            "[build-id] ⚠ neither BALANCE_LANDING_COMMIT nor git named the commit this landing is built from: the pages carry no build id, and scripts/smoke_public.sh will report that.",
          );
        }
      }
      return id ? [{ tag: "meta", attrs: { name: "balance-build", content: id }, injectTo: "head" }] : [];
    },
  };
}
