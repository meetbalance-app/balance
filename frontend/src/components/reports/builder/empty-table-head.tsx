/**
 * An EMPTY table keeps its column heads — her `ANTWOORD-leeg-blok-selectie-ongedaan.md` §1:
 * "Kolomkoppen van een tabel blijven staan, zodat te zien is wat er gestaan zou hebben."
 *
 * THE HEADS COME FROM THE QUESTION, not from the rows. With nothing in the dataset there is no row
 * zero to read a key off, and the renderer's own detectors both answer `[]` on it — so the heads
 * are the dimensions and metrics the block ASKED for, in the order the filled table draws them
 * (dimensions, then metrics). The metrics are the figure columns, right-aligned, exactly as they
 * would have been.
 *
 * NOT A MONEY MODULE. Nothing here reads a figure or adds one up: it is a list of names and the
 * markup that stands over the sentence the renderer already had. The renderer hands its label
 * function in rather than this file importing it, because the renderer imports this file.
 */
import type { ReactNode } from "react";

import type { ReportTemplateWidget } from "@/lib/types";
import { cn } from "@/lib/utils";

/** One column the table would have drawn: its key, and whether it holds a figure. */
export type QuestionColumn = { key: string; numeric: boolean };

/**
 * The columns a table's QUESTION promises — dimensions first, then metrics, each key once.
 *
 * Once, because a key is a React key here and a heading on paper: asked for as both a dimension
 * and a metric it would otherwise stand twice under one name.
 * @internal Test seam (#1560): the test reads the promised columns without drawing a table.
 */
export function questionColumns(widget: ReportTemplateWidget): QuestionColumn[] {
  const out: QuestionColumn[] = [];
  const seen = new Set<string>();
  const add = (key: string, numeric: boolean) => {
    if (!key || seen.has(key)) return;
    seen.add(key);
    out.push({ key, numeric });
  };
  for (const key of widget.datasource?.dimensions ?? []) add(key, false);
  for (const key of widget.datasource?.metrics ?? []) add(key, true);
  return out;
}

/**
 * The table's head, over whatever the caller puts under it — the renderer's own empty-dataset
 * notice, so the reason and its sentence keep coming from the one place that knows them.
 *
 * SAME WRAPPER, SAME CELLS as the filled table in the renderer: the print stylesheet finds the
 * heads through `.report-print-table-scroll th`, and an empty table that dressed its heads
 * differently would print a different rule under them than the filled one beside it.
 */
export function EmptyTableHead({
  widget,
  label,
  children,
}: {
  widget: ReportTemplateWidget;
  /** The renderer's `formatDisplayLabel`, with its translator already bound. */
  label: (key: string) => string;
  children: ReactNode;
}) {
  return (
    <div
      data-empty-table=""
      className="report-print-table-scroll h-full overflow-auto rounded-card bg-bg-surface"
    >
      <table className="min-w-full text-xs">
        <thead className="text-text-secondary">
          <tr>
            {questionColumns(widget).map((column) => (
              <th
                key={column.key}
                data-numeric={column.numeric ? "true" : "false"}
                className={cn(
                  "whitespace-nowrap border-b border-border-soft px-2 py-1.5 font-semibold",
                  column.numeric ? "text-right" : "text-left",
                )}
              >
                {label(column.key)}
              </th>
            ))}
          </tr>
        </thead>
      </table>
      {children}
    </div>
  );
}
