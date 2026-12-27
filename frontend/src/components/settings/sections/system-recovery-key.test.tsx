/**
 * THE RECOVERY KEY UNDER SETTINGS → SYSTEM (#2081, item 7 and 8).
 *
 * The row says whether there is a key and since when; without one it says what that costs. A new
 * key asks the password and the code first, is shown once in a panel that says the copies on this
 * server follow it and the off-site ones already sent do not, and is gone once the panel closes.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const status = vi.fn();
const make = vi.fn();

vi.mock("@/hooks/use-api", () => ({
  useRecoveryKeyStatus: () => ({ data: status() }),
  useMakeRecoveryKey: () => ({ mutateAsync: make, isPending: false }),
}));

import { RecoveryKeyRow } from "./system-recovery-key";

const KEY = "ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD"; // shaped like a key, plainly not one

beforeEach(() => {
  status.mockReset();
  make.mockReset();
});

function stepUp() {
  const panel = screen.getByRole("dialog", { name: en.settings.system.recoveryKey });
  fireEvent.change(within(panel).getByLabelText("Current password"), {
    target: { value: "pw-2081" },
  });
  fireEvent.change(within(panel).getByLabelText("Verification code"), {
    target: { value: "123456" },
  });
  fireEvent.click(within(panel).getByRole("button", { name: en.settings.system.recoveryKeyNew }));
}

describe("the recovery key under Settings → System", () => {
  it("says what having none costs, and offers to make one", () => {
    status.mockReturnValue({ exists: false, since: null });
    render(<RecoveryKeyRow />);
    expect(screen.getByText(en.settings.system.recoveryKeyNone)).toBeInTheDocument();
    expect(screen.getByText(en.settings.system.recoveryKeyNoneBody)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: en.settings.system.recoveryKeyMake }),
    ).toBeInTheDocument();
  });

  it("asks both factors, shows the new key once, and lets it go when the panel closes", async () => {
    status.mockReturnValue({ exists: true, since: "2026-10-01T08:00:00+00:00" });
    make.mockResolvedValue({ recovery_key: KEY, since: "2026-10-06T09:00:00+00:00", copies: 7 });
    render(<RecoveryKeyRow />);
    expect(screen.getByText(/^Made on /)).toBeInTheDocument();
    expect(screen.queryByText(en.settings.system.recoveryKeyNoneBody)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: en.settings.system.recoveryKeyNew }));
    expect(make).not.toHaveBeenCalled();
    expect(screen.getByText(en.settings.system.recoveryKeyStepUp)).toBeInTheDocument();
    stepUp();

    await waitFor(() =>
      expect(make).toHaveBeenCalledWith({ currentPassword: "pw-2081", totpCode: "123456" }),
    );
    expect(await screen.findByTestId("recovery-key")).toHaveTextContent(KEY);
    expect(
      screen.getByText(
        "7 copies on this server are being switched to this key; then they open with it.",
      ),
    ).toBeInTheDocument();

    // The footer's Close; the panel's cross carries the same name.
    fireEvent.click(screen.getAllByRole("button", { name: "Close" }).at(-1)!);
    // The key leaves with the panel's exit animation, which a loaded runner can stretch past
    // waitFor's default 1 s (#2364).
    await waitFor(() => expect(screen.queryByTestId("recovery-key")).toBeNull(), {
      timeout: 5000,
    });
    expect(document.body.textContent).not.toContain(KEY);
  });
});

/* A HOSTED BALANCE'S NEW KEY NAMES NO SERVER FILE (launch audit, hosted onboarding): its reader
   holds no `.env`, so the key's last line says what the key means to them; a self-hosted one keeps
   its text. */
describe("a new key on a hosted Balance", () => {
  it.each([
    [true, en.auth.recoveryKeyOnceHosted, en.auth.recoveryKeyOnce],
    [false, en.auth.recoveryKeyOnce, en.auth.recoveryKeyOnceHosted],
  ])("with cloud=%s says the line that belongs to it", async (cloud, shown, absent) => {
    status.mockReturnValue({ exists: true, since: "2026-10-01T08:00:00+00:00" });
    make.mockResolvedValue({ recovery_key: KEY, since: "2026-10-06T09:00:00+00:00", copies: 1 });
    render(<RecoveryKeyRow cloud={cloud} />);
    fireEvent.click(screen.getByRole("button", { name: en.settings.system.recoveryKeyNew }));
    stepUp();
    expect(await screen.findByTestId("recovery-key")).toHaveTextContent(KEY);
    expect(screen.getByText(shown)).toBeInTheDocument();
    expect(screen.queryByText(absent)).toBeNull();
  });
});
