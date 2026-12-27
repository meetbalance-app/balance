"use client";

import { useState } from "react";
import { RotateCcw } from "lucide-react";

import { PanelSection } from "@/components/ui/side-panel";
import { Toggle } from "@/components/ui/toggle";
import { useAccountsIncludingHidden, useUpdateAccount } from "@/hooks/use-api";
import { stroke16 } from "@/lib/icon-stroke";
import { useT } from "@/lib/i18n/context";
import { formatEur } from "@/lib/utils";

/**
 * WHAT THE READER HID, AND THE WAY BACK (#579, the UI from #1073). Hiding used to be a soft delete
 * the next sync undid, and between the two there was no screen that listed a hidden account and
 * none that restored it. Hiding sticks now (`hidden_by_user`), so the list of what is hidden and a
 * single Restore per row are the other half of the same promise.
 *
 * Renders nothing while nothing is hidden: a section announcing "0 hidden accounts" is a control
 * with nothing to control. With hidden accounts it draws one line — the count and a switch — and
 * the rows only once the switch is on, so the panel does not grow by what the reader chose not to
 * see. The switch is per open of the panel, deliberately: hidden means hidden, not "collapsed".
 */
export function HiddenAccountsSection() {
  const t = useT();
  const [showing, setShowing] = useState(false);
  const { data } = useAccountsIncludingHidden();
  const { mutate: updateAccount, isPending } = useUpdateAccount();
  const hidden = (data ?? []).filter((account) => account.hidden_by_user);
  if (hidden.length === 0) return null;

  return (
    <PanelSection
      plain
      label={t("accountsPanel.hiddenSection", { count: hidden.length })}
      action={
        <Toggle checked={showing} onChange={setShowing} label={t("accountsPanel.hiddenShow")} />
      }
    >
      {showing && (
        <ul className="space-y-2" data-testid="hidden-accounts">
          {hidden.map((account) => (
            <li
              key={account.id}
              className="flex items-center gap-3 rounded-[10px] border border-border bg-bg-surface px-3 py-2 text-[13px]"
            >
              <span className="min-w-0 flex-1 truncate text-text-primary">{account.name}</span>
              <span className="num tabular text-text-muted">
                {formatEur(account.balance, "row")}
              </span>
              <button
                type="button"
                disabled={isPending}
                onClick={() => updateAccount({ id: account.id, body: { hidden_by_user: false } })}
                className="flex items-center gap-[6px] rounded-pill px-[10px] py-[6px] text-[11.5px] text-text-muted transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
              >
                <RotateCcw size={12} strokeWidth={stroke16(1.3)} />
                {t("accountsPanel.restoreShort")}
              </button>
            </li>
          ))}
        </ul>
      )}
    </PanelSection>
  );
}
