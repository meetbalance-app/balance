/**
 * A linked entry without an IBAN reads its name and sync date from the stored row the backend
 * resolved for it (#1179, the panel half).
 *
 * PayPal identifies by e-mail. The row matched stored accounts by IBAN — or by the bank's own
 * identification, which the stored row does not carry either — so a PayPal entry always showed
 * the holder's name and "never synced", beside a stored account that had synced that morning.
 * The backend now hands the row `account_id`; the row reads from it first.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";

import { renderWithI18n, screen } from "@/test/render";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";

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
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

import * as useApi from "@/hooks/use-api";
import { AccountsPanel } from "./accounts-panel";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const STORED_ID = "3f1c2b6e-0f7d-4b7a-9d2e-1a2b3c4d5e6f";
const LIVE_UID = "8a9b0c1d-2e3f-4a5b-8c6d-7e8f9a0b1c2d";

beforeEach(() => {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [
      {
        id: STORED_ID,
        name: "PayPal",
        is_manual: false,
        is_active: true,
        currency: "EUR",
        balance: 0,
        iban: STORED_ID,
        last_synced: "2026-09-15T16:04:00Z",
      },
    ],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);

  vi.mocked(useApi.useSyncSessions).mockReturnValue({
    data: {
      sessions: [
        {
          session_id: "sess-paypal",
          aspsp_name: "PayPal",
          aspsp_country: "NL",
          source: "session",
          valid_until: "2026-12-14",
          can_disconnect: true,
          accounts: [
            {
              uid: LIVE_UID,
              name: "Jan de Vries",
              iban: null,
              identification: "j••@example.com",
              account_id: STORED_ID,
            },
          ],
        },
      ],
    },
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useSyncSessions>);
});

describe("a linked entry without an IBAN", () => {
  it("reads its name and sync date from the stored row the backend resolved", async () => {
    renderWithI18n(
      <ConfirmProvider>
        <AccountsPanel open onClose={() => {}} />
      </ConfirmProvider>,
    );

    const rows = await screen.findAllByText("PayPal");
    expect(rows.length, "the stored name is on the row, not only on the bank card").toBeGreaterThan(
      1,
    );
    expect(
      screen.queryByText("Jan de Vries"),
      "the holder's name gives way to the stored name",
    ).toBeNull();
    expect(
      screen.queryByText(/^(nooit|never)$/i),
      "the row synced this morning and may not say never",
    ).toBeNull();
  });
});
