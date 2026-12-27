/**
 * The bulk-recategorise report shows its two figures, and never a placeholder (#535).
 *
 * `tr(t, key, fallback, vars)` returns `t(key, vars)` whenever the key EXISTS, so the English
 * sentence written beside the call is unreachable. `settingsGovernance.bootstrapSuccess` said
 * "Bootstrap finished with {count} sample." while the call passed `{memory, recategorized}`, and
 * `t()` leaves a placeholder it was not given — so the reader was shown the four characters
 * `{count}` and neither number, in all twenty-two languages.
 *
 * This asserts what the reader sees. `check-i18n-placeholders.mjs` is the other half and the one
 * that generalises: it reads every `tr()` call site and fails when a key and the sentence beside
 * it are different sentences.
 *
 * Only the success path is rendered here. A companion test for the failure path was written and
 * dropped: a mock that rejects is reported by the runner as an unhandled error before the
 * component's own `catch` records it, and the assertion it would make — that `bootstrapError`
 * shows no placeholder — is one the gate above already makes for every key.
 */
import { describe, it, expect, vi } from "vitest";
import { renderWithI18n, screen, waitFor } from "@/test/render";

vi.mock("@/lib/api", () => ({ api: {} }));
/* THE REPORT MOVED WITH THE WORK. Re-sort no longer holds a request open and then prints a toast;
   it starts a background task, and the finished task carries what it did. So the fixture is the
   TASK rather than a resolved promise — same two figures, same sentence, read from where the
   screen now reads it. */
const doneTask = {
  kind: "recategorize" as const,
  status: "done" as const,
  phase: "categories",
  done: 4033,
  total: 4033,
  started_at: "2026-09-18T19:00:00+00:00",
  finished_at: "2026-09-18T19:03:00+00:00",
  result: { memory_rows_touched: 812, recategorized: 4033 },
  error: null,
};

// The opt-in row for the external model has its own test (model-proposals-row.test.tsx);
// here it would only need four more hooks mocked for nothing this file asserts.
vi.mock("../model-proposals-row", () => ({ ModelProposalsRow: () => null }));
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { demo_instance: false } }),
}));
vi.mock("@/hooks/use-api", () => ({
  useCategorizationMetrics: () => ({ data: undefined, isLoading: false }),
  useStartTask: () => ({ mutate: vi.fn(), isPending: false }),
  useTask: () => doneTask,
  useInvalidateAfterTask: () => vi.fn(),
}));

import { CategorizationGovernanceSection } from "./categorization-governance";

describe("the bulk-recategorise report", () => {
  it("names both figures and prints no placeholder", async () => {
    renderWithI18n(<CategorizationGovernanceSection />);

    const report = await waitFor(() => screen.getByText(/things remembered/));
    // The runtime groups thousands, so the figures are matched rather than compared literally.
    expect(report.textContent).toMatch(/812/);
    expect(report.textContent).toMatch(/4[.,\u202f\u00a0]?033/);
    // The defect, stated as itself: a curly brace in a sentence a reader is shown.
    expect(report.textContent).not.toContain("{");
  });
});
