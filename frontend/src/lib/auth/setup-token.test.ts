/**
 * The welcome link's setup token (#2467): taken out of the address bar at once,
 * sent with the two setup calls only, kept for a reload in the middle of setup, gone once setup is.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { authApi } from "@/lib/api";
import {
  captureSetupToken,
  forgetSetupToken,
  holdSetupToken,
  renewSetupGrant,
  setupTokenHeaders,
  setupTokenRefused,
  setupTokenState,
} from "./setup-token";

// The header the backend reads; spelled out so a rename on one side alone fails here.
const SETUP_TOKEN_HEADER = "X-Setup-Token";
const TOKEN = "a".repeat(32) + "0123456789abcdef0123456789abcdef"; // a fixture, not a real token

function open(url: string) {
  window.history.replaceState(null, "", url);
}

beforeEach(() => {
  forgetSetupToken();
  window.sessionStorage.clear();
  window.localStorage.clear();
  open("/");
});

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("the welcome link's fragment", () => {
  it("leaves the address bar and is held for the setup calls", () => {
    open(`/?lang=nl#setup=${TOKEN}`);
    captureSetupToken();
    expect(window.location.hash).toBe("");
    expect(window.location.search).toBe("?lang=nl");
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: TOKEN });
  });

  it("outlives a reload in the middle of setup, in this tab", () => {
    open(`/#setup=${TOKEN}`);
    captureSetupToken();
    expect(window.sessionStorage.getItem("balance.setup-token")).toBe(TOKEN);
  });

  it("is still held where session storage refuses", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("refused");
    });
    open(`/#setup=${TOKEN}`);
    captureSetupToken();
    expect(window.location.hash).toBe("");
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: TOKEN });
  });

  it("is dropped once setup is done", () => {
    open(`/#setup=${TOKEN}`);
    captureSetupToken();
    forgetSetupToken();
    expect(setupTokenHeaders()).toEqual({});
    expect(window.sessionStorage.getItem("balance.setup-token")).toBeNull();
  });

  it.each([`#other=${TOKEN}`, "#section"])(
    "leaves a fragment that is no setup link alone: %s",
    (hash) => {
      open(`/${hash}`);
      captureSetupToken();
      expect(window.location.hash).toBe(hash);
      expect(setupTokenHeaders()).toEqual({});
      expect(setupTokenState()).toBe("none");
    },
  );

  it.each(["#setup=short", "#setup=", `#setup=${TOKEN}&x=1`, `#setup=${TOKEN}.`])(
    "takes a setup link that is no token out of the address bar too, and marks it: %s",
    (hash) => {
      open(`/${hash}`);
      captureSetupToken();
      expect(window.location.hash).toBe("");
      expect(setupTokenHeaders()).toEqual({});
      expect(setupTokenState()).toBe("malformed");
    },
  );

  it("judges the newest link: a cut-short one replaces a token an earlier link left", () => {
    open(`/#setup=${TOKEN}`);
    captureSetupToken();
    open("/#setup=short");
    captureSetupToken();
    expect(setupTokenState()).toBe("malformed");
    expect(window.sessionStorage.getItem("balance.setup-token")).toBeNull();
  });

  it("tells the setup screen what this tab holds", () => {
    expect(setupTokenState()).toBe("none");
    open(`/#setup=${TOKEN}`);
    expect(setupTokenState()).toBe("held");
    forgetSetupToken();
    window.sessionStorage.setItem("balance.setup-token", TOKEN);
    expect(setupTokenState()).toBe("held");
  });

  it("is out of the address bar when the module loads, before anything renders or asks", async () => {
    open(`/?lang=nl#setup=${TOKEN}`);
    vi.resetModules();
    const fresh = await import("./setup-token");
    expect(window.location.hash).toBe("");
    expect(window.location.search).toBe("?lang=nl");
    expect(fresh.setupTokenState()).toBe("held");
    fresh.forgetSetupToken();
  });
});

describe("the setup calls", () => {
  function answer(body: unknown) {
    return vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify(body), {
        status: 200,
        headers: { "content-type": "application/json" },
      }),
    );
  }

  function sent(fetch: ReturnType<typeof answer>): Record<string, string> {
    return (fetch.mock.calls[0]?.[1]?.headers ?? {}) as Record<string, string>;
  }

  it("carry the token, both of them", async () => {
    open(`/#setup=${TOKEN}`);
    const begin = answer({ secret: "S", provisioning_uri: "otpauth://x" });
    await authApi.setup("owner", "a-long-password-1");
    expect(sent(begin)[SETUP_TOKEN_HEADER]).toBe(TOKEN);
    vi.restoreAllMocks();
    const confirm = answer({ recovery_codes: [] });
    await authApi.setupConfirm("owner", "a-long-password-1", "123456");
    expect(sent(confirm)[SETUP_TOKEN_HEADER]).toBe(TOKEN);
  });

  it("include the activation link's check, which sends no body (#2623)", async () => {
    open(`/#setup=${TOKEN}`);
    const check = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(null, { status: 204 }));
    await expect(authApi.setupCheck()).resolves.toBeUndefined();
    expect(String(check.mock.calls[0]?.[0])).toMatch(/\/auth\/setup\/check$/);
    expect(check.mock.calls[0]?.[1]?.method).toBe("POST");
    expect(check.mock.calls[0]?.[1]?.body).toBeUndefined();
    expect(sent(check)[SETUP_TOKEN_HEADER]).toBe(TOKEN);
  });

  it("carry none when this tab has none: a self-hosted Balance sets up as before", async () => {
    const begin = answer({ secret: "S", provisioning_uri: "otpauth://x" });
    await authApi.setup("owner", "a-long-password-1");
    expect(SETUP_TOKEN_HEADER in sent(begin)).toBe(false);
  });

  it("are the only ones that carry it", async () => {
    open(`/#setup=${TOKEN}`);
    captureSetupToken();
    const login = answer({ challenge: "c" });
    await authApi.login("owner", "a-long-password-1");
    expect(SETUP_TOKEN_HEADER in sent(login)).toBe(false);
  });
});

// A spent `full` reset link's token (#2628): the server's grant is an hour from the spend, counted
// again from each `/setup` it lets through, so the browser keeps it with that end, beyond the tab.
const GRANT_KEY = "balance.setup-grant";
const HOUR = 60 * 60 * 1000;
const RESET = "r".repeat(43); // a fixture, not a real token

function storedGrant(): Record<string, unknown> | null {
  const raw = window.localStorage.getItem(GRANT_KEY);
  return raw === null ? null : (JSON.parse(raw) as Record<string, unknown>);
}

describe("a spent reset link's setup grant", () => {
  it("is kept in local storage with its end, and outlives the tab", () => {
    vi.useFakeTimers({ now: new Date("2026-10-30T12:00:00Z") });
    holdSetupToken(RESET);
    expect(storedGrant()).toEqual({ token: RESET, until: Date.now() + HOUR });
    expect(window.sessionStorage.getItem("balance.setup-token")).toBeNull();
    // Another tab or the installed app: no session storage, the module holds nothing in memory.
    window.sessionStorage.clear();
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: RESET });
    expect(setupTokenState()).toBe("held");
  });

  it("is dropped once its hour has passed, leaving a mark and no token", () => {
    vi.useFakeTimers({ now: new Date("2026-10-30T12:00:00Z") });
    holdSetupToken(RESET);
    vi.setSystemTime(Date.now() + HOUR + 1);
    expect(setupTokenHeaders()).toEqual({});
    expect(setupTokenState()).toBe("ended");
    expect(window.localStorage.getItem(GRANT_KEY)).not.toContain(RESET);
  });

  it("counts its hour again from a setup step", () => {
    vi.useFakeTimers({ now: new Date("2026-10-30T12:00:00Z") });
    holdSetupToken(RESET);
    vi.setSystemTime(Date.now() + 50 * 60 * 1000);
    renewSetupGrant();
    expect(storedGrant()).toEqual({ token: RESET, until: Date.now() + HOUR });
    vi.setSystemTime(Date.now() + 59 * 60 * 1000); // 109 minutes after the spend
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: RESET });
    vi.setSystemTime(Date.now() + 2 * 60 * 1000);
    expect(setupTokenHeaders()).toEqual({});
  });

  it("counts as ended when its end lies further ahead than an hour (a clock set back)", () => {
    window.localStorage.setItem(
      GRANT_KEY,
      JSON.stringify({ token: RESET, until: Date.now() + 2 * HOUR }),
    );
    expect(setupTokenHeaders()).toEqual({});
    expect(setupTokenState()).toBe("ended");
  });

  it("is dropped when the server refuses it, and the refusal says it was a reset link's", () => {
    holdSetupToken(RESET);
    expect(setupTokenRefused()).toBe(true);
    expect(setupTokenHeaders()).toEqual({});
    expect(setupTokenState()).toBe("ended");
    expect(window.localStorage.getItem(GRANT_KEY)).not.toContain(RESET);
  });

  it("is no reset link's refusal when the tab sent a welcome token", () => {
    open(`/#setup=${TOKEN}`);
    captureSetupToken();
    expect(setupTokenRefused()).toBe(false);
  });

  it("is forgotten, mark and all, once setup is done", () => {
    holdSetupToken(RESET);
    forgetSetupToken();
    expect(window.localStorage.getItem(GRANT_KEY)).toBeNull();
    expect(setupTokenState()).toBe("none");
  });

  it("gives way to a newer welcome link", () => {
    holdSetupToken(RESET);
    open(`/#setup=${TOKEN}`);
    captureSetupToken();
    expect(window.localStorage.getItem(GRANT_KEY)).toBeNull();
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: TOKEN });
  });

  it.each(["#setup=short", "#setup="])(
    "outlives a garbled welcome link while it runs, and only then: %s",
    (hash) => {
      vi.useFakeTimers({ now: new Date("2026-10-30T12:00:00Z") });
      holdSetupToken(RESET);
      open(`/${hash}`);
      captureSetupToken();
      expect(window.location.hash).toBe("");
      expect(setupTokenState()).toBe("held");
      expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: RESET });
      vi.setSystemTime(Date.now() + HOUR + 1);
      open(`/${hash}`);
      captureSetupToken();
      expect(setupTokenState()).toBe("malformed");
    },
  );

  it("outlives a garbled welcome link where local storage refused it too", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("refused");
    });
    holdSetupToken(RESET);
    open("/#setup=short");
    captureSetupToken();
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: RESET });
  });

  it("is held for this page, with its end, where local storage refuses", () => {
    vi.useFakeTimers({ now: new Date("2026-10-30T12:00:00Z") });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new Error("refused");
    });
    holdSetupToken(RESET);
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: RESET });
    vi.setSystemTime(Date.now() + HOUR + 1);
    expect(setupTokenHeaders()).toEqual({});
  });

  it("reads nothing, and throws nothing, where local storage cannot be reached", () => {
    vi.spyOn(window, "localStorage", "get").mockImplementation(() => {
      throw new Error("blocked");
    });
    expect(() => holdSetupToken(RESET)).not.toThrow();
    expect(setupTokenHeaders()).toEqual({ [SETUP_TOKEN_HEADER]: RESET });
    expect(() => forgetSetupToken()).not.toThrow();
  });
});
