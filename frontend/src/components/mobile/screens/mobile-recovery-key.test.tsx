/**
 * THE RECOVERY KEY ON A PHONE (#2171, item 4). The dashboard's alert and the off-site job say "Make
 * one under Settings → System", and the phone's System screen had no way to: the row lived on the
 * desktop screen only. It asserts the call that makes the key behind both factors, not a button.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import en from "@/lib/i18n/messages/en.json";

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/hooks/queries/system", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ user: null, logout: vi.fn(), status: { demo_instance: false } }),
}));
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => new URLSearchParams("s=system"),
}));

import { MobileSettings } from "./mobile-settings";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

const make = vi.fn();

beforeEach(() => {
  answerFetches({ "/api/v1/region": NO_ANSWER });
  make.mockReset().mockResolvedValue({
    recovery_key: "ABCD-EFGH",
    since: "2026-10-06T09:00:00+00:00",
    copies: 2,
  });
  vi.mocked(useApi.useMakeRecoveryKey).mockReturnValue({
    mutateAsync: make,
    isPending: false,
  } as never);
});

describe("the recovery key on a phone", () => {
  it("is offered in the System screen while there is none, and made behind both factors", async () => {
    vi.mocked(useApi.useRecoveryKeyStatus).mockReturnValue({
      data: { exists: false, since: null },
    } as never);
    render(<MobileSettings />);

    expect(screen.getByText(en.settings.system.recoveryKeyNone)).toBeInTheDocument();
    expect(screen.getByText(en.settings.system.recoveryKeyNoneBody)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: en.settings.system.recoveryKeyMake }));
    expect(make).not.toHaveBeenCalled();

    const panel = await screen.findByRole("dialog", { name: en.settings.system.recoveryKey });
    fireEvent.change(within(panel).getByLabelText("Current password"), {
      target: { value: "pw-2171" },
    });
    fireEvent.change(within(panel).getByLabelText("Verification code"), {
      target: { value: "123456" },
    });
    fireEvent.click(
      within(panel).getByRole("button", { name: en.settings.system.recoveryKeyMake }),
    );

    await waitFor(() =>
      expect(make).toHaveBeenCalledWith({ currentPassword: "pw-2171", totpCode: "123456" }),
    );
    expect(await screen.findByTestId("recovery-key")).toHaveTextContent("ABCD-EFGH");
  });

  it("offers a new one once there is a key", () => {
    vi.mocked(useApi.useRecoveryKeyStatus).mockReturnValue({
      data: { exists: true, since: "2026-10-01T08:00:00+00:00" },
    } as never);
    render(<MobileSettings />);

    expect(screen.getByText(/^Made on /)).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: en.settings.system.recoveryKeyNew }),
    ).toBeInTheDocument();
  });
});
