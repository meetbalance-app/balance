/**
 * HER ANSWER A1 OF 25 SEPTEMBER 2026: the drawing stays, and its two sentences point at the list
 * above it on *What Balance does*. They used to say that nothing else leaves on its own, under a
 * list that names exchange rates, the release check and the map tiles — the ways out belong in that
 * list, not in the figure.
 */
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { WhereYourDataGoes } from "./where-your-data-goes";

describe("where your data goes", () => {
  it("points at the list above it, in the drawing and in its description", () => {
    const { container } = render(<WhereYourDataGoes />);
    expect(container.querySelector("desc")?.textContent).toBe(
      "Your bank connects to this app, read-only, so it can calculate for you. What else leaves is in the list above, and most of it only when you switch it on.",
    );
    expect(container.textContent).toContain(
      "Beyond that list, nothing is copied or shared. The only other file that leaves is the one you export.",
    );
  });
});
