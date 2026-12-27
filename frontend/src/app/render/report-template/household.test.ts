/**
 * A demo render of the American household reads the American backend (#1822).
 *
 * The demo has one frontend and two backends. A template export parks its payload in the backend
 * that asked for it, and the render page fetches it back server-side. The American backend's
 * renders name their household (`?household=us`, `main.demo_subprocess_env`); the route opens the
 * render page with it, and the page fetches from `BACKEND_URL_US`. Without it the page asked the
 * Dutch backend for a session only the American one holds.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import type { NextRequest } from "next/server";

const visited: string[] = [];

vi.mock("@/lib/render-caller", () => ({
  renderCallerAllowed: () => true,
  tryAcquireRenderSlot: () => true,
  releaseRenderSlot: () => undefined,
}));

/* NO REAL BROWSER: a page that records where it was sent and answers 404, which ends the route. */
vi.mock("@/lib/report-pdf-finish", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/report-pdf-finish")>()),
  launchPdfBrowser: async () => ({ close: async () => undefined }),
  newPdfPage: async () => ({
    route: async () => undefined,
    goto: async (url: string) => {
      visited.push(url);
      return { status: () => 404 };
    },
    close: async () => undefined,
  }),
}));

vi.mock("next/navigation", () => ({
  notFound: () => {
    throw new Error("NOT_FOUND");
  },
}));

function renderRequest(query: string): NextRequest {
  return {
    json: async () => ({ sessionId: "session-1" }),
    nextUrl: new URL(`http://127.0.0.1:3001/render/report-template${query}`),
  } as unknown as NextRequest;
}

async function openedFor(query: string): Promise<string | undefined> {
  visited.length = 0;
  vi.stubEnv("RENDER_SELF_ORIGIN", "http://127.0.0.1:3001");
  const { POST } = await import("./route");
  const res = await POST(renderRequest(query));
  expect(res.status).toBe(502);
  return visited[0];
}

async function fetchedFrom(
  household: string | undefined,
  env: Record<string, string>,
): Promise<string> {
  for (const [name, value] of Object.entries(env)) vi.stubEnv(name, value);
  const fetched: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      fetched.push(url);
      return { ok: false } as Response;
    }),
  );
  const { default: RenderReportTemplatePage } = await import("./[sessionId]/page");
  await expect(
    RenderReportTemplatePage({
      params: Promise.resolve({ sessionId: "session-1" }),
      searchParams: Promise.resolve(household === undefined ? {} : { household }),
    }),
  ).rejects.toThrow("NOT_FOUND");
  expect(fetched).toHaveLength(1);
  return fetched[0]!;
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("the template render route", () => {
  it("opens the render page for the household the render names", async () => {
    expect(await openedFor("?household=us")).toBe(
      "http://127.0.0.1:3001/render/report-template/session-1?household=us",
    );
  });

  it("opens it as before for the Dutch household and for any other value", async () => {
    for (const query of ["", "?household=nl", "?household=../x"]) {
      expect(await openedFor(query), query).toBe(
        "http://127.0.0.1:3001/render/report-template/session-1",
      );
    }
  });
});

describe("the render page", () => {
  const DEMO = { BACKEND_URL: "http://localhost:8100", BACKEND_URL_US: "http://localhost:8101" };

  it("reads an American render's payload from the American backend", async () => {
    expect(await fetchedFrom("us", DEMO)).toBe(
      "http://localhost:8101/api/v1/reports/render-sessions/session-1",
    );
  });

  it("reads a Dutch render's payload from the Dutch backend", async () => {
    expect(await fetchedFrom(undefined, DEMO)).toBe(
      "http://localhost:8100/api/v1/reports/render-sessions/session-1",
    );
  });

  it("reads every render's payload from the one backend a server without the American one has", async () => {
    // The operator's frontend has no American backend: the household changes nothing there.
    expect(process.env.BACKEND_URL_US).toBeUndefined();
    expect(await fetchedFrom("us", { BACKEND_URL: "http://localhost:8000" })).toBe(
      "http://localhost:8000/api/v1/reports/render-sessions/session-1",
    );
  });
});
