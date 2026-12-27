/**
 * Making an API key asks for the password and the code first (#1584). Measured: the step-up
 * reaches the caller; a refusal — a 403, because a 401 on this route would sign the reader out —
 * keeps the panel open with its sentence and clears the spent code; a taken name says so; empty
 * fields send nothing.
 */
import { renderWithI18n as render, screen, fireEvent, waitFor } from "@/test/render";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "@/lib/api";
import { ApiKeyStepUpPanel } from "./api-key-step-up-panel";

const onConfirm = vi.fn();

function fill(password: string, code: string) {
  fireEvent.change(screen.getByLabelText("Current password"), { target: { value: password } });
  fireEvent.change(screen.getByLabelText("Verification code"), { target: { value: code } });
  fireEvent.click(screen.getByRole("button", { name: "Create" }));
}

beforeEach(() => {
  vi.clearAllMocks();
  render(<ApiKeyStepUpPanel open onClose={() => {}} onConfirm={onConfirm} />);
});

describe("the API key step-up panel", () => {
  it("hands the password and the trimmed code to the caller", async () => {
    onConfirm.mockResolvedValue(undefined);
    fill("pw-1584", " 123456 ");
    await waitFor(() => expect(onConfirm).toHaveBeenCalledWith("pw-1584", "123456"));
  });

  it("stays open on a refusal, says so, and clears the spent code", async () => {
    onConfirm.mockRejectedValue(new ApiError(403, "Password or authenticator code is incorrect."));
    fill("pw-1584", "123456");
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "Password or authenticator code is incorrect. A code works once",
    );
    expect(screen.getByLabelText("Verification code")).toHaveValue("");
    expect(screen.getByLabelText("Current password")).toHaveValue("pw-1584");
  });

  it("says so when the name is taken, a revoked key's included", async () => {
    onConfirm.mockRejectedValue(new ApiError(409, "An API key named 'x' already exists."));
    fill("pw-1584", "123456");
    expect(await screen.findByRole("alert")).toHaveTextContent("already has this name");
  });

  it("sends nothing while a field is empty or the code is not a code", () => {
    fill("", "123456");
    fill("pw-1584", "12ab");
    expect(onConfirm).not.toHaveBeenCalled();
  });
});
