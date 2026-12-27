/**
 * The copilot page says every question to a cloud provider also carries a short summary of this
 * month and the facts the copilot remembers (#2109). The drawing on that page lists what crosses
 * the line, so it names both, in a row of its own and in the description a screen reader hears.
 */
import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { WhatTheProviderIsGiven } from "./what-the-provider-is-given";

describe("what the provider is given", () => {
  it("names the month summary and the remembered facts among what a cloud provider receives", () => {
    const { container } = render(<WhatTheProviderIsGiven />);
    const rows = Array.from(container.querySelectorAll("text")).map((t) => t.textContent);
    expect(rows).toContain("a short summary of this month");
    expect(rows).toContain("up to 30 facts it remembers about you");
    const desc = container.querySelector("desc")?.textContent ?? "";
    expect(desc).toContain("a short summary of this month");
    expect(desc).toContain("up to 30 facts it remembers about you");
  });
});
