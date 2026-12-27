/**
 * The one confirmation dialog this screen has (§19, TOETS B6), in her words.
 *
 * `tekeningen/Balance - bouwer bewaren.dc.html:165-171`: the title asks about the report by name
 * ("Huishoudelijke cashflow verwijderen?"), a red line names what goes with it, a muted line says
 * this is the only action here with no way back, and the ink button carries the count
 * ("Verwijderen · 4 versies"). R14: "het gevaar zit in het woord en het aantal".
 *
 * MEASURED ON 3 SEPTEMBER 2026 against that drawing: the title read "Verwijderen", the button
 * "Verwijderen" without a count, the red line "met de 1 bewaarde versies", and a receipt pill
 * followed the deletion — none of which she draws.
 *
 * WHAT IS LEFT OUT, AND WHY. Her red line also names the share link ("De deellink werkt daarna
 * niet meer"); this app has no share link yet (her §14 is unbuilt, question 5 of the 3 September
 * dispatch), and a warning about a thing that does not exist is a false sentence. Her muted line
 * has a second sentence about "het archief van iedereen in het huishouden"; this app's archive
 * lists renders, not reports (her open question 4 of 1 September), so only her first sentence
 * stands until that is settled. Both omissions are in the question that goes back to her.
 */
type TFn = (key: string, vars?: Record<string, string | number>) => string;

export interface DeleteReportDialogCopy {
  title: string;
  /** The neutral lead: what this is, before what it costs. */
  detail: string;
  /** The red line — only when something is actually lost beyond the report itself. */
  message?: string;
  confirmLabel: string;
}

export function deleteReportDialogCopy(
  t: TFn,
  {
    name,
    versionCount,
    hasSchedule = false,
  }: { name: string; versionCount: number; hasSchedule?: boolean },
): DeleteReportDialogCopy {
  /* HER §24, LAST LINE: "Het rapport verwijderen stopt de zending, en dat komt bij de gevaarregel
     van die dialoog." The red line names what goes with the report; a schedule that hangs on it is
     one of those things, in the same sentence. */
  const losses = [
    versionCount > 0
      ? t("reports.builderUi.deleteReport.versionsGo", { count: versionCount })
      : null,
    hasSchedule ? t("reports.builderUi.deleteReport.scheduleStops") : null,
  ].filter((line): line is string => Boolean(line));
  return {
    title: t("reports.builderUi.deleteReport.title", { name }),
    detail: t("reports.builderUi.deleteReport.irreversible"),
    message: losses.length > 0 ? losses.join(" ") : undefined,
    confirmLabel:
      versionCount > 0
        ? t("reports.builderUi.deleteReport.confirm", { count: versionCount })
        : t("common.delete"),
  };
}
