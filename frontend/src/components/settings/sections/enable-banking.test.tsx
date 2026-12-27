/**
 * The Enable Banking section after her panel 2 of 20 September 2026: three numbered steps while
 * it is being set up, three ticked lines once it is, and the address's fixed tail drawn as part
 * of the field.
 *
 * What stayed, and is asserted here as before: the app-id never comes back in full (#1095), so the
 * field starts empty, the masked value is the placeholder, and a save sends an app-id only when
 * one was typed. The key test spends one call (#1106) and answers in the working block, never in
 * a toast. A new app-id says how many connections stand on the previous one (#1104).
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";

const mutateAsync = vi.fn();
const uploadMutate = vi.fn();
const config = {
  enable_banking_app_id: "****4e5f",
  enable_banking_app_id_set: true,
  enable_banking_redirect_url: "https://balance.example/api/v1/sync/callback",
  enable_banking_redirect_url_is_default: false,
  enable_banking_redirect_url_editable: true,
  enable_banking_installation_origin: "http://192.0.2.10:3000",
  enable_banking_cert_uploaded: true,
  enable_banking_cert_path: "/opt/balance/backend/data/certs/balance.pem",
};

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/api")>();
  return { ...actual, api: { ...actual.api, sync: { ...actual.api.sync, listAspsps: vi.fn() } } };
});

/** Set by a test that needs the config read to go another way than a plain answer. */
let configRead: {
  data: undefined;
  isLoading: boolean;
  isError: boolean;
  refetch: () => void;
} | null = null;

vi.mock("@/hooks/use-api", () => ({
  useSystemConfig: () => configRead ?? { data: config, isLoading: false },
  useUpdateSystemConfig: () => ({ mutateAsync, isPending: false }),
  useUploadCert: () => ({ mutateAsync: uploadMutate, isPending: false }),
}));

import { EnableBankingSection, needsHttpsOnAName, originOf } from "./enable-banking";
import { answerFetches, NO_ANSWER } from "@/test/network-brake";

// What its screens fetch beyond this file's mocks, answered by nothing, as in CI (#1907).
beforeEach(() => answerFetches({ "/api/v1/region": NO_ANSWER }));

/** The install as the first visit finds it: nothing set, the stored address still the default. */
function fresh() {
  config.enable_banking_app_id = "";
  config.enable_banking_app_id_set = false;
  config.enable_banking_cert_uploaded = false;
  config.enable_banking_redirect_url = "http://localhost:3000/api/v1/sync/callback";
  config.enable_banking_redirect_url_is_default = true;
}

beforeEach(() => {
  configRead = null;
  mutateAsync.mockReset();
  uploadMutate.mockReset();
  config.enable_banking_app_id = "****4e5f";
  config.enable_banking_app_id_set = true;
  config.enable_banking_cert_uploaded = true;
  config.enable_banking_redirect_url = "https://balance.example/api/v1/sync/callback";
  config.enable_banking_redirect_url_is_default = false;
  config.enable_banking_redirect_url_editable = true;
});

describe("the two pure rules", () => {
  it("originOf strips the fixed tail and nothing else", () => {
    expect(originOf("https://balance.example.com/api/v1/sync/callback")).toBe(
      "https://balance.example.com",
    );
    expect(originOf("http://192.0.2.10:3000/API/V1/SYNC/CALLBACK/")).toBe("http://192.0.2.10:3000");
    // A pre-rule value with the wrong path keeps its scheme and host and loses the path.
    expect(originOf("http://host:8000/callback")).toBe("http://host:8000");
  });

  it("needsHttpsOnAName is https and not an IP literal, and says nothing about garbage", () => {
    expect(needsHttpsOnAName("https://balance.example.com")).toBe(false);
    expect(needsHttpsOnAName("http://balance.example.com")).toBe(true);
    expect(needsHttpsOnAName("https://192.0.2.10")).toBe(true);
    expect(needsHttpsOnAName("https://[::1]")).toBe(true);
    expect(needsHttpsOnAName("not an address")).toBe(false);
  });
});

describe("a config read that failed (#1787)", () => {
  it("says the settings could not be read instead of loading for good, and offers the read again", async () => {
    const refetch = vi.fn();
    configRead = { data: undefined, isLoading: false, isError: true, refetch };

    render(<EnableBankingSection />);

    expect(screen.getByRole("alert")).toHaveTextContent("This card could not be updated.");
    expect(screen.queryByText("Loading...")).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(refetch).toHaveBeenCalled();
  });
});

describe("2a — the empty stand: three numbered steps", () => {
  beforeEach(fresh);

  it("draws the three steps with fields, the fixed tail beside the address, and no ticked lines", () => {
    render(<EnableBankingSection />);
    expect(screen.getByLabelText("The app ID")).toHaveAttribute(
      "placeholder",
      "00000000-0000-0000-0000-000000000000",
    );
    expect(screen.getByText("It is in the Enable Banking Control Panel.")).toBeInTheDocument();
    expect(screen.getByLabelText("This address, on their side too")).toBeInTheDocument();
    expect(screen.getByText("/api/v1/sync/callback")).toBeInTheDocument();
    expect(screen.getByText("Drop your .pem here")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Change" })).not.toBeInTheDocument();
  });

  it("proposes the address the reader came in on while the stored one is still the default, and Save is ready", () => {
    render(<EnableBankingSection />);
    expect(screen.getByLabelText("This address, on their side too")).toHaveValue(
      "http://192.0.2.10:3000",
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeEnabled();
  });

  it("puts the one line under an http-on-an-IP address, with the link to the page, and takes it away for https on a name", async () => {
    render(<EnableBankingSection />);
    expect(screen.getByText(/Enable Banking wants https on a name/)).toBeInTheDocument();
    // The link's accessible name is the generic aria-label every help mark carries; its WORDS are
    // the page's name, so the assertion reads the text and follows it to the anchor.
    const link = screen.getByText("Giving Balance a name").closest("a");
    expect(link).toHaveAttribute("href", "/help?p=giving-balance-a-name");

    const field = screen.getByLabelText("This address, on their side too");
    await userEvent.clear(field);
    await userEvent.type(field, "https://balance.example.com");
    expect(screen.queryByText(/Enable Banking wants https on a name/)).not.toBeInTheDocument();
  });

  it("the key test is off and says why, until an app-id and a certificate are there", () => {
    render(<EnableBankingSection />);
    expect(screen.getByRole("button", { name: "Test the key" })).toBeDisabled();
    expect(screen.getByText("Once the app ID and the certificate are there")).toBeInTheDocument();
  });

  it("uploads the certificate the moment it is chosen — there is no Save for it", async () => {
    uploadMutate.mockResolvedValue({});
    render(<EnableBankingSection />);
    const input = document.getElementById("eb-cert-file") as HTMLInputElement;
    const file = new File(["not a key, and the upload is a mock"], "balance.pem", {
      type: "application/x-pem-file",
    });
    await userEvent.upload(input, file);
    expect(uploadMutate).toHaveBeenCalledWith(file);
    expect(await screen.findByText("Saved.")).toBeInTheDocument();
  });
});

describe("a refused upload says why (#1794)", () => {
  /* The server names each refusal by a code beside its English sentence; the section printed one
     general sentence of its own for all of them, so the reason never reached the screen. The keys
     are read by name so the table is checked against the dictionary, not against itself. */
  const refused = en.settings.eb as Record<string, unknown> as {
    certRefused?: Record<string, string>;
  };
  it.each([
    ["cert.empty", "empty"],
    ["cert.too_large", "tooLarge"],
    ["cert.not_pem", "notPem"],
    ["cert.no_private_key", "noPrivateKey"],
    ["cert.unreadable", "unreadable"],
    ["cert.not_rsa", "notRsa"],
    ["cert.key_too_short", "keyTooShort"],
  ])("%s", async (code, key) => {
    const sentence = refused.certRefused?.[key];
    expect(sentence, `settings.eb.certRefused.${key} in en.json`).toBeTruthy();
    uploadMutate.mockRejectedValue(new ApiError(422, "The server's own English sentence.", code));
    render(<EnableBankingSection />);

    await userEvent.upload(
      document.getElementById("eb-cert-file") as HTMLInputElement,
      new File(["a key"], "balance.pem", { type: "application/x-pem-file" }),
    );

    expect(await screen.findByText(sentence as string)).toBeInTheDocument();
    expect(screen.queryByText(en.settings.eb.certUploadFailed)).toBeNull();
    expect(screen.queryByText("The server's own English sentence.")).toBeNull();
  });

  it("keeps the general sentence for a failure without a known code", async () => {
    uploadMutate.mockRejectedValue(new ApiError(502, "Bad gateway"));
    render(<EnableBankingSection />);

    await userEvent.upload(
      document.getElementById("eb-cert-file") as HTMLInputElement,
      new File(["a key"], "balance.pem", { type: "application/x-pem-file" }),
    );

    expect(await screen.findByText(en.settings.eb.certUploadFailed)).toBeInTheDocument();
  });
});

describe("the address is saved with its fixed tail, and only when it changed", () => {
  it("sends the beginning plus the tail, and leaves the app-id out", async () => {
    mutateAsync.mockResolvedValue({});
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Change" }));
    const field = screen.getByLabelText("This address, on their side too");
    expect(field).toHaveValue("https://balance.example");
    await userEvent.clear(field);
    await userEvent.type(field, "https://new.example");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(mutateAsync).toHaveBeenCalledWith({
      enable_banking_app_id: undefined,
      enable_banking_redirect_url: "https://new.example/api/v1/sync/callback",
    });
  });

  it("sends the app-id only when one was typed, and the address not at all when it stood still", async () => {
    mutateAsync.mockResolvedValue({});
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Change" }));
    const field = screen.getByLabelText("The app ID");
    expect(field).toHaveValue("");
    expect(field).toHaveAttribute("placeholder", "****4e5f");
    expect(screen.getByText("Leave it empty to keep the current one.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();

    await userEvent.type(field, "00000000-1111-4222-8333-444444444e5f");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(mutateAsync).toHaveBeenCalledWith({
      enable_banking_app_id: "00000000-1111-4222-8333-444444444e5f",
      enable_banking_redirect_url: undefined,
    });
  });
});

describe("2b — set up: the three steps become three ticked lines", () => {
  it("shows the masked app-id, the whole address and the file name, one action each, and no fields", () => {
    render(<EnableBankingSection />);
    expect(screen.queryByLabelText("The app ID")).not.toBeInTheDocument();
    expect(screen.getByText("****4e5f")).toBeInTheDocument();
    expect(screen.getByText("https://balance.example/api/v1/sync/callback")).toBeInTheDocument();
    expect(screen.getByText("balance.pem")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Change" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument();
    // The sentence is the short one, and Save is not on the screen: nothing here is a form.
    expect(screen.queryByRole("button", { name: "Save" })).not.toBeInTheDocument();
  });

  it("Change opens the steps with the values in place, and Cancel closes them again", async () => {
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Change" }));
    expect(screen.getByLabelText("The app ID")).toBeInTheDocument();
    expect(screen.getByLabelText("This address, on their side too")).toHaveValue(
      "https://balance.example",
    );
    // The certificate that is there is a line with Replace, not an empty drop zone.
    expect(screen.queryByText("Drop your .pem here")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Replace" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("The app ID")).not.toBeInTheDocument();
  });

  it("Copy puts the whole address on the clipboard and says so for a moment", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    // jsdom has no secure context; `copyText` takes the clipboard API only in one.
    Object.defineProperty(window, "isSecureContext", { value: true, configurable: true });
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Copy" }));
    expect(writeText).toHaveBeenCalledWith("https://balance.example/api/v1/sync/callback");
    expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  });

  it("keeps the one line under the address line when the saved address is http on an IP", () => {
    config.enable_banking_redirect_url = "http://192.0.2.10:3000/api/v1/sync/callback";
    render(<EnableBankingSection />);
    expect(screen.queryByLabelText("The app ID")).not.toBeInTheDocument();
    expect(screen.getByText(/Enable Banking wants https on a name/)).toBeInTheDocument();
  });
});

describe("the band — four outcomes, no toast", () => {
  const working = () => document.querySelector(".bg-bg-tint");

  it("spends one list-aspsps call, answers in the block, and the button becomes Test again", async () => {
    vi.mocked(api.sync.listAspsps).mockResolvedValueOnce({
      country: "NL",
      aspsps: ["ABN AMRO", "ING", "Rabobank"],
      consent_days: { "ABN AMRO": 90, ING: 90, Rabobank: 180 },
    });
    render(<EnableBankingSection />);
    expect(working()?.querySelector(".font-serif")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Test the key" }));

    expect(await screen.findByText("The key works")).toBeInTheDocument();
    const block = working();
    expect(block?.querySelector(".font-serif")).not.toBeNull();
    expect(block?.textContent).toMatch(/3 banks for NL/);
    expect(screen.getByRole("button", { name: "Test again" })).toBeInTheDocument();
    expect(api.sync.listAspsps).toHaveBeenCalledTimes(1);
  });

  it("a refusal keeps the provider's words and the help under one sentence", async () => {
    vi.mocked(api.sync.listAspsps).mockRejectedValueOnce(
      new ApiError(502, "Enable Banking API error 401 for /aspsps", "sync.provider_error"),
    );
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Test the key" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("did not accept the request with this key");
    expect(alert).toHaveTextContent("Enable Banking API error 401 for /aspsps");
    expect(within(alert).getByRole("link")).toHaveAttribute(
      "href",
      expect.stringContaining("errors"),
    );
  });

  it("names the app-id in the sentence itself when the code is sync.key_rejected", async () => {
    vi.mocked(api.sync.listAspsps).mockRejectedValueOnce(
      new ApiError(
        400,
        'Enable Banking did not accept the signature for app-id ****4e5f (Enable Banking API error 401 for /aspsps: {"code":401,"message":"Wrong signature"})',
        "sync.key_rejected",
      ),
    );
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Test the key" }));

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("The key does not belong to app ID ****4e5f.");
    expect(alert).toHaveTextContent("Wrong signature");
    expect(alert).not.toHaveTextContent("did not accept the request with this key");
  });

  it("draws the request id of a failed test on a line of its own (#2071)", async () => {
    vi.mocked(api.sync.listAspsps).mockRejectedValueOnce(
      new ApiError(500, "Internal server error.", undefined, "reqkeytest1"),
    );
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Test the key" }));

    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("reqkeytest1")).toBeVisible();
    expect(within(alert).getByText(en.settings.eb.keyTestFailed).textContent).not.toContain(
      "reqkeytest1",
    );
  });

  it("names the request id's Copy apart from the address's Copy (#2114, item 10)", async () => {
    vi.mocked(api.sync.listAspsps).mockRejectedValueOnce(
      new ApiError(500, "Internal server error.", undefined, "reqkeytest2"),
    );
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Test the key" }));

    await screen.findByRole("alert");
    // A screen reader heard two buttons called Copy: the address's, and the request id's.
    expect(screen.getAllByRole("button", { name: "Copy" })).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Copy request id" })).toBeVisible();
  });
});

describe("a new app-id and the sessions it leaves behind (#1104)", () => {
  it("says how many connections still stand on the previous app-id, as a standing line", async () => {
    mutateAsync.mockResolvedValue({ enable_banking_sessions_under_previous_app_id: 2 });
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Change" }));
    await userEvent.type(
      screen.getByLabelText("The app ID"),
      "00000000-1111-4222-8333-444444444e5f",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(
      await screen.findByText("2 bank connections still stand on the previous app ID"),
    ).toBeInTheDocument();
    expect(screen.getByText(/They keep reading until their consent runs out/)).toBeInTheDocument();
    // Saved is the report on the click and stays a toast beside it.
    expect(screen.getByText("Saved.")).toBeInTheDocument();
  });

  it("reads plain Saved when none were, and closes the steps again", async () => {
    mutateAsync.mockResolvedValue({ enable_banking_sessions_under_previous_app_id: 0 });
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Change" }));
    await userEvent.type(
      screen.getByLabelText("The app ID"),
      "00000000-1111-4222-8333-444444444e5f",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));

    expect(await screen.findByText("Saved.")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByText(/still stand on the previous app ID/)).not.toBeInTheDocument();
    expect(screen.queryByLabelText("The app ID")).not.toBeInTheDocument();
  });
});

describe("on a cloud tenant the address is the hosting side's (#2329)", () => {
  it("shows the address with its copy button, no field, and a save leaves it out", async () => {
    config.enable_banking_redirect_url = "https://tenant.example/api/v1/sync/callback";
    config.enable_banking_redirect_url_editable = false;
    mutateAsync.mockResolvedValue({});
    render(<EnableBankingSection />);
    await userEvent.click(screen.getByRole("button", { name: "Change" }));

    expect(screen.queryByLabelText("This address, on their side too")).not.toBeInTheDocument();
    expect(
      screen.getAllByText("https://tenant.example/api/v1/sync/callback").length,
    ).toBeGreaterThan(0);

    await userEvent.type(
      screen.getByLabelText("The app ID"),
      "00000000-1111-4222-8333-444444444e5f",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(mutateAsync).toHaveBeenCalledWith({
      enable_banking_app_id: "00000000-1111-4222-8333-444444444e5f",
      enable_banking_redirect_url: undefined,
    });
  });
});
