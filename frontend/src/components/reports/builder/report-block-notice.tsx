/**
 * A block that draws no figure — her `BOUWERSCHERM.md` §5, §23 and §26.6, as ONE shape.
 *
 * **Why one shape.** Her §5 separates two cases and gives them the same furniture: EMPTY means there
 * was nothing, SOURCE UNAVAILABLE means we could not ask. Her §23 adds a third — excluded by the
 * report filter — and says outright that it takes "dezelfde verdeling als bij een niet-gekoppelde
 * rekening (§5)". Her §26.6 adds a fourth, for an account that is gone. Four reasons, one sentence
 * each, one frame.
 *
 * **The frame is the axes, and that is the whole design.** Measured off her `emptyBlock` and
 * `blockError` states on 31 August — the first two of her eight switches anyone had opened — both
 * render the identical container:
 *
 *     margin-top:14px; height:104px;
 *     border-left:1px solid var(--c-border); border-bottom:1px solid var(--c-border);
 *     display:flex; align-items:center; justify-content:center
 *     └ <span style="font-size:11.5px; color:var(--c-text-muted)">…</span>
 *
 * The title and its hairline stay above it; the tick labels, the marks, the axis captions and the
 * block's own footnote all go. What a reader sees is a block still occupying its place on the page,
 * saying inside its own axes why it is not drawing.
 *
 * **What it must never be.** Ours drew every one of these in a dashed, tinted, 14px-radius card —
 * furniture on a sheet whose §5 opens by forbidding frames — and drew the unreachable-source case in
 * the amber warning ink with a dot beside it. Her §5 rules that out in as many words: never a red
 * field and never a warning triangle, because an account that is not connected is a missing
 * connection rather than a fault.
 *
 * **The split of labour.** On paper the FACT, with no instruction, because the reader of a print
 * cannot connect an account. The SOLUTION lives in the inspector, where the reader who *can* act is
 * sitting. This file is the paper half.
 */

/** The translate function both callers already hold. */
type TFn = (key: string, vars?: Record<string, string | number>) => string;

/**
 * Key with an English fallback.
 *
 * A LOCAL COPY, and deliberately not an import. `report-print-document.tsx` exports the same eight
 * lines, but it is a money-guarded file and it imports this one — taking `tr` from there would make
 * the pair a cycle between a guarded module and a new one, for a helper shorter than the import
 * statement. The fallback itself is not optional: the headless PDF path renders this component
 * outside the i18n provider.
 */
function tr(t: TFn, key: string, fallback: string): string {
  const value = t(key);
  return value === key ? fallback : value;
}

/** The reasons a block draws nothing. The planner names one; the client never invents one. */
export type BlockEmptyReason = "no_rows" | "source_unavailable" | "filtered_out" | "source_deleted";

/**
 * Her sentence per reason.
 *
 * `no_rows` is the only one that does not open with the words "no data", and that is her distinction
 * rather than an inconsistency: the other three are refusals — we could not ask, or were not
 * allowed to — while an empty period is an answer.
 */
export function blockEmptySentence(reason: BlockEmptyReason, t: TFn): string {
  switch (reason) {
    case "source_unavailable":
      return tr(
        t,
        "reports.builderUi.paper.emptySourceUnavailable",
        "No data · account not connected",
      );
    case "filtered_out":
      return tr(
        t,
        "reports.builderUi.paper.emptyFilteredOut",
        "No data · excluded by the report filter",
      );
    case "source_deleted":
      return tr(
        t,
        "reports.builderUi.paper.emptySourceDeleted",
        "No data · this account no longer exists",
      );
    case "no_rows":
    default:
      return tr(t, "reports.builderUi.paper.emptyNoRows", "No payments in this period");
  }
}

/**
 * The block's own axes, holding one sentence.
 *
 * `data-block-notice` carries the reason into the DOM, which is what both PDF paths scrape and what
 * a test can assert on — a refusal that survives only on screen is not a refusal the document
 * makes. `settings` is the fifth value and the one that is not hers: a block whose configuration
 * and data disagree. It gets the same frame, because the frame is about the sheet rather than about
 * the reason.
 */
export function BlockNotice({
  sentence,
  reason = "no_rows",
}: {
  sentence: string;
  reason?: BlockEmptyReason | "settings";
}) {
  return (
    /* HER HEIGHT, NOT THE BLOCK'S. `h-full` made this box as tall as whatever footprint the type
       had asked for before anything was resolved, so four blocks saying the same sentence drew it
       at 294, 220, 146 and 80 pixels on one report — four sizes of the same statement, and the
       tallest of them a 294px hairline corner with eleven words in the middle. Hers is 104px on
       every one of them, which is what makes it a unit rather than a hole in the page. */
    <div
      data-block-notice={reason}
      className="report-block-shell flex h-[104px] items-center justify-center border-b border-l border-border px-3 text-center"
    >
      <span className="text-[11.5px] leading-[1.45] text-text-muted">{sentence}</span>
    </div>
  );
}
