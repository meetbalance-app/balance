import { afterEach, describe, expect, it, vi } from "vitest";

import { POST as periodLabel } from "@/app/render/period-label/route";
import { POST as workbookLabels } from "@/app/render/workbook-labels/route";
import type { NextRequest } from "next/server";

import { releaseRenderSlot, renderCallerAllowed, tryAcquireRenderSlot } from "./render-caller";

/**
 * THE RENDER ROUTES ANSWER ONLY THE BACKEND (#1351). They used to answer anyone who reached the
 * frontend — measured from the LAN without a cookie: `report-pdf` ran its handler and put the
 * caller's HTML in an unsandboxed Chromium, `period-label` answered 200.
 */

const TOKEN = "a".repeat(64);

function withHeaders(authorization?: string, body: unknown = {}): NextRequest {
  const headers = new Headers(authorization ? { authorization } : {});
  return { headers, json: async () => body } as unknown as NextRequest;
}

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("who may ask the frontend to render", () => {
  it("accepts the machine token as a bearer and nothing else", () => {
    vi.stubEnv("API_TOKEN", TOKEN);
    expect(renderCallerAllowed(withHeaders(`Bearer ${TOKEN}`))).toBe(true);
    expect(renderCallerAllowed(withHeaders())).toBe(false);
    expect(renderCallerAllowed(withHeaders("Bearer nope"))).toBe(false);
    expect(renderCallerAllowed(withHeaders(`Bearer ${TOKEN}x`))).toBe(false);
  });

  it("refuses everyone in production when no token is configured", () => {
    vi.stubEnv("API_TOKEN", "");
    vi.stubEnv("NODE_ENV", "production");
    expect(renderCallerAllowed(withHeaders())).toBe(false);
  });

  it("the period-label route answers 401 to a caller without the token", async () => {
    vi.stubEnv("API_TOKEN", TOKEN);
    const refused = await periodLabel(
      withHeaders(undefined, { from: "2026-08-01", to: "2026-08-31", locale: "nl" }),
    );
    expect(refused.status).toBe(401);
    const answered = await periodLabel(
      withHeaders(`Bearer ${TOKEN}`, { from: "2026-08-01", to: "2026-08-31", locale: "nl" }),
    );
    expect(answered.status).toBe(200);
  });

  it("the workbook-labels route answers 401 to a caller without the token (#1790)", async () => {
    vi.stubEnv("API_TOKEN", TOKEN);
    const body = { locale: "nl", titles: {}, widgets: [] };
    expect((await workbookLabels(withHeaders(undefined, body))).status).toBe(401);
    expect((await workbookLabels(withHeaders(`Bearer ${TOKEN}`, body))).status).toBe(200);
  });
});

describe("at most two renders at once", () => {
  it("hands out two slots, refuses the third, and takes one back", () => {
    expect(tryAcquireRenderSlot()).toBe(true);
    expect(tryAcquireRenderSlot()).toBe(true);
    expect(tryAcquireRenderSlot()).toBe(false);
    releaseRenderSlot();
    expect(tryAcquireRenderSlot()).toBe(true);
    releaseRenderSlot();
    releaseRenderSlot();
  });
});
