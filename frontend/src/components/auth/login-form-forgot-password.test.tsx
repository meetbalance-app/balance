/**
 * "Forgot your password?" shows only where the hosting side runs a recovery page
 * (`forgot_password_url` in /auth/status, Balance Cloud); a self-hosted box has none.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const auth: { status: { forgot_password_url?: string | null; demo_instance?: boolean } } = {
  status: {},
};

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ markAuthenticated: vi.fn(), status: auth.status }),
}));

import { LoginForm } from "./login-form";

describe("the sign-in screen's forgot link", () => {
  it("points at the hosting side's recovery page when there is one", () => {
    auth.status = { forgot_password_url: "https://billing.example.test/recover" };
    render(<LoginForm />);
    expect(screen.getByRole("link", { name: en.auth.forgotPassword })).toHaveAttribute(
      "href",
      "https://billing.example.test/recover",
    );
  });

  it("is absent on a self-hosted box", () => {
    auth.status = { forgot_password_url: null };
    render(<LoginForm />);
    expect(screen.queryByRole("link", { name: en.auth.forgotPassword })).toBeNull();
  });
});
