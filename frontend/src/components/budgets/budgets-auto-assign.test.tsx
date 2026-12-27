import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { BudgetsAutoAssign } from "./budgets-auto-assign";
import { ApiError } from "@/lib/api";

/**
 * Her `Automatisch toewijzen` menu.
 *
 * THE FIGURE ON EACH LINE IS THE POINT. "To their target" on its own is a leap; "To their target
 * €132" is a sentence a reader can decide on. And the one thing a figure cannot say for itself is
 * that it was CAPPED — a line that only ever wanted that much looks identical.
 */
vi.mock("@/hooks/use-api", () => ({
  useAutoAssign: vi.fn(),
  useAutoAssignPreview: vi.fn(),
  /* A WHOLE-MODULE FACTORY MUST LIST EVERY EXPORT THE COMPONENT IMPORTS, and it fails on the first
     one missing -- taking the whole file with it, which reads like the component broke rather than
     the mock. Adding a hook to a component is also a change to its tests; this is the fifth time
     that has bitten in this directory. */
  useCategoryName: vi.fn(() => (_id: string, fallback: string) => fallback),
}));

let runMutate: ReturnType<typeof vi.fn>;

function preview(options: { strategy: string; applies: number; wanted: number }[]) {
  vi.mocked(useApi.useAutoAssignPreview).mockReturnValue({
    data: { month_key: "2026-09", options },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAutoAssignPreview>);
}

beforeEach(() => {
  vi.clearAllMocks();
  runMutate = vi.fn().mockResolvedValue({
    applies: 132,
    wanted: 132,
    changed_count: 4,
    // Everything asked for fitted, so the pill says the figure and nothing about counts.
    eligible_count: 4,
    funded_count: 4,
    unfunded_dated_category_id: null,
    unfunded_dated_category_name: null,
  });
  vi.mocked(useApi.useAutoAssign).mockReturnValue({
    mutateAsync: runMutate,
    isPending: false,
  } as never);
  preview([
    { strategy: "toTarget", applies: 132, wanted: 132 },
    { strategy: "likeLastMonth", applies: 400, wanted: 400 },
    { strategy: "averageSpent", applies: 380, wanted: 380 },
    { strategy: "spentLastMonth", applies: 410, wanted: 410 },
    { strategy: "allBack", applies: -3945, wanted: -3945 },
  ]);
});

const open = async (props: Partial<Parameters<typeof BudgetsAutoAssign>[0]> = {}) => {
  const user = userEvent.setup();
  const drawn = render(<BudgetsAutoAssign monthKey="2026-09" {...props} />);
  await user.click(screen.getByRole("button", { name: /auto-assign/i }));
  return { user, ...drawn };
};

describe("the auto-assign menu", () => {
  it("offers all eight, each with the figure it would move", async () => {
    /* EIGHT SINCE 10 SEPTEMBER 2026, and it was five. The three that arrived complete the
       set — and two of them exist because a measurement corrected the study that asked for them:
       `averageThreeMonths` averaged SPENDING, not what was assigned, and `allBack` resets what was
       assigned rather than emptying the envelope. */
    await open();

    for (const label of [
      "To their target",
      "Like last month",
      "Average assigned",
      "Average spent",
      "What went out last month",
      "Take back what is over target",
      "Everything back to Ready to assign",
      "Empty every envelope",
    ]) {
      expect(
        await screen.findByRole("button", { name: new RegExp(label, "i") }),
      ).toBeInTheDocument();
    }
    expect(document.body.textContent).toContain("132");
  });

  it("says when the pool could not cover it, which the figure alone cannot", async () => {
    preview([
      { strategy: "toTarget", applies: 100, wanted: 400 },
      { strategy: "likeLastMonth", applies: 400, wanted: 400 },
      { strategy: "averageSpent", applies: 0, wanted: 0 },
      { strategy: "spentLastMonth", applies: 0, wanted: 0 },
      { strategy: "allBack", applies: 0, wanted: 0 },
    ]);
    await open();

    expect(await screen.findByText(/of.*fits/i)).toBeInTheDocument();
  });

  it("says nothing about fitting when it did", async () => {
    await open();
    await screen.findByRole("button", { name: /to their target/i });

    expect(screen.queryByText(/fits/i)).toBeNull();
  });

  it("runs the one that was pressed, and says what happened with the number in it", async () => {
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /to their target/i }));

    expect(runMutate).toHaveBeenCalledWith({
      month_key: "2026-09",
      strategy: "toTarget",
      category_ids: null,
    });
    const bar = await screen.findByRole("status");
    expect(bar.textContent).toContain("132");
    expect(bar.textContent).toContain("assigned");
  });

  it("says money went BACK when it did, rather than calling it assigned", async () => {
    runMutate.mockResolvedValueOnce({
      applies: -3945,
      wanted: -3945,
      changed_count: 16,
      eligible_count: 0,
      funded_count: 0,
      unfunded_dated_category_id: null,
      unfunded_dated_category_name: null,
    });
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /everything back/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).toContain("back to Ready to assign");
    expect(bar.textContent).toContain("3,945");
  });

  it("signs the line that hands money back, rather than leaving it to the colour", async () => {
    /* #1995: "Everything back" moves money INTO the pool, drawn in the income ink with no sign,
       and income and expense are one colour under protanopia (ADR-0017). */
    await open();

    const back = await screen.findByRole("button", { name: /everything back/i });
    expect(back.textContent).toMatch(/\+\s*€\s*3,945/);
    const target = await screen.findByRole("button", { name: /to their target/i });
    expect(target.textContent).not.toContain("+");
  });

  it("carries a selection through, which is the whole of her selection band", async () => {
    const done = vi.fn();
    const { user } = await open({ selection: ["cat_a", "cat_b"], onDone: done });

    await user.click(await screen.findByRole("button", { name: /like last month/i }));

    expect(runMutate).toHaveBeenCalledWith({
      month_key: "2026-09",
      strategy: "likeLastMonth",
      category_ids: ["cat_a", "cat_b"],
    });
    await waitFor(() => expect(done).toHaveBeenCalled());
  });

  it("says a run did not land rather than leaving the month looking assigned", async () => {
    runMutate.mockRejectedValueOnce(new Error("nope"));
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /to their target/i }));

    expect((await screen.findByRole("alert")).textContent).toMatch(/did not go through/i);
  });

  /* A CLOSED MONTH SAYS SO (#2240, item 2): the server's refusal carries the code allocate, adjust
     and move give, and the menu said only its generic line. */
  it("names a closed month when the run is refused there", async () => {
    runMutate.mockRejectedValueOnce(
      new ApiError(
        422,
        "2026-08 is closed and 'Garden' has no envelope in it",
        "budgets.month_closed",
      ),
    );
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /everything back/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toMatch(/this month is closed/i);
    expect(alert.textContent).not.toMatch(/did not go through/i);
  });
});

describe("what the pill says when the pot did not stretch", () => {
  /* HER V8 OF 9 SEPTEMBER AND HER V6 OF 10 SEPTEMBER, and the pair is one argument. She kept
     filling in the board's own order — which is the reader's order since the list stopped being
     alphabetical — and closed the gap that a date-first order would have closed by SAYING it:

       "Een machine die de volgorde omgooit die je net hebt gemaakt, neemt een besluit dat jij al
        genomen had."

     So the pill carries the count (three rows got nothing, and it was the pot, not the rows) and,
     where something dated in this month stayed empty, names it. */
  it("counts what was filled against what asked, so an empty row reads as an empty pot", async () => {
    runMutate.mockResolvedValueOnce({
      applies: 100,
      wanted: 340,
      changed_count: 2,
      eligible_count: 5,
      funded_count: 2,
      unfunded_dated_category_id: null,
      unfunded_dated_category_name: null,
    });
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /to their target/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).toContain("2 of 5");
    expect(bar.textContent).toMatch(/pot was empty/i);
  });

  it("says nothing about counts when everything asked for fitted", async () => {
    /* Five out of five is noise. The default fixture is that case, which is why it is asserted
       here rather than assumed: a pill that always counted would read as a warning every time. */
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /to their target/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).not.toMatch(/of 4 envelopes/i);
    expect(bar.textContent).not.toMatch(/pot was empty/i);
  });

  it("names an envelope that falls due this month and stayed empty", async () => {
    runMutate.mockResolvedValueOnce({
      applies: 100,
      wanted: 340,
      changed_count: 2,
      eligible_count: 5,
      funded_count: 2,
      unfunded_dated_category_id: "cat_rent",
      unfunded_dated_category_name: "Rent",
    });
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /to their target/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).toContain("Rent");
    expect(bar.textContent).toMatch(/falls due this month and is still empty/i);
    // Both halves, in her order: what happened, then what a reader would otherwise not know.
    expect(bar.textContent!.indexOf("2 of 5")).toBeLessThan(
      bar.textContent!.indexOf("falls due this month"),
    );
  });

  it("leaves the dated clause off when nothing dated was left behind", async () => {
    runMutate.mockResolvedValueOnce({
      applies: 100,
      wanted: 340,
      changed_count: 2,
      eligible_count: 5,
      funded_count: 2,
      unfunded_dated_category_id: null,
      unfunded_dated_category_name: null,
    });
    const { user } = await open();

    await user.click(await screen.findByRole("button", { name: /to their target/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).not.toMatch(/falls due this month/i);
  });
});
