"use client";

import { useT } from "@/lib/i18n/context";
import { getActiveLanguageTag } from "@/lib/i18n/runtime";
import type { BankRouteAnswer } from "@/lib/bank-route";
import { cn } from "@/lib/utils";

/** The country's name in the reader's language, or its code where the runtime has no name. */
export function countryName(code: string): string {
  try {
    return new Intl.DisplayNames([getActiveLanguageTag()], { type: "region" }).of(code) ?? code;
  } catch {
    return code;
  }
}

/**
 * What stands where "link a bank" stands when the installation's country is not one Enable Banking
 * reaches (#1799): in the US and Canada, that the bank link is SimpleFIN Bridge (#1795), set up in Settings;
 * elsewhere, that importing a statement is the way in. A sentence, not a button that goes nowhere.
 * Nothing at all in an Enable Banking country.
 */
export function BankRouteNotice({
  answer,
  className,
}: {
  answer: BankRouteAnswer;
  className?: string;
}) {
  const t = useT();
  if (answer.route === "enable_banking") return null;
  return (
    <p data-bank-route={answer.route} className={cn("text-caption text-text-muted", className)}>
      {answer.route === "simplefin"
        ? t("connectBank.routeSimplefin")
        : t("connectBank.routeImportOnly", { country: countryName(answer.country) })}
    </p>
  );
}
