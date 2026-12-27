/**
 * The goal editor — her answer A4 of 24 September 2026, with its drawing.
 *
 * Pinned is what she named. It opens with the account's name at its head. An amount it cannot read
 * and a date that has passed are REFUSED under the field, with Save still pressable and the focus
 * on the first wrong field. A save closes it and says nothing, because the row is the confirmation.
 * A removal asks nothing and offers the way back instead.
 */
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import { DEFAULT_REGION, setInstallationRegion } from "@/lib/installation-region";
import { formatBalanceInput } from "@/lib/money-input";

import { SavingsGoalEditor } from "./savings-goal-editor";

/* PARTIAL: `@/test/render` wraps every render in the real `UndoToastProvider`. */
const showUndo = vi.fn();
vi.mock("@/components/ui/undo-toast", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  useUndoToast: () => showUndo,
}));

vi.mock("@/hooks/use-api", () => ({
  useUpdateAccount: vi.fn(),
}));

type User = ReturnType<typeof userEvent.setup>;

let sent: Array<Record<string, unknown>>;

beforeEach(() => {
  vi.clearAllMocks();
  sent = [];
  vi.mocked(useApi.useUpdateAccount).mockReturnValue({
    // The request lands: the body is kept and the caller's success runs, as the server's would.
    mutate: (vars: { body: Record<string, unknown> }, options?: { onSuccess?: () => void }) => {
      sent.push(vars.body);
      options?.onSuccess?.();
    },
    isPending: false,
  } as never);
});

async function openEditor({
  goal = 1000,
  targetDate = "2099-01-01",
}: { goal?: number | null; targetDate?: string | null } = {}) {
  const user = userEvent.setup();
  render(
    <SavingsGoalEditor accountId="acc_pot" name="Holiday" goal={goal} targetDate={targetDate}>
      <button type="button">{"Open"}</button>
    </SavingsGoalEditor>,
  );
  await user.click(screen.getByRole("button", { name: "Open" }));
  const editor = await screen.findByRole("dialog");
  return { user, editor };
}

async function typeAmount(user: User, editor: HTMLElement, raw: string) {
  const amount = within(editor).getByLabelText("Target amount");
  await user.clear(amount);
  await user.type(amount, raw);
  return amount;
}

describe("what it opens with", () => {
  it("is a dialog named by the account it edits", async () => {
    await openEditor();
    expect(await screen.findByRole("dialog", { name: "Holiday" })).toBeInTheDocument();
  });

  it("has the account's name at its head and the goal in the reader's notation", async () => {
    const { editor } = await openEditor();
    expect(within(editor).getByText("Holiday")).toBeInTheDocument();
    const amount = within(editor).getByLabelText("Target amount");
    expect(amount).toHaveValue(formatBalanceInput(1000));
  });

  it("opens empty where there is no goal, with No date and nothing to remove", async () => {
    const { editor } = await openEditor({ goal: null, targetDate: null });
    expect(within(editor).getByLabelText("Target amount")).toHaveValue("");
    const date = within(editor).getByRole("button", { name: "Target date" });
    expect(date).toHaveTextContent("No date");
    const remove = within(editor).queryByRole("button", { name: "Remove goal" });
    expect(remove).not.toBeInTheDocument();
  });
});

describe("a field it cannot take is refused under the field", () => {
  it("keeps an unreadable amount, says so, sends nothing and puts the focus there", async () => {
    const { user, editor } = await openEditor();
    const amount = await typeAmount(user, editor, "abc");
    const save = within(editor).getByRole("button", { name: "Save" });
    await user.click(save);

    const refusal = within(editor).getByRole("alert");
    expect(refusal).toHaveTextContent("I can't read that amount.");
    expect(amount).toHaveValue("abc");
    expect(amount).toHaveAttribute("aria-invalid", "true");
    expect(amount).toHaveAttribute("aria-describedby", refusal.id);
    expect(amount).toHaveFocus();
    // Refused out loud, never greyed out: Save stays pressable.
    expect(save).toBeEnabled();
    expect(sent).toEqual([]);
  });

  it("asks for an amount when the field is empty, and sends nothing", async () => {
    // Her answer of 25 September 2026: an empty field is not an unreadable one.
    const { user, editor } = await openEditor();
    const amount = within(editor).getByLabelText("Target amount");
    await user.clear(amount);
    await user.click(within(editor).getByRole("button", { name: "Save" }));
    expect(within(editor).getByRole("alert")).toHaveTextContent("Enter an amount.");
    expect(amount).toHaveFocus();
    expect(sent).toEqual([]);
  });

  it("says a goal is more than 0 when zero is typed, and sends nothing", async () => {
    const { user, editor } = await openEditor();
    const amount = await typeAmount(user, editor, "0");
    await user.click(within(editor).getByRole("button", { name: "Save" }));
    expect(within(editor).getByRole("alert")).toHaveTextContent(/^A goal is more than 0\.$/);
    expect(amount).toHaveAttribute("aria-invalid", "true");
    expect(amount).toHaveFocus();
    expect(sent).toEqual([]);
  });

  it("lets the refusal go on the next keystroke", async () => {
    const { user, editor } = await openEditor();
    const amount = await typeAmount(user, editor, "abc");
    await user.click(within(editor).getByRole("button", { name: "Save" }));
    await user.type(amount, "1");
    expect(within(editor).queryByRole("alert")).not.toBeInTheDocument();
  });

  it("refuses a date that has passed, with the focus on the date", async () => {
    const { user, editor } = await openEditor({ targetDate: "2020-01-01" });
    await user.click(within(editor).getByRole("button", { name: "Save" }));

    expect(within(editor).getByRole("alert")).toHaveTextContent("That date has already passed.");
    expect(within(editor).getByRole("button", { name: "Target date" })).toHaveFocus();
    expect(sent).toEqual([]);
  });

  it("names both when both are wrong, and starts with the amount", async () => {
    const { user, editor } = await openEditor({ targetDate: "2020-01-01" });
    const amount = await typeAmount(user, editor, "abc");
    await user.click(within(editor).getByRole("button", { name: "Save" }));

    expect(within(editor).getAllByRole("alert")).toHaveLength(2);
    expect(amount).toHaveFocus();
  });
});

describe("the date inside it", () => {
  it("keeps the editor open while a day is picked in the calendar", async () => {
    const { user, editor } = await openEditor();
    await user.click(within(editor).getByRole("button", { name: "Target date" }));
    const calendar = screen.getByRole("dialog", { name: "Target date" });
    await user.click(within(calendar).getByRole("button", { name: "15" }));
    await user.click(within(editor).getByRole("button", { name: "Save" }));

    expect(sent).toEqual([{ savings_goal: 1000, savings_target_date: "2099-01-15" }]);
  });

  it("closes only the calendar on Escape", async () => {
    const { user, editor } = await openEditor();
    await user.click(within(editor).getByRole("button", { name: "Target date" }));
    expect(screen.getByRole("dialog", { name: "Target date" })).toBeInTheDocument();
    await user.keyboard("{Escape}");

    expect(screen.queryByRole("dialog", { name: "Target date" })).not.toBeInTheDocument();
    expect(editor).toBeInTheDocument();
  });

  it("goes back to No date, and saves no date", async () => {
    const { user, editor } = await openEditor();
    await user.click(within(editor).getByRole("button", { name: "Target date" }));
    await user.click(screen.getByRole("button", { name: "No date" }));
    await user.click(within(editor).getByRole("button", { name: "Save" }));

    expect(sent).toEqual([{ savings_goal: 1000, savings_target_date: null }]);
  });
});

describe("saving and removing", () => {
  it("saves both fields in one request and closes, with no strip", async () => {
    const { user, editor } = await openEditor();
    await typeAmount(user, editor, "2500");
    await user.click(within(editor).getByRole("button", { name: "Save" }));

    expect(sent).toEqual([{ savings_goal: 2500, savings_target_date: "2099-01-01" }]);
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // The row is the confirmation; a strip would be a second one.
    expect(showUndo).not.toHaveBeenCalled();
  });

  it("removes with no question asked, and the strip puts the goal back", async () => {
    const { user, editor } = await openEditor();
    await user.click(within(editor).getByRole("button", { name: "Remove goal" }));

    expect(sent).toEqual([{ savings_goal: 0, savings_target_date: null }]);
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(showUndo).toHaveBeenCalledTimes(1);
    const strip = showUndo.mock.calls[0]![0] as { message: string; onUndo: () => void };
    expect(strip.message).toBe("Goal for Holiday removed.");

    strip.onUndo();
    expect(sent[1]).toEqual({ savings_goal: 1000, savings_target_date: "2099-01-01" });
  });
});

describe("a save the server refuses", () => {
  it("stays open and says it did not save", async () => {
    vi.mocked(useApi.useUpdateAccount).mockReturnValue({
      mutate: (_vars: unknown, options?: { onError?: () => void }) => options?.onError?.(),
      isPending: false,
    } as never);
    const { user, editor } = await openEditor();
    await typeAmount(user, editor, "2500");
    await user.click(within(editor).getByRole("button", { name: "Save" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(within(editor).getByText("That did not save. Nothing was changed.")).toBeInTheDocument();
  });
});

describe("the goal is in the base (#1850)", () => {
  afterEach(() => setInstallationRegion(DEFAULT_REGION));

  it("carries the base's sign in its amount field, not the euro", async () => {
    setInstallationRegion({ ...DEFAULT_REGION, country: "US", chosen: true, baseCurrency: "USD" });
    const { editor } = await openEditor();

    const field = within(editor).getByLabelText("Target amount").parentElement!;
    expect(field.textContent).toContain("$");
    expect(field.textContent).not.toContain("€");
  });
});
