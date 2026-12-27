/**
 * Which edits can move a number, and which cannot.
 *
 * The builder used to answer this question ten times, identically, and wrongly: every edit path
 * reset the resolved document to null, so deleting a widget, dragging a corner or renaming a
 * chart cost a full re-resolve of every widget on the page. A resize fired it on every unthrottled
 * mousemove.
 *
 * THE ANSWER IS NOT A MATTER OF TASTE — it is written down in the resolver. For each widget,
 * `build_report_render_payload` (backend/app/services/report_planner.py) reads exactly four
 * fields: `datasource.key`, `datasource.dimensions`, `datasource.metrics` and
 * `datasource.filters`. It never reads `type`, never reads `style`, and never sees `layout` at
 * all — `widget["type"]` is echoed straight back into the response and nothing else. So a change
 * to anything outside those four cannot alter a single figure, and the document that was already
 * resolved is still the right answer to the question the reader is now asking.
 *
 * This module is where that correspondence lives. If the resolver ever starts reading a fifth
 * field, `widgetQuestion` is the one place that has to learn it — and `report_planner_question`
 * in the backend tests asserts the two lists still agree.
 */
import type {
  ReportResolvedWidget,
  ReportTemplateConfig,
  ReportTemplateWidget,
  ReportWidgetQuestion,
} from "@/lib/types";

/**
 * Key order is not part of a question. `{a:1,b:2}` and `{b:2,a:1}` are the same filter set, and a
 * naive JSON.stringify would call them different and re-resolve the whole page for a re-ordered
 * object — the exact over-firing this module exists to stop.
 */
function stable(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(stable);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.entries(value as Record<string, unknown>)
        .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0))
        .map(([k, v]) => [k, stable(v)]),
    );
  }
  return value;
}

/**
 * The question this widget puts to the backend, as a comparable string.
 *
 * A NOTE PUTS NONE (§22). Its key is its own type rather than an empty question: two notes must not
 * compare equal to each other by accident, and neither must a note and a chart whose datasource has
 * gone missing. Nothing joins on this string for a note anyway — the planner never answers one.
 */
export function widgetQuestion(widget: ReportTemplateWidget): string {
  const source = widget.datasource;
  if (!source) return JSON.stringify(["note", widget.id]);
  return JSON.stringify([
    source.key,
    stable(source.dimensions ?? []),
    stable(source.metrics ?? []),
    stable(source.filters ?? {}),
  ]);
}

export interface ResolvedReport {
  config: ReportTemplateConfig;
  widgets: ReportResolvedWidget[];
}

export interface ResolutionPlan {
  /** The answers that still stand, in the order `nextConfig` lists them. */
  carried: ReportResolvedWidget[];
  /** Widget ids whose question changed, or that were never asked at all. */
  needsResolve: string[];
}

/**
 * Split an edit into what still holds and what has to be asked again.
 *
 * The report used to be resolved as one indivisible request, so changing a single metric threw
 * away thirteen answers to get one. The planner has always worked widget by widget
 * (`build_report_render_payload` loops over `config_json["widgets"]`), so asking it about one
 * widget is not a new capability — the client simply never used it.
 *
 * A widget that needs re-resolving KEEPS ITS STALE ANSWER in `carried` when it has one. That is
 * deliberate: the page holds its shape while the new answer is in flight, and the block shows the
 * refusal from `widgetAnswerState` — quiet, and honest about why — instead of collapsing the
 * layout under the reader's cursor.
 */
export function planResolution(
  previous: ResolvedReport,
  nextConfig: ReportTemplateConfig,
): ResolutionPlan {
  const askedBefore = new Map(previous.config.widgets.map((w) => [w.id, widgetQuestion(w)]));
  const answered = new Map(previous.widgets.map((w) => [w.widget_id, w]));

  const carried: ReportResolvedWidget[] = [];
  const needsResolve: string[] = [];

  for (const widget of nextConfig.widgets) {
    const before = askedBefore.get(widget.id);
    const answer = answered.get(widget.id);
    const changed = before === undefined || before !== widgetQuestion(widget);
    if (changed || answer === undefined) needsResolve.push(widget.id);
    if (answer !== undefined) carried.push({ ...answer, widget_type: widget.type });
  }

  return { carried, needsResolve };
}

/** Replace answers by widget id, keeping `config`'s order and dropping anything it no longer holds. */
export function mergeResolved(
  existing: ReportResolvedWidget[],
  fresh: ReportResolvedWidget[],
  config: ReportTemplateConfig,
): ReportResolvedWidget[] {
  const byId = new Map(existing.map((w) => [w.widget_id, w]));
  for (const widget of fresh) byId.set(widget.widget_id, widget);
  return config.widgets
    .map((widget) => byId.get(widget.id))
    .filter((widget): widget is ReportResolvedWidget => widget !== undefined);
}

/** A window the reader is looking at, as the two ISO dates the planner stamps. */
export interface ResolvedPeriod {
  fromDate: string;
  toDate: string;
}

export type WidgetAnswerState = "answers" | "unstamped" | "stale";

/**
 * Does this dataset answer the question the widget is asking now?
 *
 * `"stale"` is the case that matters: the settings on screen and the data in hand disagree, and
 * drawing anyway means printing one question's figures under another's heading. The renderer used
 * to resolve that by guessing — `detectMetricKeys` falls back to "any numeric column row zero
 * happens to have" — which is how a widget switched to [net] kept drawing income and expense.
 *
 * `"unstamped"` is a dataset from before the stamp existed (an archived report, a saved run). It
 * is drawn: refusing every report anyone saved last month would be a worse answer than the guess
 * it replaces, and those payloads are frozen, so config and data cannot drift apart in them.
 *
 * THE PERIOD IS PART OF THE QUESTION. `generateReport` writes the new window into state before it
 * awaits the resolve, so for the whole duration of every regenerate the page shows last period's
 * numbers under this period's dates. Comparing the window turns that silent window into a visible
 * one.
 */
export function widgetAnswerState(
  widget: ReportTemplateWidget,
  resolved: ReportResolvedWidget | undefined,
  period: ResolvedPeriod | null,
): WidgetAnswerState {
  /* A NOTE IS ITS OWN ANSWER (her section 22), so it can be neither stale nor unstamped.
     WITHOUT THIS IT WAS INVISIBLE ON PAPER, and silently: the note is never resolved, `!resolved`
     returned "stale", and the printed document drew the stale-answer state over the sentence the
     reader typed. It looked like a rendering choice and was a missing branch — which is why the
     fix is here, one line above every caller, rather than in each of them. */
  if (widget.type === "note") return "answers";
  if (!resolved) return "stale";
  const question: ReportWidgetQuestion | null | undefined = resolved.question;
  if (!question) return "unstamped";

  const asked = widgetQuestion(widget);
  const answered = JSON.stringify([
    question.datasource_key,
    stable(question.dimensions ?? []),
    stable(question.metrics ?? []),
    stable(question.filters ?? {}),
  ]);
  if (asked !== answered) return "stale";

  if (period && (period.fromDate !== question.from_date || period.toDate !== question.to_date)) {
    return "stale";
  }
  return "answers";
}
