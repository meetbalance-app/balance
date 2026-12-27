/**
 * Her rules for the sessions list, read in one place (build letter of 21 September 2026): a row
 * is a device on a network, the nameless are one row, the clock is the newest, this device first.
 */
import { describe, expect, it } from "vitest";

import type { AuthSessionRead } from "@/lib/types";

import { groupSessions } from "./session-rows";

function session(over: Partial<AuthSessionRead>): AuthSessionRead {
  return {
    id: 1,
    device: "Chrome on macOS",
    user_agent: "ua",
    ip_address: "203.0.113.10",
    created_at: "2026-09-14T09:00:00",
    last_seen_at: "2026-09-21T09:00:00",
    current: false,
    ...over,
  };
}

describe("a row is a device", () => {
  it("joins sign-ins from the same browser on the same network, and keeps the newest clock", () => {
    const rows = groupSessions([
      session({ id: 1, last_seen_at: "2026-09-20T09:00:00", created_at: "2026-09-10T09:00:00" }),
      session({ id: 2, last_seen_at: "2026-09-21T09:00:00", created_at: "2026-09-12T09:00:00" }),
      // Same browser, another network: another device as far as the list can tell — seen last.
      session({ id: 3, ip_address: "198.51.100.7", last_seen_at: "2026-09-21T11:00:00" }),
    ]);
    expect(rows.map((r) => r.ids)).toEqual([[3], [1, 2]]);
    expect(rows[1]!.lastSeen).toBe("2026-09-21T09:00:00");
    expect(rows[1]!.since).toBe("2026-09-10T09:00:00");
  });

  it("gathers every nameless sign-in into one row, whatever its network", () => {
    const rows = groupSessions([
      session({ id: 1, device: null, ip_address: "127.0.0.1" }),
      session({ id: 2, device: null, ip_address: "192.168.1.9" }), // balance:allow-host — the case under test
      session({ id: 3, device: null, ip_address: null }),
    ]);
    expect(rows).toHaveLength(1);
    expect(rows[0]!.device).toBeNull();
    expect(rows[0]!.ids).toEqual([1, 2, 3]);
    // A private address and no address: the row does not claim a place it cannot know.
    expect(rows[0]!.place).toBe("unknown");
  });

  it("calls a private or loopback address the local network, and hides nothing else about it", () => {
    const [local] = groupSessions([session({ ip_address: "10.0.0.4" })]); // balance:allow-host — the case under test
    expect(local!.place).toBe("local");
    const [v6] = groupSessions([session({ ip_address: "::1" })]);
    expect(v6!.place).toBe("local");
    const [pub] = groupSessions([session({ ip_address: "203.0.113.10" })]);
    expect(pub!.place).toBe("unknown");
  });

  it("never folds another sign-in into this device's row, so it keeps its Sign out (#1961)", () => {
    // Two Macs with Safari on one home network: the same name, the same "local network".
    const rows = groupSessions([
      session({ id: 1, device: "Safari on macOS", ip_address: "192.168.1.20", current: true }), // balance:allow-host — the case under test
      session({ id: 2, device: "Safari on macOS", ip_address: "192.168.1.31" }), // balance:allow-host — the case under test
      session({ id: 3, device: "Safari on macOS", ip_address: "10.0.0.8" }), // balance:allow-host — the case under test
      session({ id: 4, device: null, ip_address: null, current: false }),
    ]);
    expect(rows.map((r) => [r.ids, r.current])).toEqual([
      [[1], true],
      [[2, 3], false],
      [[4], false],
    ]);
    // Nameless, this device is still its own row and never part of "Unknown browser".
    const nameless = groupSessions([
      session({ id: 5, device: null, ip_address: null, current: true }),
      session({ id: 6, device: null, ip_address: null }),
    ]);
    expect(nameless.map((r) => r.ids)).toEqual([[5], [6]]);
  });

  it("puts this device first, then the rest by last seen, newest first", () => {
    const rows = groupSessions([
      session({ id: 1, device: "Safari on iPhone", last_seen_at: "2026-09-21T10:00:00" }),
      session({ id: 2, device: "Firefox on Windows", last_seen_at: "2026-09-14T10:00:00" }),
      session({
        id: 3,
        device: "Chrome on macOS",
        last_seen_at: "2026-09-18T10:00:00",
        current: true,
      }),
    ]);
    expect(rows.map((r) => r.device)).toEqual([
      "Chrome on macOS",
      "Safari on iPhone",
      "Firefox on Windows",
    ]);
    expect(rows[0]!.current).toBe(true);
  });
});
