import { CreditCard, HandCoins, Landmark, PiggyBank, TrendingUp, Wallet } from "lucide-react";
import type { LucideIcon } from "lucide-react";

import type { AccountRead } from "@/lib/types";

/**
 * THE ACCOUNT ON A ROW IS A MARK, NOT A WORD — the owner's ruling of 12 September 2026:
 * *"rekening pills moeten allemaal icons worden … en ze moeten ook dezelfde maat hebben als de
 * categorie icons en dezelfde uitlijning verticaal hebben."*
 *
 * The name was already the quietest thing on the row and it was still the longest: "Checking
 * account" repeated down ten rows is eleven characters saying what one glyph says, and it was the
 * one label a reader never had to read because it rarely changes. A mark keeps the fact and costs
 * a tenth of the width.
 *
 * THE NAME DOES NOT DISAPPEAR, it stops being drawn: it is the `title` and the accessible name, so
 * a hover and a screen reader both still say which account. A glyph with no name would be the
 * cheaper change and the wrong one.
 *
 * WHY IT IS KEYED ON THE KIND. `manual_account_kind` is the same field the accounts panel, the
 * import dialog and the settings picker already choose from — one set, in `account-kinds.ts`. A
 * kind that is null is an account nobody has typed yet, and it takes the neutral bank mark rather
 * than being guessed into one of the four.
 */
/* A MAP, like `category-icons.tsx`'s ICON_MAP, and for the same two reasons: a lookup keyed on a
   string the API may widen without this file knowing, and a return the caller resolves at render
   rather than one a reader (or a linter) can trace back to a literal component. */
const ACCOUNT_KIND_ICON = new Map<string, LucideIcon>([
  ["savings", PiggyBank],
  ["checking", Wallet],
  ["card", CreditCard],
  ["broker", TrendingUp],
  ["debt", HandCoins],
]);

export function getAccountIcon(account: AccountRead | null | undefined): LucideIcon {
  return ACCOUNT_KIND_ICON.get(account?.manual_account_kind ?? "") ?? Landmark;
}

/**
 * IT LIVES IN ITS OWN MODULE, beside `category-icons.tsx`, and that is not only tidiness.
 * `react-hooks/static-components` reads a factory it can SEE — a function in the same file that
 * returns a different component per call trips it the moment a caller assigns the result to a
 * capitalised local during render. `getCategoryIcon` has always sat behind a module boundary for
 * the same reason, and this is the second mapping of the same shape, so it takes the same place.
 */
