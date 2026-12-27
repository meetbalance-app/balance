/**
 * WHAT A BLOCK ACTUALLY COVERS, when that is not what the page head promises.
 *
 * HER FINDING, and it is a lie rather than an omission (`besluiten/ANTWOORD-blok-eigen-periode.md`,
 * unread here until tonight):
 *
 *   "Het vermogensverloopblok toonde acht kwartalen op een pagina waarvan de kop 1 – 29 augustus
 *    2026 belooft. Een lezer die de kop leest en dan de lijn bekijkt, leest een verloop van
 *    augustus. Dat was geen ontwerpkeuze maar een gat: er was geen plek waar een blok zijn eigen
 *    periode kon melden."
 *
 * HER RULE: a block follows the report period and says nothing; a block that deviates prints its
 * own span beside its title, muted, on the same line — "Op papier zichtbaar, ook in zwart-wit. Geen
 * kleur, geen pictogram: gewoon de periode uitgeschreven."
 *
 * WHAT THIS HALF DOES AND WHAT IT DELIBERATELY DOES NOT. Her ruling has two halves: SAYING the
 * deviation, and CHOOSING one (two chips in the inspector, "Volgt het rapport" / "Eigen periode").
 * Only the first is here, and that is the honest order — a per-block period the reader can choose
 * needs the planner to resolve one widget over a different window, which is backend money-path work
 * behind an approval. Printing a chosen period the resolver did not use would be the exact defect
 * this whole section exists to remove.
 *
 * SO IT MEASURES RATHER THAN DECLARES. The span comes out of the rows the block was handed. A
 * dataset whose period column runs outside the report window is a block covering something else,
 * whoever asked for it — which is how her net-worth line deviates today without anybody having
 * chosen anything.
 */

import { monthLabel } from "@/lib/utils";
import { getActiveBcp47 } from "@/lib/i18n/runtime";

/**
 * The window a block was RESOLVED over, when that is not the report's — declared by the planner
 * rather than measured off the rows.
 *
 * The two are different questions and both are answered here. The sheet and the canvas print
 * `datasetSpan`, because a reader compares the head against what is DRAWN and a sparse series would
 * overstate itself. The inspector reads this, because a panel is about the block's setting, and a
 * setting is what was asked for whether or not the data came back.
 */
export function ownWindowOf(
  resolved:
    | { question?: { read_from_date?: string | null; read_to_date?: string | null } | null }
    | undefined,
): { fromDate: string; toDate: string } | null {
  const question = resolved?.question;
  if (!question?.read_from_date || !question?.read_to_date) return null;
  return { fromDate: question.read_from_date, toDate: question.read_to_date };
}

/**
 * HER THIRD STATE (§26.3): "Reikt de periode verder terug dan de gegevens, dan staat onder de
 * blokkop `Gegevens vanaf 4 maart 2024 · de periode begint eerder`."
 *
 * Returns the sentence, or null when there is nothing to say — which is every report whose source
 * can answer its whole period. The date is the PLANNER's, measured on the source: a dataset's first
 * row is the first month with activity, and reporting that would turn a quiet January into a claim
 * about when the household started.
 */
export function dataFromSentence(
  resolved: { question?: { data_from?: string | null } | null } | undefined,
  t: (key: string, vars?: Record<string, string | number>) => string,
): string | null {
  const from = resolved?.question?.data_from;
  if (!from) return null;
  /* THE YEAR IS ALWAYS THERE, which is why this does not reach for the shared `formatDate`: that
     one drops the year inside the current year, and this sentence exists precisely on a block whose
     window reaches back into another one. And the formatting lives HERE rather than at the two call
     sites, so the canvas and the sheet cannot spell the same date differently. */
  const parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(from);
  if (!parts) return null;
  const day = new Date(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]));
  const date = new Intl.DateTimeFormat(getActiveBcp47(), {
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(day);
  return t("reports.builderUi.dataFrom", { date });
}

/** Period-shaped dimensions, in the order a dataset is searched. */
const PERIOD_DIMENSIONS = ["month", "quarter", "year", "date", "period"] as const;

export interface BlockSpan {
  /** The lowest and highest key present, as the dataset spells them. */
  from: string;
  to: string;
  /** Which column they came from — the caller formats a quarter differently from a month. */
  dimension: string;
}

/**
 * The lowest and highest period key in the rows. PURE, and string comparison is deliberate: every
 * shape this handles (`2026-08`, `2026-Q3`, `2026`, `2026-08-14`) sorts correctly as text, and a
 * parser would have to guess at a shape it has not seen instead of simply declining.
 */
export function datasetSpan(dataset: Array<Record<string, unknown>>): BlockSpan | null {
  if (!dataset || dataset.length === 0) return null;
  for (const dimension of PERIOD_DIMENSIONS) {
    const values = dataset
      .map((row) => row[dimension])
      .filter((value): value is string => typeof value === "string" && value.length > 0);
    if (values.length === 0) continue;
    let from = values[0] as string;
    let to = from;
    for (const value of values) {
      if (value < from) from = value;
      if (value > to) to = value;
    }
    return { from, to, dimension };
  }
  return null;
}

/** The ISO day a period key OPENS on — `null` for a shape we do not recognise, which is a refusal
 *  rather than a guess. */
function startOf(key: string): string | null {
  const quarter = /^(\d{4})-Q([1-4])$/.exec(key);
  if (quarter) {
    const firstMonth = (Number(quarter[2]) - 1) * 3 + 1;
    return `${quarter[1]}-${String(firstMonth).padStart(2, "0")}-01`;
  }
  const month = /^(\d{4})-(\d{2})$/.exec(key);
  if (month) {
    const m = Number(month[2]);
    return m >= 1 && m <= 12 ? `${key}-01` : null;
  }
  if (/^\d{4}-\d{2}-\d{2}$/.test(key)) return key;
  if (/^\d{4}$/.test(key)) return `${key}-01-01`;
  return null;
}

/**
 * Does the block cover ground the report period does not?
 *
 * MEASURED ON WHERE EACH PERIOD OPENS, not on where the last one closes, and the difference is a
 * false alarm this had on its first pass: her own example report runs 1–29 August, so a plain
 * August month key CLOSES on the 31st — two days outside a window it is squarely inside. What
 * marks a deviation is a period that BEGINS before the report does or after it ends, which is
 * exactly her eight quarters and never a partial month.
 *
 * ONE-SIDED ON PURPOSE. A block covering LESS than the report window is not a deviation the reader
 * needs told — an August report whose merchant table happens to hold three days of payments still
 * answers the question the head asks.
 */
export function spanDeviates(
  span: BlockSpan | null,
  period: { fromDate: string; toDate: string } | null | undefined,
): boolean {
  if (!span || !period?.fromDate || !period?.toDate) return false;
  const first = startOf(span.from);
  const last = startOf(span.to);
  if (!first || !last) return false;
  return first < period.fromDate || last > period.toDate;
}

/**
 * HER FORM, written out: `K4 2024 – K3 2026`. Muted, on the title's line, and — her words — "op
 * papier zichtbaar, ook in zwart-wit. Geen kleur, geen pictogram: gewoon de periode uitgeschreven."
 *
 * The quarter word is a key rather than a letter, because "K" is Dutch and this app renders in
 * twenty-two languages; the month name comes from the shared month formatter so the span reads the
 * way every other month on the sheet does. A key we cannot spell returns as it stands, which is
 * still true and never invented.
 */
export function spanLabel(
  span: BlockSpan,
  t: (key: string, vars?: Record<string, string | number>) => string,
): string {
  const from = periodKeyLabel(span.from, t);
  const to = periodKeyLabel(span.to, t);
  return from === to ? from : `${from} \u2013 ${to}`;
}

/**
 * A PERIOD KEY, WRITTEN THE WAY A READER WRITES IT: `2026-08` becomes `augustus 2026`.
 *
 * WHY IT LEFT `spanLabel` AND BECAME ITS OWN FUNCTION. The same keys are the DIMENSION VALUES of
 * every block grouped by month or quarter, and a table printed them raw — measured on :3010,
 * 3 September: the `Maand` column of `Inkomsten vs uitgaven` read `2026-08` on a Dutch sheet whose
 * head one hand's width above it read `1–29 augustus 2026`. The span beside a block title had been
 * spelling the same key correctly since it was built; the cell under it had its own answer.
 *
 * A KEY IT CANNOT SPELL COMES BACK AS IT STANDS, which is still true and never invented — a
 * category, a counterparty and an account name all pass through here untouched.
 */
export function periodKeyLabel(
  key: string,
  t: (key: string, vars?: Record<string, string | number>) => string,
): string {
  const quarter = /^(\d{4})-Q([1-4])$/.exec(key);
  if (quarter) return `${t("common.quarterShort", { n: Number(quarter[2]) })} ${quarter[1]}`;
  const month = /^(\d{4})-(\d{2})$/.exec(key);
  if (month) {
    const m = Number(month[2]);
    if (m >= 1 && m <= 12) return `${monthLabel(key)} ${month[1]}`;
  }
  return key;
}
