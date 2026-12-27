import { describe, expect, it } from "vitest";

import * as hooks from "@/hooks/use-api";
import { api } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";

/**
 * Scenario planning left the app (#1392, the owner's decision of 2 October 2026).
 *
 * The screen, the routes and the logic went; the backend keeps the three tables one release, for a
 * rollback, and nothing here may reach them. So the client has no call for the scenario routes, no
 * hook that reads or writes a scenario or the `?scenario=` address, and no words left for a screen
 * that is not there.
 */
describe("scenario planning is gone", () => {
  it("has no client for the scenario routes", () => {
    expect(Object.keys(api)).not.toContain("scenarios");
  });

  it("has no hook that reads or writes a scenario", () => {
    expect(Object.keys(hooks).filter((name) => /scenario/i.test(name))).toEqual([]);
  });

  it("ships no words for it", () => {
    const keys: string[] = [];
    const walk = (node: unknown, path: string) => {
      if (node && typeof node === "object") {
        for (const [key, value] of Object.entries(node)) walk(value, path ? `${path}.${key}` : key);
      } else if (/scenario|simulated/i.test(path)) {
        keys.push(path);
      }
    };
    walk(en, "");
    expect(keys).toEqual([]);
  });
});
