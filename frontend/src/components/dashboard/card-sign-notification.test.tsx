/**
 * A withheld net worth names the card that withholds it, on the board, with its door (#1182).
 *
 * The board showed a dash and nothing named the account; the reason sat in the figure's own
 * explain panel, and the owner found it in the sync log. The alert says which card, what it
 * costs, and what fixes it — and takes the reader to the accounts panel where the type is set.
 * Off the board (the phone's notification sheet hangs off the header) there is no panel to open,
 * so the sentence stands without its door rather than with a dead one.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import * as useApi from "@/hooks/use-api";
import type { DashboardAlert } from "@/lib/types";

import { AccountsPanelDoorProvider } from "./accounts-panel-door";
import { InsightsPills } from "./insights-pills";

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
  useSettlementCandidates: vi.fn(),
  useUpdateAccount: vi.fn(),
  // #603: the loose-leg handlings read this hook; a mock that lists its exports must name it.
  usePatchTransaction: vi.fn(() => ({ mutate: vi.fn(), isPending: false })),
  useCategoryName: () => (_id: string, fallback: string) => fallback,
}));

const alert: DashboardAlert = {
  id: "card_sign_unestablished:bunq",
  kind: "card_sign_unestablished",
  severity: "warning",
  label: "Bunq",
  amount: null,
  limit: null,
  pct: null,
  message: null,
  category_id: null,
  account_id: "bunq",
} as DashboardAlert;

function mount(alerts: DashboardAlert[], door?: () => void) {
  vi.mocked(useApi.useDashboardAlerts).mockReturnValue({
    data: alerts,
  } as unknown as ReturnType<typeof useApi.useDashboardAlerts>);
  vi.mocked(useApi.useAccounts).mockReturnValue({ data: [] } as unknown as ReturnType<
    typeof useApi.useAccounts
  >);
  vi.mocked(useApi.useDashboardInsights).mockReturnValue({ data: [] } as unknown as ReturnType<
    typeof useApi.useDashboardInsights
  >);
  vi.mocked(useApi.useAcknowledgeDashboardAlert).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useAcknowledgeDashboardAlert>);
  vi.mocked(useApi.useSafeToSpend).mockReturnValue({ data: undefined } as unknown as ReturnType<
    typeof useApi.useSafeToSpend
  >);
  vi.mocked(useApi.useSettlementCandidates).mockReturnValue({
    data: [],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSettlementCandidates>);
  vi.mocked(useApi.useUpdateAccount).mockReturnValue({
    mutate: vi.fn(),
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useUpdateAccount>);
  const tree = <InsightsPills />;
  render(door ? <AccountsPanelDoorProvider open={door}>{tree}</AccountsPanelDoorProvider> : tree);
}

const two = [
  { ...alert, id: "low_balance:chk", kind: "low_balance", label: "Betaalrekening" },
  alert,
] as DashboardAlert[];

describe("the card-sign notification", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("names the card, says what it withholds and what fixes it, and opens the panel", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const door = vi.fn();
    mount(two, door);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(screen.getByText(/Bunq — card balance without a sign/i)).toBeInTheDocument();
    expect(screen.getByText(/net worth is withheld/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /open the account/i }));
    expect(door).toHaveBeenCalledTimes(1);
  });

  it("stands without its door where no panel can be opened", async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    mount(two);

    await user.click(screen.getByRole("button", { name: /notifications \+1/i }));
    expect(screen.getByText(/Bunq — card balance without a sign/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /open the account/i })).not.toBeInTheDocument();
  });
});
