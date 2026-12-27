/** The sync loop writes `<kind>: <diagnostic>`; the card needs the two halves apart (#716). */
import { describe, expect, it } from "vitest";
import { SYNC_FAILURE_KINDS, SYNC_FAILURE_SENTENCE, syncFailure } from "./sync-failure";

describe("syncFailure", () => {
  it("splits the kind from the diagnostic the loop wrote", () => {
    expect(
      syncFailure(
        "session_expired: consent for ABN AMRO lapsed on 2026-08-30; link the bank again",
      ),
    ).toEqual({
      kind: "session_expired",
      detail: "consent for ABN AMRO lapsed on 2026-08-30; link the bank again",
    });
    expect(
      syncFailure(
        'provider_error: Enable Banking API error 401 for /accounts: {"code":401,"message":"Wrong signature"}',
      ),
    ).toEqual({
      kind: "provider_error",
      detail:
        'Enable Banking API error 401 for /accounts: {"code":401,"message":"Wrong signature"}',
    });
  });

  it("a kind alone has no diagnostic", () => {
    expect(syncFailure("database_error")).toEqual({ kind: "database_error", detail: null });
  });

  it("a refused balance is its own kind, not a failed sync (#1399)", () => {
    expect(
      syncFailure("balance_unavailable: status=500 code=ASPSP_ERROR at 2026-09-24T08:14Z"),
    ).toEqual({
      kind: "balance_unavailable",
      detail: "status=500 code=ASPSP_ERROR at 2026-09-24T08:14Z",
    });
  });

  it("a listing that left transactions out is its own kind, not an incomplete sync (#1776)", () => {
    expect(
      syncFailure(
        "transactions_missing: the bank refused the window from 2026-05-01 and listed transactions from 2026-07-02 only",
      ),
    ).toEqual({
      kind: "transactions_missing",
      detail:
        "the bank refused the window from 2026-05-01 and listed transactions from 2026-07-02 only",
    });
  });

  it("an entry in no known shape is an unexpected error that quotes the whole entry", () => {
    expect(syncFailure("something else entirely")).toEqual({
      kind: "unexpected_error",
      detail: "something else entirely",
    });
  });

  it("nothing is nothing", () => {
    expect(syncFailure(undefined)).toBeNull();
    expect(syncFailure("")).toBeNull();
  });

  it("every kind has its sentence key", () => {
    for (const kind of SYNC_FAILURE_KINDS) {
      expect(SYNC_FAILURE_SENTENCE[kind]).toBe(`accountsPanel.syncFailure.${kind}`);
    }
  });
});
