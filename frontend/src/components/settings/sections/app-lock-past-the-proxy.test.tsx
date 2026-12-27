/**
 * NO PASSKEY ON THE BOX'S OWN ADDRESS BEHIND A PROXY (#2083, the owner's decision of 5 October 2026).
 *
 * A passkey added there would belong to that address and not sign in through your own domain, and
 * the backend refuses its registration. So App lock does not offer one where Settings → System's
 * answer says this visit is past the proxy, and says the owner's sentence instead. Anywhere else —
 * through the proxy, a box reached directly, or no answer at all — the offer is as it was.
 */
import { renderWithI18n, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => ({ enabled: false, credentialId: null, userId: null }),
  subscribeAppLockEvents: () => () => {},
  requestAppLockNow: vi.fn(),
  unlockWithAppLock: vi.fn(),
  disableAppLock: vi.fn(),
  registerAppLockPasskey: vi.fn(),
  isPasskeyAlreadyOnDevice: () => false,
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ logout: vi.fn() }) }));

import { AppLockSection } from "./app-lock";

const PAST_THE_PROXY = "Passkeys work through your own domain, not through this address.";

function answer(data: unknown, isLoading = false) {
  vi.mocked(useApi.useSystemConnection).mockReturnValue({
    data,
    isLoading,
  } as unknown as ReturnType<typeof useApi.useSystemConnection>);
}

beforeEach(() => {
  vi.clearAllMocks();
});

describe("App lock behind a proxy", () => {
  it("offers no passkey on the box's own address, and says why", () => {
    answer({ reach: "proxy", passkey_notice: "past_the_proxy" });
    renderWithI18n(<AppLockSection />);
    expect(screen.queryByRole("button", { name: "Enable passkey lock" })).not.toBeInTheDocument();
    expect(screen.getByText(PAST_THE_PROXY)).toBeInTheDocument();
  });

  it("offers none while the answer is still on its way (#2166)", () => {
    answer(undefined, true);
    renderWithI18n(<AppLockSection />);
    expect(screen.queryByRole("button", { name: "Enable passkey lock" })).not.toBeInTheDocument();
  });

  it("offers none where a configured name does not fit this visit, and says why (#2166)", () => {
    // `cannot_add`: no passkey yet, and the registration would meet the browser's refusal.
    answer({
      reach: "direct",
      passkey_name: "balance.example.org",
      visit_name: "192.0.2.10",
      passkey_notice: "cannot_add",
    });
    renderWithI18n(<AppLockSection />);
    expect(screen.queryByRole("button", { name: "Enable passkey lock" })).not.toBeInTheDocument();
    expect(
      screen.getByText(
        /A passkey cannot be added from this address\. The passkey name is balance\.example\.org, and this visit comes in on 192\.0\.2\.10\./,
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(PAST_THE_PROXY)).not.toBeInTheDocument();
  });

  it.each([
    ["through the proxy", { reach: "proxy", passkey_notice: null }],
    ["on a box reached directly", { reach: "direct", passkey_notice: null }],
    ["with no answer", undefined],
  ])("offers one %s", (_name, data) => {
    answer(data);
    renderWithI18n(<AppLockSection />);
    expect(screen.getByRole("button", { name: "Enable passkey lock" })).toBeInTheDocument();
    expect(screen.queryByText(PAST_THE_PROXY)).not.toBeInTheDocument();
  });
});
