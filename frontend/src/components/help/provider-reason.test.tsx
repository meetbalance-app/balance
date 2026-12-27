import { describe, expect, it } from "vitest";

import { renderWithI18n as render, screen } from "@/test/render";
import { ApiError } from "@/lib/api";

import { ProviderReason } from "./provider-reason";

/**
 * BOTH BRANCHES, because "shows nothing" passes on a component that never reads its input.
 *
 * The owner's ruling of 5 September 2026 is that the real error is always shown. What makes that
 * safe rather than noisy is the second half: a failure that never reached the provider carries no
 * sentence worth repeating, and an empty line under an error is worse than no line. The allowlist
 * entry in `check-raw-error-text.mjs` names this file as the thing that holds both.
 */
describe("ProviderReason", () => {
  it("repeats what the provider said", () => {
    render(
      <ProviderReason
        error={
          new ApiError(
            502,
            'Enable Banking API error 401 for /auth: {"code":401,"message":"Wrong signature"}',
            "sync.provider_error",
          )
        }
      />,
    );

    // The reader gets the words that tell a rejected signature apart from a bank that is down.
    expect(screen.getByText(/Wrong signature/)).toBeVisible();
  });

  it("draws nothing when the failure carries no sentence", () => {
    const { container } = render(<ProviderReason error={new ApiError(502, "   ")} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("draws nothing for a failure that never reached the provider", () => {
    const { container } = render(<ProviderReason error={new TypeError("Failed to fetch")} />);
    // Not an ApiError: no round trip happened, so there is no other system to quote.
    expect(container).toBeEmptyDOMElement();
  });
});
