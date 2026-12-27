/**
 * THE WELCOME CARD AS SHE DREW IT (#1276, her A2 of 25 September 2026), with the three demands of
 * #1283: it closes and stays closed, every step that is an action does something, and "done" is
 * read from the facts the page hands in, never from a stand-in.
 */
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { READER_PREFS } from "@/lib/reader-prefs";
import { renderWithI18n as render, screen } from "@/test/render";

// The server half of a reader preference; the mirror half is this browser's real localStorage.
type Write = (key: string, value: string) => Promise<{ items: Record<string, string> }>;
const written = vi.fn<Write>(async () => ({ items: {} }));
vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      preferences: {
        read: async () => ({ items: {} }),
        write: (key: string, value: string) => written(key, value),
      },
    },
  };
});

// The dialog has its own tests; here it is a stand-in that can pick a file and be left.
vi.mock("./import-transactions-dialog", () => ({
  ImportTransactionsDialog: ({
    open,
    onClose,
    keepOnClose,
    onFilesChosen,
  }: {
    open: boolean;
    onClose: () => void;
    keepOnClose?: boolean;
    onFilesChosen?: (names: string[]) => void;
  }) =>
    open ? (
      <div data-testid="import-dialog" data-keep={String(Boolean(keepOnClose))}>
        <button
          type="button"
          aria-label="pick ing-2026.csv"
          onClick={() => onFilesChosen?.(["ing-2026.csv"])}
        />
        <button type="button" aria-label="leave the import" onClick={onClose} />
      </div>
    ) : null,
}));

import { OnboardingCard } from "./onboarding-card";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const FACTS = { hasAccounts: false, hasTransactions: false, bankReady: false, monthSet: false };

function renderCard(facts: Partial<typeof FACTS> = {}, onConnectBank = () => {}) {
  return render(<OnboardingCard {...FACTS} {...facts} onConnectBank={onConnectBank} />);
}

/** A step row by its number; the card numbers them 1 to 4. */
const step = (n: number) => document.querySelector<HTMLElement>(`[data-step="${n}"]`)!;
const card = () => document.querySelector("[data-welcome-card]");
const MIRROR = READER_PREFS["welcome-card"];

beforeEach(() => {
  written.mockClear();
});

describe("before the choice", () => {
  it("offers two ways in and counts four steps", () => {
    renderCard();
    expect(screen.getByRole("heading", { name: "Welcome to Balance" })).toBeInTheDocument();
    expect(screen.getByText("Two ways in. Pick one.")).toBeInTheDocument();
    expect(document.querySelectorAll("[data-step]")).toHaveLength(4);
    expect(within(step(1)).getByText("How does your money come in?")).toBeInTheDocument();
    expect(within(step(1)).getByRole("button", { name: "Link a bank" })).toBeInTheDocument();
    expect(within(step(1)).getByRole("button", { name: "Import a file" })).toBeInTheDocument();
    expect(within(step(2)).getByText("Set up Enable Banking")).toBeInTheDocument();
    expect(within(step(2)).getByText("or choose a file")).toBeInTheDocument();
    expect(within(step(3)).getByText("or check the columns and import")).toBeInTheDocument();
    expect(within(step(4)).getByText("Set your month")).toBeInTheDocument();
    expect(within(step(4)).getByText("after your first board")).toBeInTheDocument();
  });
});

describe("the import route", () => {
  it("ticks step 1 with the route and Change, and never names Enable Banking", async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole("button", { name: "Import a file" }));

    expect(written).toHaveBeenCalledWith("welcome-card", "import");
    expect(step(1)).toHaveAttribute("data-done");
    expect(within(step(1)).getByText("Import a file")).toBeInTheDocument();
    expect(within(step(1)).getByText("CSV, CAMT.053, MT940, OFX or QFX")).toBeInTheDocument();
    expect(within(step(1)).getByRole("button", { name: "Change" })).toBeInTheDocument();
    expect(screen.getByText("Two steps to your first board.")).toBeInTheDocument();
    expect(document.querySelectorAll("[data-step]")).toHaveLength(4);
    expect(screen.queryByText(/Enable Banking/)).toBeNull();
  });

  it("opens the import dialog, ticks the file it chose, and Continue picks it up", async () => {
    const user = userEvent.setup();
    renderCard();
    await user.click(screen.getByRole("button", { name: "Import a file" }));
    await user.click(within(step(2)).getByRole("button", { name: "Continue" }));
    expect(screen.getByTestId("import-dialog")).toHaveAttribute("data-keep", "true");

    await user.click(screen.getByRole("button", { name: "pick ing-2026.csv" }));
    await user.click(screen.getByRole("button", { name: "leave the import" }));
    expect(screen.queryByTestId("import-dialog")).toBeNull();
    expect(step(2)).toHaveAttribute("data-done");
    expect(within(step(2)).getByText("ing-2026.csv")).toBeInTheDocument();
    expect(screen.getByText("One step to your first board.")).toBeInTheDocument();

    await user.click(within(step(3)).getByRole("button", { name: "Continue" }));
    expect(screen.getByTestId("import-dialog")).toBeInTheDocument();
  });

  it("remembers the route across a reload, and Change goes back to the choice", async () => {
    window.localStorage.setItem(MIRROR, "import");
    const user = userEvent.setup();
    renderCard();
    expect(step(1)).toHaveAttribute("data-done");
    expect(within(step(2)).getByText("Choose a file")).toBeInTheDocument();

    await user.click(within(step(1)).getByRole("button", { name: "Change" }));
    expect(written).toHaveBeenCalledWith("welcome-card", "");
    expect(screen.getByText("Two ways in. Pick one.")).toBeInTheDocument();
  });
});

describe("the bank route", () => {
  it("sends step 2 to the Enable Banking settings and step 3 to the link flow", async () => {
    const user = userEvent.setup();
    const onConnectBank = vi.fn();
    const view = renderCard({}, onConnectBank);
    await user.click(screen.getByRole("button", { name: "Link a bank" }));
    expect(written).toHaveBeenCalledWith("welcome-card", "bank");
    expect(within(step(2)).getByRole("link", { name: "Continue" })).toHaveAttribute(
      "href",
      "/settings/enable-banking",
    );
    expect(within(step(3)).queryByRole("button", { name: "Continue" })).toBeNull();

    // Set up is a fact from the config: the step ticks, and the next one takes the action.
    view.rerender(<OnboardingCard {...FACTS} bankReady onConnectBank={onConnectBank} />);
    expect(step(2)).toHaveAttribute("data-done");
    expect(screen.getByText("One step to your first board.")).toBeInTheDocument();
    await user.click(within(step(3)).getByRole("button", { name: "Continue" }));
    expect(onConnectBank).toHaveBeenCalledTimes(1);
  });

  it("never ticks Enable Banking because an account exists", async () => {
    const user = userEvent.setup();
    renderCard({ hasAccounts: true });
    await user.click(screen.getByRole("button", { name: "Link a bank" }));
    expect(step(2)).not.toHaveAttribute("data-done");
    expect(screen.getByText("Two steps to your first board.")).toBeInTheDocument();
  });
});

describe("after step 3", () => {
  it("is one line above the board with step 4 and a close", () => {
    renderCard({ hasAccounts: true, hasTransactions: true });
    expect(card()).toHaveAttribute("data-welcome-card", "month");
    expect(screen.queryByRole("heading", { name: "Welcome to Balance" })).toBeNull();
    expect(document.querySelectorAll("[data-step]")).toHaveLength(0);
    expect(screen.getByText("Your board is ready. One last thing:")).toBeInTheDocument();
    expect(
      screen.getByText(/set your month, so the forecast starts on payday\./),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Set your month" })).toHaveAttribute(
      "href",
      "/settings/salary-cycle",
    );
    expect(screen.getByRole("button", { name: "Close" })).toBeInTheDocument();
  });
});

describe("closing", () => {
  it("closes for good: the answer travels and the next load stays closed", async () => {
    const user = userEvent.setup();
    const first = renderCard();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(written).toHaveBeenCalledWith("welcome-card", "closed");
    expect(card()).toBeNull();
    first.unmount();

    // The next load reads the mirror, before the first board and after it alike.
    expect(window.localStorage.getItem(MIRROR)).toBe("closed");
    renderCard();
    renderCard({ hasAccounts: true, hasTransactions: true });
    expect(card()).toBeNull();
  });

  it("closes from the one line too", async () => {
    const user = userEvent.setup();
    renderCard({ hasAccounts: true, hasTransactions: true });
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(written).toHaveBeenCalledWith("welcome-card", "closed");
    expect(card()).toBeNull();
  });
});

describe("done is read from the facts", () => {
  it("goes with accounts, transactions and a month, and not one fact sooner", () => {
    const view = renderCard({ hasAccounts: true, hasTransactions: true, monthSet: true });
    expect(card()).toBeNull();

    // An account and a month without a transaction are not a board: the four steps are back.
    view.rerender(<OnboardingCard {...FACTS} hasAccounts monthSet onConnectBank={() => {}} />);
    expect(document.querySelectorAll("[data-step]")).toHaveLength(4);

    // Transactions without the month: the one line, not nothing.
    view.rerender(
      <OnboardingCard {...FACTS} hasAccounts hasTransactions onConnectBank={() => {}} />,
    );
    expect(card()).toHaveAttribute("data-welcome-card", "month");
  });
});
