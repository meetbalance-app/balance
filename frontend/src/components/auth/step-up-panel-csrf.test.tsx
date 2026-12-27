/**
 * A stale CSRF token is no wrong password or code (#2146, item 3).
 *
 * The restore and the backup download refuse a wrong password or code with 403, because their
 * request layer reads a 401 as an ended session. The session check answers a missing or stale CSRF
 * token with 403 too ("CSRF token is missing or invalid."), and the panel took every 403 for a
 * refusal: the reader was told the password or code was wrong. That 403 now goes to the caller's
 * `onFailed`, as any other failure does; the refusal keeps its sentence. A new API key's step-up,
 * a panel of its own that refuses with 403 too, says it failed instead.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

import { ApiError } from "@/lib/api";
import { ApiKeyStepUpPanel } from "./api-key-step-up-panel";
import { StepUpPanel } from "./step-up-panel";

function open(onConfirm: () => Promise<void>) {
  const onFailed = vi.fn(() => "The backup was not made.");
  render(
    <StepUpPanel
      open
      onClose={() => {}}
      eyebrow="System"
      title="Backup"
      what="The whole database leaves this machine."
      act="Download backup"
      acting="Downloading"
      refusedStatus={403}
      onConfirm={onConfirm}
      onFailed={onFailed}
    />,
  );
  fireEvent.change(screen.getByLabelText(en.auth.currentPassword), {
    target: { value: "pw-2146" },
  });
  fireEvent.change(screen.getByLabelText(en.auth.code), { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Download backup" }));
  return onFailed;
}

describe("a step-up whose route refuses with 403", () => {
  it("hands a CSRF refusal to the caller and does not say the password or code is wrong", async () => {
    const onFailed = open(() =>
      Promise.reject(new ApiError(403, "CSRF token is missing or invalid.")),
    );

    await waitFor(() => expect(onFailed).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(en.auth.stepUpRefused)).toBeNull();
    expect(screen.getByRole("alert")).toHaveTextContent("The backup was not made.");
  });

  it("still says so when the password or code is refused", async () => {
    const onFailed = open(() =>
      Promise.reject(new ApiError(403, "Password or authenticator code is incorrect.")),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(en.auth.stepUpRefused);
    expect(onFailed).not.toHaveBeenCalled();
  });
});

describe("a new API key's step-up, which refuses with 403 too", () => {
  it("does not read a CSRF refusal as a wrong password or code", async () => {
    render(
      <ApiKeyStepUpPanel
        open
        onClose={() => {}}
        onConfirm={() => Promise.reject(new ApiError(403, "CSRF token is missing or invalid."))}
      />,
    );
    fireEvent.change(screen.getByLabelText(en.auth.currentPassword), {
      target: { value: "pw-2146" },
    });
    fireEvent.change(screen.getByLabelText(en.auth.code), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "Create" }));

    expect(await screen.findByRole("alert")).toHaveTextContent(en.auth.genericError);
    expect(screen.queryByText(en.settings.apiKeys.stepUpRefused)).toBeNull();
  });
});
