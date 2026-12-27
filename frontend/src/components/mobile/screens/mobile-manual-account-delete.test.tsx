/**
 * Deleting a manual account on a phone asks the desktop's question first (#1376).
 *
 * The trash icon turned into a bare Delete / Cancel pair, and Delete sent `force: true` — which on
 * a manual account takes every transaction on it along, and nothing brings them back. The desktop
 * asks first, in the shared confirmation, with the count and "This cannot be undone."; the phone
 * said neither.
 *
 * THIS IS THE ISSUE'S OWN ACCEPTANCE SENTENCE, built as written: the phone screen shows the
 * confirmation with the number of transactions, and no request with `force: true` leaves before
 * the reader confirms there.
 *
 * IT REPLACES A SOURCE-READING TEST (#471) that anchored on the inline pair and could only see that
 * `force: true` and `onError` were spelled near it. Both still hold and both are asserted here, on
 * the rendered screen, where the order — ask, then delete — is visible and a regex is not.
 */
import { fireEvent, renderWithI18n as render, screen, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ConfirmProvider } from "@/components/ui/confirm-dialog";
import { ApiError } from "@/lib/api";

const { listMock } = vi.hoisted(() => ({ listMock: vi.fn() }));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as { api: Record<string, unknown> };
  return {
    ...actual,
    api: {
      ...actual.api,
      transactions: { ...(actual.api.transactions as object), list: listMock },
    },
  };
});

/* Every hook the screen reads is a quiet stub; the two this test is about are set per test. */
vi.mock("@/hooks/use-api", async (importOriginal) => {
  const stub = () => ({ data: undefined, isLoading: false, isPending: false, mutate: vi.fn() });
  const actual = (await importOriginal()) as Record<string, unknown>;
  return Object.fromEntries(Object.keys(actual).map((name) => [name, vi.fn(stub)]));
});

/* Opened through the URL parameter, as the hub row does (#528). */
const params = new URLSearchParams("s=manual");
vi.mock("next/navigation", () => ({
  usePathname: () => "/settings",
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn() }),
  useSearchParams: () => params,
}));

import * as useApi from "@/hooks/use-api";
import { MobileSettings } from "./mobile-settings";

const JAR = {
  id: "acc-jar",
  name: "Holiday jar",
  is_manual: true,
  balance: 250,
  savings_goal: null,
};
/* The count is grouped by the locale, as `t()` groups every number it is handed. */
const TOLL_BUTTON = "Delete · 1,482 transactions";

const del = vi.fn();

/** What the mutation does with a server that refuses: it calls the handler the screen gave it. */
function refuse(_vars: unknown, options: { onError: (e: unknown) => void }) {
  options.onError(new Error("409"));
}

beforeEach(() => {
  del.mockReset();
  /* Every row the delete takes: 1,000 listed with the transfers, and 482 hidden ones. */
  listMock.mockReset().mockImplementation(async (filter: { merged_only?: boolean }) => ({
    items: [],
    total: filter.merged_only ? 482 : 1000,
  }));
  window.innerWidth = 392;
  vi.mocked(useApi.useAccounts).mockReturnValue({
    data: [JAR],
    isLoading: false,
  } as unknown as ReturnType<typeof useApi.useAccounts>);
  vi.mocked(useApi.useDeleteAccount).mockReturnValue({
    mutate: del,
    isPending: false,
  } as unknown as ReturnType<typeof useApi.useDeleteAccount>);
});

function renderScreen() {
  render(
    <ConfirmProvider>
      <MobileSettings />
    </ConfirmProvider>,
  );
}

/** The trash icon is named by the bare verb; the dialog's own button carries the count. */
async function tapTrash() {
  fireEvent.click(screen.getByRole("button", { name: /^delete$/i }));
  return screen.findByRole("dialog", { name: "Delete account" });
}

describe("deleting a manual account on a phone", () => {
  it("asks with the count and says it cannot be undone, before anything is sent", async () => {
    renderScreen();
    const dialog = await tapTrash();

    expect(listMock).toHaveBeenCalledWith({
      account_ids: ["acc-jar"],
      exclude_internal: false,
      page_size: 1,
    });
    expect(listMock).toHaveBeenCalledWith({
      account_ids: ["acc-jar"],
      merged_only: true,
      exclude_internal: false,
      page_size: 1,
    });
    expect(dialog).toHaveTextContent("Holiday jar and everything on it disappears from Balance.");
    expect(dialog).toHaveTextContent("1,482 transactions go with it. This cannot be undone.");
    expect(screen.getByRole("button", { name: TOLL_BUTTON })).toBeInTheDocument();
    expect(del).not.toHaveBeenCalled();
  });

  it("deletes nothing on Cancel", async () => {
    renderScreen();
    await tapTrash();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(del).not.toHaveBeenCalled();
  });

  it("deletes once, with force, only after the reader confirms", async () => {
    renderScreen();
    await tapTrash();
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: TOLL_BUTTON }));

    await waitFor(() => expect(del).toHaveBeenCalledTimes(1));
    expect(del).toHaveBeenCalledWith(
      { id: "acc-jar", force: true },
      expect.objectContaining({ onError: expect.any(Function) }),
    );
  });

  it("still asks when the count cannot be fetched, without a number it does not have", async () => {
    listMock.mockRejectedValue(new Error("offline"));
    renderScreen();
    const dialog = await tapTrash();

    expect(dialog).toHaveTextContent("This cannot be undone.");
    expect(dialog).not.toHaveTextContent("transactions go with it");
    expect(del).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Delete account" }));
    await waitFor(() => expect(del).toHaveBeenCalledTimes(1));
    expect(del).toHaveBeenCalledWith(
      { id: "acc-jar", force: true },
      expect.objectContaining({ onError: expect.any(Function) }),
    );
  });

  it("says so on the row when the server refuses the delete (#471)", async () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    del.mockImplementation(refuse);
    renderScreen();
    await tapTrash();
    expect(screen.queryByText("Could not delete account.")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: TOLL_BUTTON }));

    expect(await screen.findByText("Could not delete account.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).toBeNull();
    quiet.mockRestore();
  });

  it("names the loan when putting a merged copy back would take it above zero (#2757)", async () => {
    const quiet = vi.spyOn(console, "error").mockImplementation(() => {});
    del.mockImplementation((_vars: unknown, options: { onError: (e: unknown) => void }) =>
      options.onError(new ApiError(422, "A loan never goes above zero.", "loan.in_credit")),
    );
    renderScreen();
    await tapTrash();
    fireEvent.click(screen.getByRole("button", { name: TOLL_BUTTON }));

    expect(await screen.findByText("Not deleted: a loan can't go above zero.")).toBeInTheDocument();
    expect(screen.queryByText("Could not delete account.")).toBeNull();
    quiet.mockRestore();
  });
});
