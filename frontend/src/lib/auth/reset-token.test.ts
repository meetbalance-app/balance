/**
 * The reset link's token: taken out of the address bar at once, kept in this tab for a reload,
 * gone once it is spent or refused.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { forgetResetToken, resetToken } from "./reset-token";

const TOKEN = "b".repeat(32) + "0123456789-_abcdef"; // a fixture, not a real token

function open(url: string) {
  window.history.replaceState(null, "", url);
}

beforeEach(() => {
  forgetResetToken();
  window.sessionStorage.clear();
  open("/reset-password");
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe("the reset link's fragment", () => {
  it("leaves the address bar and is held for the reset calls", () => {
    open(`/reset-password?lang=nl#token=${TOKEN}`);
    resetToken();
    expect(window.location.hash).toBe("");
    expect(window.location.pathname).toBe("/reset-password");
    expect(window.location.search).toBe("?lang=nl");
    expect(resetToken()).toBe(TOKEN);
  });

  it("outlives a reload, in this tab", () => {
    open(`/reset-password#token=${TOKEN}`);
    resetToken();
    expect(window.sessionStorage.getItem("balance.reset-token")).toBe(TOKEN);
  });

  it("is still held where session storage refuses", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("refused");
    });
    open(`/reset-password#token=${TOKEN}`);
    expect(resetToken()).toBe(TOKEN);
    expect(window.location.hash).toBe("");
  });

  it("is dropped once spent or refused", () => {
    open(`/reset-password#token=${TOKEN}`);
    resetToken();
    forgetResetToken();
    expect(resetToken()).toBeNull();
    expect(window.sessionStorage.getItem("balance.reset-token")).toBeNull();
  });

  it.each(["#token=short", "#token=", `#setup=${TOKEN}`, `#token=${TOKEN}&x=1`, "#section"])(
    "takes nothing from %s",
    (hash) => {
      open(`/reset-password${hash}`);
      expect(resetToken()).toBeNull();
      expect(window.location.hash).toBe(hash);
    },
  );
});
