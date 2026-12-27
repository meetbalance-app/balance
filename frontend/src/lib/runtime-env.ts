/**
 * Runtime environment checks. Kept behind a function so callers can depend on the
 * decision (and tests can mock it) rather than reading `process.env.NODE_ENV`
 * directly — bundlers statically inline that read, which makes the branch
 * impossible to exercise in unit tests.
 */
export function isProductionBuild(): boolean {
  return process.env.NODE_ENV === "production";
}
