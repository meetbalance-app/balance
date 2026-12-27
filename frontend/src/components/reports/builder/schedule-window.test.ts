/**
 * The window a send carries, in her dialog's words: `augustus 2026` · `K3 2026` · `2025`.
 */
import { describe, expect, it } from "vitest";

import en from "@/lib/i18n/messages/en.json";

import { scheduleWindowLabel } from "./schedule-window";

const t = (key: string, vars?: Record<string, string | number>) =>
  key === "common.quarterShort" ? en.common.quarterShort.replace("{n}", String(vars?.n)) : key;

describe("scheduleWindowLabel", () => {
  it("reads a whole month as its name and year", () => {
    expect(scheduleWindowLabel("2026-08-01", "2026-08-31", t)).toMatch(/^\S+ 2026$/);
    expect(scheduleWindowLabel("2026-02-01", "2026-02-28", t)).toMatch(/^\S+ 2026$/);
  });

  it("reads a whole quarter as Q and year, and a whole year as the year", () => {
    expect(scheduleWindowLabel("2026-07-01", "2026-09-30", t)).toBe("Q3 2026");
    expect(scheduleWindowLabel("2025-10-01", "2025-12-31", t)).toBe("Q4 2025");
    expect(scheduleWindowLabel("2025-01-01", "2025-12-31", t)).toBe("2025");
  });

  it("leaves a window that is none of those as its two dates", () => {
    expect(scheduleWindowLabel("2026-08-05", "2026-08-31", t)).toBe("2026-08-05 – 2026-08-31");
    expect(scheduleWindowLabel("2026-08-01", "2026-09-30", t)).toBe("2026-08-01 – 2026-09-30");
  });
});
