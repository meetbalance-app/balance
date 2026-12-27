/**
 * A HOSTED BALANCE'S BANK-LINK FAILURE SENDS ITS READER TO THE APP'S OWN SETTINGS (launch audit,
 * hosted onboarding).
 *
 * Under every failed link the dialog linked the self-hosting guide, a page for whoever runs the
 * server, outside the app. A hosted reader runs no server, and sets up their bank link under
 * Settings → Enable Banking; a self-hosted installation keeps the guide.
 */
import { beforeEach, describe, expect, it, vi } from "vitest";
import { within } from "@testing-library/react";
import { renderWithI18n, screen, fireEvent, waitFor } from "@/test/render";
import { ConnectBankDialog } from "./connect-bank-dialog";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";

const deployment = vi.hoisted(() => ({ value: "selfhost" as "selfhost" | "cloud" }));
const config = vi.hoisted(() => vi.fn());
vi.mock("@/lib/api", async (importOriginal) => ({
  ApiError: (await importOriginal<typeof import("@/lib/api")>()).ApiError,
  api: {
    sync: {
      listAspsps: async () => ({ aspsps: ["Testbank"] }),
      connect: async () => {
        throw new ApiError(500, "Internal server error.");
      },
    },
    system: { config: () => config() },
  },
}));
vi.mock("@/lib/bank-route", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/bank-route")>()),
  useBankRoute: () => ({ route: "enable_banking", country: "NL" }),
}));

beforeEach(() => {
  config.mockReset();
  config.mockImplementation(async () => ({ deployment: deployment.value }));
});

const onClose = vi.fn();
const onLeave = vi.fn();

async function failALink() {
  vi.spyOn(window, "open").mockReturnValue({
    location: { href: "" },
    close: vi.fn(),
  } as unknown as Window);
  onClose.mockReset();
  onLeave.mockReset();
  renderWithI18n(<ConnectBankDialog open onClose={onClose} onLeave={onLeave} />);
  fireEvent.click(await screen.findByText("Testbank"));
  fireEvent.click(screen.getByRole("button", { name: en.connectBank.connect }));
  return screen.findByRole("alert");
}

describe("the link under a failed bank link", () => {
  it("is the app's own bank settings on a hosted Balance", async () => {
    deployment.value = "cloud";
    const alert = await failALink();
    const link = await within(alert).findByRole("link", { name: en.onboarding.bankSetup });
    expect(link).toHaveAttribute("href", "/settings/enable-banking");
    expect(within(alert).queryByRole("link", { name: en.connectBank.setupGuide })).toBeNull();
    // The page opens under the dialog and the panel that hold it: both close (as the panel's own
    // links do), or the link looks dead.
    fireEvent.click(link);
    expect(onClose).toHaveBeenCalledOnce();
    expect(onLeave).toHaveBeenCalledOnce();
  });

  it("is the self-hosting guide on a self-hosted one", async () => {
    deployment.value = "selfhost";
    const alert = await failALink();
    // The config's answer is in, so the guide is the self-hosted branch, not the wait's default.
    await waitFor(() => expect(config).toHaveBeenCalled());
    await config.mock.results[0]!.value;
    const link = within(alert).getByRole("link", { name: en.connectBank.setupGuide });
    expect(link.getAttribute("href")).toMatch(/docs\/self-hosting\/enable-banking\.md$/);
  });
});
