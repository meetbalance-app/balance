/**
 * THE PROXY TRUST LIST, THROUGH THE REAL STACK — this browser → `server.mjs` → the backend.
 *
 * Serial on purpose, and in one file: step 1 needs a proxy that trusts nobody (the harness gives
 * the frontend `TRUSTED_PROXY_IPS=""` and a `.env` copy without the line), and step 2 writes that
 * line through the dashboard, after which the proxy trusts loopback for the rest of the run.
 * Split across files, Playwright's workers would run them in whatever order the shard gave.
 *
 * 1 · #1116, the default install: a visitor's `X-Forwarded-Host` does not choose the passkey RP ID.
 *     The backend's one peer is the bundled proxy, trusted by default, and it used to pass every
 *     header through verbatim — so a trust test on the backend alone closed nothing here.
 * 2 · A save from Settings → System reaches BOTH readers without a restart: the backend clears
 *     its settings cache, the proxy re-reads the file when its mtime moves, and the proxy tells
 *     the backend which list it applied on every request (`x-balance-trusted-proxies`), which
 *     `GET /system/config` reports back as `trusted_proxy_ips_proxy` / `_in_sync`. That header is
 *     the instrument: a save that reached one reader and not the other shows as `in_sync: false`.
 * 3 · Removing the addition reaches both readers the same way, and loopback is never dropped.
 * 4 · What the server refuses, refused through the real path: every address, and a range holding
 *     the saver's own address.
 */
import { expect, test, type Page } from "@playwright/test";

import { handOnTheSession, readCreds } from "./helpers/session";
import { generateTotp } from "./helpers/totp";

test.describe.configure({ mode: "serial" });

// Steps 2-4 go through `system.py` (the config field, the header, the refusals), which reaches
// the maintainer as an applyscript; until it lands they are EXPECTED to fail — `test.fail()` is
// strict, so the day the change is in without this flipped, the suite goes red. The applyscript
// flips it in the same run.
const untilApplyscript = false;

type ConfigView = {
  trusted_proxy_ips: string;
  trusted_proxy_ips_editable: boolean;
  trusted_proxy_ips_proxy: string | null;
  trusted_proxy_ips_in_sync: boolean | null;
};

async function csrfHeaders(page: Page): Promise<Record<string, string>> {
  const me = await page.request.get("/api/v1/auth/me");
  expect(me.ok(), await me.text()).toBe(true);
  const { csrf_token: token } = (await me.json()) as { csrf_token: string };
  return { "x-csrf-token": token };
}

async function readConfig(page: Page): Promise<ConfigView> {
  const res = await page.request.get("/api/v1/system/config");
  expect(res.status(), await res.text()).toBe(200);
  return (await res.json()) as ConfigView;
}

test.describe("the proxy trust list", () => {
  /* THE SUITE'S SESSION, HANDED ON (#1767). Re-confirming revokes the session it ran in, and the
     cookie now names the new one; the next test of this project starts from state.json, so the new
     cookie goes back there (`handOnTheSession`). The project runs after the others, one test at a time
     (`playwright.config.ts`), so nothing else reads the file meanwhile. */
  test.afterEach(async ({ context }) => {
    await handOnTheSession(context);
  });

  test("1 · a forged X-Forwarded-Host through the bundled proxy still binds the passkey to this host", async ({
    page,
    baseURL,
  }) => {
    /* Adding a passkey asks for the password and a code that works once per step (#1353); the
       other specs spend steps too, so a refusal waits for the next one. */
    test.setTimeout(90_000);
    const { password, secret } = readCreds();
    const headers = { ...(await csrfHeaders(page)), "x-forwarded-host": "evil.example" };
    let res = await page.request.post("/api/v1/auth/webauthn/register/options", {
      headers,
      data: { current_password: password, totp_code: generateTotp(secret) },
    });
    for (let attempt = 1; res.status() === 401 && attempt < 3; attempt++) {
      await page.waitForTimeout(30_000 - (Date.now() % 30_000) + 500);
      res = await page.request.post("/api/v1/auth/webauthn/register/options", {
        headers,
        data: { current_password: password, totp_code: generateTotp(secret) },
      });
    }
    expect(res.status(), await res.text()).toBe(200);
    const body = (await res.json()) as { options: { rp: { id: string } } };

    // What the browser is asked to bind the credential to: the host it addressed, never the claim.
    const expected = new URL(baseURL ?? "http://localhost:3000").hostname;
    expect(body.options.rp.id).toBe(expected);
    expect(body.options.rp.id).not.toBe("evil.example");
  });

  test("2 · a save from the dashboard reaches the backend AND the proxy, with no restart", async ({
    page,
  }) => {
    test.fail(untilApplyscript, "lands with the trusted-proxies applyscript (system.py)");
    const headers = await csrfHeaders(page);
    const before = await readConfig(page);
    expect(before.trusted_proxy_ips_editable).toBe(true);
    // The harness starts the proxy on the environment's empty list; the backend on its default.
    expect(before.trusted_proxy_ips_proxy).toBe("");

    const saved = await page.request.put("/api/v1/system/config", {
      headers,
      data: { trusted_proxy_ips: "203.0.113.7" },
    });
    expect(saved.status(), await saved.text()).toBe(200);
    const savedView = (await saved.json()) as ConfigView;
    expect(savedView.trusted_proxy_ips).toBe("127.0.0.1,::1,203.0.113.7");

    // The next request through the proxy carries what the proxy re-read from the file.
    const after = await readConfig(page);
    expect(after.trusted_proxy_ips).toBe("127.0.0.1,::1,203.0.113.7");
    expect(after.trusted_proxy_ips_proxy).toBe("127.0.0.1,::1,203.0.113.7");
    expect(after.trusted_proxy_ips_in_sync).toBe(true);
  });

  test("3 · removing the addition reaches both readers too, and loopback stays", async ({
    page,
  }) => {
    test.fail(untilApplyscript, "lands with the trusted-proxies applyscript (system.py)");
    const headers = await csrfHeaders(page);
    const saved = await page.request.put("/api/v1/system/config", {
      headers,
      data: { trusted_proxy_ips: "" },
    });
    expect(saved.status(), await saved.text()).toBe(200);

    const after = await readConfig(page);
    expect(after.trusted_proxy_ips).toBe("127.0.0.1,::1");
    expect(after.trusted_proxy_ips_proxy).toBe("127.0.0.1,::1");
    expect(after.trusted_proxy_ips_in_sync).toBe(true);
  });

  test("4 · every address, and a range holding the saver's own address, are refused", async ({
    page,
  }) => {
    test.fail(untilApplyscript, "lands with the trusted-proxies applyscript (system.py)");
    const headers = await csrfHeaders(page);
    const everyone = await page.request.put("/api/v1/system/config", {
      headers,
      data: { trusted_proxy_ips: "0.0.0.0/0" },
    });
    expect(everyone.status()).toBe(422);
    expect(await everyone.text()).toContain("every address");

    // The saver reaches the backend through the proxy from loopback, so 127.0.0.0/8 holds them.
    const self = await page.request.put("/api/v1/system/config", {
      headers,
      data: { trusted_proxy_ips: "127.0.0.0/8" },
    });
    expect(self.status()).toBe(422);
    expect(await self.text()).toContain("your own address");

    const unchanged = await readConfig(page);
    expect(unchanged.trusted_proxy_ips).toBe("127.0.0.1,::1");
  });
});
