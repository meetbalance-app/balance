/**
 * Both new-password forms hold the server's bounds before they send (#2049).
 *
 * The server takes 12 to 256 characters, counted the way Pydantic counts them: in code points, so
 * an emoji is one character, not the two UTF-16 units of its JavaScript `.length`. The forms checked
 * only the floor, in UTF-16 units: 257 characters went out and came back as "Something went wrong",
 * and six emoji passed the floor here and were refused there. The real `authApi` runs against a
 * stubbed fetch that answers as the server does: 422 with a list detail outside the bounds.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh: vi.fn() }) }));

// The setup form's two selects hold every country (about 250) and every IANA time zone (about
// 400), and each fireEvent renders both again in jsdom: on a starved box this file took 73 s and
// two of its tests ran out of their 20 s (#2137). These tests are about the password, so each list
// holds two; the zones' spy is made per test, since the setup restores every spy after each one.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { ChangePasswordPanel } from "./change-password-panel";
import { SetupForm } from "./setup-form";

function server() {
  const fetchSpy = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    if (url.includes("/auth/setup") || url.includes("/auth/change-password")) {
      const body = JSON.parse(String(init?.body)) as { password?: string; new_password?: string };
      const length = Array.from(body.password ?? body.new_password ?? "").length;
      if (length < 12 || length > 256) {
        return new Response(JSON.stringify({ detail: [{ type: "string_too_long" }] }), {
          status: 422,
          headers: { "content-type": "application/json" },
        });
      }
      if (url.includes("/auth/change-password")) return new Response(null, { status: 204 });
      return new Response(
        JSON.stringify({ secret: "SECRET", provisioning_uri: "otpauth://totp/Balance:owner" }),
        { status: 200, headers: { "content-type": "application/json" } },
      );
    }
    return new Response("{}", { status: 404, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchSpy);
  return (path: string) => fetchSpy.mock.calls.filter(([input]) => String(input).includes(path));
}

function setUp(password: string) {
  render(<SetupForm />);
  // The hidden native selects carry two countries and two zones, not some 650 options.
  expect(document.querySelectorAll("option")).toHaveLength(4);
  fireEvent.change(screen.getByLabelText(en.auth.username), { target: { value: "owner" } });
  fireEvent.change(screen.getByLabelText(en.auth.password), { target: { value: password } });
  fireEvent.change(screen.getByLabelText(en.auth.confirmPassword), { target: { value: password } });
  fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
}

function change(next: string) {
  render(<ChangePasswordPanel open onClose={vi.fn()} />);
  fireEvent.change(screen.getByLabelText(en.auth.currentPassword), {
    target: { value: "pw-2049" },
  });
  fireEvent.change(screen.getByLabelText(en.auth.code), { target: { value: "123456" } });
  fireEvent.change(screen.getByLabelText(en.auth.newPassword), { target: { value: next } });
  fireEvent.change(screen.getByLabelText(en.auth.repeatNewPassword), { target: { value: next } });
  fireEvent.click(screen.getByRole("button", { name: en.auth.savePassword }));
}

beforeEach(() => {
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("setup holds 12 to 256 code points before it sends (#2049)", () => {
  it("refuses 257 characters with its own sentence and sends nothing", async () => {
    const sent = server();
    setUp("a".repeat(257));
    expect(await screen.findByText(en.auth.passwordTooLong)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.genericError)).toBeNull();
    expect(sent("/auth/setup")).toHaveLength(0);
  });

  it("sends 256 characters", async () => {
    const sent = server();
    setUp("a".repeat(256));
    await waitFor(() => expect(sent("/auth/setup")).toHaveLength(1));
  });

  it("sends 200 emoji, which are 400 UTF-16 units", async () => {
    const sent = server();
    setUp("😀".repeat(200));
    await waitFor(() => expect(sent("/auth/setup")).toHaveLength(1));
    expect(screen.queryByText(en.auth.passwordTooLong)).toBeNull();
  });

  it("refuses 6 emoji, which are 12 UTF-16 units, as too short and sends nothing", async () => {
    const sent = server();
    setUp("😀".repeat(6));
    expect(await screen.findByText(en.auth.passwordTooShort)).toBeInTheDocument();
    expect(sent("/auth/setup")).toHaveLength(0);
  });
});

describe("a password change holds 12 to 256 code points before it sends (#2049)", () => {
  it("refuses 257 characters with its own sentence, sends nothing and goes to the field", async () => {
    const sent = server();
    change("a".repeat(257));
    expect(await screen.findByText(en.auth.passwordTooLong)).toBeInTheDocument();
    expect(sent("/auth/change-password")).toHaveLength(0);
    expect(screen.getByLabelText(en.auth.newPassword)).toHaveFocus();
  });

  it("sends 256 characters", async () => {
    const sent = server();
    change("a".repeat(256));
    await waitFor(() => expect(sent("/auth/change-password")).toHaveLength(1));
  });

  it("sends 200 emoji, which are 400 UTF-16 units", async () => {
    const sent = server();
    change("😀".repeat(200));
    await waitFor(() => expect(sent("/auth/change-password")).toHaveLength(1));
  });

  it("refuses 6 emoji, which are 12 UTF-16 units, as too short and sends nothing", async () => {
    const sent = server();
    change("😀".repeat(6));
    expect(await screen.findByText(en.auth.attemptTooShort)).toBeInTheDocument();
    expect(sent("/auth/change-password")).toHaveLength(0);
  });
});
