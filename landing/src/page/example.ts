/* The example month every part of the page tells: the statement of copy.ts, the figure it leaves,
   and the days after it. All of it is invented, and the page says so. */

import type { UntangleCopy } from '../copy';

/** What is free to spend in the example, on the day the statement ends. */
export const FREE = 1842;
/** The day the example statement was exported. */
export const TODAY = 11;
/** What the example household spends on an ordinary day, for the days still to come. */
const EVERYDAY = 24;

/** The balance that leaves `FREE` once the bills and the cards are set aside. */
export const bufferOf = (u: UntangleCopy) => FREE + u.upcoming.reduce((s, b) => s + b.amount, 0) + u.cardsDue;

export interface Day {
  day: number;
  balance: number;
  events: { name: string; amount: number }[];
}

/** The balance at the end of each day: booked up to TODAY, expected after it. */
export function monthOf(u: UntangleCopy, days: number): Day[] {
  let balance = bufferOf(u) - u.rows.reduce((s, r) => s + r.amount, 0);
  return Array.from({ length: days }, (_, i) => {
    const day = i + 1;
    const events = [
      ...u.rows.filter((r) => r.day === day).map((r) => ({ name: r.party, amount: r.amount })),
      ...u.upcoming.filter((b) => b.day === day).map((b) => ({ name: b.party, amount: -b.amount })),
    ];
    balance += events.reduce((s, e) => s + e.amount, 0) - (day > TODAY ? EVERYDAY : 0);
    return { day, balance, events };
  });
}
