import { describe, expect, it, vi } from "vitest";

import { assertNoUnmockedFetch } from "./network-brake";

/**
 * THE BRAKE ITSELF (#1907). The setup installs it in every test file; these cases prove it holds:
 * a bare fetch fails at once with the test's name and the URL, and the check the setup runs after
 * each test fails on it. A mocked fetch and a `data:` URL are not refused.
 */
describe("the network brake", () => {
  it("refuses a bare fetch at once, naming the test and the URL", async () => {
    await expect(fetch("/api/v1/region")).rejects.toThrow(
      /Network brake \(#1907\): "the network brake > refuses a bare fetch at once, naming the test and the URL" fetched http:\/\/localhost:3000\/api\/v1\/region without a mock/,
    );
    // The check the setup runs after every test fails on it — and forgets it, so this test passes.
    expect(() => assertNoUnmockedFetch()).toThrow(
      /fetched http:\/\/localhost:3000\/api\/v1\/region/,
    );
    expect(() => assertNoUnmockedFetch()).not.toThrow();
  });

  it("lets a test's own mock answer", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 200 }));
    const response = await fetch("/api/v1/region");
    expect(response.status).toBe(200);
  });

  it("lets a data URL through, which never leaves the process", async () => {
    const response = await fetch("data:text/plain,balance");
    expect(await response.text()).toBe("balance");
  });
});

/**
 * THE SETUP'S CHECK IS WIRED. A rejected fetch inside a query is an error state a screen passes
 * straight through, so the refusal alone fails nothing: the `afterEach` in `src/test/setup.ts`
 * does. The first test swallows its refusal, as such a screen would, and must then fail after its
 * hooks — which is where `it.fails` reads the result, so it passes only if the setup failed it; the
 * second checks that the failure is the brake's, naming that test and its URL. Without the setup's
 * check the first goes red ("Expect test to fail") and the second finds no message.
 */
describe("the setup's check after each test", () => {
  let failure = "";

  it.fails("fails a test that swallowed a bare fetch", async ({ onTestFinished }) => {
    onTestFinished(({ task }) => {
      failure = (task.result?.errors ?? []).map((error) => String(error.message)).join("\n");
    });
    await fetch("/api/v1/financial-health").catch(() => undefined);
  });

  it("failed it with the brake's message, naming the test and the URL", () => {
    expect(failure).toMatch(
      /Network brake \(#1907\): "the setup's check after each test > fails a test that swallowed a bare fetch" fetched http:\/\/localhost:3000\/api\/v1\/financial-health without a mock/,
    );
  });
});
