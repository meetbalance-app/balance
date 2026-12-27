/**
 * Which accounts a whole report covers — or silence (#658).
 *
 * A line on a cover naming the accounts covered is a claim about the correctness of every figure
 * under it. There were only ever two ways to fill it before the scope existed: invent it ("all
 * accounts", or whichever accounts happen to appear in the data), which is untrue the moment two
 * blocks count differently — and they did; or derive it per widget, which is a list rather than a
 * line and does not belong on a cover.
 *
 * Silence was the honest third option, and it was the only one available. It is not any more: every
 * resolved widget carries the scope it was answered under (#670), so the cover can READ it instead
 * of deriving it.
 *
 * THE RULE IS THE ISSUE'S OWN SENTENCE, taken literally, because every loosening of it is a claim
 * somebody would have to decide:
 *
 *   · every resolved widget carries the SAME scope — same name, same accounts. A report mixing two
 *     scopes has no single answer, and summarising it silently is the defect this whole section
 *     exists to remove;
 *   · a widget with NO scope is not neutral. `net_worth_history`, `investment_value_history` and
 *     `balance_statement` read no transaction at all, so an accounts line is not true of them — they
 *     differ from a transaction scope rather than agreeing with everything;
 *   · a widget whose payload predates the stamp says nothing, so the report says nothing;
 *   · and a scope that restricts no accounts has no accounts to name. "Every account" is a claim
 *     this payload cannot support: it lists the accounts a figure MAY draw from, never the ones
 *     that exist.
 *
 * Anything short of all four is silence. An empty cover does not lie.
 */
import type { ReportResolvedWidget, ReportWidgetScope } from "@/lib/types";

/** The identity two scopes must share to be the same scope: the name and the accounts. */
function identity(scope: ReportWidgetScope): string {
  return JSON.stringify([scope.name, [...(scope.account_ids ?? [])].sort()]);
}

/**
 * WHICH BLOCKS ON A SHEET CARRY THE SCOPE WORD — her A8, reading (a), 4 September 2026.
 *
 * "Per vel: op elk vel draagt de bovenste kop die een bereik invoert het bereikwoord; een kop op
 * hetzelfde vel binnen hetzelfde bereik draagt er geen; een blok met een ander bereik draagt zijn
 * eigen woord. Een vervolgvel herhaalt de kop mét woord."
 *
 * PER SHEET AND NOT PER REPORT, and she gave the reason when she chose between three readings: a
 * printed page is read on its own, so page 3 out of a stack has to say for itself what it counted.
 * The chip exists because a card repayment was counted as income for eight months while both
 * screens looked right (#642, #670) — a trust surface, and one that has to survive being pulled
 * out of a pile.
 *
 * THE COVER INTRODUCES NOTHING. It names which ACCOUNTS may count; the word names which
 * TRANSACTIONS a figure reads. Two axes, her correction of our third reading — so a cover never
 * takes a word off a sheet.
 *
 * A NOTE IS NOT IN THIS AT ALL. It reads nothing, so it has no scope to inherit or to pass on; it
 * carries `Geschreven` always and is not passed to this function.
 *
 * PURE, and given one sheet's blocks in reading order — the caller knows what a sheet is, and on
 * the two surfaces that answer that differently (the canvas paginates, the print document lets the
 * browser break) that difference must stay visible rather than be guessed at here.
 */
export function carriesScopeWord(
  blocks: readonly { id: string; scope?: ReportWidgetScope | null | undefined }[],
): Set<string> {
  const carriers = new Set<string>();
  let standing: string | null = null;
  for (const block of blocks) {
    /* UNDEFINED IS NOT A SCOPE AND NEITHER IS NULL, and they are not the same silence: undefined is
       a payload from before the stamp (the chip renders nothing), null is a figure that reads no
       transaction (the chip says so). Both END the standing scope rather than continuing it — the
       next transaction figure introduces its own, because nothing between them carried one. */
    const key = block.scope ? identity(block.scope) : block.scope === null ? "null" : null;
    if (key === null) {
      standing = null;
      continue;
    }
    if (key !== standing) {
      carriers.add(block.id);
      standing = key;
    }
  }
  return carriers;
}

/**
 * The account names to print on the cover, or `null` for silence.
 *
 * PURE, and that is deliberate: the whole value of this line is that it can be reasoned about
 * without a browser, and every one of its four refusals is a separate assertion.
 */
export function coveredAccounts(widgets: readonly ReportResolvedWidget[]): string[] | null {
  if (widgets.length === 0) return null;

  const scopes: ReportWidgetScope[] = [];
  for (const widget of widgets) {
    const scope = widget.question?.scope;
    // Undefined = a payload from before the stamp; null = a figure that reads no transactions.
    // Neither can be counted as agreement.
    if (!scope) return null;
    scopes.push(scope);
  }

  const first = scopes[0];
  if (!first) return null;
  const shared = identity(first);
  if (scopes.some((scope) => identity(scope) !== shared)) return null;

  if (!first.restricts_accounts) return null;
  // One scope's names are its accounts less those closed before the block reads (#2172): nested
  // lists, so the longest is their union, and the blocks' order does not decide the line.
  const widest = scopes.reduce((wide, scope) =>
    (scope.account_names?.length ?? 0) > (wide.account_names?.length ?? 0) ? scope : wide,
  );
  const names = (widest.account_names ?? []).filter((name) => name.trim().length > 0);
  return names.length > 0 ? names : null;
}
