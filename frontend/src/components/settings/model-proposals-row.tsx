"use client";

import { useState } from "react";

import { useFixedSetting } from "./fixed-setting";
import { SettingRow } from "./settings-row";
import { Toggle } from "@/components/ui/toggle";
import {
  useProposalsPreview,
  useRunProposals,
  useSystemConfig,
  useUpdateSystemConfig,
} from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type { ProposalsFailure } from "@/lib/types";

/* The reason in plain words, one per code the server keeps (#1383) — never the error's own text. */
const FAILURE_REASON: Record<ProposalsFailure, string> = {
  key_refused: "settingsGovernance.proposalsFailedKey",
  no_answer: "settingsGovernance.proposalsFailedNoAnswer",
  unreachable: "settingsGovernance.proposalsFailedUnreachable",
  credit_exhausted: "settingsGovernance.proposalsFailedCredit",
  unreadable: "settingsGovernance.proposalsFailedUnreadable",
};

/* THE PROVIDER BY NAME, her answer of 25 September 2026: the sentences carry it as a parameter.
   The proposals only ever go to Anthropic (`model_proposals.API_URL`), so that is the provider
   configured for them. */
const PROVIDER = "Anthropic";

/* The retry runs on the server AFTER its 202 — a batch can take minutes — so reading the preview once
   when the request returns reads the old reason. While a retry is out the preview is read again
   (`useProposalsPreview`'s poll), until the line goes or three minutes have passed. */
const RETRY_POLL_FOR_MS = 180_000;

/**
 * The opt-in for category proposals from an external model (#1310).
 *
 * WHAT THE READER SEES BEFORE SWITCHING IT ON is what #1303 asked for: a line that would leave this
 * machine, verbatim — a person's name already a code. Not a description of the data, the data
 * itself, so the choice is made on what is sent.
 *
 * Absent means off: a config read that does not carry the field keeps the switch off, the
 * restrictive reading, like the assistant's share-transactions switch.
 */
export function ModelProposalsRow() {
  const t = useT();
  const config = useSystemConfig();
  const [retrying, setRetrying] = useState(false);
  const preview = useProposalsPreview(true, retrying);
  const update = useUpdateSystemConfig();
  const run = useRunProposals();
  const fixed = useFixedSetting()("category_proposals_enabled");
  const enabled = config.data?.category_proposals_enabled ?? false;
  const keyConfigured = preview.data?.key_configured ?? false;
  const example = preview.data?.examples[0];
  // Only while it is on with a key: a failure kept from before the switch went off is not news.
  const failure = enabled && keyConfigured ? preview.data?.failure : null;

  const toggle = () => {
    const next = !enabled;
    update.mutate(
      { category_proposals_enabled: next },
      { onSuccess: () => (next ? run.mutate() : undefined) },
    );
  };

  return (
    <SettingRow
      label={t("settingsGovernance.proposalsTitle")}
      fixed={fixed}
      hint={
        keyConfigured
          ? t("settingsGovernance.proposalsLine")
          : t("settingsGovernance.proposalsNoKey")
      }
      control={
        <Toggle
          checked={enabled}
          onChange={toggle}
          disabled={!keyConfigured || update.isPending || !!fixed}
          label={t("settingsGovernance.proposalsTitle")}
        />
      }
    >
      {failure ? (
        /* HER ANSWER B5 OF 24 SEPTEMBER 2026, the failure form: the switch stays on, because that is
           the reader's choice, and one line under it says it does not work and why, in plain words.
           Never the raw error — that stays in the log. The line goes after the first proposal that
           succeeds; the retry asks now and reads the preview again (`useRunProposals`). The
           panel below is always there (#1313), so the line always keeps its gap to it. */
        <p data-proposals-failed className="mb-3 text-[11.5px] leading-[1.45] text-danger">
          <strong>{t("settingsGovernance.proposalsFailed")}</strong>{" "}
          {t(FAILURE_REASON[failure], { provider: PROVIDER })}{" "}
          <button
            type="button"
            onClick={() => {
              setRetrying(true);
              window.setTimeout(() => setRetrying(false), RETRY_POLL_FOR_MS);
              run.mutate();
            }}
            disabled={run.isPending || retrying}
            /* WHILE IT READS AGAIN, her answer of 25 September 2026: the screen's own busy word
               stands on the link's place, in plain words, until the line goes or the reading
               stops. */
            className={retrying ? undefined : "underline underline-offset-2 disabled:opacity-60"}
          >
            {retrying ? t("settingsGovernance.resortBusy") : t("settingsGovernance.proposalsRetry")}
          </button>
        </p>
      ) : null}
      {/* HER DRAWING OF 24 SEPTEMBER: always there, switch on or off, on the elevated ground — a
          micro-label, ONE line exactly as it is sent (a real one, from the reader's own rows, never
          an invented example), and one sentence of what does not go. That sentence is true of the
          request as built: the counterparty and one description line, a name in initials and a
          surname as a code and a first name on its own as written (the owner's decision 6, #1310).
          ALWAYS includes a preview with no row to quote (#1313): only the line waits for one, and
          what never leaves is the half a reader needs before switching it on. */}
      <div className="rounded-input bg-bg-elevated px-3.5 py-3" data-proposals-leaves>
        <p className="label-group">{t("settingsGovernance.proposalsLeaves")}</p>
        {example ? (
          <p className="mt-1.5 truncate font-mono text-[11.5px] text-text-primary">
            {/* The scrub can leave the counterparty empty (a card line that was only metadata):
              then the description stands alone, without a separator in front of it. */}
            {example.counterparty}
            {example.description ? (
              <span>
                {example.counterparty ? " · " : ""}
                {example.description}
              </span>
            ) : null}
          </p>
        ) : null}
        <p className="mt-1.5 text-[11.5px] text-text-secondary">
          {t("settingsGovernance.proposalsNever")}
        </p>
      </div>
    </SettingRow>
  );
}
