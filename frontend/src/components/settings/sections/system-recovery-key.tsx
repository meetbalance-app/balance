"use client";

import { useState } from "react";

import { StepUpPanel, type StepUp } from "@/components/auth/step-up-panel";
import { RecoveryKeyShown } from "@/components/auth/recovery-key-shown";
import {
  PanelFooter,
  PanelSecondaryButton,
  PanelSection,
  SidePanel,
} from "@/components/ui/side-panel";
import { useMakeRecoveryKey, useRecoveryKeyStatus } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { RecoveryKeyMade } from "@/lib/types";
import { cn, formatDate } from "@/lib/utils";

/**
 * THE BACKUPS' RECOVERY KEY (#2081, item 7): whether there is one and since when, and a new one
 * behind the password and the code. The new key is shown once, in a panel that stays until the
 * reader closes it; the copies on this server follow it at once, the off-site copies already sent
 * do not, and the panel says so. While there is none, the row says what that costs: without `.env`
 * no copy can be restored.
 */
export function RecoveryKeyRow({ cloud = false }: { cloud?: boolean }) {
  const t = useT();
  const { data: status } = useRecoveryKeyStatus();
  const make = useMakeRecoveryKey();
  const [stepUp, setStepUp] = useState(false);
  const [made, setMade] = useState<RecoveryKeyMade | null>(null);
  const [failed, setFailed] = useState(false);
  const exists = status?.exists === true;

  async function doMake({ currentPassword, totpCode }: StepUp) {
    const result = await make.mutateAsync({ currentPassword, totpCode });
    setStepUp(false);
    setMade(result);
  }

  return (
    <div className="mt-[14px] border-t border-border-soft pt-[14px] text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[11.5px] text-text-muted">{t("settings.system.recoveryKey")}</div>
          <div className={cn("text-xs", exists ? "text-text-primary" : "text-warn")}>
            {status === undefined
              ? "—"
              : exists && status.since
                ? t("settings.system.recoveryKeySince", { date: formatDate(status.since) })
                : t("settings.system.recoveryKeyNone")}
          </div>
        </div>
        <button
          type="button"
          onClick={() => {
            setFailed(false);
            setStepUp(true);
          }}
          disabled={make.isPending}
          className={cn(
            "inline-flex flex-none items-center gap-2 rounded-pill border border-border bg-bg-surface px-[14px] py-2 max-sm:min-h-[44px] text-xs text-text-secondary transition-colors hover:bg-bg-elevated disabled:opacity-[var(--disabled-opacity)]",
            make.isPending && "is-waiting",
          )}
        >
          {exists ? t("settings.system.recoveryKeyNew") : t("settings.system.recoveryKeyMake")}
        </button>
      </div>
      {status !== undefined && !exists && (
        <p className="mt-2 text-xs leading-[1.45] text-text-muted">
          {t("settings.system.recoveryKeyNoneBody")}
        </p>
      )}
      {failed && (
        <p className="mt-2 text-xs text-danger" role="alert">
          {t("settings.system.recoveryKeyFailed")}
        </p>
      )}
      {/* A refusal answers 403: this route goes through the app's own request layer. */}
      <StepUpPanel
        open={stepUp}
        onClose={() => setStepUp(false)}
        eyebrow={t("settings.system.title")}
        title={t("settings.system.recoveryKey")}
        what={t("settings.system.recoveryKeyStepUp")}
        act={exists ? t("settings.system.recoveryKeyNew") : t("settings.system.recoveryKeyMake")}
        acting={t("settings.system.recoveryKeyMaking")}
        refusedStatus={403}
        onConfirm={doMake}
        onFailed={() => {
          setStepUp(false);
          setFailed(true);
        }}
      />
      <SidePanel
        open={made !== null}
        onClose={() => setMade(null)}
        eyebrow={t("settings.system.title")}
        title={t("settings.system.recoveryKey")}
        closeOnOutside={false}
        footer={
          <PanelFooter
            secondary={
              <PanelSecondaryButton onClick={() => setMade(null)}>
                {t("common.close")}
              </PanelSecondaryButton>
            }
            primary={null}
          />
        }
      >
        {made && (
          <PanelSection className="gap-[12px]">
            <p className="text-[13px] leading-[1.45] text-text-muted">
              {t("settings.system.recoveryKeyMade", { count: made.copies })}
            </p>
            <RecoveryKeyShown recoveryKey={made.recovery_key} hosted={cloud} />
          </PanelSection>
        )}
      </SidePanel>
    </div>
  );
}
