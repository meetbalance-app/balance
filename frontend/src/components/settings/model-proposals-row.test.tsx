import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup } from "@testing-library/react";

import { fireEvent, renderWithI18n, screen } from "@/test/render";

/**
 * The opt-in for category proposals (#1310). Before it is switched on, the reader sees a line that
 * would leave the machine — verbatim, a person's name already a code — and switching it on
 * saves the choice and then asks once, now, instead of waiting a night.
 */

const state = vi.hoisted(() => ({
  enabled: false,
  keyConfigured: true,
  failure: null as string | null,
  examples: null as { counterparty: string; description: string }[] | null,
  update: vi.fn(),
  run: vi.fn(),
  polls: [] as (boolean | undefined)[],
}));

vi.mock("@/hooks/use-api", () => ({
  useSystemConfig: () => ({ data: { category_proposals_enabled: state.enabled } }),
  useProposalsPreview: (_enabled?: boolean, pollWhileFailing?: boolean) => {
    state.polls.push(pollWhileFailing);
    return {
      data: {
        counterparties: 212,
        examples: state.examples ?? [
          { counterparty: "Kapsalon Anna", description: "knippen" },
          { counterparty: "PERSON-7F3A2B", description: "zakgeld mei" },
        ],
        key_configured: state.keyConfigured,
        enabled: state.enabled,
        failure: state.failure,
      },
    };
  },
  useUpdateSystemConfig: () => ({ mutate: state.update, isPending: false }),
  useRunProposals: () => ({ mutate: state.run, isPending: false }),
}));

const { ModelProposalsRow } = await import("./model-proposals-row");

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  state.enabled = false;
  state.keyConfigured = true;
  state.failure = null;
  state.examples = null;
  state.polls = [];
});

describe("ModelProposalsRow", () => {
  it("shows one line exactly as it is sent, and what does not go (her drawing of 24 September)", () => {
    const { container } = renderWithI18n(<ModelProposalsRow />);

    expect(screen.getByText("What leaves your computer")).toBeInTheDocument();
    const panel = container.querySelector("[data-proposals-leaves]") as HTMLElement;
    expect(panel.textContent).toContain("Kapsalon Anna · knippen");
    // ONE line, a real one: the second example is not drawn.
    expect(panel.textContent).not.toContain("PERSON-7F3A2B");
    expect(
      screen.getByText(/No amount, no date, no balance, no account number/),
    ).toBeInTheDocument();
  });

  it("promises a code only for the names the code knows — the owner's decision 6 (#1310)", () => {
    // "Kapsalon Anna" goes as written: a first name on its own is no shape the code recognises,
    // so the sentence may not say that every person's name goes as a code.
    renderWithI18n(<ModelProposalsRow />);

    expect(
      screen.getByText(
        "No amount, no date, no balance, no account number — also where the bank wrote one into the text. One exception: a bare number of up to four digits stays in a counterparty's name, because it is usually a shop's number. A name written as initials and a surname goes as a code; a first name on its own goes as written.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/A person's name goes as a code/)).toBeNull();
  });

  it("names the one number the scrub leaves: a bare one of up to four digits in a name (#1981)", () => {
    // `model_proposals._scrub` keeps such a number in the counterparty's name, because nothing
    // tells it from a shop's number; "No amount" alone promised more than the scrub does.
    renderWithI18n(<ModelProposalsRow />);

    expect(
      screen.getByText(/a bare number of up to four digits stays in a counterparty's name/),
    ).toBeInTheDocument();
  });

  it("says what never leaves even when there is no line to show yet (#1313)", () => {
    state.examples = [];
    const { container } = renderWithI18n(<ModelProposalsRow />);

    expect(container.querySelector("[data-proposals-leaves]")).not.toBeNull();
    expect(screen.getByText("What leaves your computer")).toBeInTheDocument();
    expect(
      screen.getByText(/No amount, no date, no balance, no account number/),
    ).toBeInTheDocument();
  });

  it("draws a line with no counterparty without a separator in front of it (#1310)", () => {
    state.examples = [{ counterparty: "", description: "knippen" }];
    const { container } = renderWithI18n(<ModelProposalsRow />);
    const panel = container.querySelector("[data-proposals-leaves]") as HTMLElement;
    expect(panel.textContent).toContain("knippen");
    expect(panel.textContent).not.toContain("· knippen");
  });

  it("switching it on saves the choice and then asks once, now", () => {
    state.update.mockImplementation((_body, opts) => opts?.onSuccess?.());
    renderWithI18n(<ModelProposalsRow />);

    fireEvent.click(screen.getByRole("switch", { name: "Proposals from an external model" }));

    expect(state.update).toHaveBeenCalledWith(
      { category_proposals_enabled: true },
      expect.anything(),
    );
    expect(state.run).toHaveBeenCalledTimes(1);
  });

  it("says the first round runs when it is switched on, not at night (#1590)", () => {
    renderWithI18n(<ModelProposalsRow />);

    expect(screen.getByText(/straight away when you switch this on/)).toBeInTheDocument();
    expect(screen.queryByText(/^At night/)).toBeNull();
  });

  it("cannot be switched on without a key, and says where the key goes", () => {
    state.keyConfigured = false;
    renderWithI18n(<ModelProposalsRow />);

    expect(screen.getByRole("switch", { name: "Proposals from an external model" })).toBeDisabled();
    expect(screen.getByText(/none is set yet/)).toBeInTheDocument();
  });

  it("a failed run keeps the switch on and says why in one line, with a retry (her answer B5)", () => {
    state.enabled = true;
    state.failure = "key_refused";
    const { container } = renderWithI18n(<ModelProposalsRow />);

    expect(
      screen.getByRole("switch", { name: "Proposals from an external model" }),
    ).toHaveAttribute("aria-checked", "true");
    const line = container.querySelector("[data-proposals-failed]") as HTMLElement;
    expect(line.textContent).toBe("Not working. The key was refused. Try again");
    expect(line).toHaveClass("text-danger");

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(state.run).toHaveBeenCalledTimes(1);
    expect(state.update).not.toHaveBeenCalled();
  });

  it("reads the line again while the retry runs on the server", () => {
    state.enabled = true;
    state.failure = "unreachable";
    renderWithI18n(<ModelProposalsRow />);
    expect(state.polls.at(-1)).toBe(false);

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    // The run answers 202 and works on after it: one read at the return would see the old reason.
    expect(state.polls.at(-1)).toBe(true);
    // Her answer of 25 September 2026: meanwhile the busy word stands on the link's place.
    expect(screen.queryByRole("button", { name: "Try again" })).toBeNull();
    expect(screen.getByRole("button", { name: "Working…" })).toBeDisabled();
  });

  it("names each reason in plain words", () => {
    state.enabled = true;
    for (const [failure, words] of [
      ["no_answer", "The model gave no answer."],
      ["unreachable", "Anthropic could not be reached."],
      ["credit_exhausted", "Your credit with Anthropic has run out."],
      ["unreadable", "The saved answers could not be read."],
    ] as const) {
      state.failure = failure;
      const { container, unmount } = renderWithI18n(<ModelProposalsRow />);
      expect(container.querySelector("[data-proposals-failed]")?.textContent).toContain(words);
      unmount();
    }
  });

  it("draws no line while it works, or once it is switched off", () => {
    state.enabled = true;
    const working = renderWithI18n(<ModelProposalsRow />);
    expect(working.container.querySelector("[data-proposals-failed]")).toBeNull();
    working.unmount();

    state.enabled = false;
    state.failure = "key_refused";
    const off = renderWithI18n(<ModelProposalsRow />);
    expect(off.container.querySelector("[data-proposals-failed]")).toBeNull();
  });
});
