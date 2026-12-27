/**
 * Whether this process was asked to be a DEV server (#563).
 *
 * WHAT WENT WRONG. The decision used to read:
 *
 *     const dev = process.argv.includes("--dev") || process.env.NODE_ENV !== "production";
 *
 * so dev was the FALLBACK. `npm run start` is `node server.mjs` and sets nothing, which made the
 * command named *start* a dev server — and a Next dev server deletes the dist directory it is
 * pointed at. Without `NEXT_DIST_DIR` that is `.next`, the directory the running service is serving
 * from at that moment. Measured, 23 August: `.next-shots/BUILD_ID` existed at 19:31:18 and was gone
 * eight seconds after such a start, with `✓ Compiled /_not-found` in the log as proof of the mode.
 *
 * That is the outage that left the app answering 200 with every asset 400 for four days. #537
 * repaired the script *named* `dev` by giving it its own dist directory. The danger was never in the
 * name.
 *
 * SO DEV IS NOW ASKED FOR AND NEVER FALLEN INTO. The only way in is `--dev` on the command line,
 * which is what `npm run dev` already passes. Nothing has to be remembered to be safe; something has
 * to be typed to be dangerous, which is the right way round for a decision whose wrong branch
 * deletes a running deployment.
 *
 * IT ALSO SETTLES `NODE_ENV`, because half a decision is worse than none: a production server whose
 * environment still says development hands React its development bundles and every library its
 * development branch. When dev was not asked for and nothing was declared, this states production —
 * an explicit `NODE_ENV` from an operator or a unit file always wins.
 */

/** True only when `--dev` is on the command line. */
export function devRequested(argv) {
  return argv.includes("--dev");
}

/**
 * The `NODE_ENV` this process should run under, given what was asked for and what was declared.
 *
 * Returns null when the caller should leave the environment alone — either it was declared, or dev
 * was asked for and Next sets its own.
 */
export function nodeEnvFor(argv, env) {
  if (devRequested(argv)) return null;
  if (env.NODE_ENV) return null;
  return "production";
}
