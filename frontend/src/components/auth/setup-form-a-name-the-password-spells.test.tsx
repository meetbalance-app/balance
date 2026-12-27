/**
 * The setup wizard after a reset asks for another name, not another password (#2146, item 9).
 *
 * Once an account exists the wizard takes only its own password, and refuses a new username that
 * this password spells. That refusal came back as the guessable password's, and the form said
 * "Choose another one": a reader who did typed other passwords, each a 401 counted toward the
 * account's lock. The server now gives it a code of its own and the form asks for another name;
 * a new account's guessable password keeps its own sentence.
 */
import { renderWithI18n as render, screen, fireEvent } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";
import en from "@/lib/i18n/messages/en.json";

const setup = vi.fn();

vi.mock("@/lib/api", async (importOriginal) => {
  const actual = (await importOriginal()) as Record<string, unknown>;
  return {
    ...actual,
    authApi: {
      ...(actual.authApi as Record<string, unknown>),
      setup: (username: string, password: string) => setup(username, password),
    },
  };
});
vi.mock("@/lib/auth/context", () => ({ useAuth: () => ({ refresh: vi.fn() }) }));

// The form's two selects hold every country (about 250) and every IANA time zone (about 400), and
// each fireEvent renders both again in jsdom, as in `setup-form.test.tsx` (#2137): under load the
// form's first render took some 3 s and every field change up to 0.5 s, and these tests ran out of
// their 20 s in the merge queue (20 Oct 2026). These tests are about the refusal's sentence, so
// each list holds two. The zones' spy is made per test, since the setup restores every spy after
// each one.
vi.mock("@/lib/countries", () => ({ COUNTRY_CODES: ["NL", "US"] }));

import { ApiError } from "@/lib/api";
import { SetupForm } from "./setup-form";

function submitStepOne(typed: string) {
  render(<SetupForm />);
  // The hidden native selects carry two countries and two zones, not some 650 options.
  expect(document.querySelectorAll("option")).toHaveLength(4);
  fireEvent.change(screen.getByLabelText(en.auth.username), { target: { value: "Owner1984" } });
  fireEvent.change(screen.getByLabelText(en.auth.password), { target: { value: typed } });
  fireEvent.change(screen.getByLabelText(en.auth.confirmPassword), { target: { value: typed } });
  fireEvent.click(screen.getByRole("button", { name: en.auth.continue }));
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(["Europe/Amsterdam", "America/New_York"]);
});

describe("a new username the kept password spells", () => {
  it("asks for another username, not another password", async () => {
    setup.mockRejectedValue(
      new ApiError(422, "Refused. [request_id=req-2146]", "username.spelled_by_password"),
    );
    submitStepOne("Owner-1984-2026!");

    expect(await screen.findByText(/Choose another username/)).toBeInTheDocument();
    expect(screen.queryByText(en.auth.passwordGuessable)).toBeNull();
    expect(screen.queryByText(/Choose another one/)).toBeNull();
  });

  it("leaves a new account's guessable password its own sentence", async () => {
    setup.mockRejectedValue(
      new ApiError(422, "Refused. [request_id=req-2146]", "password.guessable"),
    );
    submitStepOne("Owner-1984-2026!");

    expect(await screen.findByText(en.auth.passwordGuessable)).toBeInTheDocument();
  });
});
