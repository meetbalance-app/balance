/**
 * A plain sign-out the server did not confirm says so on the sign-in screen (#2016).
 *
 * Every sign-out — the desktop's account menu, the phone's header and settings — lands here, the
 * same screen on both. A failed `/auth/logout` used to land here in silence, looking exactly like
 * a sign-out that worked, while the session stayed valid until it expired.
 */
import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";

const auth = { signOutUnconfirmed: false };

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({ markAuthenticated: vi.fn(), signOutUnconfirmed: auth.signOutUnconfirmed }),
}));

import { LoginForm } from "./login-form";

describe("the sign-in screen after a sign-out", () => {
  it("says the server did not confirm it, and that the session may still be valid", () => {
    auth.signOutUnconfirmed = true;
    render(<LoginForm />);
    const notice = screen.getByRole("alert");
    expect(notice).toHaveTextContent("The server did not confirm the sign-out.");
    expect(notice).toHaveTextContent("the session may stay valid until it expires");
  });

  it("says nothing after a sign-out the server confirmed", () => {
    auth.signOutUnconfirmed = false;
    render(<LoginForm />);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});
