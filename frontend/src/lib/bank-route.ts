/**
 * WHICH BANK CONNECTION THE INSTALLATION'S COUNTRY IS OFFERED (#1799).
 *
 * One answer, the backend's (`app/core/region.bank_route`, served on `GET /region`): Enable
 * Banking in the EEA and the United Kingdom, SimpleFIN Bridge in the United States and Canada
 * (#1795), statement import everywhere else. Every screen that offers to link a bank reads it here
 * rather than deciding for itself. Until the answer has arrived, the installation is the one that
 * never chose — the Netherlands, Enable Banking — which is what every screen offered before.
 */
import { useInstallationRegion } from "@/hooks/queries/region";
import { DEFAULT_REGION } from "./installation-region";
import type { BankRoute } from "./types";

export interface BankRouteAnswer {
  route: BankRoute;
  country: string;
}

const ROUTES: ReadonlySet<string> = new Set<BankRoute>(["enable_banking", "simplefin", "import"]);

export function useBankRoute(): BankRouteAnswer {
  const { data } = useInstallationRegion();
  // An answer without a known route and a country (an empty body from a proxy) is no answer: the
  // screens keep what they offered before rather than print "a bank in undefined".
  return data && ROUTES.has(data.bank_route) && typeof data.country === "string"
    ? { route: data.bank_route, country: data.country }
    : { route: "enable_banking", country: DEFAULT_REGION.country };
}

/** The country Enable Banking's bank list opens on: the installation's when Enable Banking covers
 *  it, else the Netherlands — the backend's `region.enable_banking_country` rule. */
export function enableBankingCountry(answer: BankRouteAnswer): string {
  return answer.route === "enable_banking" ? answer.country : DEFAULT_REGION.country;
}

/** Where "connect an account" leads on this installation (#1832): the settings of its bank link —
 *  Enable Banking's or SimpleFIN Bridge's — or, where no bank link reaches, the statement import. */
export function bankLinkHref(route: BankRoute): string {
  if (route === "simplefin") return "/settings/simplefin";
  if (route === "import") return "/transactions?import=1";
  return "/settings/enable-banking";
}
