"use client";

import { useEffect, useId, useState, type ReactNode } from "react";
import Link from "next/link";
import { Check, X } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { cn } from "@/lib/utils";
import { stroke16 } from "@/lib/icon-stroke";
import { onReaderPrefChange, readLocal, writePreference } from "@/lib/reader-prefs";
import { HelpLink } from "@/components/help/help-link";
import { ImportTransactionsDialog } from "./import-transactions-dialog";
import { BankRouteNotice } from "@/components/bank-route-notice";
import { useBankRoute } from "@/lib/bank-route";

/**
 * THE WELCOME CARD — her drawing of 25 September 2026 (A2), built for #1276 with the three demands
 * of #1283: it closes, every step that is an action does something, and "done" reads the facts.
 *
 * FOUR STEPS, THE SAME COUNT FOR BOTH ROUTES. Step 1 is a choice, not a task — link a bank or
 * import a file — and after it the choice stays as a ticked line with Change. Whoever imports
 * never meets Enable Banking: for them that step does not exist. The board appears after step 3;
 * step 4, the month, comes AFTER the first board, when the card shrinks to one line above it.
 * Nothing here is required: × closes the card for good.
 *
 * EVERY TICK IS A FACT THE PAGE HANDS IN. Enable Banking is set up when its app id AND its
 * certificate are there, the settings topic's own "set up" — never because an account exists:
 * that stand-in handed a reader who only imports "Set up Enable Banking" for good. Step 3 is an
 * active account with transactions; the month is the salary cycle switched on. The one fact no
 * server holds, which file the reader just picked, comes from the import dialog and goes with
 * its batch.
 *
 * THE ROUTE AND THE CLOSE ARE ONE READER PREFERENCE, `welcome-card` ("bank", "import" or
 * "closed"), kept the way the passkey invitation keeps its answer: a choice travels with the
 * reader, so another device does not ask again what this one already answered.
 */

type Route = "bank" | "import";

/** The step's disc: its number while the step is open, a tick once its fact is there. */
function StepMark({ n, done = false }: { n: number; done?: boolean }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "grid h-5 w-5 flex-none place-items-center rounded-full text-caption font-semibold",
        done ? "bg-accent text-on-accent" : "border-[1.5px] border-border-strong text-text-muted",
      )}
    >
      {done ? <Check size={11} strokeWidth={stroke16(1.5)} /> : n}
    </span>
  );
}

function StepRow({
  n,
  title,
  sub,
  done = false,
  action,
}: {
  n: number;
  title: string;
  sub?: string | null;
  done?: boolean;
  action?: ReactNode;
}) {
  const t = useT();
  return (
    <li
      className="flex items-center gap-3 border-t border-border py-3"
      data-step={n}
      data-done={done ? "" : undefined}
    >
      <StepMark n={n} done={done} />
      <div className="flex min-w-0 flex-1 flex-col gap-[2px]">
        <span className="text-body font-semibold text-text-primary">
          {title}
          {done && <span className="sr-only"> · {t("onboarding.stepDone")}</span>}
        </span>
        {sub && <span className="truncate text-caption text-text-muted">{sub}</span>}
      </div>
      {action}
    </li>
  );
}

interface OnboardingCardProps {
  hasAccounts: boolean;
  hasTransactions: boolean;
  /** Enable Banking's app id and certificate are both in place. */
  bankReady: boolean;
  /** The salary cycle is on, so the month starts on payday. */
  monthSet: boolean;
  onConnectBank: () => void;
}

export function OnboardingCard({
  hasAccounts,
  hasTransactions,
  bankReady,
  monthSet,
  onConnectBank,
}: OnboardingCardProps) {
  const t = useT();
  const titleId = useId();
  const [stored, setStored] = useState(() => readLocal("welcome-card"));
  const [importOpen, setImportOpen] = useState(false);
  const [chosenFiles, setChosenFiles] = useState<string[]>([]);
  /* THE BANK ROUTE IS THE COUNTRY'S (#1799). Where Enable Banking does not reach, step 1 offers the
     import alone and says why, and the steps after it are the import's. */
  const bankRoute = useBankRoute();
  const bankOffered = bankRoute.route === "enable_banking";

  // The reconcile can bring another device's answer in after this has mounted.
  useEffect(
    () =>
      onReaderPrefChange((key, value) => {
        if (key === "welcome-card") setStored(value);
      }),
    [],
  );

  const remember = (value: string) => {
    setStored(value);
    void writePreference("welcome-card", value);
  };

  /* A "bank" chosen where Enable Banking reached is no choice once the country moved to where it
     does not (onboarding audit ONB-7): step 1 asks again, offering what this country has. */
  const route: Route | null =
    (stored === "bank" && bankOffered) || stored === "import" ? stored : null;
  const boardReady = hasAccounts && hasTransactions;
  const done = stored === "closed" || (boardReady && monthSet);
  const fileChosen = chosenFiles.length > 0;
  const step2Done = route === "bank" ? bankReady : route === "import" && fileChosen;
  const openImport = () => setImportOpen(true);

  const continueButton = (onClick: () => void) => (
    <button type="button" onClick={onClick} className="btn-primary">
      {t("onboarding.continue")}
    </button>
  );
  const closeButton = (
    <button
      type="button"
      onClick={() => remember("closed")}
      aria-label={t("common.close")}
      className="flex-none text-text-muted hover:text-text-primary"
    >
      <X size={16} strokeWidth={stroke16(1.3)} />
    </button>
  );

  return (
    <>
      {!done && boardReady && (
        <section
          aria-label={t("onboarding.title")}
          data-welcome-card="month"
          className="card flex w-full max-w-[720px] items-center gap-[14px] !px-4 !py-3"
        >
          <StepMark n={4} />
          <p className="min-w-0 flex-1 text-body text-text-primary">
            <strong className="font-semibold">{t("onboarding.readyLead")}</strong>{" "}
            {t("onboarding.readyMonth")}
          </p>
          <Link href="/settings/salary-cycle" className="btn-primary">
            {t("onboarding.monthTitle")}
          </Link>
          {closeButton}
        </section>
      )}
      {!done && !boardReady && (
        <section
          aria-labelledby={titleId}
          data-welcome-card="steps"
          className="card w-full max-w-[460px] !px-[22px] !pb-2 !pt-5"
        >
          <div className="flex items-start justify-between gap-3 pb-3">
            <div className="flex min-w-0 flex-col gap-1">
              <h2 id={titleId} className="font-serif text-xl font-normal text-text-primary">
                {t("onboarding.title")}
              </h2>
              <p className="text-body text-text-secondary">
                {route === null
                  ? t("onboarding.subtitleChoose")
                  : step2Done
                    ? t("onboarding.subtitleOneStep")
                    : t("onboarding.subtitleTwoSteps")}
              </p>
            </div>
            <div className="flex flex-none items-center gap-3">
              {/* The help mark rides the title, as it did on the old card: `getting-started` is
                  this screen's page, and `day-one-links.test.tsx` measures the anchor. */}
              <HelpLink page="getting-started" />
              {closeButton}
            </div>
          </div>
          <ol className="flex flex-col">
            {route === null ? (
              <StepRow
                n={1}
                title={t("onboarding.chooseTitle")}
                action={
                  <div className="flex flex-none gap-2">
                    {bankOffered && (
                      <button
                        type="button"
                        onClick={() => remember("bank")}
                        className="btn-primary"
                      >
                        {t("onboarding.routeBank")}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={() => remember("import")}
                      className={bankOffered ? "btn-ghost" : "btn-primary"}
                    >
                      {t("onboarding.routeImport")}
                    </button>
                  </div>
                }
              />
            ) : (
              <StepRow
                n={1}
                done
                title={t(route === "bank" ? "onboarding.routeBank" : "onboarding.routeImport")}
                sub={route === "import" ? t("onboarding.routeImportFormats") : null}
                action={
                  <button
                    type="button"
                    onClick={() => remember("")}
                    className="flex-none text-body text-text-secondary underline underline-offset-2 hover:text-text-primary"
                  >
                    {t("onboarding.change")}
                  </button>
                }
              />
            )}
            {route === "bank" ? (
              <StepRow
                n={2}
                done={bankReady}
                title={t("onboarding.bankSetup")}
                action={
                  !bankReady && (
                    <Link href="/settings/enable-banking" className="btn-primary">
                      {t("onboarding.continue")}
                    </Link>
                  )
                }
              />
            ) : route === "import" ? (
              <StepRow
                n={2}
                done={fileChosen}
                title={t("onboarding.importChoose")}
                sub={fileChosen ? chosenFiles.join(", ") : null}
                action={!fileChosen && continueButton(openImport)}
              />
            ) : bankOffered ? (
              <StepRow
                n={2}
                title={t("onboarding.bankSetup")}
                sub={t("onboarding.orImportChoose")}
              />
            ) : (
              <StepRow n={2} title={t("onboarding.importChoose")} />
            )}
            {route === null ? (
              bankOffered ? (
                <StepRow
                  n={3}
                  title={t("onboarding.bankLink")}
                  sub={t("onboarding.orImportCheck")}
                />
              ) : (
                <StepRow n={3} title={t("onboarding.importCheck")} />
              )
            ) : (
              <StepRow
                n={3}
                title={t(route === "bank" ? "onboarding.bankLink" : "onboarding.importCheck")}
                action={step2Done && continueButton(route === "bank" ? onConnectBank : openImport)}
              />
            )}
            <StepRow n={4} title={t("onboarding.monthTitle")} sub={t("onboarding.monthLater")} />
          </ol>
          <BankRouteNotice answer={bankRoute} className="border-t border-border py-3" />
        </section>
      )}
      {/* Mounted in the same place in every state, so a close keeps the batch — and an import
          that completes the last fact still shows its result and its Undo. */}
      {(!done || importOpen) && (
        <ImportTransactionsDialog
          open={importOpen}
          onClose={() => setImportOpen(false)}
          keepOnClose
          onFilesChosen={setChosenFiles}
        />
      )}
    </>
  );
}
