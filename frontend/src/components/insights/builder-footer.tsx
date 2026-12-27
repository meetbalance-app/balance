"use client";

import Link from "next/link";

import { useT } from "@/lib/i18n/context";

/**
 * THE WAY TO THE BUILDER (brief §11), at the foot of the page under a hairline: one sentence on
 * what the builder is for, the archive, and the primary button. The builder itself is unchanged.
 */
export function BuilderFooter() {
  const t = useT();
  return (
    <div className="flex flex-wrap items-center justify-between gap-6 border-t border-border-strong pt-10">
      <div className="flex max-w-[560px] flex-col gap-1.5">
        {/* 23 and 13 where she drew 26 and 13.5: her rounding table. */}
        <h2 className="font-serif text-[23px] font-normal leading-[1.2] text-text-primary">
          {t("insightsPage.footer.title")}
        </h2>
        <p className="text-[13px] leading-[1.6] text-text-secondary">
          {t("insightsPage.footer.body")}
        </p>
      </div>
      <div className="flex items-center gap-[18px]">
        <Link
          href="/insights/builder?view=archive"
          className="border-b border-border-strong text-[13px] text-text-secondary hover:text-text-primary"
        >
          {t("insightsPage.footer.archive")}
        </Link>
        {/* Her 44-high pill; 13 where she drew 14. */}
        <Link href="/insights/builder" className="btn-primary h-11 gap-2 rounded-full px-[22px]">
          {t("insightsPage.footer.build")}
          <span aria-hidden>→</span>
        </Link>
      </div>
    </div>
  );
}
