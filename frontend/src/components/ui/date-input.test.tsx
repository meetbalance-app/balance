/**
 * The date field's empty state, which a caller may now name — and the way back to it.
 *
 * Her answer A4 of 24 September 2026 gives the savings goal's date an empty state. The field
 * printed a bare dash for every empty value and could only ever emit a chosen day, so a date once
 * set could not be taken away again. Both are opt-in: a caller that names nothing keeps the field
 * it had.
 */
import userEvent from "@testing-library/user-event";
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import { DateInput } from "./date-input";

describe("an empty date", () => {
  it("still reads as a dash for a caller that names no empty state", () => {
    render(<DateInput value="" onChange={vi.fn()} aria-label="Date" />);
    expect(screen.getByRole("button", { name: "Date" })).toHaveTextContent("—");
  });

  it("reads as the caller's own words when it names one", () => {
    render(<DateInput value="" onChange={vi.fn()} aria-label="Date" emptyLabel="No date" />);
    expect(screen.getByRole("button", { name: "Date" })).toHaveTextContent("No date");
  });

  it("can be reached again from a set date, through the calendar", async () => {
    const onChange = vi.fn();
    render(
      <DateInput value="2099-01-15" onChange={onChange} aria-label="Date" emptyLabel="No date" />,
    );
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Date" }));
    await user.click(screen.getByRole("button", { name: "No date" }));
    expect(onChange).toHaveBeenCalledWith("");
  });

  it("offers no way back to a caller that named no empty state", async () => {
    render(<DateInput value="2099-01-15" onChange={vi.fn()} aria-label="Date" />);
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Date" }));
    expect(screen.getByRole("dialog", { name: "Date" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "No date" })).not.toBeInTheDocument();
  });
});
