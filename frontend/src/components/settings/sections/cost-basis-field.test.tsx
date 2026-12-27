import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

import { CostBasisField } from "./cost-basis-field";

describe("the purchase price field (#1088)", () => {
  it("is labelled, shows the draft as typed and hands every keystroke back", () => {
    const onValueChange = vi.fn();
    render(<CostBasisField value="1.250,50" onValueChange={onValueChange} className="x" />);
    const input = screen.getByLabelText("Purchase price");
    expect(input).toHaveValue("1.250,50");
    fireEvent.change(input, { target: { value: "1300" } });
    expect(onValueChange).toHaveBeenCalledWith("1300");
  });

  it("refuses a price it cannot read under the field when the row says so (her answer B1)", () => {
    render(
      <CostBasisField
        value="twaalf"
        onValueChange={vi.fn()}
        className="x"
        refusalId="cost-refused"
      />,
    );
    const input = screen.getByLabelText("Purchase price");
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAttribute("aria-describedby", "cost-refused");
    expect(screen.getByRole("alert")).toHaveTextContent("I can't read that amount.");
    expect(screen.getByRole("alert")).toHaveAttribute("id", "cost-refused");
  });
});
