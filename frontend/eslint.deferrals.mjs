/**
 * THE REACT COMPILER RULES, PARKED PER FILE — and the list only ever shrinks.
 *
 * `eslint-config-next@16` switched on the React Compiler rule set. It found 107 things over 60
 * files in 7 rules, and every one was read before any of it was parked: 97 are the rule being
 * conservative about a shape that converges here, 3 were real, and the rest needed a decision.
 * The 3 were fixed rather than parked, which is why this list starts at 99 rather than 107 and
 * why `@next/next/no-location-assign-relative-destination` is absent entirely — it is at zero.
 *
 * WHAT WAS PARKED IS NOT "IGNORED". These rules are signal — `react-hooks/refs` reports "Cannot
 * update ref during render", `set-state-in-effect` reports the shape behind most render loops —
 * so switching them off would be adopting a checker and deleting the half that speaks. Fixing 57
 * more files to land a version string would be the other mistake.
 *
 * KEYED ON THE FILE AND THE COUNT, never on a total. A total lets a new violation hide behind a
 * repaired one; a count per file does not.
 *
 * THE RULES OF THIS LIST, enforced by `scripts/check-eslint-deferrals.mjs` rather than by good
 * intentions:
 *
 *   - a (file, rule) that is NOT here and fires: the gate fails. New violations are violations.
 *   - a count that goes UP: the gate fails.
 *   - a count that goes DOWN, or an entry that stops firing at all: the gate fails too, and the
 *     fix is to edit this file. A repair deletes its own line, so the list cannot go stale
 *     quietly. That is how 107 became 99 — the gate demanded this edit.
 *
 * NEVER add an entry to make a run pass. An entry leaving is a file repaired, and the run prints
 * how many are left.
 */
export const DEFERRED = {
  // 63 finding(s) over 38 file(s)
  "react-hooks/set-state-in-effect": {
    "src/app/global-error.tsx": 1,
    "src/components/auth/app-lock-gate.tsx": 1,
    "src/components/auth/auth-gate.tsx": 1,
    "src/components/auth/change-password-panel.tsx": 1,
    "src/components/command-palette/command-palette.tsx": 1,
    "src/components/connect-bank-dialog.tsx": 3,
    "src/components/dashboard/accounts/account-card.tsx": 3,
    "src/components/dashboard/budget-settings.tsx": 1,
    "src/components/dashboard/category-command-picker.tsx": 1,
    "src/components/dashboard/category-trend-card.tsx": 1,
    "src/components/dashboard/dashboard-page.tsx": 4,
    "src/components/dashboard/kpi-hero.tsx": 1,
    "src/components/dashboard/net-worth-trend.tsx": 1,
    "src/components/dashboard/subscription-profile-drawer.tsx": 1,
    "src/components/dashboard/subscriptions-card.tsx": 1,
    "src/components/dashboard/transaction-detail-drawer.tsx": 3,
    "src/components/dashboard/transaction-table.tsx": 7,
    "src/components/help/help-screen.tsx": 1,
    "src/components/layout/header.tsx": 3,
    "src/components/reports/builder/render-preview-pane.tsx": 2,
    "src/components/reports/builder/report-builder-studio.tsx": 4,
    "src/components/reports/builder/report-save-as-dialog.tsx": 1,
    "src/components/reports/builder/report-share-dialog.tsx": 1,
    "src/components/settings/rules-section.tsx": 2,
    "src/components/settings/sections/app-lock.tsx": 1,
    "src/components/settings/sections/notification-channels.tsx": 1,
    "src/components/settings/sections/notification-matrix.tsx": 1,
    "src/components/ui/card-detail.tsx": 2,
    "src/components/ui/theme-switcher.tsx": 1,
    "src/components/ui/undo-toast.tsx": 1,
    "src/hooks/use-dashboard-config.ts": 1,
    "src/hooks/use-in-view.ts": 1,
    "src/hooks/use-offline-status.ts": 1,
    "src/hooks/use-period-picker.ts": 2,
    "src/hooks/use-rest-mode.tsx": 1,
    "src/hooks/use-web-push.ts": 1,
    "src/lib/auth/context.tsx": 1,
  },
  // 8 finding(s) over 7 file(s)
  "react-hooks/refs": {
    "src/components/dashboard/decision-explain-drawer.tsx": 1,
    "src/components/reports/builder/use-report-autosave.ts": 1,
    "src/components/reports/builder/use-report-lease.ts": 1,
    "src/components/reports/builder/use-report-shortcuts.ts": 1,
    "src/hooks/use-attempt-save.ts": 2,
    "src/hooks/use-dashboard-config.ts": 1,
    "src/lib/use-dismissable.ts": 1,
  },
  // 7 finding(s) over 6 file(s)
  "react-hooks/immutability": {
    "src/components/dashboard/dashboard-masonry-board.tsx": 1,
    "src/components/dashboard/forecast-card.tsx": 1,
    "src/components/dashboard/kpi-hero.tsx": 1,
    "src/components/mobile/screens/mobile-reports.tsx": 2,
    "src/components/reports/builder/template-portrait.tsx": 1,
    "src/lib/auth/context.tsx": 1,
  },
  // 1 finding(s) over 1 file(s) — three left with #765 §4: the `useMemo` over the earliest month
  // in the dashboard page, the report preview and the period hook is `ledgerBounds()` now.
  "react-hooks/preserve-manual-memoization": {
    "src/components/reports/builder/layout-grid-canvas.tsx": 1,
  },
  // 4 finding(s) over 2 file(s)
  "react-hooks/static-components": {
    "src/components/dashboard/budget-overview.tsx": 2,
    "src/components/dashboard/transaction-category-cell.tsx": 2,
  },
  // 2 finding(s) over 2 file(s)
  "react-hooks/purity": {
    "src/components/dashboard/accounts/account-card.tsx": 1,
    "src/components/reports/builder/use-report-lease.ts": 1,
  },
};

/** The override blocks eslint needs, derived from the list above so the two cannot drift. */
export const REACT_COMPILER_DEFERRALS = Object.entries(DEFERRED).map(([rule, files]) => ({
  files: Object.keys(files),
  rules: { [rule]: "off" },
}));
