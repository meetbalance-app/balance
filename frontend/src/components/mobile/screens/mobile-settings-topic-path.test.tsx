/**
 * A `/settings/<topic>` ADDRESS OPENS THE PHONE'S VIEW OF THAT TOPIC (#2120, item 6).
 *
 * The shell hands every registered topic's address to the phone's Settings (#2067), and the screen
 * opened its view only for `/settings/sessions`: `/settings/simplefin` — which the SimpleFIN sync
 * links to — and the other topics with a phone view landed on the hub. Without `?s=` the view whose
 * topic the address names opens now; a topic with no phone view still lands on the hub, and `?s=`
 * still wins over the path.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";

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

const nav = { pathname: "/settings", params: new URLSearchParams() };
vi.mock("next/navigation", () => ({
  usePathname: () => nav.pathname,
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => nav.params,
}));

import { MobileSettings } from "./mobile-settings";

type Messages = Record<string, unknown>;
function label(key: string): string {
  const value = key
    .split(".")
    .reduce<unknown>((node, part) => (node as Messages | undefined)?.[part], en as Messages);
  if (typeof value !== "string") throw new Error(`no message at ${key}`);
  return value;
}

const hubRows = () => document.querySelectorAll("[data-settings-row]").length;

beforeEach(() => {
  nav.pathname = "/settings";
  nav.params = new URLSearchParams();
});

describe("the phone's Settings opened on a topic's address", () => {
  it.each([
    ["/settings/simplefin", "settings.simplefin.title"],
    ["/settings/enable-banking", "settings.eb.title"],
    ["/settings/notification-channels", "settings.notifications.title"],
    ["/settings/sessions", "settingsSessions.title"],
  ])("opens the view of %s", (pathname, key) => {
    nav.pathname = pathname;
    render(<MobileSettings />);
    expect(screen.getByText(`· ${label(key)}`)).toBeInTheDocument();
    expect(hubRows()).toBe(0);
  });

  it("lands on the hub for a topic the phone has no view of", () => {
    nav.pathname = "/settings/assets";
    render(<MobileSettings />);
    expect(hubRows()).toBeGreaterThan(0);
  });

  it("lets ?s= choose over the address", () => {
    nav.pathname = "/settings/simplefin";
    nav.params = new URLSearchParams("s=banks");
    render(<MobileSettings />);
    expect(screen.getByText(`· ${label("mobile.set.banks")}`)).toBeInTheDocument();
    expect(screen.queryByText(`· ${label("settings.simplefin.title")}`)).toBeNull();
  });
});
