/**
 * #2019: this proxy reads TRUSTED_PROXY_IPS as the backend reads it, and judges a range by what it
 * trusts.
 *
 * `Number()` read `/8.0` and `/0x8` as a prefix of 8 and `12.0.0.0/8/9` as `/8`, which the backend
 * refuses, and `::ffff:0:0/96` trusted every IPv4 visitor here: a BlockList holds an IPv4 address
 * and its IPv4-mapped form as one. The cases are the backend's own list
 * (`backend/tests/fixtures/trusted_proxy_entries.json`, walked by
 * `test_a_range_is_judged_by_what_it_trusts.py` too), so the two readers answer one list.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";

import { describe, expect, it, vi } from "vitest";

import { isTrustedPeer, parseTrustedProxies } from "./proxy-headers.mjs";

const CASES = join(import.meta.dirname, "../../backend/tests/fixtures/trusted_proxy_entries.json");
const { cases } = JSON.parse(readFileSync(CASES, "utf8"));

describe("#2019 — one reader of TRUSTED_PROXY_IPS in both languages", () => {
  it("reads the list the backend's test reads", () => {
    const entries = cases.map((c) => c.entry);
    expect(entries).toEqual(
      expect.arrayContaining(["::ffff:0:0/96", "::/64", "12.0.0.0/8.0", "12.0.0.0/0x8"]),
    );
  });

  it.each(cases.map((c) => [c.entry, c]))("reads %s as the backend does", (_entry, c) => {
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      const list = parseTrustedProxies(c.entry);
      if (c.read === false) {
        expect(list).toBeNull();
        return;
      }
      expect(list).not.toBeNull();
      for (const peer of c.in) expect(isTrustedPeer(peer, list), peer).toBe(true);
      for (const peer of c.out) expect(isTrustedPeer(peer, list), peer).toBe(false);
    } finally {
      warn.mockRestore();
    }
  });

  it.each(cases.filter((c) => c.every).map((c) => c.entry))(
    "skips %s with the warning a range of every address gets, and trusts no IPv4 visitor by it",
    (entry) => {
      const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
      try {
        const list = parseTrustedProxies(`127.0.0.1, ${entry}`);
        expect(isTrustedPeer("127.0.0.1", list)).toBe(true);
        expect(isTrustedPeer("198.51.100.1", list)).toBe(false);
        expect(isTrustedPeer("::ffff:198.51.100.1", list)).toBe(false);
        expect(warn).toHaveBeenCalledWith(expect.stringContaining("would trust every address"));
      } finally {
        warn.mockRestore();
      }
    },
  );
});
