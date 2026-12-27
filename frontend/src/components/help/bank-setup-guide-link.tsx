"use client";

import Link from "next/link";
import { ExternalLink } from "lucide-react";

import { useSystemConfig } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";

const SELF_HOSTING_GUIDE =
  "https://github.com/meetbalance-app/balance/blob/main/docs/self-hosting/enable-banking.md";

/**
 * WHERE A FAILED BANK LINK SENDS ITS READER FOR THE SETUP. A self-hosted installation's operator
 * gets the self-hosting guide. A hosted Balance's reader runs no server, so that guide is not
 * theirs to follow; their bank link is set up in this app's own Settings → Enable Banking (launch
 * audit, hosted onboarding). It is mounted under a failure only, so the config is asked for then.
 * `onLeave` closes whatever stays mounted over the page the link opens (a dialog, a panel).
 */
export function BankSetupGuideLink({ onLeave }: { onLeave?: () => void }) {
  const t = useT();
  const cloud = useSystemConfig().data?.deployment === "cloud";
  const className = "inline-flex items-center gap-1 underline underline-offset-2";
  if (cloud) {
    return (
      <Link href="/settings/enable-banking" onClick={onLeave} className={className}>
        {t("onboarding.bankSetup")}
      </Link>
    );
  }
  return (
    <a href={SELF_HOSTING_GUIDE} target="_blank" rel="noopener noreferrer" className={className}>
      {t("connectBank.setupGuide")}
      <ExternalLink size={12} />
    </a>
  );
}
