/**
 * A new authenticator from the app (#1235): the begin step costs the password and the current
 * code — or a recovery code where the old phone is gone — the QR and its key appear once, the
 * first code from the new app confirms, a refusal names itself, and nothing is confirmed by a
 * malformed code. Once it is confirmed, the panel offers to sign out the other devices, and only a
 * press signs anything out (#2028), never this device (#2123).
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const begin = vi.fn();
const confirm = vi.fn();
const logoutAll = vi.fn();
const logoutOthers = vi.fn();
const logout = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      totpReenrollBegin: (password: string, code?: string, recovery?: string) =>
        begin(password, code, recovery),
      totpReenrollConfirm: (token: string, code: string) => confirm(token, code),
      logoutAll: (password: string, code: string) => logoutAll(password, code),
      logoutOthers: () => logoutOthers(),
    },
  };
});
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ logout }) }));

const copyText = vi.fn();
vi.mock("@/lib/clipboard", () => ({ copyText: (text: string) => copyText(text) }));

import { ApiError } from "@/lib/api";
import { TotpReenrollPanel } from "./totp-reenroll-panel";

const BEGUN = {
  provisioning_uri: "otpauth://totp/Balance:alice?secret=JBSWY3DPEHPK3PXP&issuer=Balance",
  secret: "JBSWY3DPEHPK3PXP",
  token: "MTo.sig",
};

beforeEach(() => {
  vi.clearAllMocks();
});

describe("the two-step verification panel", () => {
  it("shows the new key behind the password and the current code, and confirms on the first code", async () => {
    begin.mockResolvedValue(BEGUN);
    confirm.mockResolvedValue(undefined);
    render(<TotpReenrollPanel open onClose={() => {}} />);
    expect(screen.queryByTestId("two-step-secret")).toBeNull();
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    await waitFor(() => expect(screen.getByTestId("two-step-secret")).toBeInTheDocument());
    expect(begin).toHaveBeenCalledWith("pw", "123456", undefined);
    expect(screen.getByTestId("two-step-secret")).toHaveTextContent("JBSWY3DPEHPK3PXP");
    expect(screen.getByText("Scan, then enter the first code")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Enter the code from your app to confirm."), {
      target: { value: "654321" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.getByTestId("two-step-done")).toBeInTheDocument());
    expect(confirm).toHaveBeenCalledWith("MTo.sig", "654321");
    // The secret is gone from the screen with the confirm.
    expect(screen.queryByTestId("two-step-secret")).toBeNull();
    expect(screen.queryByRole("button", { name: "Confirm" })).toBeNull();
  });

  it("takes a recovery code in place of the code when the old phone is gone", async () => {
    begin.mockResolvedValue(BEGUN);
    render(<TotpReenrollPanel open onClose={() => {}} />);
    fireEvent.click(screen.getByTestId("two-step-toggle-factor"));
    expect(screen.queryByLabelText("Verification code")).toBeNull();
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Recovery code"), { target: { value: "AAAA-1111" } });
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    await waitFor(() => expect(begin).toHaveBeenCalledWith("pw", undefined, "AAAA-1111"));
  });

  it("refuses a wrong factor in words and keeps the form", async () => {
    begin.mockRejectedValue(new ApiError(401, "refused"));
    render(<TotpReenrollPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "000000" } });
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "Password, authenticator code or recovery code is incorrect.",
      ),
    );
    expect(screen.queryByTestId("two-step-secret")).toBeNull();
    expect(screen.getByLabelText("Current password")).toBeInTheDocument();
  });

  it("a wrong first code is refused in words and the key stays on screen", async () => {
    begin.mockResolvedValue(BEGUN);
    confirm.mockRejectedValue(new ApiError(401, "refused"));
    render(<TotpReenrollPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    await waitFor(() => expect(screen.getByTestId("two-step-secret")).toBeInTheDocument());
    fireEvent.change(screen.getByLabelText("Enter the code from your app to confirm."), {
      target: { value: "000000" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent(
        "The code is wrong, or the ten minutes are over — start again.",
      ),
    );
    expect(screen.getByTestId("two-step-secret")).toBeInTheDocument();
  });

  it("does not send an empty password or a malformed code", () => {
    render(<TotpReenrollPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "12" } });
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    expect(begin).not.toHaveBeenCalled();
  });

  it("says so when the key could not be copied (#1379)", async () => {
    // Plain http on the LAN has no clipboard object; the key's button used to do nothing there.
    copyText.mockResolvedValue(false);
    begin.mockResolvedValue(BEGUN);
    render(<TotpReenrollPanel open onClose={() => {}} />);
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    await waitFor(() => expect(screen.getByTestId("two-step-secret")).toBeInTheDocument());
    fireEvent.click(screen.getByTestId("two-step-secret"));
    expect(await screen.findByText("Copy failed")).toBeInTheDocument();
    expect(copyText).toHaveBeenCalledWith("JBSWY3DPEHPK3PXP");
  });

  it("offers to sign out the other devices once the new app is confirmed, and only when asked (#2123)", async () => {
    begin.mockResolvedValue(BEGUN);
    confirm.mockResolvedValue(undefined);
    logoutOthers.mockResolvedValue(undefined);
    render(<TotpReenrollPanel open onClose={() => {}} />);
    expect(document.querySelector("[data-sign-out-offer]")).toBeNull();
    fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw" } });
    fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
    fireEvent.click(screen.getByRole("button", { name: "New authenticator" }));
    await waitFor(() => expect(screen.getByTestId("two-step-secret")).toBeInTheDocument());
    expect(document.querySelector("[data-sign-out-offer]")).toBeNull();
    fireEvent.change(screen.getByLabelText("Enter the code from your app to confirm."), {
      target: { value: "654321" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(screen.getByTestId("two-step-done")).toBeInTheDocument());

    // The offer stands; nothing is signed out by itself.
    const offer = document.querySelector<HTMLElement>("[data-sign-out-offer]")!;
    expect(offer).toHaveTextContent("Other devices stay signed in");
    expect(offer).toHaveTextContent("this one stays signed in");
    expect(logoutOthers).not.toHaveBeenCalled();

    // The press signs the other devices out; this one stays, and Sign out everywhere is not run.
    fireEvent.click(within(offer).getByRole("button", { name: "Sign out other devices" }));
    expect(await within(offer).findByRole("status")).toHaveTextContent(
      "Other devices are signed out.",
    );
    expect(logoutOthers).toHaveBeenCalledTimes(1);
    expect(logoutAll).not.toHaveBeenCalled();
    expect(logout).not.toHaveBeenCalled();
    expect(screen.getByTestId("two-step-done")).toBeInTheDocument();
  });
});
