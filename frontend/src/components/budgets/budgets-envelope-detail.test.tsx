import { renderWithI18n as render, screen, waitFor } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

import * as useApi from "@/hooks/use-api";
import * as newest from "@/lib/newest-on-categories";
import { BudgetsEnvelopeDetail } from "./budgets-envelope-detail";
import { formatEur } from "@/lib/utils";
import type { BudgetEnvelopeBoard } from "@/lib/types";

type EnvelopeRow = BudgetEnvelopeBoard["items"][number];

/**
 * The envelope detail (her §7), and what it is for is SETTING a target rather than reading one.
 *
 * The cases below are the ones where a target can be half-set and look finished: a kind with no
 * amount, a dated kind with no date, an emptied field that might mean "zero" or might mean "none".
 * Each of those is an envelope that quietly asks for nothing while the screen looks settled.
 */
vi.mock("@/lib/newest-on-categories", () => ({ useNewestOnCategories: vi.fn() }));
vi.mock("@/hooks/use-api", () => ({
  useUpdateCategory: vi.fn(),
  /* A WHOLE-MODULE FACTORY MUST LIST EVERY EXPORT THE COMPONENT IMPORTS, and it fails on the first
     one missing -- taking every case in the file with it. Adding a hook to a component is also a
     change to its tests; this is the sixth time that has bitten in this directory. */
  useEnvelopeMovements: vi.fn(() => ({ data: [], isLoading: false })),
  useEnvelopeTrend: vi.fn(() => ({ data: [], isLoading: false })),
  useCategoryName: vi.fn(() => (_id: string, fallback: string) => fallback),
}));

/* HER ACTION ROW IS STUBBED, and the reason is the mock above rather than a preference. A
   whole-module factory has to list every export the render reaches, and the action row pulls six
   more hooks out of `use-api` — so every case in this file would die on a missing export instead
   of on its own assertion. The row is measured next door, in `budgets-envelope-actions.test.tsx`. */
vi.mock("@/components/budgets/budgets-envelope-actions", () => ({
  BudgetsEnvelopeActions: () => <div data-testid="the-actions" />,
}));

const row = (over: Partial<EnvelopeRow> = {}): EnvelopeRow => ({
  base_currency: "EUR",
  envelope_id: "env_1",
  month_key: "2026-09",
  category_id: "cat_clothing",
  category_name: "Clothing",
  category_color: null,
  category_icon: null,
  parent_id: null,
  parent_name: null,
  rollover_enabled: true,
  status: "open",
  opening_balance: 0,
  budgeted_amount: 100,
  spent_amount: 129,
  available_amount: -29,
  target_amount: 85,
  target_type: "monthly",
  target_date: null,
  target_due_day: null,
  target_snoozed_month: null,
  note: null,
  target_needed: 20,
  suggested_allocation: 0,
  planned_amount: 0,
  refunded_amount: 0,
  own_spent_gross: 0,
  branch_lines: [],
  planned_count: 0,
  planned_unmeasured: false,
  planned_charges: [],
  planned_next_date: null,
  expected_end_of_month: null,
  ...over,
});

let updateMutate: ReturnType<typeof vi.fn>;

function movements(items: unknown[]) {
  vi.mocked(useApi.useEnvelopeMovements).mockReturnValue({
    data: items,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useEnvelopeMovements>);
}

function transactions(items: unknown[]) {
  vi.mocked(newest.useNewestOnCategories).mockReturnValue({
    data: { items, total: items.length },
    isLoading: false,
  } as unknown as ReturnType<typeof newest.useNewestOnCategories>);
}

function trend(months: unknown[]) {
  vi.mocked(useApi.useEnvelopeTrend).mockReturnValue({
    data: months,
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useEnvelopeTrend>);
}

beforeEach(() => {
  vi.clearAllMocks();
  updateMutate = vi.fn().mockResolvedValue({});
  vi.mocked(useApi.useUpdateCategory).mockReturnValue({
    mutateAsync: updateMutate,
    isPending: false,
  } as never);
  transactions([]);
  movements([]);
  trend([]);
});

const draw = (over: Partial<EnvelopeRow> = {}) =>
  render(<BudgetsEnvelopeDetail row={row(over)} name="Clothing" monthKey="2026-09" />);

const amountField = () => screen.getByLabelText(/target amount/i);

describe("the envelope detail", () => {
  it("asks its month's rows in the board's own scope, the rows its Spent counts (#2825, DRL-1)", () => {
    draw();
    expect(vi.mocked(newest.useNewestOnCategories)).toHaveBeenCalledWith(
      expect.objectContaining({
        from_date: "2026-09-01",
        to_date: "2026-09-30",
        budget_scope: true,
      }),
    );
  });

  it("asks for the whole branch its Spent folds, not its own category alone (#2825, TXN-8)", () => {
    /* A booking on a subcategory counts in the envelope's Spent (#1255); asked by the envelope's
       own id alone, the list read "Transactions (0)" under the subcategories' Spent. */
    draw({ category_id: "cat_groceries", branch_category_ids: ["cat_bakery", "cat_supermarket"] });
    const asked = vi.mocked(newest.useNewestOnCategories).mock.calls.at(-1)?.[0];
    expect(asked?.category_ids).toEqual(["cat_groceries", "cat_bakery", "cat_supermarket"]);
    expect(asked).not.toHaveProperty("category_id");
    const link = screen.getByRole("link", { name: "All of Clothing" });
    const target = new URL(link.getAttribute("href") ?? "", "http://balance.test");
    expect(target.searchParams.get("txn_cats")).toBe("cat_groceries,cat_bakery,cat_supermarket");
  });

  it("says its list did not load rather than counting none (#2924)", () => {
    vi.mocked(newest.useNewestOnCategories).mockReturnValue({
      data: undefined,
      isLoading: false,
      isError: true,
    } as unknown as ReturnType<typeof newest.useNewestOnCategories>);
    draw();
    expect(screen.queryByText(/Transactions · 0/)).toBeNull();
    expect(screen.queryByText("Nothing has come out of this envelope this month.")).toBeNull();
    expect(screen.getByRole("alert").textContent).toMatch(/went wrong while loading/);
  });

  it("asks for its own category when the row names no branch", () => {
    draw({ category_id: "cat_clothing" });
    expect(vi.mocked(newest.useNewestOnCategories).mock.calls.at(-1)?.[0]?.category_ids).toEqual([
      "cat_clothing",
    ]);
  });

  it("offers all eight kinds and marks the one this envelope has", () => {
    draw();
    for (const label of [
      "monthly",
      "top up",
      "weekly",
      "weekly top up",
      "yearly",
      "yearly set aside",
      "by date",
      "balance",
    ]) {
      expect(screen.getByRole("button", { name: label })).toBeInTheDocument();
    }
    expect(screen.getByRole("button", { name: "monthly" })).toHaveAttribute("aria-pressed", "true");
  });

  it("reads along the row in pairs rather than in the order the kinds arrived", () => {
    /* HERS, 10 September 2026: *"Acht chips zijn er veel; ze zijn alleen leesbaar als de paren
       zichtbaar zijn. Niet op volgorde van toevoeging, maar per paar."* Position is the whole of
       what she decided, so position is what is asserted — the previous case would pass just as
       happily on eight chips in the order they were built. */
    const { container } = draw();
    const labels = Array.from(container.querySelectorAll("button[aria-pressed]")).map((chip) =>
      chip.textContent?.trim(),
    );

    expect(labels).toEqual([
      "monthly",
      "top up",
      "weekly",
      "weekly top up",
      "yearly",
      "yearly set aside",
      "by date",
      "balance",
    ]);
  });

  it("gives an envelope a kind, which is what makes its amount readable at all", async () => {
    const user = userEvent.setup();
    draw({ target_type: null, target_amount: 600, target_needed: 0 });

    await user.click(screen.getByRole("button", { name: "top up" }));

    expect(updateMutate).toHaveBeenCalledWith({
      id: "cat_clothing",
      body: { target_type: "refill" },
    });
  });

  it("takes the target off when the kind it already has is pressed again", async () => {
    /* There has to be a way to say "this envelope no longer has a target", and null means
       "unchanged" on every other field — hence `clear_target` rather than a null kind. */
    const user = userEvent.setup();
    draw();

    await user.click(screen.getByRole("button", { name: "monthly" }));

    expect(updateMutate).toHaveBeenCalledWith({
      id: "cat_clothing",
      body: { clear_target: true },
    });
  });

  it("keeps an emptied field apart from a typed zero", async () => {
    /* "No opinion" against "this should hold nothing". Collapsing them is what made
       `monthly_budget` unusable as a target in the first place (#408). */
    const user = userEvent.setup();
    const { rerender } = draw();

    await user.clear(amountField());
    await user.tab();
    await waitFor(() =>
      expect(updateMutate).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { clear_target: true },
      }),
    );

    updateMutate.mockClear();
    rerender(
      <BudgetsEnvelopeDetail row={row({ target_amount: 85 })} name="Clothing" monthKey="2026-09" />,
    );
    await user.clear(amountField());
    await user.type(amountField(), "0");
    await user.tab();
    await waitFor(() =>
      expect(updateMutate).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { target_amount: 0 },
      }),
    );
  });

  it("does not go to the server when the amount did not move", async () => {
    /* Money is Float (ADR-0003), so the comparison is a tolerance rather than an equality. */
    const user = userEvent.setup();
    draw();

    await user.clear(amountField());
    await user.type(amountField(), "85");
    await user.tab();

    await waitFor(() => expect(amountField()).toHaveValue("85"));
    expect(updateMutate).not.toHaveBeenCalled();
  });

  it("refuses a target that is not a number under the field, not with the server's sentence", async () => {
    /* Her answer B1 of 24 September 2026. The field used to answer "That did not save", which
       names a server failure for a figure that never reached the server. */
    const user = userEvent.setup();
    draw();

    await user.clear(amountField());
    await user.type(amountField(), "tien euro");
    await user.tab();

    const refusal = await screen.findByRole("alert");
    expect(refusal).toHaveTextContent("I can't read that amount.");
    expect(screen.queryByText(/That did not save/)).toBeNull();
    expect(amountField()).toHaveAttribute("aria-invalid", "true");
    expect(amountField()).toHaveAttribute("aria-describedby", refusal.id);
    expect(amountField()).toHaveValue("tien euro");
    expect(updateMutate).not.toHaveBeenCalled();

    await user.type(amountField(), "x");
    expect(screen.queryByRole("alert")).toBeNull();
  });

  it("says a negative target is refused, not that the server failed", async () => {
    // The owner, 24 September 2026: never refuse silently, and each case in its own words.
    const user = userEvent.setup();
    draw();

    await user.clear(amountField());
    await user.type(amountField(), "-5");
    await user.tab();

    const refusal = await screen.findByRole("alert");
    expect(refusal).toHaveTextContent("A target can't be negative.");
    expect(screen.queryByText(/That did not save/)).toBeNull();
    expect(amountField()).toHaveAttribute("aria-describedby", refusal.id);
    expect(updateMutate).not.toHaveBeenCalled();
  });

  it("asks for a month only where the amount cannot be read without one", () => {
    /* `byDate` and `yearly` divide by the months left. Her drawing has one input, the amount, and
       a dated target with no date silently returns 0 — the envelope asks for nothing while the
       screen looks settled. */
    /* The first half of this asserted on an empty DOM until it was caught: `queryByLabelText`
       before any draw() is a pass about nothing. It draws a monthly envelope first now. */
    const monthly = draw().container;
    expect(monthly.querySelector("[aria-label='Due month']")).toBeNull();

    const dated = draw({
      target_type: "byDate",
      target_amount: 1200,
      target_date: "2026-12-01",
    }).container;
    expect(dated.querySelector("[aria-label='Due month']")).not.toBeNull();
  });

  it("says a dated target is unfinished rather than letting it read as on course", () => {
    draw({ target_type: "byDate", target_amount: 1200, target_date: null, target_needed: 0 });

    expect(screen.getByText(/pick a month/i)).toBeInTheDocument();
    expect(screen.queryByText(/on track/i)).toBeNull();
  });

  it("writes the month the picker answers with as the first of it", async () => {
    const user = userEvent.setup();
    draw({ target_type: "byDate", target_amount: 1200, target_date: "2026-12-01" });

    await user.click(screen.getByLabelText(/due month/i));
    const cell = await screen.findByRole("button", { name: /^November$/i });
    await user.click(cell);

    await waitFor(() =>
      expect(updateMutate).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { target_date: "2026-11-01" },
      }),
    );
  });

  describe("the due day, which is what makes the pill's second half possible", () => {
    /* The designer's decision 4 of 10 September 2026, quoted because this field exists for it:
       *"Zonder vervaldag kan de toewijspil niet zeggen 'Huur
       vervalt deze maand en is nog leeg' — dan is die tweede helft altijd stil. Dit veld is geen
       losse toevoeging; het is wat dat besluit werkend maakt."* */
    const dayField = () => screen.getByLabelText(/due day/i);

    it("appears on the monthly pair and on nothing else", () => {
      /* A day of the month says nothing about a weekly target, the two dated kinds already carry
         a calendar date, and a balance has no month it lands in. */
      const monthly = draw().container;
      expect(monthly.querySelector("[aria-label='Due day']")).not.toBeNull();

      const refill = draw({ target_type: "refill" }).container;
      expect(refill.querySelector("[aria-label='Due day']")).not.toBeNull();

      for (const kind of [
        "weekly",
        "weeklyRefill",
        "yearly",
        "yearlySetAside",
        "balance",
      ] as const) {
        const other = draw({ target_type: kind }).container;
        expect(other.querySelector("[aria-label='Due day']")).toBeNull();
      }
    });

    it("writes the day the reader typed", async () => {
      const user = userEvent.setup();
      draw();

      await user.type(dayField(), "23");
      await user.tab();

      await waitFor(() =>
        expect(updateMutate).toHaveBeenCalledWith({
          id: "cat_clothing",
          body: { target_due_day: 23 },
        }),
      );
    });

    it("clears the day with an explicit null rather than by leaving the field out", async () => {
      /* Null means "unchanged" on every field of that payload, so an omitted field is how a day
         gets set once and never removed again. */
      const user = userEvent.setup();
      draw({ target_due_day: 23 });

      await user.clear(dayField());
      await user.tab();

      await waitFor(() =>
        expect(updateMutate).toHaveBeenCalledWith({
          id: "cat_clothing",
          body: { target_due_day: null },
        }),
      );
    });

    it("refuses a day no month has, and says so rather than sending it", async () => {
      const user = userEvent.setup();
      draw();

      await user.type(dayField(), "32");
      await user.tab();

      await waitFor(() => expect(screen.getByRole("alert")).toBeInTheDocument());
      expect(updateMutate).not.toHaveBeenCalled();
    });
  });

  describe("skipping the target for one month", () => {
    /* HERS: not a sixth action in the action row but a quiet text action under the target
       sentence — *"dan staat de uitzondering naast de regel waarop ze geldt."* */
    const skip = () => screen.getByRole("button", { name: /skip this month/i });

    it("writes the month on screen rather than a flag", async () => {
      const user = userEvent.setup();
      draw();

      await user.click(skip());

      expect(updateMutate).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { target_snoozed_month: "2026-09" },
      });
    });

    it("undoes itself in the month it was pressed", async () => {
      /* The month key ends the skip by itself once the month turns, which is no help at all to
         somebody who pressed it by accident this morning. */
      const user = userEvent.setup();
      draw({ target_snoozed_month: "2026-09" });

      await user.click(screen.getByRole("button", { name: /stop skipping this month/i }));

      expect(updateMutate).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { target_snoozed_month: null },
      });
    });

    it("reads the month on screen and not the calendar", async () => {
      /* Paging back to August has to show August's answer. A boolean could not tell the two
         months apart, which is the whole reason the column holds a month key. */
      const { container } = render(
        <BudgetsEnvelopeDetail
          row={row({ target_snoozed_month: "2026-08" })}
          name="Clothing"
          monthKey="2026-09"
        />,
      );

      expect(container.textContent).toContain("Skip this month");
      expect(container.textContent).not.toContain("Stop skipping");
    });

    it("says the month is skipped instead of saying the target was reached", async () => {
      /* `target_needed` is 0 for a skipped month, and 0 reads as "reached" everywhere else on
         this screen. Met and skipped are different sentences about different months. */
      const { container } = draw({ target_snoozed_month: "2026-09", target_needed: 0 });

      expect(container.textContent).toContain("skipped this month");
      expect(container.textContent).toContain("It asks again in October");
      expect(container.textContent).not.toContain("reached");
    });

    it("is not offered on a target that has not finished being set", async () => {
      /* No rule yet, so no exception to it. */
      draw({ target_type: null, target_amount: null });

      expect(screen.queryByRole("button", { name: /skip this month/i })).toBeNull();
    });
  });

  describe("the sentence under it", () => {
    const said = () => document.body.textContent ?? "";

    it("tells a monthly target how far behind this month is", () => {
      draw();
      expect(said()).toContain("less than the target");
    });

    it("says a met monthly target is met, which the list column deliberately does not", () => {
      /* "Gehaald staat er niet" is a rule about the LIST, where a second line under every row is
         noise. Here the reader is looking straight at the target and the state is the point. */
      draw({ target_needed: 0 });
      expect(said()).toContain("met this month");
    });

    it("names the balance a refill target is topping up", () => {
      draw({ target_type: "refill", target_amount: 500, available_amount: 268 });
      expect(said()).toContain("topped up to");
    });

    it("turns a weekly figure into the month it becomes", () => {
      draw({ target_type: "weekly", target_amount: 28, target_needed: 22 });
      // 28 x 4.35 = 121.8
      expect(said()).toMatch(/12[12]/);
    });

    it("says a weekly TOP-UP counts what is already in the envelope, which weekly does not", () => {
      /* THE PAIR IS THE WHOLE POINT of the seventh kind (9 September 2026). Same week, same
         envelope: `weekly` sets aside the full month again and the balance compounds, this one
         tops it up TO the month's weekly total. Groceries wants the second and could not ask for
         it. So the sentence has to name the balance -- a reader choosing between two chips one
         word apart should see the difference in the words. */
      draw({ target_type: "weeklyRefill", target_amount: 28, available_amount: 268 });
      const sentence = said();
      expect(sentence).toMatch(/12[12]/); // 28 x 4.35 = 121.8, as weekly also says
      expect(sentence, "and this is what weekly's sentence never mentions").toContain("268");
      // Her two shorter sentences of 5 October 2026 (B7, #2130).
      expect(sentence).toContain("in a 4.35-week month. It is topped up to that amount;");
      expect(sentence).toContain("is already in it.");
    });

    it("says a yearly set-aside asks a twelfth a month and leaves the balance out of it", () => {
      /* Her second shorter sentence (B7, 5 October 2026): the yearly figure, its twelfth, and that
         the balance does not count. "Assigned" left the sentence; the row shows it already. */
      draw({ target_type: "yearlySetAside", target_amount: 600, budgeted_amount: 100 });
      const sentence = said();
      expect(sentence).toContain(`${formatEur(600, "row")} a year is ${formatEur(50, "row")}`);
      expect(sentence).toContain("a month. What is already in it does not count.");
      expect(sentence).not.toContain("Assigned");
    });

    it("reports a balance target as a share of itself", () => {
      draw({ target_type: "balance", target_amount: 5000, available_amount: 2500 });
      expect(said()).toContain("50% reached");
    });

    it("states no share of a balance target whose balance is withheld (#1850)", () => {
      draw({ target_type: "balance", target_amount: 5000, available_amount: null });
      expect(said()).not.toContain("% reached");
    });

    it("does not call a refill target reached when its balance is withheld (#1850)", () => {
      draw({
        target_type: "refill",
        target_amount: 500,
        available_amount: null,
        target_needed: null,
      });
      expect(screen.queryByText("reached", { exact: true })).toBeNull();
    });

    it("leaves no dated target the whole amount to go when its balance is withheld (#1850)", () => {
      draw({
        target_type: "byDate",
        target_amount: 1200,
        target_date: "2026-12-01",
        available_amount: null,
        target_needed: null,
      });
      expect(said()).not.toContain(`${formatEur(1200, "row")} to go`);
    });

    it("asks for a kind when there is none, instead of explaining a target it cannot read", () => {
      draw({ target_type: null, target_amount: null });
      expect(said()).toContain("Choose a kind");
    });
  });

  it("keeps a note on the envelope, and only sends one that changed", async () => {
    const user = userEvent.setup();
    draw({ note: "Winter coat in October." });
    const field = screen.getByLabelText(/note/i);

    await user.click(field);
    await user.tab();
    expect(updateMutate).not.toHaveBeenCalled();

    await user.clear(field);
    await user.type(field, "Moved to November.");
    await user.tab();
    await waitFor(() =>
      expect(updateMutate).toHaveBeenCalledWith({
        id: "cat_clothing",
        body: { note: "Moved to November." },
      }),
    );
  });

  it("lists this month's transactions with their cents, and says so when there are none", () => {
    /* R12: a transaction is a thing that happened and the cents are part of what happened. The
       rounded figures everywhere else on this screen are sums. */
    transactions([
      { id: "t1", booking_date: "2026-09-02", counterparty_name: "Zara", amount: -59.9 },
    ]);
    const { container } = draw();
    expect(container.textContent).toContain("59.90");
    expect(container.textContent).toContain("Transactions · 1");

    transactions([]);
    const empty = draw().container;
    expect(empty.textContent).toContain("Nothing has come out of this envelope");
  });

  it("links 'All of' to this envelope's own transactions in the month on screen", () => {
    /* The list reads its category from `txn_cats` and its period from `from`/`to`
       (transaction-table.tsx, transactions-page.tsx); a `category=` it never read opened every
       transaction, or the reader's last filter, under a link that named this envelope. */
    draw({ category_id: "cat_clothing" });
    const link = screen.getByRole("link", { name: "All of Clothing" });
    const target = new URL(link.getAttribute("href") ?? "", "http://balance.test");
    expect(target.pathname).toBe("/transactions");
    expect(Object.fromEntries(target.searchParams)).toEqual({
      txn_cats: "cat_clothing",
      from: "2026-09-01",
      to: "2026-09-30",
    });
  });

  it("lists a refund as an ordinary line with its plus (her ruling of 20 September 2026)", () => {
    /* R12: a change carries its sign. A spend prints its minus; a refund — a positive booked
       line — its plus, in the same ink as any other booked line, and nothing else marks it. */
    transactions([
      { id: "t1", booking_date: "2026-09-02", counterparty_name: "Zara", amount: -59.9 },
      { id: "t2", booking_date: "2026-09-05", counterparty_name: "Zara", amount: 12.5 },
    ]);
    const { container } = draw();
    const figures = [...container.querySelectorAll(".num")].map((n) => n.textContent ?? "");
    const refund = figures.find((f) => f.includes("12.50"));
    expect(refund).toBeDefined();
    expect(refund).toMatch(/^\+/);
    const cell = [...container.querySelectorAll(".num")].find((n) =>
      n.textContent?.includes("12.50"),
    );
    expect(cell?.className).toContain("text-text-primary");
  });

  it("says a save did not land rather than showing the old value as if it had", async () => {
    updateMutate.mockRejectedValueOnce(new Error("nope"));
    const user = userEvent.setup();
    draw({ target_type: null, target_amount: null });

    await user.click(screen.getByRole("button", { name: "weekly" }));

    expect(await screen.findByRole("alert")).toBeInTheDocument();
  });
});

describe("the left column is one timeline", () => {
  /* HER RULING OF 10 SEPTEMBER 2026, and it is a rule about the COLUMN rather than about either
     kind in it: *"Een uitgave en een verplaatsing zijn allebei een antwoord daarop. Ze horen in
     dezelfde kolom, op tijdvolgorde door elkaar, niet in twee stapeltjes."* */
  const rowsOf = (container: HTMLElement) =>
    Array.from(
      container.querySelectorAll("div.grid.grid-cols-\\[48px_minmax\\(0\\,1fr\\)_auto\\]"),
    );

  it("puts a move between the transactions it happened between, not under them", () => {
    transactions([
      { id: "t1", booking_date: "2026-09-20", counterparty_name: "Albert Heijn", amount: -62.4 },
      { id: "t2", booking_date: "2026-09-02", counterparty_name: "Zeeman", amount: -18.95 },
    ]);
    movements([
      {
        on: "2026-09-18",
        amount: 40,
        counterpart_name: "Groceries",
        counterpart_category_id: "cat_groceries",
        notes: "holiday is coming",
      },
    ]);
    const { container } = draw();

    const text = rowsOf(container).map((row) => row.textContent ?? "");
    expect(text).toHaveLength(3);
    expect(text[0]).toContain("Albert Heijn");
    expect(text[1]).toContain("Groceries");
    expect(text[2]).toContain("Zeeman");
  });

  it("says where the money came from, and quotes the note the reader left", () => {
    movements([
      {
        on: "2026-09-18",
        amount: 40,
        counterpart_name: "Groceries",
        counterpart_category_id: "cat_groceries",
        notes: "holiday is coming",
      },
    ]);
    const { container } = draw();

    const row = rowsOf(container)[0]!;
    expect(row.textContent).toContain("from Groceries");
    expect(row.textContent).toContain("holiday is coming");
  });

  it("turns the sentence round when the money left", () => {
    /* The sign chooses the verb: arriving comes FROM an envelope, leaving goes TO one, and the
       counterpart is the same field either way. Dutch takes `uit` against `naar`. */
    movements([
      {
        on: "2026-09-18",
        amount: -40,
        counterpart_name: "Groceries",
        counterpart_category_id: "cat_groceries",
        notes: null,
      },
    ]);
    const { container } = draw();

    expect(rowsOf(container)[0]!.textContent).toContain("to Groceries");
  });

  it("names Ready to assign where there was no other envelope", () => {
    /* An allocation or an adjustment has no sibling posting, and the other side of it is the pool
       by definition. The server leaves it null on purpose — the pool's name is a translated
       string. */
    movements([
      {
        on: "2026-09-18",
        amount: 100,
        counterpart_name: null,
        counterpart_category_id: null,
        notes: null,
      },
    ]);
    const { container } = draw();

    expect(rowsOf(container)[0]!.textContent).toMatch(/Ready to assign/i);
  });

  it("leaves no dangling separator when there is no note", () => {
    movements([
      {
        on: "2026-09-18",
        amount: 40,
        counterpart_name: "Groceries",
        counterpart_category_id: "cat_groceries",
        notes: "   ",
      },
    ]);
    const { container } = draw();

    expect(rowsOf(container)[0]!.textContent).not.toMatch(/·\s*$/);
  });

  it("draws a move quieter than a transaction, which is the whole of her ink rule", () => {
    /* *"hij is geen geld dat het huis verliet, hij is geld dat van kamer wisselde."* Same row, same
       sizes, muted ink — her own sketch does exactly that (#8B8578 against #241E16). */
    transactions([
      { id: "t1", booking_date: "2026-09-20", counterparty_name: "Albert Heijn", amount: -62.4 },
    ]);
    movements([
      {
        on: "2026-09-18",
        amount: 40,
        counterpart_name: "Groceries",
        counterpart_category_id: "cat_groceries",
        notes: null,
      },
    ]);
    const { container } = draw();

    const [booked, moved] = rowsOf(container);
    expect(booked!.innerHTML).toContain("text-text-primary");
    expect(moved!.innerHTML).not.toContain("text-text-primary");
    expect(moved!.innerHTML).toContain("text-text-muted");
  });

  it("still says the column is empty when neither kind has anything in it", () => {
    const { container } = draw();
    expect(container.textContent).toContain("Nothing has come out of this envelope");
  });
});

describe("what is still coming out of this envelope", () => {
  /* HER §7, and it is the half the row cannot do: the row sums what is expected, this says WHICH
     payment it is. On an envelope holding € 90 against € 210 expected, the name is most of what a
     reader needs — and it belongs in the same timeline, because "wat is er met deze envelop
     gebeurd" and "wat gaat er nog gebeuren" are one column read top to bottom. */
  const rowsOf = (container: HTMLElement) =>
    Array.from(
      container.querySelectorAll("div.grid.grid-cols-\\[48px_minmax\\(0\\,1fr\\)_auto\\]"),
    );

  it("names each planned charge and marks it as planned", () => {
    const { container } = render(
      <BudgetsEnvelopeDetail
        row={row({
          planned_amount: 210,
          planned_count: 2,
          planned_charges: [
            { on: "2026-09-23", name: "Netflix", amount: 13.99 },
            { on: "2026-09-28", name: "Rent", amount: 196.01 },
          ],
        })}
        name="Clothing"
        monthKey="2026-09"
      />,
    );

    const text = rowsOf(container).map((r) => r.textContent ?? "");
    expect(text.some((line) => line.includes("Netflix") && /planned/i.test(line))).toBe(true);
    expect(text.some((line) => line.includes("Rent"))).toBe(true);
  });

  it("shows it as money leaving, not arriving", () => {
    /* The detector keeps its figures positive because they are COSTS. In this column a sign means
       direction, like every transaction beside it. */
    const { container } = render(
      <BudgetsEnvelopeDetail
        row={row({
          planned_amount: 13.99,
          planned_count: 1,
          planned_charges: [{ on: "2026-09-23", name: "Netflix", amount: 13.99 }],
        })}
        name="Clothing"
        monthKey="2026-09"
      />,
    );

    expect(rowsOf(container)[0]!.textContent).toContain("−");
  });

  it("sorts it into the timeline by date rather than under it", () => {
    /* One column, three kinds, one order — the same rule the movements follow. A charge on the
       23rd sits between a transaction on the 28th and one on the 2nd. */
    transactions([
      { id: "t1", booking_date: "2026-09-28", counterparty_name: "Albert Heijn", amount: -62.4 },
      { id: "t2", booking_date: "2026-09-02", counterparty_name: "Zeeman", amount: -18.95 },
    ]);
    const { container } = render(
      <BudgetsEnvelopeDetail
        row={row({
          planned_amount: 13.99,
          planned_count: 1,
          planned_charges: [{ on: "2026-09-23", name: "Netflix", amount: 13.99 }],
        })}
        name="Clothing"
        monthKey="2026-09"
      />,
    );

    const text = rowsOf(container).map((r) => r.textContent ?? "");
    expect(text).toHaveLength(3);
    expect(text[0]).toContain("Albert Heijn");
    expect(text[1]).toContain("Netflix");
    expect(text[2]).toContain("Zeeman");
  });

  it("draws it quieter than a transaction, like a movement", () => {
    const { container } = render(
      <BudgetsEnvelopeDetail
        row={row({
          planned_amount: 13.99,
          planned_count: 1,
          planned_charges: [{ on: "2026-09-23", name: "Netflix", amount: 13.99 }],
        })}
        name="Clothing"
        monthKey="2026-09"
      />,
    );

    expect(rowsOf(container)[0]!.innerHTML).not.toContain("text-text-primary");
  });

  it("draws a dash for a charge with no euro amount, never €0.00 (#1581)", () => {
    /* A bill in a currency Balance has no rate for is still coming, so it is listed. `-null` is 0,
       and the column printed it as a payment of nothing. */
    const { container } = render(
      <BudgetsEnvelopeDetail
        row={row({
          planned_count: 1,
          planned_charges: [{ on: "2026-09-23", name: "Streaming", amount: null }],
        })}
        name="Clothing"
        monthKey="2026-09"
      />,
    );

    const line = rowsOf(container)[0]!.textContent ?? "";
    expect(line).toContain("Streaming");
    expect(line).toContain("—");
    expect(line).not.toMatch(/0[.,]00/);
  });
});

describe("where the envelope lands at the end of the month (#1044)", () => {
  /* HER LINE, VERBATIM IN SHAPE: "verwacht over eind september EUR 90 / beschikbaar EUR 300 -
     EUR 210 gepland". The figure is the server's, so the detail draws what it is handed and
     never subtracts for itself. */
  it("says the figure and the two terms it is the sum of, in the detail and not on the row", () => {
    const { container } = draw({
      available_amount: 300,
      planned_amount: 210,
      planned_count: 1,
      planned_charges: [{ on: "2026-09-23", name: "Energiebedrijf", amount: 210 }],
      expected_end_of_month: 90,
    });
    const line = container.querySelector("[data-expected-end-of-month]");
    expect(line, "one line, in the detail").not.toBeNull();
    expect(line?.textContent).toContain("Expected over the end of September");
    expect(line?.textContent).toContain("€90");
    expect(line?.textContent).toContain("available €300 − €210 planned");
  });

  it("draws nothing when nothing is planned — there is no projection to draw", () => {
    const { container } = draw({ available_amount: 300, expected_end_of_month: null });
    expect(container.querySelector("[data-expected-end-of-month]")).toBeNull();
    expect(container.textContent).not.toContain("Expected over the end of");
  });
});

describe("the envelope's months, as a trend (#1079, F60)", () => {
  /* HER ANSWER OF 20 SEPTEMBER 2026: the twelve-month chart is reused in the envelope detail, not
     drawn again. So the form is the account card's — a sparkline, the window, the lowest and the
     highest — and every figure in it is one the server sent. */
  const trendBlock = (container: HTMLElement) => container.querySelector("[data-envelope-trend]");
  const lines = (block: Element) => block.querySelectorAll('path[fill="none"]');

  it("asks for this envelope's months up to the month on screen", () => {
    draw();
    expect(useApi.useEnvelopeTrend).toHaveBeenCalledWith("2026-09", "cat_clothing");
  });

  it("draws the months the server sent, with the lowest and the highest under the line", () => {
    trend([
      { month_key: "2026-07", spent_amount: 120 },
      { month_key: "2026-08", spent_amount: 240 },
      { month_key: "2026-09", spent_amount: 129 },
    ]);
    const block = trendBlock(draw().container);
    expect(block, "the trend is in the detail").not.toBeNull();
    expect(block!.textContent).toContain("Spent per month");
    expect(block!.textContent).toContain("lowest €120");
    expect(block!.textContent).toContain("highest €240");
    expect(lines(block!)).toHaveLength(1);
  });

  it("breaks the line over a month the server withheld, and never reads it as zero", () => {
    trend([
      { month_key: "2026-05", spent_amount: 60 },
      { month_key: "2026-06", spent_amount: 80 },
      { month_key: "2026-07", spent_amount: null },
      { month_key: "2026-08", spent_amount: 120 },
      { month_key: "2026-09", spent_amount: 129 },
    ]);
    const block = trendBlock(draw().container)!;
    expect(block.textContent).toContain("lowest €60");
    expect(block.textContent).not.toContain("€0");
    // Two runs, May to June and August to September. Bridged, it would be one line through July.
    expect(lines(block)).toHaveLength(2);
  });

  it("draws nothing from a single measured month — one value is not a trend", () => {
    trend([{ month_key: "2026-09", spent_amount: 129 }]);
    expect(trendBlock(draw().container)).toBeNull();
  });
});
