"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";

import { copyText } from "@/lib/clipboard";
import { useT } from "@/lib/i18n/context";

/**
 * THE RECOVERY KEY, SHOWN ONCE (#2081): at the end of setup, and after a new one under Settings →
 * System. The key, a copy button, and where it belongs: a password manager, not this server, not
 * where the off-site copy is. Nothing here keeps it; once the screen closes it exists only where
 * the reader put it. A hosted Balance's reader (`hosted`) holds no server and no `.env`, so the
 * last line says what the key means to them instead.
 */
export function RecoveryKeyShown({
  recoveryKey,
  hosted = false,
}: {
  recoveryKey: string;
  hosted?: boolean;
}) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);

  // Through `copyText`: over plain http on the LAN there is no Clipboard API (#1379).
  async function copyKey() {
    if (await copyText(recoveryKey)) {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } else {
      setCopyFailed(true);
      setTimeout(() => setCopyFailed(false), 1800);
    }
  }

  return (
    <div className="flex flex-col gap-3">
      <code
        data-testid="recovery-key"
        className="block break-all rounded-card border border-border bg-bg-elevated p-4 font-mono text-caption tracking-wider text-text-primary"
      >
        {recoveryKey}
      </code>
      <button type="button" className="btn-ghost justify-center" onClick={() => void copyKey()}>
        {copied ? <Check size={14} className="text-income" /> : <Copy size={14} />}
        {copied
          ? t("common.copied")
          : copyFailed
            ? t("common.copyFailed")
            : t("auth.recoveryKeyCopy")}
      </button>
      <ul className="list-disc space-y-1 pl-5 text-caption text-text-muted">
        <li>{t("auth.recoveryKeyWhere")}</li>
        <li>{t("auth.recoveryKeyNotHere")}</li>
        <li>{t(hosted ? "auth.recoveryKeyOnceHosted" : "auth.recoveryKeyOnce")}</li>
      </ul>
    </div>
  );
}
