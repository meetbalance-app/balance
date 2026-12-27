import { render } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

/**
 * THE QUERY TRAVELS WITH THE READER. `/settings?rule_pattern=…#rules-section` is what a
 * transaction's "make a rule" wrote until 19 September 2026; measured on the review build, the
 * redirect sent it to `/settings/enable-banking` with the query dropped and the form shut.
 */

const replace = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace }) }));

import { SettingsIndexRedirect } from "./settings-index-redirect";

/* jsdom's `location` cannot be redefined, but it can be navigated: `history.replaceState` sets
   the search and the hash the component reads without leaving the document. */
function at(url: string) {
  window.history.replaceState({}, "", url);
}

describe("the settings index redirect", () => {
  it("keeps the query and resolves the rule anchor to the rules topic", () => {
    replace.mockClear();
    at("/settings?rule_pattern=netflix&rule_field=counterparty_name#rules-section");
    render(<SettingsIndexRedirect />);
    expect(replace).toHaveBeenCalledWith(
      "/settings/rules?rule_pattern=netflix&rule_field=counterparty_name",
    );
  });

  it("sends the old accounts anchor to the bank link, and a bare index to the default topic", () => {
    replace.mockClear();
    at("/settings#accounts");
    render(<SettingsIndexRedirect />);
    expect(replace).toHaveBeenCalledWith("/settings/enable-banking");
    replace.mockClear();
    at("/settings");
    render(<SettingsIndexRedirect />);
    expect(replace).toHaveBeenCalledWith("/settings/enable-banking");
  });

  /* INVESTMENTS IS NO TOPIC ANY MORE (#1820): the holdings are rows of the one list on Assets &
     liabilities. An old link therefore lands on that page AT that list — the fragment travels,
     after the query, because the topic is only half of where the reader was sent. */
  it.each(["investments", "holdings"])(
    "sends the old #%s anchor to the one list on Assets & liabilities",
    (anchor) => {
      replace.mockClear();
      at(`/settings#${anchor}`);
      render(<SettingsIndexRedirect />);
      expect(replace).toHaveBeenCalledWith("/settings/assets#investments");
    },
  );

  it("keeps the query in front of that fragment", () => {
    replace.mockClear();
    at("/settings?from=dashboard#investments");
    render(<SettingsIndexRedirect />);
    expect(replace).toHaveBeenCalledWith("/settings/assets?from=dashboard#investments");
  });
});
