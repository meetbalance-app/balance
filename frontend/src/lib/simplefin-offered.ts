/**
 * WHETHER SIMPLEFIN BRIDGE IS OFFERED HERE (#1795): the bank connection for the United States and
 * Canada, where Enable Banking reaches no bank.
 *
 * The one place that answers it, from the installation's bank route (#1799, `useBankRoute`): the
 * country decides it — SimpleFIN for US and CA, Enable Banking for Europe and the UK, statement
 * import elsewhere — and SimpleFIN is offered where that route is SimpleFIN.
 */
import type { BankRoute } from "./types";

export function simplefinOffered(route: BankRoute): boolean {
  return route === "simplefin";
}
