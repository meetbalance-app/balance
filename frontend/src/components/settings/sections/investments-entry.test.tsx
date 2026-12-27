/**
 * Entering a holding, and what the one form does after it (#565, #2128).
 *
 * #565 kept the form open after a holding, with its kind, so three holdings were one act. Her A12
 * of 5 October 2026 made it one behaviour on the one list: after Save the form closes for every
 * kind and starts again from Property, as it does after an asset.
 *
 * AND THE VALUE FELL SILENTLY TO ZERO — `Number(…) || 0` here, `current_value: float = 0.0` on the
 * read model — so a holding with no figure was valid all the way down and counted as €0 in net
 * worth. Worse, creating one stamps `last_valued` with today, so the one signal that could have
 * said "this has no figure yet" said the opposite. Since price syncing went, nobody fills it in
 * later either.
 *
 * THE FIRST ASSERTION IS THE ONE THAT CARRIES IT. Closing after a save is a behaviour of the form.
 * Refusing a holding with no value is a claim about what may enter the net worth, and it is the one
 * a future "just let it through" would break.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

const created: unknown[] = [];
const createMock = vi.fn((body: unknown, opts?: { onSuccess?: () => void }) => {
  created.push(body);
  opts?.onSuccess?.();
});

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    mutate: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useInvestments: () => ({ data: [], isLoading: false, isError: false }),
    // The assets share the list since #1820; an empty page opens its form once both have come.
    useManualAssets: () => ({ data: [], isLoading: false, isError: false }),
    useCreateInvestment: () => ({ mutate: createMock, isPending: false }),
    useInvestmentSnapshots: () => ({ data: [], isLoading: false }),
  };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [], isPending: false }),
}));

import { AssetsTopicSection } from "./assets-and-investments";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() =>
  answerFetches({
    "/api/v1/dashboard/summary": NO_ANSWER,
    "/api/v1/preferences/investments.first-value-notice": NO_ANSWER,
  }),
);

/** Exactly the form's own button. "Add" is the toggle that opens the form, and a loose
 *  matcher catches both — the first draft of this file did. */
const SAVE = "Create";

/** Choose a kind in the form's one picker, by the word the reader sees. */
function choose(kind: string) {
  fireEvent.click(screen.getByRole("combobox"));
  const option = screen
    .getAllByRole("option")
    .find((o) => (o.textContent ?? "").trim().toLowerCase() === kind.toLowerCase());
  if (!option) throw new Error(`no ${kind} kind in the picker — this test measured nothing`);
  fireEvent.click(option);
}

/** Since her answer 9 an empty topic renders with the form already open, and this suite mocks an
 *  empty list — so rendering IS opening, and a click on Add would close it again. The one form of
 *  Assets & liabilities opens on Property since #1820, so a holding's kind is chosen first. */
function open(kind = "ETF") {
  render(<AssetsTopicSection />);
  choose(kind);
}

/** The form's own two inputs: the name box and the number box beside it. */
function fields() {
  const name = screen.getByLabelText("Name");
  const value = screen.getByLabelText("Value");
  return { name, value };
}

function enter(name: string, value: string) {
  const f = fields();
  fireEvent.change(f.name, { target: { value: name } });
  fireEvent.change(f.value, { target: { value } });
}

beforeEach(() => {
  created.length = 0;
  createMock.mockClear();
});

describe("entering holdings one after another", () => {
  it("refuses a holding with no value, and says why", () => {
    // THE LOAD-BEARING ONE. A holding with no figure used to be valid end to end and counted as €0
    // in net worth, with `last_valued` stamped today.
    open();
    const f = fields();
    fireEvent.change(f.name, { target: { value: "World ETF" } });

    const save = screen.getByRole("button", { name: SAVE });
    expect(save).toBeDisabled();
    // A control that refuses with no reason is a puzzle — her rule of 13 August.
    expect(screen.getByText(/without a value/i)).toBeInTheDocument();

    fireEvent.click(save);
    expect(createMock).not.toHaveBeenCalled();
  });

  it("refuses a value with no name, the same way", () => {
    open();
    const f = fields();
    fireEvent.change(f.value, { target: { value: "1000" } });
    expect(screen.getByRole("button", { name: SAVE })).toBeDisabled();
  });

  it("says nothing once both are filled", () => {
    // The line appears only while it is true, so it is never standing text on a form that is fine.
    open();
    enter("World ETF", "1000");
    expect(screen.queryByText(/without a value/i)).toBeNull();
    expect(screen.getByRole("button", { name: SAVE })).toBeEnabled();
  });

  it("closes after saving, as an asset does, and opens again on Property", () => {
    // Pick a kind that is not the one the form opens on, so "starts again" means something.
    open("Stock");
    enter("ASML", "5000");
    fireEvent.click(screen.getByRole("button", { name: SAVE }));

    expect(created[0]).toMatchObject({ name: "ASML", kind: "stock", current_value: 5000 });
    expect(screen.queryByRole("button", { name: SAVE })).toBeNull();
    expect(document.activeElement?.tagName).not.toBe("INPUT");

    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    expect(fields().name).toHaveValue("");
    expect(fields().value).toHaveValue("");
    expect(screen.getByRole("combobox")).toHaveTextContent("Property");
  });

  it("offers no crypto kind: coins are a wallet, under Crypto wallets (#1221)", () => {
    open();
    fireEvent.click(screen.getByRole("combobox"));
    const labels = screen.getAllByRole("option").map((o) => (o.textContent ?? "").trim());
    // The picker is open and read, so the absence below is measured rather than assumed.
    expect(labels).toContain("Stock");
    expect(labels.filter((label) => /crypto/i.test(label))).toEqual([]);
  });

  it("sends a decimal point through as a number", () => {
    open();
    enter("Fund", "1234.50");
    fireEvent.click(screen.getByRole("button", { name: SAVE }));
    expect(created[0]).toMatchObject({ current_value: 1234.5 });
  });

  it("takes the comma a Dutch keyboard types", () => {
    // THIS ASSERTION USED TO RECORD THE DEFECT. The field was `type="number"`, so the browser
    // discarded "1234,50" before the handler saw it, and every `replace(",", ".")` in the submit
    // path was dead code that looked like care. #574 replaced the control; the test that locked the
    // bug in place now proves the repair, because a test that passes only while the bug exists is
    // worse than no test.
    open();
    enter("Fund", "1234,50");
    fireEvent.click(screen.getByRole("button", { name: SAVE }));
    expect(created[0]).toMatchObject({ current_value: 1234.5 });
  });
});
