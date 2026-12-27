/**
 * audit13 MOB: the phone's salary sheet saves a different day than the reader typed.
 *
 * mobile-settings.tsx clamped the day to 1..28 (`Math.min(28, ...)`); the desktop field
 * (settings/sections/salary-cycle.tsx:366-374) takes 1..31 and the server accepts 1..31
 * (backend/app/schemas/system.py:254-258, `ge=1, le=31`; `clamp_day` folds a short month to its end).
 * The phone's field keeps showing what was typed, so nothing says 28 was stored.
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

beforeEach(() => {
  save.mockReset();
  config.data = { salary_cycle_enabled: true, salary_day_auto: false, salary_day: 25 };
});

describe("audit13 MOB: the phone's salary day is the day the reader typed", () => {
  it.each([29, 30, 31])("saves the %ith as the day typed", (typed) => {
    render(<MobileSettings />);
    const box = screen.getByRole("textbox");
    fireEvent.change(box, { target: { value: String(typed) } });
    fireEvent.click(screen.getByRole("button", { name: en.mobile.save }));
    const sent = save.mock.calls[0]?.[0] as { salary_day?: number } | undefined;
    expect(
      sent?.salary_day,
      `the reader typed ${typed} (the desktop and the server take 1-31); the phone sends ` +
        `salary_day=${sent?.salary_day} and its field still reads "${(box as HTMLInputElement).value}"`,
    ).toBe(typed);
  });
});
