/**
 * A ROW IS A DEVICE, NOT A SIGN-IN — her build letter of 21 September 2026 for Apparaten en
 * sessies. The list she measured showed sixty-three rows saying the same unknown thing: every
 * sign-in had become a row, and that is a log, not a list. Her rules, held here as one pure
 * reading so the panel only draws them:
 *
 *   one row is one device — the browser and the platform the user agent named, together with
 *   the network (the address without its last part); everything equal on that is one row, and
 *   the sign-ins are a count on it;
 *   what the browser does not know, this list does not invent — no user agent, then ONE row
 *   "Unknown browser" with the count, whatever the network, not fifty-nine of the same;
 *   one clock per row: last seen, the newest of the row's sign-ins; the sign-in moment gets no
 *   column of its own (the row this browser holds says "since <date>" instead of a count);
 *   the place is the city off the address when there is one — there is no lookup on this box,
 *   so it is "local network" for a private or loopback address and "unknown network" otherwise;
 *   the address itself never stands in the row;
 *   this device first, then by last seen, newest first.
 *
 * ONE DEVIATION, ours (#1961): this device's row holds this session alone. Every private address
 * is one "local network", so a second Mac with Safari at home read as this device and lost its
 * Sign out; the other sign-ins still group by her rule.
 */
import type { AuthSessionRead } from "@/lib/types";

type Place = "local" | "unknown";

export interface DeviceRow {
  /** Stable across renders: the device name and the network, or "unknown" for the nameless. */
  key: string;
  /** What the user agent said, or null for the one row that gathers every nameless sign-in. */
  device: string | null;
  place: Place;
  /** Every session id on this row — what signing the row out revokes. */
  ids: number[];
  /** Whether one of them is the session making this request. */
  current: boolean;
  /** ISO, the newest `last_seen_at` on the row. */
  lastSeen: string;
  /** ISO, the oldest `created_at` on the row — the "since" a device shows instead of a count. */
  since: string;
  /** The user agent of the newest sign-in, for the row's title. */
  userAgent: string | null;
}

const PRIVATE_V4 = [/^10\./, /^127\./, /^192\.168\./, /^172\.(1[6-9]|2\d|3[01])\./, /^169\.254\./];

/** The network an address belongs to: the address without its last part, or "local"/"unknown". */
function networkOf(ip: string | null | undefined): { place: Place; network: string } {
  if (!ip) return { place: "unknown", network: "unknown" };
  const v4 = /^(\d+)\.(\d+)\.(\d+)\.(\d+)$/.exec(ip);
  if (v4) {
    if (PRIVATE_V4.some((re) => re.test(ip))) return { place: "local", network: "local" };
    return { place: "unknown", network: `${v4[1]}.${v4[2]}.${v4[3]}` };
  }
  const lower = ip.toLowerCase();
  if (
    lower === "::1" ||
    lower.startsWith("fc") ||
    lower.startsWith("fd") ||
    lower.startsWith("fe80")
  ) {
    return { place: "local", network: "local" };
  }
  // IPv6: the first four groups are the network, whatever the notation did with the rest.
  return { place: "unknown", network: lower.split("::")[0]!.split(":").slice(0, 4).join(":") };
}

export function groupSessions(sessions: readonly AuthSessionRead[]): DeviceRow[] {
  const rows = new Map<string, DeviceRow>();
  for (const s of sessions) {
    const { place, network } = networkOf(s.ip_address);
    const key = s.current ? "current" : s.device ? `${s.device}|${network}` : "unknown";
    const row = rows.get(key);
    if (!row) {
      rows.set(key, {
        key,
        device: s.device ?? null,
        place,
        ids: [s.id],
        current: s.current,
        lastSeen: s.last_seen_at,
        since: s.created_at,
        userAgent: s.user_agent ?? null,
      });
      continue;
    }
    row.ids.push(s.id);
    row.current = row.current || s.current;
    if (s.last_seen_at > row.lastSeen) {
      row.lastSeen = s.last_seen_at;
      row.userAgent = s.user_agent ?? row.userAgent;
    }
    if (s.created_at < row.since) row.since = s.created_at;
    // The nameless row's place is the place of its nameless sign-ins; a mix reads as unknown.
    if (!s.device && place !== row.place) row.place = "unknown";
  }
  return [...rows.values()].sort((a, b) => {
    if (a.current !== b.current) return a.current ? -1 : 1;
    return b.lastSeen.localeCompare(a.lastSeen);
  });
}
