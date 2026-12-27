/**
 * A new password the server refuses as common, leaked or the obvious one is named as such (#2027).
 *
 * Setup and a password change answer 422 with `detail.code` `password.common` or
 * `password.guessable`. The auth calls read a string detail only, so the code never reached a
 * screen and both forms said "Something went wrong". The real `authApi` runs here, against a
 * stubbed fetch that answers as the server does.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh: vi.fn() }) }));

// The form's two selects hold every country (about 250) and every IANA time zone (about 400), and
// each fireEvent renders both again in jsdom, as in `setup-form.test.tsx` (#2137): under load the
// form's first render took some 3 s and every field change up to 0.5 s, and these tests ran out of
// their 20 s in the merge queue (20 Oct 2026). These tests are about the refusal's sentence, so
// each list holds two. The zones' spy is made per test, since the setup restores every spy after
// each one.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { ChangePasswordPanel } from "./change-password-panel";
import { SetupForm } from "./setup-form";

const REFUSALS = [
  ["password.common", en.auth.passwordCommon],
  ["password.guessable", en.auth.passwordGuessable],
  // Short once the spaces around it are left out (#2142).
  ["password.short", en.auth.passwordShortWithoutSpaces],
] as const;

function serverRefuses(code: string) {
  const fetchSpy = vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input);
    if (url.includes("/auth/setup") || url.includes("/auth/change-password")) {
      return new Response(JSON.stringify({ detail: { code, message: "Refused." } }), {
        status: 422,
        headers: { "content-type": "application/json" },
      });
    }
    return new Response("{}", { status: 404, headers: { "content-type": "application/json" } });
  });
  vi.stubGlobal("fetch", fetchSpy);
  return fetchSpy;
}

beforeEach(() => {
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("a refused new password says why (#2027)", () => {
  it.each(REFUSALS)("at setup: %s", async (code, sentence) => {
    serverRefuses(code);
    render(<SetupForm />);
    // The hidden native selects carry two countries and two zones, not some 650 options.
    expect(document.querySelectorAll("option")).toHaveLength(4);
    const typed = "Balance2026!";
    fireEvent.change(screen.getByLabelText(en.auth.username), { target: { value: "owner" } });
    fireEvent.change(screen.getByLabelText(en.auth.password), { target: { value: typed } });
    fireEvent.change(screen.getByLabelText(en.auth.confirmPassword), { target: { value: typed } });
    fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
    expect(await screen.findByText(sentence)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.genericError)).toBeNull();
  });

  it.each(REFUSALS)(
    "at a change, keeping the code it did not spend: %s",
    async (code, sentence) => {
      const fetchSpy = serverRefuses(code);
      render(<ChangePasswordPanel open onClose={vi.fn()} />);
      const typed = "Balance2026!";
      fireEvent.change(screen.getByLabelText("Current password"), { target: { value: "pw-2027" } });
      fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: "123456" } });
      fireEvent.change(screen.getByLabelText("New password"), { target: { value: typed } });
      fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: typed } });
      fireEvent.click(screen.getByRole("button", { name: "Save password" }));
      expect(await screen.findByText(sentence)).toBeInTheDocument();
      expect(fetchSpy).toHaveBeenCalled();
      expect(screen.getByLabelText("Verification code")).toHaveValue("123456");
    },
  );
});
