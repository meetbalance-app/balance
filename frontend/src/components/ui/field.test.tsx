import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import { Field } from "./field";

/**
 * The two rules her `Veld.jsx` says carry everything, and the height rule is the one the owner
 * asked to have as a CHECK: if an error changes the height of the panel around it, that is a
 * defect. It is R10 — movement may never change where text is — and it is measurable.
 */
function Harness({
  validate,
  hint = "Waar meldingen naartoe gaan.",
}: {
  validate?: (v: string) => string | null;
  hint?: string;
}) {
  const [value, setValue] = useState("");
  return (
    <div data-testid="panel">
      <Field label="E-mail" value={value} onChange={setValue} hint={hint} validate={validate} />
    </div>
  );
}

/** jsdom reports every box as 0, so heights are counted in RENDERED LINES, not pixels. */
const slotOf = () => screen.getByRole("textbox").parentElement!.lastElementChild!;

describe("Field — the error takes the hint's place", () => {
  it("keeps one hint slot before and after an error, never two", () => {
    render(<Harness validate={(v) => (v.includes("@") ? null : "Dit adres mist een @.")} />);
    const input = screen.getByRole("textbox");
    const before = screen.getByTestId("panel").querySelectorAll("span").length;

    fireEvent.change(input, { target: { value: "geen-apenstaart" } });
    fireEvent.blur(input);

    expect(screen.getByRole("alert")).toHaveTextContent("Dit adres mist een @.");
    // The hint is GONE, not pushed down — same element count, same slot.
    expect(screen.queryByText("Waar meldingen naartoe gaan.")).not.toBeInTheDocument();
    expect(screen.getByTestId("panel").querySelectorAll("span").length).toBe(before);
  });

  it("reserves the slot when there is neither hint nor error", () => {
    // The floor is what stops a panel growing: an empty slot still takes its 15px.
    render(<Harness hint="" />);
    expect(slotOf().className).toContain("min-h-[15px]");
    expect(slotOf().textContent).toBe("");
  });
});

describe("Field — slow to arrive, eager to leave", () => {
  const validate = (v: string) => (v.length >= 8 ? null : "Acht tekens of meer.");

  it("says nothing while you are still typing", () => {
    render(<Harness validate={validate} />);
    const input = screen.getByRole("textbox");
    fireEvent.change(input, { target: { value: "kort" } });
    // Four characters and invalid — and it stays quiet, because the reader is not finished.
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(input).not.toHaveAttribute("aria-invalid");
  });

  it("checks on blur, then on every keystroke once an error stands", () => {
    render(<Harness validate={validate} />);
    const input = screen.getByRole("textbox");

    fireEvent.change(input, { target: { value: "kort" } });
    fireEvent.blur(input);
    expect(screen.getByRole("alert")).toBeInTheDocument();

    // Still wrong, still typing — and now it DOES re-check, so it can go the moment it is right.
    fireEvent.change(input, { target: { value: "kortmaar" } });
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(input).not.toHaveAttribute("aria-invalid");
  });
});

describe("Field — colour never carries alone (R11 generalised)", () => {
  it("carries the error in three places plus the assistive attributes", () => {
    render(<Harness validate={() => "Dit kan zo niet."} />);
    const input = screen.getByRole("textbox");
    fireEvent.blur(input);

    // 1. the sentence, in the slot, announced
    expect(screen.getByRole("alert")).toHaveTextContent("Dit kan zo niet.");
    // 2. the label's ink
    expect(screen.getByText("E-mail").className).toContain("!text-danger");
    // 3. an INSET ring — a thicker border would move the text half a pixel
    expect(input.className).toContain("shadow-[inset_0_0_0_1px_rgb(var(--c-danger))]");
    // 4. and the two that cost no pixels
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAttribute("aria-describedby");
  });
});
