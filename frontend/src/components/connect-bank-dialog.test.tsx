/**
 * The link dialog hears a FAILED return, not only a successful one (#1102).
 *
 * The bank authorisation runs in another tab; the dialog learns how it ended over
 * `BroadcastChannel("balance-connect")`, posted by the static callback page. Until #1102 that
 * channel carried one message, `connected`, and a return the bank refused — or one whose state
 * had expired — fell on a JSON error in the other tab while the dialog spun for five minutes.
 * Now the callback page posts `failed` with the backend's code, and the dialog stops the spinner
 * and says which of the two it was.
 */
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { renderWithI18n, screen, waitFor, fireEvent } from "@/test/render";
import { ConnectBankDialog } from "./connect-bank-dialog";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";
import type { BankRouteAnswer } from "@/lib/bank-route";

const connect = vi.fn();
const listAspsps = vi.fn<(country: string, psuType: string) => Promise<{ aspsps: string[] }>>(
  async () => ({ aspsps: ["Testbank"] }),
);
vi.mock("@/lib/api", async (importOriginal) => ({
  // The real class: the error block reads `requestId` off it (#2071).
  ApiError: (await importOriginal<typeof import("@/lib/api")>()).ApiError,
  api: {
    sync: {
      listAspsps: (country: string, psuType: string) => listAspsps(country, psuType),
      connect: (...args: unknown[]) => connect(...args),
    },
    // A self-hosted installation's config: the guide under a failure is the self-hosting one.
    system: { config: async () => ({ deployment: "selfhost" }) },
  },
}));

// The installation's answer, held here so a test can change it between renders.
const region = vi.hoisted(() => ({
  answer: { route: "enable_banking", country: "NL" } as BankRouteAnswer,
}));
vi.mock("@/lib/bank-route", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/bank-route")>()),
  useBankRoute: () => region.answer,
}));

/** One channel per name, so the test can post on the same channel the dialog listens to. */
class FakeBroadcastChannel {
  static channels = new Map<string, Set<FakeBroadcastChannel>>();
  onmessage: ((event: MessageEvent) => void) | null = null;
  constructor(readonly name: string) {
    const set = FakeBroadcastChannel.channels.get(name) ?? new Set();
    set.add(this);
    FakeBroadcastChannel.channels.set(name, set);
  }
  postMessage(data: unknown) {
    for (const other of FakeBroadcastChannel.channels.get(this.name) ?? []) {
      if (other !== this) other.onmessage?.({ data } as MessageEvent);
    }
  }
  close() {
    FakeBroadcastChannel.channels.get(this.name)?.delete(this);
  }
}

async function openAndStartLink() {
  connect.mockResolvedValue({ auth_url: "https://bank.example/authorise" });
  renderWithI18n(<ConnectBankDialog open onClose={() => undefined} />);
  fireEvent.click(await screen.findByText("Testbank"));
  fireEvent.click(screen.getByRole("button", { name: en.connectBank.connect }));
  await waitFor(() => expect(connect).toHaveBeenCalled());
}

describe("a failed bank return reaches the dialog", () => {
  beforeEach(() => {
    vi.stubGlobal("BroadcastChannel", FakeBroadcastChannel);
    // The dialog opens the bank's tab synchronously and fills its URL later; a fake tab keeps
    // that assignment off jsdom's own `window.location`.
    vi.spyOn(window, "open").mockReturnValue({
      location: { href: "" },
      close: vi.fn(),
    } as unknown as Window);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    FakeBroadcastChannel.channels.clear();
  });

  it("stops the spinner and says the bank declined when the callback page posts `failed`", async () => {
    await openAndStartLink();
    const link = screen.getByRole("button", { name: en.connectBank.connect });
    expect(link).toBeDisabled();

    new FakeBroadcastChannel("balance-connect").postMessage({
      type: "failed",
      code: "sync.bank_declined",
    });

    expect(await screen.findByText(en.connectBank.declinedAtBank)).toBeInTheDocument();
    expect(link).toBeEnabled();
  });

  it("names the expired state as its own case", async () => {
    await openAndStartLink();

    new FakeBroadcastChannel("balance-connect").postMessage({
      type: "failed",
      code: "sync.invalid_oauth_state",
    });

    expect(await screen.findByText(en.connectBank.stateExpired)).toBeInTheDocument();
  });

  it("still closes on `connected` — the failed branch did not eat the success path", async () => {
    const onClose = vi.fn();
    connect.mockResolvedValue({ auth_url: "https://bank.example/authorise" });
    renderWithI18n(<ConnectBankDialog open onClose={onClose} />);
    fireEvent.click(await screen.findByText("Testbank"));
    fireEvent.click(screen.getByRole("button", { name: en.connectBank.connect }));
    await waitFor(() => expect(connect).toHaveBeenCalled());

    new FakeBroadcastChannel("balance-connect").postMessage({ type: "connected" });

    await waitFor(() => expect(onClose).toHaveBeenCalled());
  });
});

describe("a link that fails to start shows its request id (#2071)", () => {
  beforeEach(() => {
    vi.spyOn(window, "open").mockReturnValue({
      location: { href: "" },
      close: vi.fn(),
    } as unknown as Window);
  });
  afterEach(() => {
    vi.restoreAllMocks();
    connect.mockReset();
  });

  it("draws the id inside the error block, on its own line", async () => {
    connect.mockRejectedValue(new ApiError(500, "Internal server error.", undefined, "reqdialog1"));
    renderWithI18n(<ConnectBankDialog open onClose={() => undefined} />);
    fireEvent.click(await screen.findByText("Testbank"));
    fireEvent.click(screen.getByRole("button", { name: en.connectBank.connect }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("reqdialog1")).toBeVisible();
    expect(within(alert).getByText(en.connectBank.startFailed).textContent).not.toContain(
      "reqdialog1",
    );
  });
});

describe("the id under a later failure is that failure's (#2071)", () => {
  beforeEach(() => {
    vi.stubGlobal("BroadcastChannel", FakeBroadcastChannel);
    vi.spyOn(window, "open").mockReturnValue({
      location: { href: "" },
      close: vi.fn(),
    } as unknown as Window);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
    FakeBroadcastChannel.channels.clear();
    connect.mockReset();
  });

  it("drops a failed start's id when the next start is declined at the bank", async () => {
    connect.mockRejectedValueOnce(
      new ApiError(500, "Internal server error.", undefined, "reqearlier1"),
    );
    renderWithI18n(<ConnectBankDialog open onClose={() => undefined} />);
    fireEvent.click(await screen.findByText("Testbank"));
    fireEvent.click(screen.getByRole("button", { name: en.connectBank.connect }));
    expect(await screen.findByText("reqearlier1")).toBeInTheDocument();

    connect.mockResolvedValue({ auth_url: "https://bank.example/authorise" });
    fireEvent.click(screen.getByRole("button", { name: en.connectBank.connect }));
    await waitFor(() => expect(connect).toHaveBeenCalledTimes(2));
    new FakeBroadcastChannel("balance-connect").postMessage({
      type: "failed",
      code: "sync.bank_declined",
    });

    expect(await screen.findByText(en.connectBank.declinedAtBank)).toBeInTheDocument();
    expect(screen.queryByText("reqearlier1")).toBeNull();
  });
});

/* THE COUNTRY STAYS WHERE THE READER LEFT IT (#2050). The dialog stays mounted under the panel, and
   the help promises that closing and reopening it keeps the country while the account type, the
   search and the picked bank start over. The effect that reset all of them on every open put the
   country back on the installation's own, so a reader linking a second bank abroad picked it twice.
   It still follows the installation's country when THAT changes. */
describe("the country in the link dialog", () => {
  beforeEach(() => {
    region.answer = { route: "enable_banking", country: "NL" };
    listAspsps.mockClear();
  });

  it("keeps the picked country over a close and a reopen, and starts the rest over", async () => {
    const user = userEvent.setup();
    const onClose = () => undefined;
    const { rerender } = renderWithI18n(<ConnectBankDialog open onClose={onClose} />);
    const countryBox = () => screen.getByRole("combobox", { name: en.connectBank.country });
    expect(countryBox()).toHaveTextContent("Netherlands");

    await user.click(countryBox());
    await user.click(await screen.findByRole("option", { name: "Belgium" }));
    await user.click(screen.getByRole("button", { name: en.connectBank.accountTypeBusiness }));
    await user.type(screen.getByPlaceholderText(en.connectBank.searchBank), "Test");
    await waitFor(() => expect(listAspsps).toHaveBeenLastCalledWith("BE", "business"));

    rerender(<ConnectBankDialog open={false} onClose={onClose} />);
    rerender(<ConnectBankDialog open onClose={onClose} />);

    expect(countryBox()).toHaveTextContent("Belgium");
    await waitFor(() => expect(listAspsps).toHaveBeenLastCalledWith("BE", "personal"));
    expect(screen.getByPlaceholderText(en.connectBank.searchBank)).toHaveValue("");
  });

  it("follows the installation's country when that answer changes", async () => {
    region.answer = { route: "enable_banking", country: "BE" };
    const onClose = () => undefined;
    const { rerender } = renderWithI18n(<ConnectBankDialog open onClose={onClose} />);
    const countryBox = () => screen.getByRole("combobox", { name: en.connectBank.country });
    expect(countryBox()).toHaveTextContent("Belgium");

    region.answer = { route: "enable_banking", country: "DE" };
    rerender(<ConnectBankDialog open onClose={onClose} />);

    await waitFor(() => expect(countryBox()).toHaveTextContent("Germany"));
    await waitFor(() => expect(listAspsps).toHaveBeenLastCalledWith("DE", "personal"));
  });
});
