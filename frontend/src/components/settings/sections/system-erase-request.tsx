"use client";

import { useState } from "react";

import { StepUpPanel, type StepUp } from "@/components/auth/step-up-panel";
import { useEraseRequest, useRequestErase } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { cn, formatDate } from "@/lib/utils";

/**
 * A CLOUD TENANT'S ERASE REQUEST (#2208). On a box of the reader's own, removing the box is
 * erasure; in Balance Cloud the container, its data and its backups are the hosting side's, so the
 * app records the request behind the password and the code, and the hosting side removes them.
 * Once asked, the row says since when; a second request changes nothing.
 */
export function EraseRequestRow() {
  const t = useT();
  const { data } = useEraseRequest(true);
  const request = useRequestErase();
  const [stepUp, setStepUp] = useState(false);
  const [failed, setFailed] = useState(false);
  const requestedAt = data?.requested_at ?? null;

  async function doRequest({ currentPassword, totpCode }: StepUp) {
    await request.mutateAsync({ currentPassword, totpCode });
    setStepUp(false);
  }

  return (
    <div className="mt-[14px] border-t border-border-soft pt-[14px] text-sm">
      <div className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <div className="text-[11.5px] text-text-muted">{t("settings.system.eraseAccount")}</div>
          <div className={cn("text-xs", requestedAt ? "text-warn" : "text-text-primary")}>
            {requestedAt
              ? t("settings.system.eraseRequestedSince", { date: formatDate(requestedAt) })
              : t("settings.system.eraseAccountBody")}
          </div>
        </div>
        {!requestedAt && (
          <button
            type="button"
            onClick={() => {
              setFailed(false);
              setStepUp(true);
            }}
            disabled={request.isPending}
            className={cn(
              "inline-flex flex-none items-center gap-2 rounded-pill border border-border bg-bg-surface px-[14px] py-2 text-xs text-text-secondary transition-colors hover:bg-warn-soft hover:text-warn disabled:opacity-[var(--disabled-opacity)]",
              request.isPending && "is-waiting",
            )}
          >
            {t("settings.system.eraseRequest")}
          </button>
        )}
      </div>
      {failed && (
        <p className="mt-2 text-xs text-danger" role="alert">
          {t("settings.system.eraseRequestFailed")}
        </p>
      )}
      {/* A refusal answers 403: this route goes through the app's own request layer. */}
      <StepUpPanel
        open={stepUp}
        onClose={() => setStepUp(false)}
        eyebrow={t("settings.system.title")}
        title={t("settings.system.eraseAccount")}
        what={t("settings.system.eraseRequestStepUp")}
        act={t("settings.system.eraseRequest")}
        acting={t("settings.system.eraseRequesting")}
        refusedStatus={403}
        onConfirm={doRequest}
        onFailed={() => {
          setStepUp(false);
          setFailed(true);
        }}
      />
    </div>
  );
}
