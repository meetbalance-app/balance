import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n as render, screen, waitFor, fireEvent } from "@/test/render";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";

const copyText = vi.fn();
vi.mock("@/lib/clipboard", () => ({ copyText: (text: string) => copyText(text) }));

import { RequestId } from "./request-id";

/**
 * THE ID ON A LINE OF ITS OWN, NOT IN THE SENTENCE (#2071, the choice of #447).
 *
 * The help asks the reader to note the request id of an error, and no screen drew it: the field
 * sat on `ApiError` and only the console read it. Both branches are pinned, because "draws
 * nothing" passes on a component that never reads its input, and the copy is pinned both ways,
 * because a copy that fails in silence is the failure `lib/clipboard.ts` was written against.
 */
describe("RequestId", () => {
  beforeEach(() => copyText.mockReset());

  it("draws the id in an element of its own, under a sentence that does not carry it", () => {
    render(
      <div>
        <p data-testid="sentence">{en.connectBank.startFailed}</p>
        <RequestId error={new ApiError(500, "Internal server error.", undefined, "req0a1b2c")} />
      </div>,
    );

    const id = screen.getByText("req0a1b2c");
    expect(id).toBeVisible();
    expect(id.textContent).toBe("req0a1b2c");
    expect(screen.getByTestId("sentence").textContent).not.toContain("req0a1b2c");
  });

  it("draws nothing for an ApiError without a request id", () => {
    const { container } = render(<RequestId error={new ApiError(502, "Bad gateway")} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("draws nothing for a failure that never reached the server", () => {
    const { container } = render(<RequestId error={new TypeError("Failed to fetch")} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("copies the id and says so", async () => {
    copyText.mockResolvedValue(true);
    render(<RequestId error={new ApiError(500, "x", undefined, "req0a1b2c")} />);

    // Named apart from any other Copy on the screen (#2114), the visible word still in the name.
    const button = screen.getByRole("button", { name: en.common.copyRequestId });
    expect(button).toHaveTextContent(en.common.copy);
    fireEvent.click(button);

    expect(copyText).toHaveBeenCalledWith("req0a1b2c");
    expect(await screen.findByRole("button", { name: en.common.copied })).toBeInTheDocument();
  });

  it("says so when the copy fails", async () => {
    copyText.mockResolvedValue(false);
    render(<RequestId error={new ApiError(500, "x", undefined, "req0a1b2c")} />);

    fireEvent.click(screen.getByRole("button", { name: en.common.copyRequestId }));

    await waitFor(() =>
      expect(screen.getByRole("button", { name: en.common.copyFailed })).toBeInTheDocument(),
    );
  });
});
