import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { BudgetsRedRow, type RedEnvelope } from "./budgets-red-row";
import { ApiError } from "@/lib/api";

/**
 * The red-envelope line (the lower half of her §3).
 *
 * What is worth asserting here is not the three sentences but the ORDER between them and what the
 * button actually posts: a row that says "covered" while an envelope is still short, or an undo
 * that posts the wrong sign, is wrong about money in a place a reader will believe.
 */
vi.mock("@/hooks/use-api", () => ({
  useAllocateEnvelopeBudget: vi.fn(),
  useAdjustEnvelopeBudget: vi.fn(),
}));

const red = (over: Partial<RedEnvelope> = {}): RedEnvelope => ({
  categoryId: "cat_clothing",
  name: "Clothing",
  shortfall: 29,
  ...over,
});

let allocateMutate: ReturnType<typeof vi.fn>;
let adjustMutate: ReturnType<typeof vi.fn>;

beforeEach(() => {
  vi.clearAllMocks();
  allocateMutate = vi.fn().mockResolvedValue({});
  adjustMutate = vi.fn().mockResolvedValue({});
  vi.mocked(useApi.useAllocateEnvelopeBudget).mockReturnValue({
    mutateAsync: allocateMutate,
    isPending: false,
  } as never);
  vi.mocked(useApi.useAdjustEnvelopeBudget).mockReturnValue({
    mutateAsync: adjustMutate,
    isPending: false,
  } as never);
});

function draw(over: Partial<Parameters<typeof BudgetsRedRow>[0]> = {}) {
  return render(<BudgetsRedRow red={[red()]} monthKey="2026-09" {...over} />);
}

const dot = (c: HTMLElement) => c.querySelector("span.rounded-full") as HTMLElement;
/**
 * THE ROW'S OWN WORDS, not the container's.
 *
 * The undo bar renders as a SIBLING of the row inside the same test container, and it carries the
 * same sentence — so `container.textContent` says "covered with" whether the row does or not.
 * Two of the assertions below are about exactly which of the two is speaking.
 */
const rowText = (c: HTMLElement) => c.firstElementChild?.textContent ?? "";

describe("the red-envelope line", () => {
  it("names the envelope and how far under it stands, with the minus in the glyph", () => {
    const { container } = draw();
    expect(container.textContent).toContain("Clothing is at");
    expect(container.textContent).toContain("−");
    expect(container.textContent).toContain("29");
  });

  it("names one red envelope, and carries the sum for two or more", () => {
    /* HER §3 OF 11 SEPTEMBER 2026, and this assertion used to say the opposite: it joined every
       name with a middle dot, on the reasoning that a name left out is an envelope the reader is
       never told about. She ruled the other way — "de rode-envelopregel noemt nooit meer dan één
       envelopnaam; bij twee of meer draagt hij de som" — and it makes this row speak the same way
       as its own covered state, which has always counted rather than listed. */
    const alone = draw({ red: [red()] });
    expect(alone.container.textContent).toContain("Clothing");

    const several = draw({
      red: [red(), red({ categoryId: "cat_sport", name: "Sport", shortfall: 12 })],
    });
    expect(several.container.textContent).not.toContain("Clothing");
    expect(several.container.textContent).not.toContain("Sport");
    expect(several.container.textContent).toContain("2 envelopes");
    /* THE SUM, DERIVED FROM THE FIXTURE rather than spelled out — the first draft of this line
       said 57 against a fixture that shorts 29, and passed nothing. A number typed into an
       assertion is a second definition of the fixture above it. */
    expect(several.container.textContent).toContain(String(29 + 12));
  });

  it("says nothing is in the red, and offers no button for a screen that does not exist yet", () => {
    /* Her clear state carries "Move money", which opens the envelope detail — her step 4. A button
       that cannot do what its label says is worse than the sentence on its own. */
    const { container } = draw({ red: [] });
    expect(container.textContent).toContain("No envelope is in the red");
    expect(container.querySelector("button")).toBeNull();
  });

  it("offers a past month the same button as any other, and says how far the change reaches", async () => {
    /* HER §9 TURNED THIS ROUND. It used to read "reports a closed month without offering to change
       it": `apply_manual_change` refused a closed envelope, so the button could only fail. A past
       month is fully editable now — *"je bladert terug, je past een bedrag aan, en dat werkt door
       in elke maand erna"* — and the reach is in the pill rather than in a warning (her point 4).

       THE MONTH IS 2020 SO THAT THE CASE CANNOT AGE. "past" is decided against the clock, and a
       key two months back would stop being past the moment this suite ran in another quarter. */
    const user = userEvent.setup();
    const { container } = draw({ monthKey: "2020-01" });
    expect(container.textContent).toContain("Clothing is at");

    await user.click(screen.getByRole("button", { name: /cover/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).toContain("Clothing covered with");
    expect(bar.textContent, "the clause names where the recomputation starts").toContain(
      "from February on",
    );
  });

  it("leaves the clause off a month that has not been, where nobody is surprised by it", async () => {
    /* The reach exists on every month; the sentence is for the reader who paged BACK. 2099 for the
       same reason 2020 is used above — the state is decided against the clock. */
    const user = userEvent.setup();
    draw({ monthKey: "2099-01" });
    await user.click(screen.getByRole("button", { name: /cover/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).toContain("Clothing covered with");
    expect(bar.textContent).not.toContain("has been recalculated");
  });

  it("colours the dot as an expense only while something is red", () => {
    expect(dot(draw().container).className).toContain("bg-expense");
    expect(dot(draw({ red: [] }).container).className).toContain("bg-income");
  });

  it("posts the shortfall to the envelope, and then says what it did", async () => {
    const user = userEvent.setup();
    const { container } = draw();
    await user.click(screen.getByRole("button", { name: /cover/i }));

    expect(allocateMutate).toHaveBeenCalledWith({
      month_key: "2026-09",
      category_id: "cat_clothing",
      amount: 29,
    });
    // The board would now report nothing red; the ROW says what happened instead of "all clear".
    await waitFor(() => expect(rowText(container)).toContain("Clothing covered with"));
  });

  it("covers every red envelope, one posting each", async () => {
    const user = userEvent.setup();
    const { container } = draw({
      red: [red(), red({ categoryId: "cat_sport", name: "Sport", shortfall: 12 })],
    });
    await user.click(screen.getByRole("button", { name: /cover/i }));

    expect(allocateMutate).toHaveBeenCalledTimes(2);
    await waitFor(() => expect(rowText(container)).toContain("2 envelopes covered with"));
    // 29 + 12 — the sentence carries the total, not the first figure it happened to have.
    expect(rowText(container)).toContain("41");
  });

  it("raises an undo bar that says what happened, with the figure in it (R14)", async () => {
    const user = userEvent.setup();
    draw();
    await user.click(screen.getByRole("button", { name: /cover/i }));

    const bar = await screen.findByRole("status");
    expect(bar.textContent).toContain("Clothing covered with");
    expect(bar.textContent).toContain("29");
  });

  it("posts the same figure back with the sign turned round, from the bar and from the row", async () => {
    /* TWO WAYS BACK, ON PURPOSE. The bar is R14's eight seconds; the row keeps the offer after
       they run out, because a cover a reader wants to take back at minute two is the same act. */
    for (const from of ["bar", "row"] as const) {
      vi.clearAllMocks();
      adjustMutate = vi.fn().mockResolvedValue({});
      vi.mocked(useApi.useAdjustEnvelopeBudget).mockReturnValue({
        mutateAsync: adjustMutate,
        isPending: false,
      } as never);
      const user = userEvent.setup();
      const { container, unmount } = draw();
      await user.click(screen.getByRole("button", { name: /cover/i }));
      const bar = await screen.findByRole("status");

      const undo =
        from === "bar"
          ? (bar.querySelector("button") as HTMLElement)
          : (container.firstElementChild!.querySelector("button") as HTMLElement);
      await user.click(undo);

      await waitFor(() =>
        expect(adjustMutate).toHaveBeenCalledWith({
          month_key: "2026-09",
          category_id: "cat_clothing",
          amount: -29,
        }),
      );
      unmount();
    }
  });

  it("keeps saying red while an envelope is still short, even after covering another", async () => {
    /* HER ORDER. Covering Clothing while Sport is still under water must not report the month as
       handled — red beats covered, and this is the case that tells them apart. */
    const user = userEvent.setup();
    const sport = red({ categoryId: "cat_sport", name: "Sport", shortfall: 12 });
    const { container, rerender } = draw({ red: [red()] });
    await user.click(screen.getByRole("button", { name: /cover/i }));
    await waitFor(() => expect(rowText(container)).toContain("covered with"));

    rerender(<BudgetsRedRow red={[sport]} monthKey="2026-09" />);
    expect(rowText(container)).toContain("Sport is at");
    expect(rowText(container)).not.toContain("covered with");
  });

  it("forgets what was covered when the reader pages to another month", async () => {
    const user = userEvent.setup();
    const { container, rerender } = draw();
    await user.click(screen.getByRole("button", { name: /cover/i }));
    await waitFor(() => expect(rowText(container)).toContain("covered with"));

    rerender(<BudgetsRedRow red={[]} monthKey="2026-10" />);
    await waitFor(() => expect(rowText(container)).toContain("No envelope is in the red"));
  });

  it("says where it stopped instead of claiming a cover that did not land", async () => {
    allocateMutate.mockRejectedValueOnce(new Error("nope"));
    const user = userEvent.setup();
    const { container } = draw();
    await user.click(screen.getByRole("button", { name: /cover/i }));

    await waitFor(() => expect(screen.getByRole("alert").textContent).toContain("did not finish"));
    expect(rowText(container)).not.toContain("covered with");
  });

  it("says why when the board refused the cover, beside where it stopped (#2227)", async () => {
    allocateMutate.mockRejectedValueOnce(
      new ApiError(422, "2026-08 is closed", "budgets.month_closed"),
    );
    const user = userEvent.setup();
    draw({ monthKey: "2026-08" });
    await user.click(screen.getByRole("button", { name: /cover/i }));

    const alert = await screen.findByRole("alert");
    expect(alert.textContent).toContain("did not finish");
    expect(alert.textContent).toMatch(/this month is closed/i);
  });
});
