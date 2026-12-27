/**
 * An accounts answer the panel cannot read is no accounts, with the sentence a failed read gets
 * (#1787).
 *
 * The panel spread the answer (`[...accounts]`), so an answer that was not a list threw — and the
 * panel is mounted, closed, on the dashboard, budgets, insights and settings, so each of those pages
 * fell to the app-wide error screen. A failed read said "no accounts yet" as if there were none.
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
import en from "@/lib/i18n/messages/en.json";
import { AccountsPanel } from "./accounts-panel";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

const refetch = vi.fn();

function answer(data: unknown, isError = false) {
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data,
    isLoading: false,
    isError,
    refetch,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
}

function mount() {
  // `open`, or the panel draws nothing and every assertion fails for that reason instead.
  return renderWithI18n(
    <ConfirmProvider>
      <AccountsPanel open onClose={() => {}} />
    </ConfirmProvider>,
  );
}

beforeEach(() => refetch.mockReset());

describe("an accounts answer the panel cannot read", () => {
  it.each([
    ["an object where the list belongs", { items: [{ id: "acc-1", is_manual: false }] }],
    ["a string", "accounts"],
  ])("reads %s as no accounts, and says it could not read them", (_, data) => {
    answer(data);

    mount();

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(en.accountsPanel.emptyHint)).not.toBeInTheDocument();
  });

  it("says the same for a read that failed, and offers it again", () => {
    answer(undefined, true);

    mount();

    expect(screen.getByRole("alert")).toHaveTextContent(en.common.loadError);
    expect(screen.queryByText(en.accountsPanel.emptyHint)).not.toBeInTheDocument();
    screen.getByRole("button", { name: en.common.retry }).click();
    expect(refetch).toHaveBeenCalled();
  });

  it("still says there are none when the list is empty", () => {
    answer([]);

    mount();

    expect(screen.getByText(en.accountsPanel.emptyHint)).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});

describe("the same answer with bank sessions present (#1792)", () => {
  it("draws the bank's rows by the names the bank sent, under the sentence", () => {
    // Each linked row looks up its stored account (`storedAccounts?.find`), and `find` on an
    // answer that was not a list threw — a case only reached with a session to draw.
    vi.mocked(useApi.useSyncSessions).mockReturnValue({
      data: {
        sessions: [
          {
            session_id: "sess-1",
            aspsp_name: "ING",
            aspsp_country: "NL",
            source: "session",
            valid_until: "2026-12-14",
            can_disconnect: true,
            accounts: [
              {
                uid: "uid-1",
                name: "J de Vries",
                iban: "NL91INGB0001234567",
                identification: null,
                account_id: "acc-1",
              },
            ],
          },
        ],
      },
      isLoading: false,
      isError: false,
    } as unknown as ReturnType<typeof useApi.useSyncSessions>);
    answer({ items: [{ id: "acc-1", is_manual: false, name: "Boodschappen" }] });

    mount();

    expect(screen.getAllByRole("alert")[0]).toHaveTextContent(en.common.loadError);
    expect(screen.getByText("J de Vries")).toBeInTheDocument();
  });
});
