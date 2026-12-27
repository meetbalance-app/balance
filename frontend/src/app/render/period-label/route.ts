import { NextRequest, NextResponse } from "next/server";
import { renderCallerAllowed } from "@/lib/render-caller";

import { SOURCE_LOCALE, isLocale, type Locale } from "@/lib/i18n/locales";
import { AVAILABLE_LOCALES, MESSAGES, loadLocaleMessages } from "@/lib/i18n/messages";
import { getActiveBcp47, setActiveLocale } from "@/lib/i18n/runtime";
import { getInstallationRegion, setInstallationRegion } from "@/lib/installation-region";
import { formatPaperPeriod } from "@/lib/utils";

/**
 * THE WINDOW, WRITTEN THE WAY THE SHEET WRITES IT — for the one sentence the backend composes
 * about a report: the scheduled send's subject (`titel · 1–31 augustus 2026`).
 *
 * WHY A ROUTE AND NOT A MONTH TABLE IN PYTHON. Every translation in this app lives in the client
 * (`report_workbook.py` says so in as many words); the backend has no CLDR and a hand-written
 * table of twenty-two languages' month names would be a second copy of the one thing that must
 * not be copied. The render page already prints this window in the schedule's language through
 * `formatPaperPeriod`; this route hands the same string back to the dispatcher, so the subject
 * and the cover spell one window one way. Measured 13 September (status readers, §24 row 90):
 * the subject carried `2026-08-01 - 2026-08-31` — R13's "nooit 2026-05-19 in de interface".
 *
 * Loopback, like the two render routes beside it: the backend calls it, the browser never does.
 */
export const runtime = "nodejs";
export const dynamic = "force-dynamic";

interface PeriodLabelBody {
  from?: unknown;
  to?: unknown;
  locale?: unknown;
  /** The moment the figures were updated (ISO datetime) — asked for the mail's one line. */
  generatedAt?: unknown;
  /** The schedule's rhythm (`previous_month` · `previous_quarter` · `previous_year`). */
  rhythm?: unknown;
  /** The reader's clock as an IANA zone — the installation's, the backend's `local_tz()`. */
  timeZone?: unknown;
  /** The installation's country (ISO alpha-2), whose notation the line is written in (#1799). */
  country?: unknown;
  /** Whether that country was ever chosen; until it is, the language writes the notation. */
  countryChosen?: unknown;
}

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;
const RHYTHMS = new Set(["previous_month", "previous_quarter", "previous_year"]);

/** One key out of the dictionary of `locale`, falling back to the source — the provider's own
 *  chain, restated for a route that has no React tree. */
function word(locale: Locale, key: string): string | undefined {
  for (const dictionary of [MESSAGES[locale], MESSAGES[SOURCE_LOCALE]]) {
    let node: unknown = dictionary;
    for (const part of key.split(".")) {
      if (!node || typeof node !== "object") {
        node = undefined;
        break;
      }
      node = (node as Record<string, unknown>)[part];
    }
    if (typeof node === "string") return node;
  }
  return undefined;
}

/**
 * HER ONE LINE FOR THE MAIL (§24: "één regel met het moment van bijwerken") — "Je maandelijkse
 * rapport uit Balance. Cijfers bijgewerkt op 1 september 06:12." The month is a NAME and the time
 * is the reader's clock (R13), which is why the dispatcher asks here instead of printing
 * `2026-09-01 06:12 UTC` from Python — measured 14 September 2026 (status, slices 2 and 8).
 */
function mailLine(
  locale: Locale,
  rhythm: string,
  generatedAt: Date,
  timeZone: string | undefined,
): string | undefined {
  const intro = word(locale, `reports.builderUi.mail.intro.${rhythm}`);
  const updated = word(locale, "reports.builderUi.mail.updatedAt");
  if (!intro || !updated) return undefined;
  /* THE READER'S CLOCK, NOT THE PROCESS'S. The dispatcher's moment is an instant; this route
     runs where the server runs (UTC on the reference box), and a formatter without a zone prints
     that clock — measured 14 September 2026 (the second readers of the block): `04:12` for her
     `06:12`. The backend names the zone it keeps every date in (`LOCAL_TZ`), and the line is set
     in it. */
  const zone = timeZone ? { timeZone } : {};
  const day = new Intl.DateTimeFormat(getActiveBcp47(), {
    day: "numeric",
    month: "long",
    ...zone,
  }).format(generatedAt);
  const clock = new Intl.DateTimeFormat(getActiveBcp47(), {
    hour: "2-digit",
    minute: "2-digit",
    ...zone,
  }).format(generatedAt);
  return `${intro} ${updated.replace("{when}", `${day} ${clock}`)}`;
}

/** An IANA zone the runtime knows, or nothing — an unknown name must not take the send down. */
function knownTimeZone(value: unknown): string | undefined {
  if (typeof value !== "string" || !value) return undefined;
  try {
    new Intl.DateTimeFormat("en", { timeZone: value });
    return value;
  } catch {
    return undefined;
  }
}

export async function POST(request: NextRequest) {
  if (!renderCallerAllowed(request)) {
    return NextResponse.json({ detail: "Not allowed" }, { status: 401 });
  }
  let body: PeriodLabelBody;
  try {
    body = (await request.json()) as PeriodLabelBody;
  } catch {
    return NextResponse.json({ detail: "body must be JSON" }, { status: 400 });
  }
  const from = typeof body.from === "string" ? body.from : "";
  const to = typeof body.to === "string" ? body.to : "";
  if (!ISO_DATE.test(from) || !ISO_DATE.test(to)) {
    return NextResponse.json({ detail: "from and to must be ISO dates" }, { status: 400 });
  }
  const requested = (typeof body.locale === "string" ? body.locale : "en")
    .slice(0, 2)
    .toLowerCase();
  const locale = isLocale(requested) && AVAILABLE_LOCALES.includes(requested) ? requested : "en";

  const generatedAt =
    typeof body.generatedAt === "string" && !Number.isNaN(new Date(body.generatedAt).getTime())
      ? new Date(body.generatedAt)
      : null;
  const rhythm = typeof body.rhythm === "string" && RHYTHMS.has(body.rhythm) ? body.rhythm : null;
  const timeZone = knownTimeZone(body.timeZone);
  await loadLocaleMessages(locale);

  /* The formatter reads the runtime locale, as every formatter here does; set it for this one
     synchronous call and put the source locale back, the way the provider does on a render. The
     installation's country the same way (#1799): it writes the dates, the language the words. */
  const country =
    typeof body.country === "string" && /^[A-Z]{2}$/.test(body.country) ? body.country : null;
  const before = getInstallationRegion();
  setActiveLocale(locale);
  if (country) {
    setInstallationRegion({ ...before, country, chosen: body.countryChosen !== false });
  }
  try {
    const bodyLine =
      generatedAt && rhythm ? mailLine(locale, rhythm, generatedAt, timeZone) : undefined;
    return NextResponse.json({
      label: formatPaperPeriod(from, to),
      ...(bodyLine ? { bodyLine } : {}),
    });
  } finally {
    setActiveLocale(SOURCE_LOCALE);
    setInstallationRegion(before);
  }
}
