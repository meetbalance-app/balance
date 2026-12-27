import { randomInt } from "node:crypto";

import { expect, type APIRequestContext } from "@playwright/test";

/**
 * SEEDING THROUGH THE API, for the specs that need rows to act on (#1381): the shape
 * `report-chain.spec.ts` seeds in, in one place once five more specs needed it.
 *
 * The isolated stack's one bank is the mock only `enable-banking-roundtrip.spec.ts` links (#1949),
 * after every other spec, so every row is typed by hand on a hand-kept account the spec creates for
 * itself. Each spec deletes that account in `afterAll` with `force=true`, which
 * takes its rows with it, and reads the list back empty: the suite shares one database, and a row
 * left behind is read by some other screen.
 */

const LETTERS = "abcdefghijklmnopqrstuvwxyz";

/**
 * Per run, so a Playwright retry does not meet what the first attempt wrote. LETTERS ONLY: a token
 * mixing letters with three or more digits is what the bank-text cleaner strips as a reference
 * (`merchant_lookup._is_hash_like_token`), and a name that lost its tag is no longer unique.
 */
export const RUN_TAG = Array.from({ length: 6 }, () =>
  LETTERS.charAt(randomInt(LETTERS.length)),
).join("");

export type CsrfHeaders = Record<string, string>;

/** The CSRF header every write needs: `deps.py` refuses an unsafe method without it. */
export async function csrfHeaders(request: APIRequestContext): Promise<CsrfHeaders> {
  const me = await request.get("/api/v1/auth/me");
  expect(me.ok(), "the session is signed in").toBeTruthy();
  const { csrf_token: token } = (await me.json()) as { csrf_token: string };
  return { "x-csrf-token": token };
}

/**
 * Today in Europe/Amsterdam, the calendar the backend books and windows in. The runner's own is
 * UTC in CI, and for the first hour or two after midnight in Amsterdam that is still yesterday: on
 * the first of a month, last month.
 */
export function amsterdamToday(): string {
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Europe/Amsterdam",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const part = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${part("year")}-${part("month")}-${part("day")}`;
}

/** A hand-kept account in euros; `force` so a retry reuses the IBAN rather than meeting a 409. */
export async function createManualAccount(
  request: APIRequestContext,
  headers: CsrfHeaders,
  account: { iban: string; name: string; balance: number; account_kind?: string },
): Promise<string> {
  const res = await request.post("/api/v1/accounts", {
    headers,
    data: { currency: "EUR", ...account },
    params: { force: "true" },
  });
  expect(res.ok(), `manual account: ${res.status()} ${await res.text()}`).toBeTruthy();
  return ((await res.json()) as { id: string }).id;
}

/** One row typed by hand today, with no category: the engine files it or leaves it waiting. */
export async function addManualRow(
  request: APIRequestContext,
  headers: CsrfHeaders,
  row: { account_id: string; amount: number; counterparty_name: string },
): Promise<string> {
  const res = await request.post("/api/v1/transactions/manual", {
    headers,
    data: { booking_date: amsterdamToday(), ...row },
  });
  expect(res.ok(), `manual row: ${res.status()} ${await res.text()}`).toBeTruthy();
  return ((await res.json()) as { id: string }).id;
}

export interface LedgerRow {
  id: string;
  amount: number;
  category_id: string | null;
  excluded_from_reports?: boolean;
  /** On a hidden row: the row it stands behind, or its own id when it was hidden on its own. */
  duplicate_of_id?: string | null;
}

/** The account's rows, as the list endpoint returns them. */
export async function rowsOf(request: APIRequestContext, accountId: string): Promise<LedgerRow[]> {
  const res = await request.get("/api/v1/transactions", {
    params: { account_id: accountId, page_size: 100 },
  });
  expect(res.ok(), `rows: ${res.status()} ${await res.text()}`).toBeTruthy();
  return ((await res.json()) as { items: LedgerRow[] }).items;
}

/**
 * The account's hidden rows, which the list above leaves out as every screen does: each merged
 * duplicate, and each row hidden on its own, with the row it stands behind. Transfers among them,
 * as the Hidden tab reads them.
 */
export async function hiddenRowsOf(
  request: APIRequestContext,
  accountId: string,
): Promise<LedgerRow[]> {
  const res = await request.get("/api/v1/transactions", {
    params: { account_id: accountId, merged_only: true, exclude_internal: false, page_size: 100 },
  });
  expect(res.ok(), `hidden rows: ${res.status()} ${await res.text()}`).toBeTruthy();
  return ((await res.json()) as { items: LedgerRow[] }).items;
}

/** Delete the spec's account and everything on it, then read the list back to prove it. */
export async function deleteAccount(
  request: APIRequestContext,
  headers: CsrfHeaders,
  accountId: string,
): Promise<void> {
  const gone = await request.delete(`/api/v1/accounts/${accountId}`, {
    headers,
    params: { force: "true" },
  });
  expect([204, 404], `cleanup account: ${gone.status()} ${await gone.text()}`).toContain(
    gone.status(),
  );
  expect(await rowsOf(request, accountId), "no seeded row survives").toEqual([]);
}
