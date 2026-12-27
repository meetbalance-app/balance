import { NextRequest, NextResponse } from "next/server";
import { renderCallerAllowed } from "@/lib/render-caller";

import { isLocale } from "@/lib/i18n/locales";
import { AVAILABLE_LOCALES, loadLocaleMessages } from "@/lib/i18n/messages";
import { translate } from "@/lib/i18n/translate";
import { localizePresetText } from "@/components/reports/builder/template-presets";
import { workbookLabels, type WorkbookBlock } from "@/components/reports/builder/workbook-labels";

/**
 * A SCHEDULED WORKBOOK'S WORDS, IN THE SCHEDULE'S LANGUAGE (#1790).
 *
 * The export sends the reader's words with its request (#1782), because every translation lives on
 * this side. A schedule has no reader at a keyboard: an xlsx schedule sent none, and its workbook
 * stayed English on a Dutch schedule. The dispatcher (`fetch_workbook_words`) posts the resolved
 * blocks — their names only — and this route answers with the words the export would have sent
 * (`workbookLabels`, the one list both read) and the block titles, which a preset writes as English
 * source text (`localizePresetText`, as the export does before it sends its config).
 *
 * Loopback, like the render routes beside it: the backend calls it, the browser never does.
 */
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

interface WorkbookLabelsBody {
  locale?: unknown;
  /** Block id → its title as the saved report holds it. */
  titles?: unknown;
  widgets?: unknown;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** A block as the dispatcher sends it, or null when it is not one. */
function blockOf(value: unknown): WorkbookBlock | null {
  if (!isRecord(value)) return null;
  const { widget_id, widget_type, dataset, total_rows } = value;
  if (typeof widget_id !== "string" || typeof widget_type !== "string") return null;
  if (!Array.isArray(dataset) || !dataset.every(isRecord)) return null;
  return {
    widget_id,
    widget_type,
    dataset,
    total_rows: typeof total_rows === "number" ? total_rows : null,
  };
}

export async function POST(request: NextRequest) {
  if (!renderCallerAllowed(request)) {
    return NextResponse.json({ detail: "Not allowed" }, { status: 401 });
  }
  let body: WorkbookLabelsBody;
  try {
    body = (await request.json()) as WorkbookLabelsBody;
  } catch {
    return NextResponse.json({ detail: "body must be JSON" }, { status: 400 });
  }
  const blocks = Array.isArray(body.widgets) ? body.widgets.map(blockOf) : [null];
  if (blocks.some((block) => block === null)) {
    return NextResponse.json({ detail: "widgets must be a list of blocks" }, { status: 400 });
  }
  const requested = (typeof body.locale === "string" ? body.locale : "en")
    .slice(0, 2)
    .toLowerCase();
  const locale = isLocale(requested) && AVAILABLE_LOCALES.includes(requested) ? requested : "en";
  await loadLocaleMessages(locale);

  const t = (key: string, vars?: Record<string, string | number>) => translate(locale, key, vars);
  const titles = isRecord(body.titles) ? body.titles : {};
  return NextResponse.json({
    labels: workbookLabels(blocks as WorkbookBlock[], t),
    titles: Object.fromEntries(
      Object.entries(titles).flatMap(([id, title]) =>
        typeof title === "string" ? [[id, localizePresetText(t, title)]] : [],
      ),
    ),
  });
}
