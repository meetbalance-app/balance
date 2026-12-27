/**
 * Her `Terugkerend versturen` dialog (§24), in its states.
 *
 * SETTING UP: three rhythm chips, three days, a read-only window line that follows the rhythm,
 * recipients as chips fed by one input, and `Inschakelen` sends the LIST and the active locale —
 * never a locale field, never `xlsx`.
 * ON: `Volgende` with the window in her words, how many went out, who it goes to, one line per
 * send with `Bekijken` only where a version exists, and `Stoppen` that asks nothing.
 * NOT A REPORT YET: her rule box and the way forward, nothing else.
 */
import { act, fireEvent, screen } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import en from "@/lib/i18n/messages/en.json";
import type { ReportSubscriptionDispatchRecord, ReportSubscriptionRecord } from "@/lib/types";
import { renderWithI18n } from "@/test/render";

const S = en.reports.builderUi.schedule;

const createMutate = vi.fn();
const updateMutate = vi.fn();
const updateSync = vi.fn();
let subscriptions: ReportSubscriptionRecord[] = [];
let dispatches: ReportSubscriptionDispatchRecord[] = [];

vi.mock("@/hooks/use-api", () => ({
  useReportSubscriptions: () => ({ data: subscriptions }),
  useReportSubscriptionDispatches: () => ({ data: dispatches }),
  useCreateReportSubscription: () => ({ mutateAsync: createMutate, isPending: false }),
  useUpdateReportSubscription: () => ({
    mutateAsync: updateMutate,
    mutate: updateSync,
    isPending: false,
  }),
}));

import { getActiveBcp47 } from "@/lib/i18n/runtime";

vi.mock("@/lib/i18n/runtime", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/i18n/runtime")>();
  return { ...real, getActiveBcp47: vi.fn(real.getActiveBcp47) };
});

import { ReportScheduleDialog } from "./report-schedule-dialog";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const mounted: Array<{ unmount: () => void }> = [];
afterEach(() => {
  while (mounted.length) mounted.pop()?.unmount();
  subscriptions = [];
  dispatches = [];
  createMutate.mockReset();
  updateMutate.mockReset();
  updateSync.mockReset();
  vi.mocked(getActiveBcp47).mockReset();
  vi.mocked(getActiveBcp47).mockImplementation(() => "en-GB");
});

describe("R13 in the send history", () => {
  it.each(["lt-LT", "fi-FI", "cs-CZ", "sk-SK", "bg-BG"])(
    "%s: a send's day carries a month NAME, not a number",
    (tag) => {
      /* Measured 13 September (rang1 row 27): `month: "short"` answers these five with digits
         ("08-13", "13.8"), and the dialog printed them. */
      vi.mocked(getActiveBcp47).mockReturnValue(tag);
      subscriptions = [schedule()];
      dispatches = [
        {
          id: "d2",
          sent_at: "2026-08-13T04:40:00Z",
          period_from: "2026-07-01",
          period_to: "2026-07-31",
          archive_id: "arc_2",
          pages: 3,
          recipients: ["erik@example.com"],
          status: "sent",
          error: null,
        },
      ];
      open();
      const row = document.querySelector("[data-schedule-history] li")?.textContent ?? "";
      const day = row.split(" ·")[0] ?? "";
      expect(/\p{L}{2,}/u.test(day.replace(/\d/g, "")), `${tag}: ${day}`).toBe(true);
    },
  );
});

function schedule(overrides: Partial<ReportSubscriptionRecord> = {}): ReportSubscriptionRecord {
  return {
    id: "rpt_sub_1",
    user_id: 1,
    name: "Household cashflow",
    recipient_email: "erik@example.com",
    report_format: "pdf",
    template_id: "tpl_1",
    period_strategy: "previous_month",
    locale: "en",
    day_of_month: 1,
    is_active: true,
    last_sent_at: "2026-08-01T04:40:00Z",
    last_sent_period: "2026-07-01..2026-07-31",
    last_error: null,
    created_at: "2026-06-01T00:00:00Z",
    updated_at: "2026-08-01T00:00:00Z",
    recipients: ["erik@example.com", "marit@example.com"],
    next_run_date: "2026-09-01",
    next_period_from: "2026-08-01",
    next_period_to: "2026-08-31",
    sent_count: 3,
    ...overrides,
  };
}

function open(props: Partial<Parameters<typeof ReportScheduleDialog>[0]> = {}) {
  const view = renderWithI18n(
    <ReportScheduleDialog
      open
      onClose={vi.fn()}
      templateId="tpl_1"
      templateName="Household cashflow"
      {...props}
    />,
  );
  mounted.push(view);
  return view;
}

describe("setting a schedule up", () => {
  it("offers her three rhythms, her three days, and a window line that follows the rhythm", () => {
    open();
    expect(document.querySelector("[data-schedule-form]")).not.toBeNull();
    for (const name of [
      S.rhythm.previous_month,
      S.rhythm.previous_quarter,
      S.rhythm.previous_year,
    ]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    expect(document.querySelector("[data-schedule-window]")?.textContent).toBe(
      S.window.previous_month,
    );
    fireEvent.click(screen.getByRole("button", { name: S.rhythm.previous_quarter }));
    expect(document.querySelector("[data-schedule-window]")?.textContent).toBe(
      S.window.previous_quarter,
    );
    /* THE DAY IS A SELECT WITH THREE ENTRIES, one of them "the last day". */
    expect(document.querySelector("[data-schedule-day]")?.textContent).toContain(S.day["1"]);
    /* AND NO LOCALE FIELD, NO FORMAT CHOICE: her dialog has neither. */
    expect(screen.queryByText(/locale/i)).toBeNull();
    expect(screen.getByText(S.pdfAttachment)).toBeInTheDocument();
  });

  it("turns typed addresses into chips and refuses one that is not an address", () => {
    open();
    const input = document.querySelector<HTMLInputElement>("[data-schedule-add]")!;
    fireEvent.change(input, { target: { value: "Erik@Example.com" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(document.querySelector('[data-recipient="erik@example.com"]')).not.toBeNull();
    expect(input.value).toBe("");

    fireEvent.change(input, { target: { value: "not an address" } });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(screen.getByText(S.addressInvalid)).toBeInTheDocument();
    expect(document.querySelectorAll("[data-recipient]")).toHaveLength(1);

    fireEvent.click(
      screen.getByRole("button", {
        name: S.removeRecipient.replace("{address}", "erik@example.com"),
      }),
    );
    expect(document.querySelectorAll("[data-recipient]")).toHaveLength(0);
  });

  it("enables with the list, the rhythm, the day, a PDF and the active locale", async () => {
    createMutate.mockResolvedValue(schedule());
    open();
    const input = document.querySelector<HTMLInputElement>("[data-schedule-add]")!;
    fireEvent.change(input, { target: { value: "erik@example.com" } });
    fireEvent.keyDown(input, { key: "Enter" });
    fireEvent.change(input, { target: { value: "marit@example.com" } });
    fireEvent.click(screen.getByRole("button", { name: S.rhythm.previous_year }));
    await act(async () => {
      fireEvent.click(document.querySelector("[data-schedule-enable]")!);
    });
    expect(createMutate).toHaveBeenCalledTimes(1);
    const body = createMutate.mock.calls[0]![0];
    expect(body).toMatchObject({
      name: "Household cashflow",
      template_id: "tpl_1",
      report_format: "pdf",
      period_strategy: "previous_year",
      day_of_month: 1,
      recipients: ["erik@example.com", "marit@example.com"],
      is_active: true,
    });
    expect(typeof body.locale).toBe("string");
    expect(body.recipient_email).toBeUndefined();
  });

  it("will not enable with nobody on the list", () => {
    open();
    expect(document.querySelector<HTMLButtonElement>("[data-schedule-enable]")?.disabled).toBe(
      true,
    );
  });
});

describe("a schedule that is on", () => {
  it("shows the next send with its window, the count, the list, and one line per send", () => {
    subscriptions = [schedule()];
    dispatches = [
      {
        id: "d2",
        sent_at: "2026-08-01T04:40:00Z",
        period_from: "2026-07-01",
        period_to: "2026-07-31",
        archive_id: "arc_2",
        pages: 3,
        recipients: ["erik@example.com", "marit@example.com"],
        status: "sent",
        error: null,
      },
      {
        id: "d1",
        sent_at: "2026-07-01T04:40:00Z",
        period_from: "2026-06-01",
        period_to: "2026-06-30",
        archive_id: null,
        pages: null,
        recipients: ["erik@example.com"],
        status: "failed",
        error: "renderer down",
      },
    ];
    open();
    expect(document.querySelector("[data-schedule-on]")).not.toBeNull();
    const next = document.querySelector("[data-schedule-next]")?.textContent ?? "";
    expect(next).toContain("1");
    expect(next).toContain(S.inTheMorning);
    expect(next).toMatch(/2026/);
    expect(document.querySelector("[data-schedule-sent]")?.textContent).toContain(
      S.sentTimes_plural.replace("{count}", "3"),
    );
    expect(document.querySelector("[data-schedule-to]")?.textContent).toBe(
      "erik@example.com, marit@example.com",
    );
    const rows = document.querySelectorAll("[data-schedule-history] li");
    expect(rows).toHaveLength(2);
    expect(rows[0]?.querySelector("[data-dispatch-open]")).not.toBeNull();
    expect(rows[0]?.textContent).toContain("3 pages");
    expect(rows[1]?.querySelector("[data-dispatch-open]")).toBeNull();
    expect(rows[1]?.textContent).toContain(S.notSent);
    expect(screen.getByText(S.versionsKept)).toBeInTheDocument();
  });

  it("stops without asking, closes, and offers the way back on the pill", async () => {
    subscriptions = [schedule()];
    updateMutate.mockResolvedValue(schedule({ is_active: false }));
    const onClose = vi.fn();
    open({ onClose });
    await act(async () => {
      fireEvent.click(document.querySelector("[data-schedule-stop]")!);
    });
    expect(updateMutate).toHaveBeenCalledWith({
      subscriptionId: "rpt_sub_1",
      body: { is_active: false },
    });
    /* The parent owns `open`; what the dialog owes is the call. */
    expect(onClose).toHaveBeenCalled();
    expect(screen.getByText(S.stopped)).toBeInTheDocument();
    /* THE PILL'S ONE BUTTON puts it back on. */
    const undo = screen.getByRole("button", { name: en.common.undo });
    fireEvent.click(undo);
    expect(updateSync).toHaveBeenCalledWith({
      subscriptionId: "rpt_sub_1",
      body: { is_active: true },
    });
  });

  it("opens a stopped schedule in the form, prefilled, so enabling is one press", () => {
    subscriptions = [schedule({ is_active: false, period_strategy: "previous_quarter" })];
    open();
    expect(document.querySelector("[data-schedule-form]")).not.toBeNull();
    expect(
      screen.getByRole("button", { name: S.rhythm.previous_quarter }).getAttribute("aria-pressed"),
    ).toBe("true");
    expect(document.querySelectorAll("[data-recipient]")).toHaveLength(2);
    expect(document.querySelector("[data-schedule-enable]")?.textContent).toBe(S.enable);
  });

  it("switches to the form on Wijzigen and saves through the schedule's own id", async () => {
    subscriptions = [schedule()];
    updateMutate.mockResolvedValue(schedule());
    open();
    fireEvent.click(screen.getByRole("button", { name: S.change }));
    expect(document.querySelector("[data-schedule-form]")).not.toBeNull();
    await act(async () => {
      fireEvent.click(document.querySelector("[data-schedule-enable]")!);
    });
    expect(updateMutate).toHaveBeenCalledTimes(1);
    expect(updateMutate.mock.calls[0]![0]).toMatchObject({
      subscriptionId: "rpt_sub_1",
      body: { recipients: ["erik@example.com", "marit@example.com"], report_format: "pdf" },
    });
  });
});

describe("a sheet that is not a report yet", () => {
  it("says so with the way forward, and offers no form", () => {
    const onSaveFirst = vi.fn();
    open({ templateId: null, onSaveFirst });
    expect(document.querySelector("[data-schedule-form]")).toBeNull();
    expect(screen.getByText(S.unsavedTitle)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: S.saveFirst }));
    expect(onSaveFirst).toHaveBeenCalled();
  });
});

describe("an address typed and the button pressed, without Enter", () => {
  it("does not grow a chip row above the field on blur, so the button stays where the pointer is", async () => {
    /* Measured by the e2e chain, 13 September: the blur drew the chip row ABOVE the field, the
       button moved down between mousedown and mouseup, and the click landed on nothing — a chip,
       no request. The field keeps the address; `enable()` reads it. */
    createMutate.mockResolvedValue(schedule());
    open();
    const input = document.querySelector<HTMLInputElement>("[data-schedule-add]")!;
    fireEvent.change(input, { target: { value: "chain@example.com" } });
    fireEvent.blur(input);
    expect(document.querySelectorAll("[data-recipient]"), "no chip on blur").toHaveLength(0);
    expect(input.value, "the address stays in the field").toBe("chain@example.com");
    await act(async () => {
      fireEvent.click(document.querySelector("[data-schedule-enable]")!);
    });
    expect(createMutate).toHaveBeenCalledTimes(1);
    expect(createMutate.mock.calls[0]![0]).toMatchObject({ recipients: ["chain@example.com"] });
  });
});
