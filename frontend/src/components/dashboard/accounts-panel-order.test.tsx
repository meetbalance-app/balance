/**
 * The accounts panel stands in the reader's order (#1078, F40).
 *
 * Her answer of 20 September 2026: one list per object, in the panel that already exists, with a
 * grip on the left of every row, the way the tile works on a card (her A5). The panel sorted by
 * name and nothing could change it. Now each group draws `(sort_order, name)` with the unplaced
 * accounts last, a card's tile is its grip, and a drop sends the WHOLE panel, both groups: the
 * route writes position in the list, so one group alone would be numbered from 0 over the other.
 *
 * The drop is reached through the context's own `onDragEnd`: jsdom lays nothing out, so neither a
 * dragged pointer nor the keyboard sensor has rectangles to move between.
 */
import type { ComponentProps } from "react";
import type { DragEndEvent } from "@dnd-kit/core";
import { act } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen, fireEvent } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import type { AccountRead } from "@/lib/types";

const { reorderMock, drop } = vi.hoisted(() => ({
  reorderMock: vi.fn(),
  drop: { current: null as ((event: DragEndEvent) => void) | null },
}));

vi.mock("@dnd-kit/core", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@dnd-kit/core")>();
  const { createElement } = await import("react");
  return {
    ...actual,
    // The real context, with its drop kept where a test can reach it.
    DndContext: (props: ComponentProps<typeof actual.DndContext>) => {
      drop.current = props.onDragEnd ?? null;
      return createElement(actual.DndContext, props);
    },
  };
});

vi.mock("@/hooks/use-fx-ready", () => ({
  useFxReady: () => ({ rates: {}, missing: [] }),
}));

vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({
    data: undefined,
    isLoading: false,
    isPending: false,
    isError: false,
    error: null,
    mutate: vi.fn(),
    mutateAsync: vi.fn(async () => ({})),
    refetch: vi.fn(),
  });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)])),
    useAccounts: () => ({ data: ACCOUNTS, isLoading: false }),
    useReorderAccounts: () => ({ mutate: reorderMock, isPending: false }),
  };
});

import { AccountsPanel } from "./accounts-panel";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const account = (id: string, name: string, over: Partial<AccountRead> = {}): AccountRead => ({
  id,
  name,
  iban: `NL00TEST${id.toUpperCase()}`,
  balance: 100,
  balance_source: "provider",
  balance_as_of: null,
  currency: "EUR",
  is_active: true,
  hidden_by_user: false,
  is_manual: false,
  is_own_account: true,
  manual_account_kind: null,
  account_kind_source: null,
  settlement_iban: null,
  savings_goal: null,
  savings_target_date: null,
  low_balance_threshold: null,
  last_synced: null,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  ...over,
});

/* A reorder put Zakelijk first and Betaal second; Spaar was linked after it and nobody placed it.
   Contant is the manual group's only account. */
const ACCOUNTS: AccountRead[] = [
  account("acc_b", "Betaal", { sort_order: 1 }),
  account("acc_c", "Contant", { is_manual: true, sort_order: 2 }),
  account("acc_s", "Spaar"),
  account("acc_z", "Zakelijk", { sort_order: 0 }),
];

function mount() {
  renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
}

function rows(): string[] {
  return Array.from(document.querySelectorAll("[data-account-row]")).map(
    (el) => el.getAttribute("data-account-row") ?? "",
  );
}

beforeEach(() => {
  reorderMock.mockClear();
  drop.current = null;
});

describe("the accounts panel in the reader's order (#1078, F40)", () => {
  it("draws the placed accounts first and the one nobody placed under them", () => {
    mount();
    expect(rows()).toEqual(["acc_z", "acc_b", "acc_s"]);
  });

  it("makes each card's tile its grip, named for its place, and leaves a group of one without", () => {
    mount();
    const grip = screen.getByRole("button", { name: "Zakelijk, position 1 of 3 — move" });
    expect(document.querySelector('[data-account-row="acc_z"]')!.contains(grip)).toBe(true);
    expect(screen.queryByRole("button", { name: /^Contant, position/ })).toBeNull();
  });

  it("sends both groups whole on a drop, and Undo sends the order before it", () => {
    mount();
    act(() => {
      drop.current!({ active: { id: "acc_s" }, over: { id: "acc_z" } } as unknown as DragEndEvent);
    });
    expect(reorderMock).toHaveBeenCalledTimes(1);
    expect(reorderMock.mock.calls[0]![0]).toEqual(["acc_s", "acc_z", "acc_b", "acc_c"]);
    expect(screen.getByText("Spaar moved")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(reorderMock).toHaveBeenCalledTimes(2);
    expect(reorderMock.mock.calls[1]![0]).toEqual(["acc_z", "acc_b", "acc_s", "acc_c"]);
  });
});
