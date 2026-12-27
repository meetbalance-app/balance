/**
 * Her one confirmation dialog (§19, TOETS B6), in her words — see `delete-report-dialog.ts`.
 *
 * MEASURED ON 3 SEPTEMBER 2026 on the running builder: title "Verwijderen", button "Verwijderen"
 * without a count, red line "met de 1 bewaarde versies". Her drawing: the name in the title, the
 * count on the button, one plural.
 */
import { describe, expect, it } from "vitest";

import { deleteReportDialogCopy } from "./delete-report-dialog";

/* A `t` that returns the key and its variables, so the test reads which key carried which number
   rather than a translation it does not own. */
const t = (key: string, vars?: Record<string, string | number>) =>
  vars
    ? `${key}(${Object.entries(vars)
        .map(([k, v]) => `${k}=${v}`)
        .join(",")})`
    : key;

describe("the delete-report dialog copy", () => {
  it("asks about the report by name, puts the count on the button, and names what goes with it", () => {
    const copy = deleteReportDialogCopy(t, { name: "Huishoudelijke cashflow", versionCount: 4 });
    expect(copy.title).toBe("reports.builderUi.deleteReport.title(name=Huishoudelijke cashflow)");
    expect(copy.confirmLabel).toBe("reports.builderUi.deleteReport.confirm(count=4)");
    expect(copy.message).toBe("reports.builderUi.deleteReport.versionsGo(count=4)");
    expect(copy.detail).toBe("reports.builderUi.deleteReport.irreversible");
  });

  it("names the send that stops, in the same red line as the versions (§24)", () => {
    /* Her §24, as built on 12 September 2026 (#1051), puts the stopped send in the dialog's
       danger line: "Het rapport verwijderen stopt de zending, en dat komt bij de gevaarregel van
       die dialoog." */
    const withBoth = deleteReportDialogCopy(t, {
      name: "Rapport",
      versionCount: 2,
      hasSchedule: true,
    });
    expect(withBoth.message).toBe(
      "reports.builderUi.deleteReport.versionsGo(count=2) reports.builderUi.deleteReport.scheduleStops",
    );
    const onlySchedule = deleteReportDialogCopy(t, {
      name: "Rapport",
      versionCount: 0,
      hasSchedule: true,
    });
    expect(onlySchedule.message).toBe("reports.builderUi.deleteReport.scheduleStops");
    expect(onlySchedule.confirmLabel).toBe("common.delete");
  });

  it("carries no red line and a bare button when there is nothing beyond the report to lose", () => {
    const copy = deleteReportDialogCopy(t, { name: "Rapport", versionCount: 0 });
    expect(copy.message).toBeUndefined();
    expect(copy.confirmLabel).toBe("common.delete");
    expect(copy.detail).toBe("reports.builderUi.deleteReport.irreversible");
  });
});
