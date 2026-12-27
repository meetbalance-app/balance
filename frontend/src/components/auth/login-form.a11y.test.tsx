import { renderWithI18n as render, screen } from "@/test/render";
import { describe, expect, it, vi } from "vitest";
import { LoginForm } from "./login-form";

vi.mock("@/lib/auth/context", () => ({
  useAuth: () => ({
    markAuthenticated: vi.fn(),
  }),
}));

describe("LoginForm accessibility smoke", () => {
  it("renders labeled controls for core auth interaction", () => {
    render(<LoginForm />);

    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.getByLabelText("Username")).toBeInTheDocument();
    expect(screen.getByLabelText("Password")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeInTheDocument();
  });
});
