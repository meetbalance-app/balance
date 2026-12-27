import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import * as useApi from "@/hooks/use-api";
import nl from "@/lib/i18n/messages/nl.json";
import type { AccountRead, DashboardAlert, SafeToSpend } from "@/lib/types";

import { alertText, BoxNotices, InsightsPills } from "./insights-pills";

/**
 * The notification's way through to the fix — issue #413.
 *
 * A warning that says your spending counts twice and then does not say where you fix it is half a
 * door. It opens the SAME dialog the account row in Settings opens: two ways in, one place, rather
 * than two forms.
 */

vi.mock("framer-motion", async () => {
  const React = await import("react");
  const motion = new Proxy(
    {},
    {
      get: (_t, key) => {
        const tag = typeof key === "string" ? key : "div";
        const Comp = React.forwardRef(
          ({ children, ...props }: { children?: ReactNode; [k: string]: unknown }, ref) =>
            React.createElement(tag, { ...props, ref }, children),
        );
        Comp.displayName = `motion.${tag}`;
        return Comp;
      },
    },
  );
  return { AnimatePresence: ({ children }: { children: ReactNode }) => <>{children}</>, motion };
});

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/hooks/use-api", () => ({
  useAccounts: vi.fn(),
  useAcknowledgeDashboardAlert: vi.fn(),
  useDashboardAlerts: vi.fn(),
  useDashboardInsights: vi.fn(),
  useSafeToSpend: vi.fn(),
  useQuestionsStrip: () => ({ data: undefined }),
  // Used by the dialog this notification opens — the REAL dialog, not a stub: the thing under
  // test is that the notification reaches it.
  useSettlementCandidates: vi.fn(),
  useUpdateAccount: vi.fn(),
  // #603: the two handlings on a loose transfer leg are the row's own PATCH.
  usePatchTransaction: vi.fn(),
  /* A RESOLVER, not a query. `useCategoryName` returns `(id, fallback) => string`; `alertText`
     and `insightLabel` are handed it as an argument, so a `vi.fn()` returning undefined would
     throw the moment a budget alert is rendered. */
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

const card: AccountRead = {
  id: "card",
  iban: "1c1c1c1c-1111-2222-3333-444444444444",
  name: "ICS Visa",
  balance: -250,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: "card",
  balance_source: "provider",
  balance_as_of: null,
  account_kind_source: "bank",
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
};

const alert: DashboardAlert = {
  id: "card_settlement_unknown:card",
  kind: "card_settlement_unknown",
  severity: "warning",
  label: "ICS Visa",
  amount: null,
  limit: null,
  pct: null,
  message: null,
  category_id: null,
  account_id: "card",
} as DashboardAlert;

function mount(alerts: DashboardAlert[], safe?: Partial<SafeToSpend>) {
  // The hook returns the array itself, not a wrapper — `alertsData ?? []` is mapped directly.
  vi.mocked(useApi.useDashboardAlerts).mockReturnValue({
    data: alerts,
  } as unknown as ReturnType<typeof useApi.useDashboardAlerts>);
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [card],
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useDashboardInsights).mockReturnValue({
    data: [],
  } as unknown as ReturnType<typeof useApi.useDashboardInsights>);
  vi.mocked(useApi.useAcknowledgeDashboardAlert).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useAcknowledgeDashboardAlert>);
  vi.mocked(useApi.useSafeToSpend).mockReturnValue({
    data: safe,
  } as unknown as ReturnType<typeof useApi.useSafeToSpend>);
  vi.mocked(useApi.useSettlementCandidates).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSettlementCandidates>);
  vi.mocked(useApi.useUpdateAccount).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useUpdateAccount>);
  vi.mocked(useApi.usePatchTransaction).mockReturnValue({
    mutate: patchMutate,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.usePatchTransaction>);
  render(<InsightsPills />);
}

const patchMutate = vi.fn();

describe("the card-settlement notification", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("leads to the place the fact is supplied, not just to the news", async () => {
    // TWO alerts, because the strip shows one inline and the rest behind the counter — the row
    // with the way through lives in that panel. A warning that says your spending counts twice
    // and then does not say where you fix it is half a door.
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
      alert,
    ] as DashboardAlert[]);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    await user.click(screen.getByRole("button", { name: /set the settlement account/i }));

    expect(screen.getByText(/which payment settles this card/i)).toBeInTheDocument();
  });

  it("offers nothing to click on a notification with nowhere to go", () => {
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
    ] as DashboardAlert[]);

    expect(
      screen.queryByRole("button", { name: /set the settlement account/i }),
    ).not.toBeInTheDocument();
  });
});

/**
 * #603 — one leg of a transfer stands alone, and the notification says so per account, with the
 * two handlings her form names: mark the other leg (only when the server found exactly one
 * look-alike) or say it is not a transfer. Both are the row's ordinary PATCH.
 */
describe("the loose-transfer-leg notification", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    patchMutate.mockReset();
  });

  const loose: DashboardAlert = {
    ...alert,
    id: "transfer_leg_loose:sav",
    kind: "transfer_leg_loose",
    label: "Savings Buffer",
    amount: 40000,
    account_id: "sav",
    count: 3,
    transaction_id: "in",
    counterpart_id: "out",
  } as DashboardAlert;

  it("names the account, the largest leg and the rest, and offers both handlings", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
      loose,
    ]);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(
      screen.getByText("One leg of a transfer stands alone: €40,000 on Savings Buffer and 2 more"),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Mark the other leg as a transfer" }));
    expect(patchMutate).toHaveBeenCalledWith({ id: "out", body: { is_internal_transfer: true } });
  });

  it("takes the mark off this leg on Not a transfer", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
      loose,
    ]);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    await user.click(screen.getByRole("button", { name: "Not a transfer" }));
    expect(patchMutate).toHaveBeenCalledWith({ id: "in", body: { is_internal_transfer: false } });
  });

  it("offers only the second handling when no look-alike was found", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
      { ...loose, count: 1, counterpart_id: null },
    ]);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(
      screen.getByText("One leg of a transfer stands alone: €40,000 on Savings Buffer"),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Mark the other leg as a transfer" })).toBeNull();
    expect(screen.getByRole("button", { name: "Not a transfer" })).toBeInTheDocument();
  });
});

/* THE BOX IS NOT THE MONEY — #765 §5, the owner's decision of 20 September 2026. Disk space and
   backup health are about the machine; the money line is reserved for one thing about your money,
   so they get a row of their own under the page head. */
describe("the box's own row", () => {
  const lowDisk: DashboardAlert = {
    id: "low_disk",
    kind: "low_disk",
    severity: "warning",
    label: "disk",
    amount: null,
    limit: null,
    pct: 91,
    message: "3 GB free",
    category_id: null,
    account_id: null,
  } as DashboardAlert;
  const overrun: DashboardAlert = {
    id: "budget:cat_groceries",
    kind: "budget_overrun",
    severity: "warning",
    label: "Groceries",
    amount: 96,
    limit: 100,
    pct: 96,
    message: null,
    category_id: "cat_groceries",
    account_id: null,
  } as DashboardAlert;

  it("keeps disk space out of the money line and puts it in its own row", () => {
    mount([lowDisk, overrun]);
    const moneyLine = screen.getByRole("list", { name: "Notifications" });
    expect(moneyLine.textContent).toContain("Groceries");
    expect(moneyLine.textContent).not.toContain("disk space");
  });

  it("draws the row only while there is a box notice", () => {
    mount([overrun]);
    expect(document.querySelector("[data-box-notices]")).toBeNull();
  });

  it("names the box notice in its row, with the kind's glyph in front", () => {
    vi.mocked(useApi.useDashboardAlerts).mockReturnValue({
      data: [lowDisk],
    } as unknown as ReturnType<typeof useApi.useDashboardAlerts>);
    vi.mocked(useApi.useAcknowledgeDashboardAlert).mockReturnValue({
      mutate: vi.fn(),
      isPending: false,
    } as unknown as ReturnType<typeof useApi.useAcknowledgeDashboardAlert>);
    render(<BoxNotices />);
    const row = document.querySelector("[data-box-notices]");
    expect(row).not.toBeNull();
    expect(row?.textContent).toContain("Low disk space (91% used)");
    expect(row?.querySelector("svg")).not.toBeNull();
  });

  /* #2081: an installation without a recovery key is asked for one, in the box row, until it exists. */
  it("asks for a recovery key in the box row, not in the money line", () => {
    const noKey = {
      id: "backup_recovery_key_missing",
      kind: "backup_recovery_key_missing",
      severity: "warning",
      label: "No recovery key for the backups",
      amount: null,
      limit: null,
      pct: null,
      message: "Until there is one, a copy of the database opens only with this server's .env.",
      category_id: null,
      account_id: null,
    } as DashboardAlert;
    mount([noKey, overrun]);
    expect(screen.getByRole("list", { name: "Notifications" }).textContent).not.toContain(
      "recovery key",
    );

    render(<BoxNotices />);
    const row = document.querySelector("[data-box-notices]");
    expect(row?.textContent).toContain("Make a recovery key for your backups");
    expect(row?.querySelector("svg")).not.toBeNull();
  });
});

/* #1984: a planned payment no rate prices only adds, so the priced ones are the least the month
   lands at. The pace notification says "at least", and in place of a projection nobody can state
   it says why there is none. */
describe("the pace notification over a plan with an unpriced payment", () => {
  const pace = (amount: number | null): DashboardAlert =>
    ({
      id: "budget_pace:cat_fixed",
      kind: "budget_pace",
      severity: "warning",
      label: "Fixed costs",
      amount,
      limit: 100,
      pct: 115,
      message: null,
      category_id: "cat_fixed",
      account_id: null,
    }) as DashboardAlert;

  it("says the least it lands at, and why the projection is missing", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
      pace(null),
    ]);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(screen.getByText("Fixed costs on pace for at least 115% of budget")).toBeInTheDocument();
    expect(
      screen.getByText("A planned payment has no exchange rate, so it is not in this figure"),
    ).toBeInTheDocument();
  });

  it("keeps the plain projection when every payment has a price", () => {
    mount([pace(115)]);
    const moneyLine = screen.getByRole("list", { name: "Notifications" });
    expect(moneyLine.textContent).toContain("Fixed costs on pace for 115% of budget");
    expect(moneyLine.textContent).not.toContain("at least");
  });
});

describe("the line with nothing on it (her answer A13, #2181)", () => {
  /* Her answer of 5 October 2026: the card says only the first sentence. The second explained
     the design to the reader and does not belong on the card. */
  it("says only that nothing needs attention", () => {
    mount([]);
    const moneyLine = screen.getByRole("list", { name: "Notifications" });
    expect(moneyLine.textContent).toBe("Nothing needs your attention.");
  });

  it("says the same single sentence in Dutch", () => {
    expect(nl.alerts.emptyLine).toBe("Niets dat je aandacht vraagt.");
  });
});

/* #2186: one notice for every past month still open, counted and translated — it was one
   untranslated "A month never closed" per month — and, after the catch-up close, a quiet one that
   says how many months it closed and that a copy came first. */
describe("the open-month notices", () => {
  const unclosed = (count: number): DashboardAlert =>
    ({
      id: "month_unclosed",
      kind: "month_unclosed",
      severity: "warning",
      label: `${count} past month(s) never closed`,
      amount: count,
      limit: null,
      pct: null,
      message: "Balance closes them itself, after a copy, at its next start.",
      category_id: null,
      account_id: null,
    }) as DashboardAlert;

  it("counts the open months in one translated notice", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
      unclosed(3),
    ]);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(screen.getByText("3 past months are still open")).toBeInTheDocument();
    expect(
      screen.getByText(
        "Balance closes them by itself after its next start, or says why above your envelopes",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/never closed/)).toBeNull();
  });

  it("says one month in the singular", () => {
    mount([unclosed(1)]);
    const moneyLine = screen.getByRole("list", { name: "Notifications" });
    expect(moneyLine.textContent).toContain("1 past month is still open");
  });

  it("tells the reader how many months the catch-up closed", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount([
      { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
      {
        ...unclosed(2),
        id: "months_closed:2026-10-06T08:02:00",
        kind: "months_closed",
        severity: "info",
        label: "2 past month(s) closed",
        message: "Balance closed the past months still open, 2026-08 to 2026-09.",
      } as DashboardAlert,
    ]);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(screen.getByText("Balance closed 2 past months")).toBeInTheDocument();
    expect(
      screen.getByText(
        "It made a copy of your data first. Your envelopes and Ready to assign stay as they were.",
      ),
    ).toBeInTheDocument();
  });
});

/* A KIND THIS SCREEN HAS NO SENTENCE FOR STILL NAMES ITS CATEGORY IN THE READER'S WORDS (#2239,
   item 1). The fallback printed the backend's `label` as sent, and the seeded category names are
   English on every install, so an unknown kind carrying a category read "Groceries" to a Dutch
   reader where every known budget kind reads "Boodschappen". */
describe("an alert kind the screen has no sentence for", () => {
  const unknown = {
    ...alert,
    id: "x",
    kind: "something_new" as DashboardAlert["kind"],
    label: "Groceries",
    message: "Backend detail",
    category_id: "cat-groceries",
  } as DashboardAlert;
  const catName = (id: string, fallback: string) =>
    id === "cat-groceries" ? "Boodschappen" : fallback;
  const t = ((key: string) => key) as unknown as Parameters<typeof alertText>[1];

  it("resolves its category through the reader's category names", () => {
    expect(alertText(unknown, t, catName)).toEqual({
      label: "Boodschappen",
      detail: "Backend detail",
    });
  });

  it("keeps the backend's label when it carries no category", () => {
    expect(alertText({ ...unknown, category_id: null }, t, catName).label).toBe("Groceries");
  });
});

/* #3065: after "same", a card payee's bills keep one row in Safe to spend, at zero, only to carry the
   answer: its card's balance is what is set aside for it. That row is no bill. It makes no "~€0"
   pill, and it does not hide the payee's own upcoming-bill alert, which names what will leave. */
describe("a row its card covers", () => {
  const covered = {
    label: "ICS Card Services",
    amount: 0,
    expected_date: "2026-05-18",
    category_id: null,
    covered_by_card: true,
    duplicate: {
      key_kind: "iban",
      key_value: "NL00ICSC0000000001",
      streams: "a,b",
      state: "same" as const,
    },
  };
  const upcomingAlert = {
    ...alert,
    id: "upcoming_bill:ics",
    kind: "upcoming_bill",
    severity: "warning",
    label: "ICS Card Services",
    amount: 29.99,
    account_id: null,
    deadline: "2026-05-18",
  } as DashboardAlert;

  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("keeps the payee's upcoming-bill alert, with its amount, and shows no zero pill", async () => {
    // A second alert in front, so the payee's line goes behind the counter, where its amount is shown.
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const lowBalance = { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Checking" };
    mount([lowBalance as DashboardAlert, upcomingAlert], { bills: [covered] });

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(screen.getByText("ICS Card Services expected 18 May")).toBeInTheDocument();
    // The line rounds to whole euros: 29.99 reads ~€30, and the zero row would read ~€0.
    expect(screen.getByText("~€30")).toBeInTheDocument();
    expect(screen.queryByText("~€0")).toBeNull();
  });

  it("takes no place beside a real bill", () => {
    const netflix = {
      label: "Netflix",
      amount: 9.99,
      expected_date: "2026-05-20",
      category_id: null,
    };
    mount([], { bills: [covered, netflix] });
    const moneyLine = screen.getByRole("list", { name: "Notifications" });
    expect(moneyLine.textContent).toContain("Netflix expected");
    expect(moneyLine.textContent).not.toContain("ICS Card Services");
    expect(screen.queryByRole("button", { name: /notifications \+1/i })).toBeNull();
  });
});
