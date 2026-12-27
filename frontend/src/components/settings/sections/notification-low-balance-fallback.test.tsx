/**
 * THE FALLBACK LOW-BALANCE THRESHOLD IS SETTABLE FROM A SCREEN (#921).
 *
 * `LOW_BALANCE_THRESHOLD` is what the low-balance alert falls back to for an account carrying no
 * threshold of its own. `PATCH /system/config` could write it and so could the copilot
 * (`assistant_agent.py` calls `set_setting_override`); no screen could. The five strings that used
 * to front it sat in all 22 locale files rendered by nothing and were deleted in the sweep that
 * found it — so the shape was a setting an assistant could change on request and its owner could
 * not.
 *
 * THIS IS THE ISSUE'S OWN ACCEPTANCE SENTENCE, built as written: *"proven by a test that renders
 * the section, changes the value and asserts the `PATCH /system/config` body carries
 * `low_balance_threshold`."*
 *
 * IT ASSERTS THE BODY, NOT THE CLICK. A test that only checked the mutation fired would pass on a
 * button wired to the wrong field, or to the right field with the typed value dropped — which is
 * the defect worth catching, because the value travels through a string the reader typed.
 */
import { describe, it, expect, vi, beforeEach } from "vitest";
import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";

const mutate = vi.fn();
const config = vi.fn();

vi.mock("@/lib/api", () => ({
  api: {
    system: { config: vi.fn(), updateConfig: vi.fn() },
  },
}));
vi.mock("@/hooks/queries/system", () => ({
  useSystemConfig: () => config(),
  useUpdateSystemConfig: () => ({ mutate, isPending: false }),
}));
vi.mock("@/hooks/use-web-push", () => ({
  useWebPush: () => ({
    state: { supported: false, subscribed: false, permission: "default", loading: false },
    subscribe: vi.fn(),
    unsubscribe: vi.fn(),
    sendTest: vi.fn(),
  }),
}));
vi.mock("@tanstack/react-query", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@tanstack/react-query")>()),
  useQuery: () => ({ data: undefined, isLoading: false }),
  useMutation: () => ({ mutate: vi.fn(), isPending: false }),
  useQueryClient: () => ({ invalidateQueries: vi.fn() }),
}));

import { NotificationMatrixSection } from "./notification-matrix";

beforeEach(() => {
  mutate.mockReset();
  /* `low_balance_auto: false` IS THE SUBJECT OF THIS FILE, not scenery. Her panel 14 gives the
     alert an "Automatic" switch: with it ON the alert works a threshold out per account and there
     is no amount to type, so the field and its Save are not rendered at all. Every case below is
     about the MANUAL path, so the fixture says the switch is off. The switch's own behaviour is
     the case at the foot of this file. */
  config.mockReturnValue({ data: { low_balance_threshold: 25, low_balance_auto: false } });
});

const field = () => screen.getByLabelText(/default low-balance warning/i);

describe("the fallback low-balance threshold", () => {
  it("shows what the server holds, rather than an invented default", async () => {
    renderWithI18n(<NotificationMatrixSection />);
    await waitFor(() => expect((field() as HTMLInputElement).value).toBe("25"));
  });

  it("opens empty, not at 0, on a threshold that is no number (#1850)", async () => {
    config.mockReturnValue({ data: { low_balance_threshold: null, low_balance_auto: false } });
    renderWithI18n(<NotificationMatrixSection />);
    await waitFor(() => expect((field() as HTMLInputElement).value).toBe(""));
  });

  it("sends the typed value as low_balance_threshold", async () => {
    renderWithI18n(<NotificationMatrixSection />);
    await waitFor(() => expect((field() as HTMLInputElement).value).toBe("25"));

    fireEvent.change(field(), { target: { value: "150" } });
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    await waitFor(() => expect(mutate).toHaveBeenCalled());
    expect(mutate.mock.calls[0]![0]).toEqual({ low_balance_threshold: 150 });
  });

  it("accepts the comma a European reader types", () => {
    /* The value travels through `MoneyInput` and `parseMoney` for exactly this reason: read with a
       bare `Number()`, "12,50" is NaN and the save would either send nothing or send garbage. */
    renderWithI18n(<NotificationMatrixSection />);
    fireEvent.change(field(), { target: { value: "12,50" } });
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(mutate).toHaveBeenCalledWith({ low_balance_threshold: 12.5 }, expect.anything());
  });

  it("refuses to send when the field cannot be read as an amount", () => {
    /* Zero is a legal value here — the backend reads it as "off" — so the guard has to be
       "unparseable", never "falsy". A `!fallbackParsed` test would have made 0 unsavable, which is
       the one value a reader needs to switch the warning off. */
    renderWithI18n(<NotificationMatrixSection />);
    fireEvent.change(field(), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    expect(mutate).not.toHaveBeenCalled();

    fireEvent.change(field(), { target: { value: "0" } });
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));
    expect(mutate).toHaveBeenCalledWith({ low_balance_threshold: 0 }, expect.anything());
  });

  it("says why it refuses a figure it cannot read (#1576)", () => {
    /* Her answer B1 of 24 September 2026. The Save was only switched off, so the refusal had no
       sentence; and "12,5,0" was read as 1250 and sent. */
    renderWithI18n(<NotificationMatrixSection />);
    fireEvent.change(field(), { target: { value: "12,5,0" } });
    fireEvent.click(screen.getByRole("button", { name: /^save$/i }));

    expect(mutate).not.toHaveBeenCalled();
    const refusal = screen.getByText("I can't read that amount.");
    expect(refusal).toHaveAttribute("role", "alert");
    expect(field()).toHaveAttribute("aria-invalid", "true");
    expect(field()).toHaveAttribute("aria-describedby", refusal.id);

    fireEvent.change(field(), { target: { value: "12,50" } });
    expect(screen.queryByText("I can't read that amount.")).toBeNull();
  });

  it("hides the amount while the alert works its own threshold out", async () => {
    /* THE SWITCH IS NOT DECORATION: with `low_balance_auto` on there is nothing to type, and a
       field offering an amount that the alert will not use is worse than no field. This is also
       the DEFAULT — the backend's `LOW_BALANCE_AUTO` is true — so it is what a fresh install
       shows. */
    config.mockReturnValue({ data: { low_balance_threshold: 25, low_balance_auto: true } });
    renderWithI18n(<NotificationMatrixSection />);
    await waitFor(() => expect(screen.queryByLabelText(/default low-balance warning/i)).toBeNull());
  });

  it("sends the switch itself, and sends nothing else with it", async () => {
    config.mockReturnValue({ data: { low_balance_threshold: 25, low_balance_auto: false } });
    renderWithI18n(<NotificationMatrixSection />);
    const toggle = await screen.findByLabelText(/automatic/i);
    fireEvent.click(toggle);
    await waitFor(() => expect(mutate).toHaveBeenCalled());
    expect(mutate.mock.calls[0]![0]).toEqual({ low_balance_auto: true });
  });
});
