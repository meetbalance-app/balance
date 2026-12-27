/**
 * A HOSTED BALANCE'S SETUP SPEAKS TO ITS READER, NOT TO A SERVER'S OPERATOR (launch audit,
 * hosted onboarding).
 *
 * The reader of a hosted Balance runs no server: the setup screen's refused password pointed them
 * at `reset_2fa --new-password` on it, and the recovery key's texts at "this server's .env". The
 * status says whether the installation is hosted (`hosted`, #2903), and every hosted text follows
 * that flag alone: the refusal offers the hosting side's recovery page where the status names one
 * (`forgot_password_url`) and otherwise asks whoever runs this Balance, and the key's texts name no
 * file. A self-hosted setup, and a status without the flag, keeps its texts word for word. The
 * screen never reads the system config for it.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";

const setup = vi.fn();
const setupConfirm = vi.fn();
const refresh = vi.fn(async () => {});
const systemConfig = vi.fn();
const auth = vi.hoisted(() => ({
  status: null as null | {
    forgot_password_url: string | null;
    hosted?: boolean;
    setup_token_required?: boolean;
  },
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    api: {
      ...(actual.api as Record<string, unknown>),
      region: { write: vi.fn(async () => ({})) },
      system: { config: () => systemConfig() },
    },
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      setup: (username: string, password: string) => setup(username, password),
      setupConfirm: (username: string, password: string, code: string) =>
        setupConfirm(username, password, code),
      me: async () => ({ username: "owner", totp_enabled: true, csrf_token: "csrf-test" }),
    },
  };
});

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh, status: auth.status }) }));
// Two countries and two zones, as in `setup-form-recovery-key.test.tsx`: the full lists are slow.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { SetupForm } from "./setup-form";

const KEY = "ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD-ABCD"; // plainly not a key
const RECOVERY_PAGE = "https://recovery.example/forgot";

/** A hosted status names the recovery page unless `page` is false; a self-hosted one never does. */
function status(hosted: boolean, page = true) {
  auth.status = { forgot_password_url: hosted && page ? RECOVERY_PAGE : null, hosted };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
  setup.mockResolvedValue({ provisioning_uri: "otpauth://totp/x?secret=A", secret: "A" });
  setupConfirm.mockResolvedValue({ recovery_codes: ["AAAA-1111"], recovery_key: KEY });
});

function fillCredentials() {
  render(<SetupForm />);
  fireEvent.change(screen.getByLabelText(en.auth.username), { target: { value: "owner" } });
  fireEvent.change(screen.getByLabelText(en.auth.password), {
    target: { value: "supersecret-123" },
  });
  fireEvent.change(screen.getByLabelText(en.auth.confirmPassword), {
    target: { value: "supersecret-123" },
  });
  fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
}

async function throughToTheKey() {
  fillCredentials();
  fireEvent.change(await screen.findByLabelText(en.auth.enrollConfirm), {
    target: { value: "123456" },
  });
  fireEvent.click(screen.getByRole("button", { name: en.auth.verify }));
  fireEvent.click(await screen.findByRole("button", { name: en.auth.recoveryConfirm }));
  expect(await screen.findByText("Step 4 of 4")).toBeInTheDocument();
}

describe("a refused password at setup", () => {
  beforeEach(() => {
    setup.mockRejectedValue(new ApiError(401, "Invalid credentials"));
  });

  it("offers a hosted reader the recovery page, not a command on the server", async () => {
    status(true);
    fillCredentials();
    expect(await screen.findByText(en.auth.setupPasswordRefusedHosted)).toBeInTheDocument();
    expect(screen.queryByText(/reset_2fa/)).toBeNull();
    expect(screen.getByRole("link", { name: en.auth.forgotPassword })).toHaveAttribute(
      "href",
      RECOVERY_PAGE,
    );
  });

  it("sends a hosted reader without the recovery page to whoever runs it (#2903)", async () => {
    status(true, false);
    fillCredentials();
    expect(await screen.findByText(en.auth.setupPasswordRefusedHostedNoLink)).toBeInTheDocument();
    expect(screen.queryByText(/reset_2fa/)).toBeNull();
    expect(screen.queryByText(en.auth.setupPasswordRefusedHosted)).toBeNull();
    expect(screen.queryByRole("link", { name: en.auth.forgotPassword })).toBeNull();
    expect(systemConfig).not.toHaveBeenCalled();
  });

  it("keeps the self-hosted text and offers no link", async () => {
    status(false);
    fillCredentials();
    expect(await screen.findByText(en.auth.setupPasswordRefused)).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: en.auth.forgotPassword })).toBeNull();
  });

  it("keeps the self-hosted text where the status carries no flag", async () => {
    auth.status = { forgot_password_url: null, setup_token_required: true };
    fillCredentials();
    expect(await screen.findByText(en.auth.setupPasswordRefused)).toBeInTheDocument();
  });
});

describe("the recovery key at the first start", () => {
  it("names no server file to a hosted reader", async () => {
    status(true);
    await throughToTheKey();
    expect(screen.getByText(en.auth.recoveryKeySubtitleHosted)).toBeInTheDocument();
    expect(screen.getByText(en.auth.recoveryKeyOnceHosted)).toBeInTheDocument();
    expect(screen.queryByText(/\.env/)).toBeNull();
  });

  it("keeps the self-hosted texts", async () => {
    status(false);
    await throughToTheKey();
    expect(screen.getByText(en.auth.recoveryKeySubtitle)).toBeInTheDocument();
    expect(screen.getByText(en.auth.recoveryKeyOnce)).toBeInTheDocument();
  });
});

describe("the recovery key on a hosted Balance without a recovery page (#2874, #2903)", () => {
  it("names no server file, from the status's flag alone", async () => {
    status(true, false);
    auth.status = { ...auth.status!, setup_token_required: true };
    await throughToTheKey();
    expect(screen.getByText(en.auth.recoveryKeySubtitleHosted)).toBeInTheDocument();
    expect(screen.getByText(KEY)).toBeInTheDocument();
    expect(screen.getByText(en.auth.recoveryKeyOnceHosted)).toBeInTheDocument();
    expect(screen.queryByText(/\.env/)).toBeNull();
    expect(screen.getByRole("button", { name: en.auth.recoveryKeyConfirm })).toBeEnabled();
    expect(systemConfig).not.toHaveBeenCalled();
  });

  it("keeps the self-hosted texts where the status carries no flag", async () => {
    auth.status = { forgot_password_url: null, setup_token_required: true };
    systemConfig.mockResolvedValue({ deployment: "cloud" });
    await throughToTheKey();
    expect(screen.getByText(en.auth.recoveryKeySubtitle)).toBeInTheDocument();
    expect(screen.getByText(en.auth.recoveryKeyOnce)).toBeInTheDocument();
    expect(systemConfig).not.toHaveBeenCalled();
  });
});
