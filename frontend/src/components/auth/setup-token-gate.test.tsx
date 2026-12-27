/**
 * No wizard without the activation link (#2623). Where the backend requires the setup token, the
 * screen asks for the link when this tab has none, checks the one it has before the wizard shows,
 * and says why a link does not work, with a way to a new one where the hosting side offers it.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const setupCheck = vi.fn();
const refresh = vi.fn();
let forgotPasswordUrl: string | null = "https://example.test/forgot";

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      setupCheck: () => setupCheck(),
    },
  };
});
vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({
    refresh,
    status: { setup_token_required: true, forgot_password_url: forgotPasswordUrl },
  }),
}));
// The wizard itself has its own tests; here it only has to show, or not.
vi.mock("./setup-form", () => ({ SetupForm: () => <form aria-label="setup wizard" /> }));

import { ApiError } from "@/lib/api";
import { forgetSetupToken, holdSetupToken, setupTokenHeaders } from "@/lib/auth/setup-token";
import { SetupTokenGate } from "./setup-token-gate";

const TOKEN = "c".repeat(32) + "0123456789abcdef0123456789abcdef"; // a fixture, not a real token

function wizard() {
  return screen.queryByRole("form", { name: "setup wizard" });
}

function newLink() {
  return screen.queryByRole("link", { name: en.auth.setupLinkRequestNew });
}

beforeEach(() => {
  vi.clearAllMocks();
  forgotPasswordUrl = "https://example.test/forgot";
  forgetSetupToken();
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.history.replaceState(null, "", "/");
});

describe("a hosted Balance's setup screen", () => {
  it("asks for the activation link and shows no wizard when this tab has none", () => {
    render(<SetupTokenGate />);
    expect(screen.getByRole("heading", { name: en.auth.setupLinkNeededTitle })).toBeVisible();
    expect(screen.getByText(en.auth.setupLinkNeeded)).toBeVisible();
    expect(newLink()).toHaveAttribute("href", "https://example.test/forgot");
    expect(wizard()).toBeNull();
    expect(setupCheck).not.toHaveBeenCalled();
  });

  it("offers no new link where the hosting side has no page for one", () => {
    forgotPasswordUrl = null;
    render(<SetupTokenGate />);
    expect(screen.getByRole("heading", { name: en.auth.setupLinkNeededTitle })).toBeVisible();
    expect(newLink()).toBeNull();
  });

  it("says a cut-short link does not work, without asking the backend", () => {
    window.history.replaceState(null, "", "/#setup=short");
    render(<SetupTokenGate />);
    expect(screen.getByRole("heading", { name: en.auth.setupLinkInvalidTitle })).toBeVisible();
    expect(window.location.hash).toBe("");
    expect(newLink()).toBeVisible();
    expect(wizard()).toBeNull();
    expect(setupCheck).not.toHaveBeenCalled();
  });

  it("checks the link first, and shows the wizard once it holds", async () => {
    let answer: () => void = () => {};
    setupCheck.mockReturnValue(new Promise<void>((resolve) => (answer = resolve)));
    window.history.replaceState(null, "", `/#setup=${TOKEN}`);
    render(<SetupTokenGate />);
    expect(screen.getByText(en.auth.setupLinkChecking)).toBeVisible();
    expect(wizard()).toBeNull();
    answer();
    await waitFor(() => expect(wizard()).not.toBeNull());
    expect(setupCheck).toHaveBeenCalledTimes(1);
  });

  it("says the link has expired, with the way to a new one", async () => {
    setupCheck.mockRejectedValue(new ApiError(403, "expired", "setup.token_expired"));
    window.history.replaceState(null, "", `/#setup=${TOKEN}`);
    render(<SetupTokenGate />);
    expect(
      await screen.findByRole("heading", { name: en.auth.setupLinkExpiredTitle }),
    ).toBeVisible();
    expect(screen.getByText(en.auth.setupLinkExpired)).toBeVisible();
    expect(newLink()).toBeVisible();
    expect(wizard()).toBeNull();
  });

  it("says a token the backend does not know does not work", async () => {
    setupCheck.mockRejectedValue(new ApiError(403, "refused", "setup.token_required"));
    window.sessionStorage.setItem("balance.setup-token", TOKEN);
    render(<SetupTokenGate />);
    expect(
      await screen.findByRole("heading", { name: en.auth.setupLinkInvalidTitle }),
    ).toBeVisible();
    expect(wizard()).toBeNull();
  });

  it.each(["setup.token_required", "setup.token_not_configured"])(
    "asks for a new reset link when a spent reset link's grant is refused as %s (#2628)",
    async (refusal) => {
      setupCheck.mockRejectedValue(new ApiError(403, "refused", refusal));
      holdSetupToken("r".repeat(43));
      render(<SetupTokenGate />);
      expect(
        await screen.findByRole("heading", { name: en.auth.setupResetLinkEndedTitle }),
      ).toBeVisible();
      expect(screen.getByRole("link", { name: en.auth.setupResetLinkRequestNew })).toBeVisible();
      expect(wizard()).toBeNull();
      expect(setupTokenHeaders()).toEqual({});
    },
  );

  it("asks for a new reset link, without asking the backend, once the grant ran out", () => {
    window.localStorage.setItem("balance.setup-grant", JSON.stringify({ ended: true }));
    render(<SetupTokenGate />);
    expect(screen.getByRole("heading", { name: en.auth.setupResetLinkEndedTitle })).toBeVisible();
    expect(setupCheck).not.toHaveBeenCalled();
  });

  it("reads the status again when another window made the account meanwhile", async () => {
    setupCheck.mockRejectedValue(new ApiError(409, "complete", "setup.already_complete"));
    window.history.replaceState(null, "", `/#setup=${TOKEN}`);
    render(<SetupTokenGate />);
    await waitFor(() => expect(refresh).toHaveBeenCalledTimes(1));
    expect(wizard()).toBeNull();
  });

  it("offers a retry rather than a spinner for ever when the status read again says nothing new", async () => {
    // The status here never changes, so the gate stays: it must not keep spinning (#2625).
    setupCheck.mockRejectedValueOnce(new ApiError(409, "complete", "setup.already_complete"));
    setupCheck.mockResolvedValueOnce(undefined);
    refresh.mockResolvedValue(undefined);
    window.history.replaceState(null, "", `/#setup=${TOKEN}`);
    render(<SetupTokenGate />);
    expect(await screen.findByText(en.auth.genericError)).toBeVisible();
    expect(screen.queryByText(en.auth.setupLinkChecking)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: en.common.retry }));
    await waitFor(() => expect(wizard()).not.toBeNull());
  });

  it.each([
    [429, en.auth.tooManyAttempts],
    [500, en.auth.genericError],
  ])("lets a check that could not answer (%s) be tried again", async (status, text) => {
    setupCheck.mockRejectedValueOnce(new ApiError(status, "no")).mockResolvedValueOnce(undefined);
    window.history.replaceState(null, "", `/#setup=${TOKEN}`);
    render(<SetupTokenGate />);
    expect(await screen.findByText(text)).toBeVisible();
    expect(wizard()).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: en.common.retry }));
    await waitFor(() => expect(wizard()).not.toBeNull());
    expect(setupCheck).toHaveBeenCalledTimes(2);
  });
});
