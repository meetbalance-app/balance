/**
 * THE USERNAME FIELD ON THE FIRST START AND AT THE FIRST SIGN-IN.
 *
 * 1. The server takes a username of 3 to 64 characters (`SetupRequest`). The setup field held no
 *    bound, so "Jo" went to the server, came back as a 422 without a code of its own, and the form
 *    said "Something went wrong. Please try again." — however often it was tried. The field holds
 *    the server's bounds now, so the browser says what is wrong before anything is sent.
 * 2. The sign-in compares the username exactly. A phone keyboard capitalises and corrects a text
 *    field unless told not to, so a name typed on a phone at setup ("Owner") and on a desktop at
 *    the first sign-in ("owner") did not match, and the first sign-in said the credentials were
 *    wrong. Both fields say the name is no sentence.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({
    refresh: vi.fn(async () => {}),
    markAuthenticated: vi.fn(),
    status: { setup_complete: true, authenticated: false, demo_instance: false },
    signOutUnconfirmed: false,
  }),
}));

// Two countries and two zones, as in `setup-form-region.test.tsx` (#2137).
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { SetupForm } from "./setup-form";
import { LoginForm } from "./login-form";

beforeEach(() => {
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
});

describe("the username field", () => {
  it("on the first start holds the length the server takes", () => {
    render(<SetupForm />);
    const field = screen.getByLabelText(en.auth.username) as HTMLInputElement;
    expect(field.minLength).toBe(3);
    expect(field.maxLength).toBe(64);
  });

  it.each([
    ["the first start", () => render(<SetupForm />)],
    ["the sign-in", () => render(<LoginForm />)],
  ])("at %s is not capitalised or corrected by a phone keyboard", (_where, draw) => {
    draw();
    const field = screen.getByLabelText(en.auth.username);
    expect(field).toHaveAttribute("autocapitalize", "none");
    expect(field).toHaveAttribute("autocorrect", "off");
    expect(field).toHaveAttribute("spellcheck", "false");
  });
});
