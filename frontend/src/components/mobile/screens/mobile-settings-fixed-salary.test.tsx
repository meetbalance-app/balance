/**
 * A SALARY SETTING THE HOSTING SIDE FIXES IS READ-ONLY ON THE PHONE TOO (#2331).
 *
 * The phone's salary sheet saved the switch, the auto-detect and the day in one call. On a cloud
 * tenant the server refuses a save that names a fixed setting with 403, whole, so one fixed field
 * made the free ones unsavable. The sheet now draws a fixed field read-only with the operator's
 * line and leaves it out of the save.
 */
import { fireEvent, renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";

const save = vi.fn();
const config: { data: Record<string, unknown> } = { data: {} };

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
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useSystemConfig: () => ({ data: config.data, isLoading: false }),
    useUpdateSystemConfig: () => ({ mutate: save, isPending: false }),
  };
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
  useSearchParams: () => new URLSearchParams("s=salary"),
}));

import { MobileSettings } from "./mobile-settings";

const operatorLine = en.settings.trustedProxies.setByOperatorTitle;

function switchFor(name: string): HTMLElement {
  return screen.getByRole("switch", { name });
}

beforeEach(() => {
  save.mockReset();
  config.data = { salary_cycle_enabled: true, salary_day_auto: false, salary_day: 25 };
});

describe("the phone's salary sheet on a tenant whose salary day is fixed", () => {
  it("saves only what the customer may set", () => {
    config.data.fixed_settings = ["salary_day_auto", "salary_day"];
    render(<MobileSettings />);
    fireEvent.click(screen.getByRole("button", { name: en.mobile.save }));
    expect(save).toHaveBeenCalledWith({ salary_cycle_enabled: true });
  });

  it("draws the fixed fields read-only with the operator's line", () => {
    config.data.fixed_settings = ["salary_day_auto", "salary_day"];
    render(<MobileSettings />);
    expect(switchFor(en.mobile.salaryAutoDetect)).toBeDisabled();
    expect(switchFor(en.mobile.salaryUseFinancial)).toBeEnabled();
    expect(screen.getByRole("textbox")).toBeDisabled();
    expect(screen.getAllByText(operatorLine)).toHaveLength(1);
  });

  it("offers no save when nothing the customer may set is left", () => {
    config.data = {
      salary_cycle_enabled: true,
      salary_day_auto: true,
      salary_day: 25,
      fixed_settings: ["salary_cycle_enabled", "salary_day_auto"],
    };
    render(<MobileSettings />);
    expect(screen.getByRole("button", { name: en.mobile.save })).toBeDisabled();
  });

  it("saves all three when nothing is fixed", () => {
    render(<MobileSettings />);
    expect(screen.queryByText(operatorLine)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: en.mobile.save }));
    expect(save).toHaveBeenCalledWith({
      salary_cycle_enabled: true,
      salary_day_auto: false,
      salary_day: 25,
    });
  });
});
