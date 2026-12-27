import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { HelpForError } from "@/components/help/help-for-error";
import { ApiError } from "@/lib/api";

/**
 * The rule this component exists to keep: it offers a way out only when there is one.
 *
 * A link that lands on a page with no matching section answers a question the reader did not ask,
 * so every case below that cannot help must render nothing at all.
 */
describe("HelpForError", () => {
  it("links to the section for a documented code", () => {
    render(<HelpForError error={new ApiError(400, "no", "sync.redirect_url_outdated")} />);
    expect(screen.getByRole("link")).toHaveAttribute(
      "href",
      "/help?p=errors#sync-redirect-url-outdated",
    );
  });

  it("draws nothing for an ApiError with no code", () => {
    const { container } = render(<HelpForError error={new ApiError(500, "boom")} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("draws nothing for a code with no section", () => {
    const { container } = render(
      <HelpForError error={new ApiError(400, "boom", "sync.not_a_real_code")} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("draws nothing for a plain Error, which is what the hand-rolled fetches throw", () => {
    const { container } = render(<HelpForError error={new Error("API POST /x → 500")} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("draws nothing for null", () => {
    const { container } = render(<HelpForError error={null} />);
    expect(container).toBeEmptyDOMElement();
  });
});
