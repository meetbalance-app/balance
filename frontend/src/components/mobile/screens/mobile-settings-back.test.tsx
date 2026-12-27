/**
 * THE PHONE SETTINGS' BACK BUTTON LEADS TO THE HUB WHEN THERE IS NOTHING TO GO BACK TO (#2158,
 * item 2).
 *
 * The button over an open view was `router.back()`. Since #2120 `/settings/<topic>` opens that
 * view directly, and the SimpleFIN sync's push lands there: in a fresh window there is no entry to
 * go back to, so the button did nothing, and from an address in a tab with history it left for
 * whatever came before. Back is the browser's own gesture only after the hub's `?s=` push (#528).
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("@/lib/security/app-lock", () => ({
  isAppLockSupported: () => true,
  readAppLockState: () => ({ enabled: false, credentialId: null }),
  subscribeAppLockEvents: () => () => {},
  registerAppLockPasskey: vi.fn(),
  disableAppLock: vi.fn(),
  isPasskeyAlreadyOnDevice: () => false,
}));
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
vi.mock("@/lib/bank-route", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/bank-route")>()),
  useBankRoute: () => ({ route: "simplefin", country: "US" }),
}));

const router = { push: vi.fn(), replace: vi.fn(), back: vi.fn() };
const nav = { pathname: "/settings", params: new URLSearchParams() };
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => router,
  useSearchParams: () => nav.params,
}));

import { MobileSettings } from "./mobile-settings";

/** Open the screen at this address, with this many entries in the window's history. */
function openAt(address: string, entries: number) {
  const [pathname = "", query = ""] = address.split("?");
  nav.pathname = pathname;
  nav.params = new URLSearchParams(query);
  vi.spyOn(window.history, "length", "get").mockReturnValue(entries);
  render(<MobileSettings />);
}

/** The bar over an open view: "‹ Settings · <view>". */
const backButton = () => screen.getByRole("button", { name: /^Settings\s*·/ });

beforeEach(() => {
  router.push.mockReset();
  router.replace.mockReset();
  router.back.mockReset();
});

describe("the back button over a phone settings view", () => {
  it("goes to the hub from /settings/simplefin opened in a fresh window", () => {
    openAt("/settings/simplefin", 1);
    fireEvent.click(backButton());
    expect(router.replace).toHaveBeenCalledWith("/settings");
    expect(router.back).not.toHaveBeenCalled();
  });

  it("goes to the hub from a topic's address in a tab that came from elsewhere", () => {
    openAt("/settings/sessions", 4);
    fireEvent.click(backButton());
    expect(router.replace).toHaveBeenCalledWith("/settings");
    expect(router.back).not.toHaveBeenCalled();
  });

  it("goes to the hub from a ?s= link opened in a fresh window", () => {
    openAt("/settings?s=banks", 1);
    fireEvent.click(backButton());
    expect(router.replace).toHaveBeenCalledWith("/settings");
    expect(router.back).not.toHaveBeenCalled();
  });

  it("still steps back to the hub the view was opened from (#528)", () => {
    openAt("/settings?s=banks", 3);
    fireEvent.click(backButton());
    expect(router.back).toHaveBeenCalledTimes(1);
    expect(router.replace).not.toHaveBeenCalled();
  });
});
