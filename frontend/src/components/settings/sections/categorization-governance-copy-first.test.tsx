/**
 * Start over promises a copy only where one is made (#2121).
 *
 * Both ways of starting over take a copy of the database first, except in the demo: the task
 * runs with `copy_first=not _is_demo_subprocess()` (`endpoints/tasks.py`), because the demo's data
 * is made up and its copies would only fill its disk. The row's line and both dialogs said "A copy
 * of your data is saved first." there too, so the sentence is drawn only outside the demo, which
 * the auth status names (`demo_instance`, the same flag the header's demo pill reads).
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { fireEvent, renderWithI18n, screen } from "@/test/render";

vi.mock("@/lib/api", () => ({ api: {} }));
vi.mock("../model-proposals-row", () => ({ ModelProposalsRow: () => null }));
vi.mock("@/hooks/use-api", () => ({
  useCategorizationMetrics: () => ({
    data: {
      overview: {
        transactions: 120,
        sorted_by_balance: 100,
        waiting: 20,
        hand_filed: 7,
        engine_ran: true,
        rules: 3,
        learned: 12,
      },
    },
    isLoading: false,
  }),
  useStartTask: () => ({ mutate: vi.fn(), isPending: false }),
  useTask: () => undefined,
  useInvalidateAfterTask: () => vi.fn(),
}));

const confirm = vi.fn<(options: { message?: unknown }) => Promise<boolean>>(async () => false);
vi.mock("@/components/ui/confirm-dialog", () => ({ useConfirm: () => confirm }));

let demo = false;
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ status: { demo_instance: demo } }),
}));

import { CategorizationGovernanceSection } from "./categorization-governance";

const COPY = "A copy of your data is saved first.";

/** The row's line under Clear all filing, and the message each of the two dialogs was given. */
async function whatTheReaderIsTold() {
  renderWithI18n(<CategorizationGovernanceSection />);
  fireEvent.click(await screen.findByRole("button", { name: /Start over/ }));
  const line = screen.getByText(/Every rule you made is deleted/).textContent ?? "";
  fireEvent.click(screen.getByRole("button", { name: "Forget" }));
  fireEvent.click(screen.getByRole("button", { name: "Clear" }));
  const messages = confirm.mock.calls.map(([options]) => String(options.message));
  expect(messages).toHaveLength(2);
  return [line, ...messages];
}

describe("start over and its copy", () => {
  beforeEach(() => {
    confirm.mockClear();
  });

  it("promises the copy outside the demo, where one is made", async () => {
    demo = false;
    for (const text of await whatTheReaderIsTold()) expect(text).toContain(COPY);
  });

  it("promises no copy in the demo, which takes none", async () => {
    demo = true;
    const told = await whatTheReaderIsTold();
    for (const text of told) expect(text).not.toContain("A copy of your data");
    // What the sentence stood beside is still there.
    expect(told[0]).toContain("Your categories stay.");
  });
});
