/**
 * A failed print on the hosted renderer says why, in the reader's language (#2250).
 */
import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api";
import en from "@/lib/i18n/messages/en.json";
import nl from "@/lib/i18n/messages/nl.json";
import { printFailureKey } from "./report-print-failure";

const FALLBACK = "reports.builderUi.exportDialog.failed";

describe("the sentence of a failed print", () => {
  it("says the report is too large when the renderer's budget refused it", () => {
    expect(printFailureKey(new ApiError(502, "x", "report_pdf.too_large"), FALLBACK)).toBe(
      "reports.builderUi.printTooLarge",
    );
  });

  it("says to try again in a minute when the renderer was busy", () => {
    expect(printFailureKey(new ApiError(502, "x", "report_pdf.busy"), FALLBACK)).toBe(
      "reports.builderUi.printBusy",
    );
  });

  it("names the hosted mail limit a share ran into (#2334)", () => {
    const SHARE = "reports.builderUi.sharingFailed";
    expect(printFailureKey(new ApiError(429, "x", "mail_limit.hour"), SHARE)).toBe(
      "reports.builderUi.mailLimitHour",
    );
    expect(printFailureKey(new ApiError(429, "x", "mail_limit.day"), SHARE)).toBe(
      "reports.builderUi.mailLimitDay",
    );
    expect(printFailureKey(new ApiError(429, "x", "mail_limit.recipients"), SHARE)).toBe(
      "reports.builderUi.mailLimitRecipients",
    );
    expect(printFailureKey(new ApiError(429, "x", "mail_limit.other"), SHARE)).toBe(SHARE);
  });

  it("keeps the caller's sentence for every other failure, the own browser's included", () => {
    expect(printFailureKey(new ApiError(502, "x", "report_pdf.failed"), FALLBACK)).toBe(FALLBACK);
    expect(printFailureKey(new ApiError(502, "PDF renderer returned 500"), FALLBACK)).toBe(
      FALLBACK,
    );
    expect(printFailureKey(new Error("offline"), FALLBACK)).toBe(FALLBACK);
  });

  it("has every sentence in English and in hand-written Dutch", () => {
    for (const messages of [en, nl]) {
      expect(messages.reports.builderUi.printTooLarge).toMatch(/\S/);
      expect(messages.reports.builderUi.printBusy).toMatch(/\S/);
      expect(messages.reports.builderUi.mailLimitHour).toMatch(/\S/);
      expect(messages.reports.builderUi.mailLimitDay).toMatch(/\S/);
      expect(messages.reports.builderUi.mailLimitRecipients).toMatch(/\S/);
    }
  });
});
