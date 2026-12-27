/**
 * The hosted print template's entry (#2250): see `print.ts` for the contract. Built on its own by
 * `npm run build:print-template` (`vite.print-template.config.mts`), never part of the app.
 */
import { createRoot } from "react-dom/client";

import "@/app/fonts.css";
import "@/app/globals.css";
import { ReportTemplatePrint } from "@/app/render/report-template/[sessionId]/report-template-print";
import { I18nProvider } from "@/lib/i18n/context";

import { finishHere, readPrintInput, untilReady } from "./print";

declare global {
  interface Window {
    balancePrint?: (input: unknown) => Promise<void>;
  }
}

window.balancePrint = async (input: unknown) => {
  const { report, labels } = readPrintInput(input);
  /* A render that throws unmounts the report; say so at once rather than after the wait. */
  let failed: (error: unknown) => void = () => {};
  const failure = new Promise<never>((_, reject) => (failed = reject));
  createRoot(document.getElementById("print-root")!, {
    onUncaughtError: (error) => failed(error),
  }).render(
    <I18nProvider>
      <ReportTemplatePrint payload={report} />
    </I18nProvider>,
  );
  await Promise.race([untilReady(), failure]);
  await finishHere(labels);
};
