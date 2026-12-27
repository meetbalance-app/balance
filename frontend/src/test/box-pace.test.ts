import { getConfig } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { atBoxPace, waitAtBoxPaceInEachTest } from "./box-pace";

describe("a wait read at a quiet box's speed (#2703)", () => {
  it("is never shorter than the wait it is given", () => {
    for (const ms of [1, 1000, 5000]) expect(atBoxPace(ms)).toBeGreaterThanOrEqual(ms);
  });

  describe("in each test of a describe that asks for it", () => {
    waitAtBoxPaceInEachTest();

    it("waits at least the usual second", () => {
      expect(getConfig().asyncUtilTimeout).toBeGreaterThanOrEqual(1000);
    });
  });

  it("and the usual second again outside it", () => {
    expect(getConfig().asyncUtilTimeout).toBe(1000);
  });
});
