"use client";

import Link from "next/link";
import { useEffect } from "react";
import { AlertTriangle, Home, RefreshCcw, RotateCcw } from "lucide-react";
import { reportFrontendError } from "@/lib/telemetry";
import { useT } from "@/lib/i18n/context";

type ErrorPageProps = {
  error: Error & { digest?: string };
  reset: () => void;
};

export default function Error({ error, reset }: ErrorPageProps) {
  const t = useT();

  // The error's own text goes to the console only (#1786): the reader gets the sentences below,
  // which say what happened in their language.
  useEffect(() => {
    reportFrontendError(error, {
      source: "NextAppErrorBoundary",
    });
  }, [error]);

  return (
    <main className="min-h-[calc(100dvh-4rem)] px-4 py-8 sm:px-6 sm:py-12">
      <div className="mx-auto w-full max-w-2xl rounded-2xl border border-border bg-bg-surface shadow-soft overflow-hidden">
        <div className="relative p-6 sm:p-8">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-0 opacity-60"
            style={{
              background:
                "radial-gradient(700px 220px at 85% -20%, rgb(var(--c-accent) / 0.08), transparent 65%), radial-gradient(620px 240px at -20% 120%, rgb(var(--c-danger) / 0.06), transparent 60%)",
            }}
          />

          <div className="relative">
            <div className="mb-5 inline-flex h-11 w-11 items-center justify-center rounded-xl border border-accent/25 bg-accent-soft text-accent dark:border-danger/25 dark:bg-danger-soft dark:text-danger">
              <AlertTriangle size={20} />
            </div>

            <h1 className="text-xl sm:text-2xl font-semibold text-text-primary">
              {t("common.loadError")}
            </h1>
            <p className="mt-2 text-sm sm:text-base text-text-secondary">
              {t("common.loadErrorBody")}
            </p>

            <div className="mt-6 flex flex-wrap gap-2">
              <button
                type="button"
                onClick={reset}
                className="inline-flex items-center gap-1.5 rounded-input border border-border bg-foreground px-3 py-2 text-sm font-medium text-background transition-colors hover:opacity-90"
              >
                <RotateCcw size={14} />
                {t("common.retry")}
              </button>

              <button
                type="button"
                onClick={() => window.location.reload()}
                className="inline-flex items-center gap-1.5 rounded-input border border-border bg-bg-surface px-3 py-2 text-sm font-medium text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
              >
                <RefreshCcw size={14} />
                {t("common.reloadPage")}
              </button>

              <Link
                href="/"
                className="inline-flex items-center gap-1.5 rounded-input border border-border bg-bg-surface px-3 py-2 text-sm font-medium text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
              >
                <Home size={14} />
                {t("common.backToDashboard")}
              </Link>
            </div>

            <p className="mt-6 text-xs text-text-muted">{t("errors.troubleshootingHint")}</p>
          </div>
        </div>
      </div>
    </main>
  );
}
