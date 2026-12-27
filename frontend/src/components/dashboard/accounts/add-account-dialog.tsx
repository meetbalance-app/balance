"use client";

import { X } from "lucide-react";

import { DialogShell, DialogHead, DialogBody } from "@/components/ui/dialog-shell";
import { useT } from "@/lib/i18n/context";
import { stroke16 } from "@/lib/icon-stroke";

import { ManualAccountForm } from "./manual-account-form";

/**
 * D2 — "Rekening toevoegen", her standalone dialog.
 *
 * She draws four numbered dialogs in `Balance - dialogen en rekeningen.dc.html`, and D2 is this
 * one: a head carrying a serif title and a round close, the six fields, then Annuleren /
 * Toevoegen. We had built the same six fields as a SECTION inside the accounts panel — which is
 * the one structural difference the component measurement kept reporting and could not bridge:
 * twenty of its thirty rows read `ref=—` because her form has no summary block and no account
 * rows. Two different surfaces, sharing one word.
 *
 * The owner ruled it goes her way, so the fields did not change at all; only their chrome did.
 *
 * WHAT OPENS IT, and this is a gap in her delivery rather than a detail we overlooked. Nothing in
 * the specification says which control opens D2 — not `toestanden.json`, not `kaarten.json`, not
 * an onClick in the markup, because that page is a catalogue of dialogs and not a flow. But her
 * panel head carries exactly one action (`actieNaam: "Account"`, and `componenten.md` makes the
 * one-slot rule explicit), the dialog is called "Rekening toevoegen", and there is no other
 * candidate anywhere in the set. There is one reading under which both of her drawings are true
 * at once, and it is that the panel's head action opens this. Written up for her; not waited on.
 *
 * "Account koppelen" is untouched and stays in the BODY, beside the BANKKOPPELINGEN label, which
 * is where she draws it.
 *
 * HER FOUR OFF-LADDER SIZES. D2 uses 18px, 12.5px, 12px and 11px, none of which are on her eight
 * rungs. Her own G3 counts eleven such sizes in the IJKPUNT and sends all eleven to the nearest
 * rung — "resten van vóór de schaal werd teruggebracht naar acht" — but D2 is a loose file and
 * fell outside that count. This is built on the ladder (17 / 13 / 11.5), because the same four
 * sizes were moved to the rungs elsewhere in the app this morning on G3's authority, and two
 * ladders in one product is worse than half a pixel. Raised with her.
 *
 * HER 404 IS NOW 420, and that is the same argument one level up. Her v4.28 ruling gives the shell
 * a single width and says a dialog that needs another one gets a NAMED variant; 404 was a seventh
 * width, sixteen pixels from the shell's, in a set where nobody can tell them apart. Raised with
 * her too — it is her number that moved, not ours.
 */
export function AddAccountDialog({ onClose }: { onClose: () => void }) {
  const t = useT();
  const titleId = "add-account-title";

  return (
    // Category B: it renders ManualAccountForm, so a click beside it does not discard it.
    <DialogShell onClose={onClose} labelledById={titleId} size="confirm" closeOnBackdrop={false}>
      {/* Her head for D2 carries a hairline under it and a round close, which her confirmation
          dialog has neither of. The sides and the top come from the shell; the 16 below the title
          is this dialog's own, because that is what the rule needs to sit clear of. */}
      <DialogHead className="flex items-center justify-between gap-3 border-b border-border-soft pb-[16px]">
        <h2
          id={titleId}
          className="font-serif text-[17px] leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]"
        >
          {t("accountsPanel.addAccount")}
        </h2>
        <button
          type="button"
          onClick={onClose}
          aria-label={t("common.close")}
          className="grid h-[26px] w-[26px] flex-none place-items-center rounded-full text-text-muted transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
        >
          <X size={13} strokeWidth={stroke16(1.3)} />
        </button>
      </DialogHead>

      {/* The form owns its own footer, as it did in the panel. */}
      <DialogBody className="pb-[20px]">
        <ManualAccountForm onClose={onClose} chrome="dialog" />
      </DialogBody>
    </DialogShell>
  );
}
