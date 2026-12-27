/**
 * A step-up on a session that has already ended is no wrong password (#2114, item 1).
 *
 * The auth routes answer a refused password or code with 401, and so does `require_user` when the
 * session has ended ("Authentication required."): signing out everywhere from a session another
 * device had ended told the reader the password or code was wrong. That 401 now sends the app to
 * the sign-in screen, as a 401 on any other route does; a refusal keeps its own sentence.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { afterEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

import { ApiError, authApi, setUnauthorizedHandler } from "@/lib/api";
import { StepUpPanel } from "./step-up-panel";

function open(onConfirm: () => Promise<void>, onFailed = vi.fn()) {
  render(
    <StepUpPanel
      open
      onClose={() => {}}
      eyebrow="Devices"
      title="Sign out everywhere"
      what="Every device signs out."
      act="Sign out everywhere"
      acting="Signing out"
      onConfirm={onConfirm}
      onFailed={onFailed}
    />,
  );
  fireEvent.change(screen.getByLabelText(en.auth.currentPassword), {
    target: { value: "pw-2114" },
  });
  fireEvent.change(screen.getByLabelText(en.auth.code), { target: { value: "123456" } });
  fireEvent.click(screen.getByRole("button", { name: "Sign out everywhere" }));
  return onFailed;
}

function signedIn(authenticated: boolean) {
  return vi.spyOn(authApi, "status").mockResolvedValue({
    setup_complete: true,
    authenticated,
    username: authenticated ? "beheerder" : null,
    totp_enabled: true,
    demo_instance: false,
  });
}

afterEach(() => {
  setUnauthorizedHandler(null);
  vi.restoreAllMocks();
});

describe("a step-up on an ended session", () => {
  it("goes to the sign-in screen and does not say the password or code is wrong", async () => {
    const signedOut = vi.fn();
    setUnauthorizedHandler(signedOut);
    signedIn(false);
    const onConfirm = vi.fn(() =>
      Promise.reject(new ApiError(401, "Authentication required. [request_id=req-2114]")),
    );
    const onFailed = open(onConfirm);

    await waitFor(() => expect(onConfirm).toHaveBeenCalled());
    await waitFor(() => expect(signedOut).toHaveBeenCalledTimes(1));
    expect(screen.queryByText(en.auth.stepUpRefused)).toBeNull();
    expect(onFailed).not.toHaveBeenCalled();
  });

  it("asks again, and stays signed in, when another step-up renewed the session (#2166)", async () => {
    // Two at once in one session (two tabs): the first renewed it and set a valid cookie, the
    // second ran in the session the first ended.
    const signedOut = vi.fn();
    setUnauthorizedHandler(signedOut);
    const status = signedIn(true);
    const onFailed = open(() =>
      Promise.reject(new ApiError(401, "Authentication required. [request_id=req-2166]")),
    );

    await waitFor(() => expect(status).toHaveBeenCalledTimes(1));
    expect(await screen.findByRole("alert")).toHaveTextContent(en.auth.stepUpSessionRenewed);
    expect(signedOut).not.toHaveBeenCalled();
    expect(onFailed).not.toHaveBeenCalled();
    expect(screen.getByLabelText(en.auth.currentPassword)).toHaveValue("pw-2114");
  });

  it("still says so when the password or code is refused", async () => {
    const signedOut = vi.fn();
    setUnauthorizedHandler(signedOut);
    const onFailed = open(() =>
      Promise.reject(
        new ApiError(401, "Password or authenticator code is incorrect. [request_id=req-2114]"),
      ),
    );

    expect(await screen.findByRole("alert")).toHaveTextContent(en.auth.stepUpRefused);
    expect(screen.getByLabelText(en.auth.code)).toHaveValue("");
    expect(signedOut).not.toHaveBeenCalled();
    expect(onFailed).not.toHaveBeenCalled();
  });
});
