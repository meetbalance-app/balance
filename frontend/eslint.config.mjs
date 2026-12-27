import js from "@eslint/js";
// ESLint flat config. Replaces the legacy `.eslintrc.json` + `next lint`, which self-reported
// "deprecated and will be removed in Next.js 16" — and now has been. The dedicated `npm run lint`
// gate (CI + release_preflight + `make gate`) is the source of truth for linting; the build runs
// no pass of its own (see `eslint.ignoreDuringBuilds` in next.config.js).
//
// THE `FlatCompat` BRIDGE IS GONE, because what it bridged no longer exists. Up to v15
// `eslint-config-next` shipped LEGACY shareable configs and `compat.extends(...)` was the path
// Next documented; v16 exports `Linter.Config[]` — flat config — from `./core-web-vitals` and
// `./typescript` directly. Feeding a flat config to the legacy bridge does not degrade politely:
// `@eslint/eslintrc` fails schema validation and then dies inside its own error formatter with
// "Converting circular structure to JSON", naming neither the config nor the rule.
import nextCoreWebVitals from "eslint-config-next/core-web-vitals";
import nextTypescript from "eslint-config-next/typescript";
import { REACT_COMPILER_DEFERRALS } from "./eslint.deferrals.mjs";

// Native UI primitive policy (owned here since the `lint:native-elements` second ESLint pass
// was folded into the main gate): these elements have accessible, theme-aware replacements.
const nativeElementSelectors = [
  {
    selector: 'JSXOpeningElement[name.name="select"]',
    message: "Native <select> is forbidden; use Radix Select.",
  },
  {
    selector: 'JSXOpeningElement[name.name="dialog"]',
    message: "Native <dialog> is forbidden; use DialogShell/Radix.",
  },
  {
    selector: 'JSXAttribute[name.name="type"][value.value="date"]',
    message: "Native date input is forbidden; use DateInput.",
  },
];

const eslintConfig = [
  {
    // Global ignores. (node_modules and .git are ignored by ESLint by default.)
    ignores: [
      ".next/**",
      ".next-preflight/**",
      "out/**",
      "build/**",
      "coverage/**",
      "next-env.d.ts",
      "public/sw.js",
    ],
  },
  // `eslint:recommended` — NOT inherited from the Next configs, which pull in neither.
  // The whole base set was therefore off: no-unreachable, no-dupe-keys, no-dupe-else-if,
  // no-unsafe-negation, no-constant-condition and the rest had never run here.
  //
  // Surveyed before enabling: 3 findings across 256 files — one real (the unreachable
  // custom_kpi branch, fixed in this same commit) and two cosmetic no-op escapes. Small
  // enough to be one change rather than a ratcheted project.
  //
  // Measurement trap, recorded because it cost a re-run: counting ESLint's JSON output by
  // `ruleId` alone reported 17. Fourteen of those were "Definition for rule not found"
  // errors, which ESLint raises CARRYING the unknown rule's id when a source file has an
  // inline disable for a rule the running config does not define. Read `message`, not
  // just `ruleId`.
  js.configs.recommended,
  ...nextCoreWebVitals,
  ...nextTypescript,
  {
    // A DISABLE THAT DISABLES NOTHING IS AN ERROR (#1371). This was "off" since the move from
    // `next lint`, and ten directives had outlived the problem they silenced; a stale one is a
    // blind spot waiting for the next real finding on that line. Checked with the parked
    // React-Compiler rules on as well (ESLINT_NO_DEFERRALS=1): none of the ten was needed there.
    linterOptions: { reportUnusedDisableDirectives: "error" },
  },
  {
    rules: {
      "no-restricted-syntax": ["error", ...nativeElementSelectors],
    },
  },
  {
    // Hardcoded-JSX-text policy (owned here since scripts/check-hardcoded-jsx-literals.mjs was
    // retired): user-facing component text must come through i18n keys. Scoped to components/
    // on purpose — app/{error,global-error}.tsx legitimately hardcode text for the case where
    // the i18n layer itself has crashed. NOTE: later flat-config blocks REPLACE (not merge) a
    // rule's options for matching files, so this block must repeat the native-element selectors.
    files: ["src/components/**/*.{ts,tsx}"],
    rules: {
      "no-restricted-syntax": [
        "error",
        ...nativeElementSelectors,
        {
          selector: "JSXText[value=/[A-Za-z]/]",
          message: "Hardcoded JSX text detected; use i18n key.",
        },
      ],
    },
  },
  /* THE PARKED REACT COMPILER RULES, last so they override what the Next config switched on.
     `ESLINT_NO_DEFERRALS=1` leaves them out — that is how `scripts/check-eslint-deferrals.mjs`
     sees the real findings and holds the list against them. */
  ...(process.env.ESLINT_NO_DEFERRALS ? [] : REACT_COMPILER_DEFERRALS),
];

export default eslintConfig;
