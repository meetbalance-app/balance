"use client";

import { useState } from "react";
import Link from "next/link";
import { notFound } from "next/navigation";
import { AlertTriangle, Bomb, Home } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { isProductionBuild } from "@/lib/runtime-env";

export default function CrashTestPage() {
  const [triggerCrash, setTriggerCrash] = useState(false);
  const t = useT();

  // Dev-only QA tool: unreachable on the deployed app. On a production build this
  // returns 404 instead of rendering. Placed after the hooks so hook order stays
  // unconditional (react-hooks/rules-of-hooks).
  if (isProductionBuild()) {
    notFound();
  }

  if (triggerCrash) {
    throw new Error("Controlled crash preview for route error boundary.");
  }

  return (
    <main className="min-h-[calc(100vh-4rem)] px-4 py-8 sm:px-6 sm:py-12">
      <section className="mx-auto w-full max-w-2xl rounded-2xl border border-border bg-bg-surface p-6 shadow-soft sm:p-8">
        <div className="mb-4 inline-flex h-11 w-11 items-center justify-center rounded-xl border border-accent/25 bg-accent-soft text-accent dark:border-expense/25 dark:bg-expense-soft dark:text-expense">
          <AlertTriangle size={20} />
        </div>

        <h1 className="text-2xl font-semibold text-text-primary">{t("crashTest.title")}</h1>
        <p className="mt-2 text-sm text-text-secondary sm:text-base">
          {t("crashTest.description")}
        </p>

        <div className="mt-6 flex flex-wrap gap-2">
          <button
            type="button"
            onClick={() => setTriggerCrash(true)}
            className="inline-flex items-center gap-1.5 rounded-input border border-accent/20 bg-foreground px-3 py-2 text-sm font-medium text-background transition-colors hover:opacity-90"
          >
            <Bomb size={14} />
            {t("crashTest.triggerButton")}
          </button>

          <Link
            href="/"
            className="inline-flex items-center gap-1.5 rounded-input border border-border bg-bg-surface px-3 py-2 text-sm font-medium text-text-secondary transition-colors hover:border-border-strong hover:text-text-primary"
          >
            <Home size={14} />
            {t("common.backToDashboard")}
          </Link>
        </div>

        <p className="mt-5 text-xs text-text-muted">{t("crashTest.safetyNote")}</p>
      </section>
    </main>
  );
}
