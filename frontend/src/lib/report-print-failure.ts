import { ApiError } from "@/lib/api";

/**
 * The sentence a failed print gets when the hosted renderer said why (#2250).
 *
 * A hosted installation prints on a shared renderer with a budget per report and a queue: the
 * backend answers `report_pdf.too_large` when the report did not fit the budget (a smaller one
 * will) and `report_pdf.busy` when the queue was full (a minute later will do). Anything else —
 * and every failure of a self-hosted installation's own browser — keeps the caller's sentence.
 */
export function printFailureKey(error: unknown, fallback: string): string {
  if (error instanceof ApiError && error.code === "report_pdf.too_large") {
    return "reports.builderUi.printTooLarge";
  }
  if (error instanceof ApiError && error.code === "report_pdf.busy") {
    return "reports.builderUi.printBusy";
  }
  // A share past the hosted mail limit (#2334): which limit, in the reader's language.
  if (error instanceof ApiError && error.code === "mail_limit.hour") {
    return "reports.builderUi.mailLimitHour";
  }
  if (error instanceof ApiError && error.code === "mail_limit.day") {
    return "reports.builderUi.mailLimitDay";
  }
  if (error instanceof ApiError && error.code === "mail_limit.recipients") {
    return "reports.builderUi.mailLimitRecipients";
  }
  return fallback;
}
