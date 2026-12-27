/**
 * The demo frontend sends each visitor to one household's backend (#1822).
 *
 * One demo frontend (:3001), two demo backends: the Dutch household on :8100 and the American one
 * on :8101. A link that names a household wins, the cookie keeps a visitor where they were, and a
 * first visit is decided by the language the browser prefers most: English goes to the American
 * household, everything else to the Dutch one.
 */
import { describe, expect, it } from "vitest";

import { demoFrontendEnv } from "./demo-env.mjs";
import {
  DEMO_HOUSEHOLD_COOKIE,
  demoBackendFor,
  demoHousehold,
  householdCookie,
  householdFromAcceptLanguage,
} from "./demo-household.mjs";

const DEMO_ENV = demoFrontendEnv({ PATH: "/usr/bin" }, "demo-token");
const US = `${DEMO_HOUSEHOLD_COOKIE}=us`;
const NL = `${DEMO_HOUSEHOLD_COOKIE}=nl`;

describe("which household a demo visitor sees", () => {
  it("lets the address decide over the cookie and the language", () => {
    expect(demoHousehold({ url: "/?household=us", cookie: NL, acceptLanguage: "nl-NL" })).toEqual({
      household: "us",
      remember: true,
    });
    expect(
      demoHousehold({ url: "/login?household=nl", cookie: US, acceptLanguage: "en-US" }),
    ).toEqual({ household: "nl", remember: true });
  });

  it("keeps a visitor with the household the cookie remembers", () => {
    expect(demoHousehold({ url: "/", cookie: `theme=dark; ${US}`, acceptLanguage: "nl" })).toEqual({
      household: "us",
      remember: false,
    });
    expect(demoHousehold({ url: "/transactions", cookie: NL, acceptLanguage: "en-GB" })).toEqual({
      household: "nl",
      remember: false,
    });
    // An API call a page makes carries the cookie the page set, and goes where the page went.
    expect(
      demoHousehold({ url: "/api/v1/accounts", cookie: US, acceptLanguage: "de" }).household,
    ).toBe("us");
  });

  it("decides a first visit by the language the browser prefers most", () => {
    for (const header of [
      "en-US,en;q=0.9",
      "en-GB",
      "EN",
      "en-AU;q=0.8,de;q=0.7",
      "de;q=0.5,en;q=0.9",
    ]) {
      expect(householdFromAcceptLanguage(header), header).toBe("us");
    }
    for (const header of [
      "nl-NL,nl;q=0.9,en-US;q=0.8,en;q=0.7",
      "de-DE",
      "fr;q=0.9,en;q=0.8",
      "en;q=0,nl",
      "*",
      "",
      undefined,
    ]) {
      expect(householdFromAcceptLanguage(header), String(header)).toBe("nl");
    }
    expect(demoHousehold({ url: "/", cookie: undefined, acceptLanguage: "en-US" })).toEqual({
      household: "us",
      remember: true,
    });
    expect(demoHousehold({ url: "/", cookie: "", acceptLanguage: "nl-BE" })).toEqual({
      household: "nl",
      remember: true,
    });
  });

  it("reads a household it does not know as none at all", () => {
    expect(
      demoHousehold({
        url: "/?household=de",
        cookie: `${DEMO_HOUSEHOLD_COOKIE}=xx`,
        acceptLanguage: "en",
      }),
    ).toEqual({ household: "us", remember: true });
  });

  it("remembers the answer for a year, for the whole site, out of the page's scripts", () => {
    expect(householdCookie("us", { secure: false })).toBe(
      `${DEMO_HOUSEHOLD_COOKIE}=us; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly`,
    );
    expect(householdCookie("nl", { secure: true })).toMatch(/; Secure$/);
  });
});

describe("the backend each household is served from", () => {
  it("is the Dutch backend on :8100 and the American one on :8101 on the demo frontend", () => {
    expect(demoBackendFor("nl", DEMO_ENV)).toBe("http://localhost:8100");
    expect(demoBackendFor("us", DEMO_ENV)).toBe("http://localhost:8101");
  });

  it("is the one backend on a server that was given no American backend", () => {
    const operator = { BACKEND_URL: "http://localhost:8000" };
    expect(demoBackendFor("us", operator)).toBe("http://localhost:8000");
    expect(demoBackendFor("nl", operator)).toBe("http://localhost:8000");
  });
});
