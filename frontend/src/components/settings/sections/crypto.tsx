"use client";

import { useEffect, useState } from "react";
import { AlertCircle, Database, Plus, RefreshCw, Trash2, Wallet } from "lucide-react";
import {
  useCryptoWallets,
  useCreateCryptoWallet,
  useUpdateCryptoWallet,
  useDeleteCryptoWallet,
  useSyncCryptoWallet,
} from "@/hooks/use-api";
import { CardTile } from "@/components/ui/card-header";
import { useDashboardSummary } from "@/hooks/queries/dashboard";
import { SectionCard, SettingsIntroBand, Toast } from "../section-card";
import {
  AllocationBar,
  AllocationGroupHead,
  allocationSegments,
  useAllocationOtherLabel,
} from "../allocation-bar";
import { useNewFirst } from "../use-new-first";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingsWorking } from "../settings-working";
import { useUndoToast } from "@/components/ui/undo-toast";
import { useT } from "@/lib/i18n/context";
import { CardCaveat } from "@/components/dashboard/card-states";
import {
  cn,
  formatDateTime,
  formatEur,
  formatSmartDate,
  formatTimeOfDay,
  utcStamp,
} from "@/lib/utils";
import { instantIsoDate, todayIso } from "@/lib/dates";
import type { CryptoBlockchain, CryptoWallet } from "@/lib/types";
import { SettingsHelp } from "../settings-help";
import { RevealOnMount } from "../reveal-on-mount";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";

/**
 * ONE ROW PER WALLET, AND IT KEEPS PANEL 8's SHAPE — her answer of 18 September, and she is explicit
 * that panel 35 does NOT come here, because it cures an illness this topic does not have — nine
 * holdings as nine open forms. In her words: *"Crypto heeft die ziekte niet. Paneel 8 tekent al een
 * leesregel. Daar valt niets op te ruimen."*
 *
 * WHAT DOES COME OVER ARE THE TWO RULES UNDER IT. Reading and editing are two states, and a quiet
 * row shows something only when there IS something. So the icon column goes — syncing and deleting
 * move into the open row, with words beside their glyphs — and the label stops being an input box
 * standing open on a resting row.
 *
 * WHAT DOES NOT COME OVER, also hers, with her reasons:
 *   · NO SHARE BAR. On two or three wallets of the same kind it measures nothing, and the question
 *     it answers is already in the uitwerking — "Samen 4,4% van je vermogen". A bar would say it
 *     twice.
 *   · NO AGEING PILL. There is no threshold for wallets and that is deliberate: six months on
 *     Investments and five per kind on Assets all measure how old a value YOU typed is, and nobody
 *     types a wallet's balance. What can go wrong here is a failed sync, which is a STATE and not an
 *     age. The error caveat does that work.
 *   · THE CHAIN IS A WORD, NOT A BADGE. Decided 16 September: no brands, the chain in mono. The
 *     badge was carrying a brand colour that no longer exists, and a frame around three letters is
 *     then only a frame. It takes the place the kind word has on the other two topics.
 *
 * AND THE SYNC TIME STAYS IN THE ROW, which took two corrections to settle. Panel 22 had said there
 * is no `last_synced_at`; there is — model, schema and client, and `crypto_service.py` writes it on
 * every successful sync. She had cited the superseded half of her own panel. Her ruling once the
 * field was measured: *"Op Beleggingen is een synctijd per rij negen keer hetzelfde goede nieuws;
 * bij wallets zijn het twee rijen en is de sync de hele relatie, want een handmatige waarde bestaat
 * niet."* The short time in the row, the full moment in the open row.
 */
function CryptoWalletRow({
  wallet,
  grouped = false,
  isOpen,
  onOpen,
  onClose,
}: {
  wallet: CryptoWallet;
  /** In a grouped list (her 35b, step 4) the group head says the chain, so the row does not. */
  grouped?: boolean;
  isOpen: boolean;
  onOpen: () => void;
  onClose: () => void;
}) {
  const t = useT();
  const update = useUpdateCryptoWallet();
  const del = useDeleteCryptoWallet();
  const create = useCreateCryptoWallet();
  const sync = useSyncCryptoWallet();
  const showUndo = useUndoToast();
  const [label, setLabel] = useState(wallet.label);

  const closeWithoutSaving = () => {
    setLabel(wallet.label);
    onClose();
  };

  const saveRow = () => {
    const trimmed = label.trim();
    if (trimmed && trimmed !== wallet.label) {
      update.mutate({ id: wallet.id, body: { label: trimmed } });
    }
    onClose();
  };

  const shortAddr = `${wallet.address.slice(0, 8)}\u2026${wallet.address.slice(-6)}`;

  /* HER "GESYNCT 06:15" IS A TIME, and a time on its own is only true today. A sync from last week
     rendered as "06:15" would be a small lie told confidently, so anything that is not today prints
     its date as well. `formatTimeOfDay` is the house formatter and gives her exact form.
     `last_synced_at` is naive UTC like every stamp column since #1799 (`syncedAt`), and "today" is
     the installation's day. */
  const syncedLabel = (() => {
    if (!wallet.last_synced_at) return null;
    const when = syncedAt(wallet.last_synced_at);
    if (Number.isNaN(when.getTime())) return null;
    const sameDay = instantIsoDate(when) === todayIso();
    return t("settings.crypto.syncedAt", {
      time: sameDay ? formatTimeOfDay(when) : formatDateTime(when),
    });
  })();

  // R14 — undo, not a dialog: a wallet is three fields the user still has (label, chain, address),
  // and the balance lives on-chain, so re-adding it and syncing restores the row exactly. Capture
  // it before the delete, because the list cache no longer holds it afterwards.
  const handleDelete = () => {
    const gone = { label: wallet.label, blockchain: wallet.blockchain, address: wallet.address };
    const wasOff = !wallet.is_active;
    del.mutate(wallet.id);
    showUndo({
      message: t("settings.crypto.walletRemoved", { label: gone.label }),
      /* A wallet that was off comes back off (#2825, INV-3): a create makes it active, and
         Balance would start looking at coins the reader had told it to stop looking at. Chained
         on the promises, not on `mutate`'s callbacks, which never run once this row has gone,
         and by the time Undo is clicked it has. */
      onUndo: () =>
        void create
          .mutateAsync(gone)
          .then((restored) =>
            wasOff
              ? update.mutateAsync({ id: restored.id, body: { is_active: false } })
              : sync.mutateAsync(restored.id),
          )
          .catch(() => undefined),
    });
  };

  if (!isOpen) {
    return (
      <button
        type="button"
        onClick={onOpen}
        aria-expanded={false}
        className="flex w-full items-center gap-4 p-5 text-left"
      >
        <span className="flex min-w-0 flex-1 flex-col gap-[3px]">
          <span
            className={cn(
              "truncate text-sm font-medium",
              /* A SWITCHED-OFF WALLET IS QUIET, NOT DISABLED — hers: dimmed means "this does
                nothing any more", not "you cannot reach this". The row still opens on a click,
                because that is where you turn it back on.

                THE WHOLE ROW SITS ON ONE TREAD, AND SHE CORRECTED HERSELF TWICE TO GET THERE. Her
                first drawing gave the name #8C8175 and the sub-lines #A29B8C. We reported that the
                second value is on no token. Measuring the first then showed it could not stand
                either: #8C8175 is `--c-text-subtle` and measures 3,50:1 on the card, under her own
                floor of 4,5 for text — it is a micro-label colour, not a name colour at 13px. So
                the row drops one tread to `--c-text-muted` (#6E6355, 5,40:1) and everything in it
                sits there: name, amount, address, coin. Her reason for flattening the hierarchy is
                the good one: *"Binnen een rij die niets meer doet hoeft geen orde te bestaan."*
                And the STATE is carried by the pill, not by the colour — the dimming must not help
                say "off", which is the double evidence she says she invents tokens for. */
              wallet.is_active ? "text-text-primary" : "text-text-muted",
            )}
          >
            {wallet.label}
          </span>
          <span className="flex min-w-0 items-center gap-2">
            {/* HER NEUTRAL WALLET MARK, drawn in the same round that took the chain badge out: the
              badge carried a brand colour that no longer exists, and a frame around three letters
              is then only a frame. */}
            <Wallet size={12} aria-hidden="true" className="shrink-0 text-text-subtle" />
            {grouped ? null : (
              <>
                <span className="label-micro shrink-0 font-mono">{wallet.blockchain}</span>
                <span aria-hidden="true" className="h-[9px] w-px shrink-0 bg-border" />
              </>
            )}
            <span
              className={cn(
                "truncate font-mono text-[11.5px]",
                wallet.is_active ? "text-text-subtle" : "text-text-muted",
              )}
            >
              {shortAddr}
            </span>
          </span>
        </span>
        <span className="flex flex-none flex-col items-end gap-[3px] text-right">
          <span
            className={cn(
              "num tabular whitespace-nowrap text-sm",
              wallet.is_active ? "text-text-primary" : "text-text-muted",
            )}
          >
            {formatEur(wallet.balance_base, "row")}
          </span>
          {/* Six decimals and the chain after it — her ruling of 16 September, and it is what the
            component already did: a coin balance is not money and does not round to two. Her reason
            for keeping it beside the euro rather than treating it as a second amount is worth the
            line: *"0,214000 BTC is niet een tweede bedrag — het is hetzelfde bedrag in een andere
            eenheid, dus het hoort bij het bedrag."* */}
          <span className="num tabular whitespace-nowrap text-[11.5px] text-text-muted">
            {wallet.balance_native.toFixed(6)} {wallet.blockchain}
          </span>
          {!wallet.is_active ? (
            /* THE "OFF" PILL STANDS WHERE THE OTHER ROWS PUT THEIR SYNC TIME, and the sync time
              drops here for the reason the row itself gives: a moment that will never change again
              is not a moment. Hers, 18 September. */
            <span className="label-micro rounded-round bg-bg-tint px-2.5 py-1 text-text-subtle">
              {t("settings.crypto.off")}
            </span>
          ) : wallet.last_error ? (
            /* A CAVEAT AND NOT A TOAST — hers: a wallet that did not update is standing on an old
              balance, and that stays true until it syncs. */
            <span
              className="flex items-center gap-1.5 text-[11.5px] text-expense"
              title={wallet.last_error}
            >
              <AlertCircle size={13} aria-hidden="true" />
              {t("settings.crypto.syncError")}
            </span>
          ) : syncedLabel ? (
            <span className="whitespace-nowrap text-[11.5px] text-text-subtle">{syncedLabel}</span>
          ) : null}
        </span>
      </button>
    );
  }

  return (
    <div className="bg-bg-elevated px-5 py-[14px]">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="truncate text-sm font-medium text-text-primary">{wallet.label}</p>
          <p className="mt-[3px] text-[11.5px] text-text-subtle">{t("common.openHint")}</p>
        </div>
        {/* WHERE THE ICON COLUMN WENT. Both actions carry words here, as on the other two topics. */}
        <div className="flex flex-none items-center gap-2">
          {/* THE ONE THING THE OPEN ROW IS FOR WHEN A WALLET IS OFF — her panel 8: *"De rij is
            niet uitgeschakeld maar stil; klikken opent hem gewoon, want daar zet je hem weer
            aan."* The row opened and there was nothing in it that could, though
            `CryptoWalletUpdate` has carried `is_active` all along. Only this direction: the help
            says in as many words that a wallet is not switched OFF from here — one you no longer
            want counted is deleted — so the control exists exactly where her sentence puts it. */}
          {!wallet.is_active && (
            <button
              type="button"
              onClick={() => update.mutate({ id: wallet.id, body: { is_active: true } })}
              disabled={update.isPending}
              className={cn("btn-ghost text-xs", update.isPending && "is-waiting")}
            >
              {t("settings.crypto.switchOn")}
            </button>
          )}
          <button
            type="button"
            onClick={() => sync.mutate(wallet.id)}
            disabled={sync.isPending}
            className={cn("btn-ghost text-xs", sync.isPending && "is-waiting")}
          >
            <RefreshCw size={14} />
            {t("settings.crypto.sync")}
          </button>
          <button
            type="button"
            onClick={handleDelete}
            className="btn-ghost text-xs text-text-expense hover:text-expense"
          >
            <Trash2 size={14} />
            {t("common.delete")}
          </button>
        </div>
      </div>

      <div className="mt-[14px] grid grid-cols-1 gap-x-4 gap-y-[14px] sm:grid-cols-4">
        <label className="space-y-1 sm:col-span-2">
          <p className="label-micro">{t("settings.crypto.labelPlaceholder")}</p>
          <input
            value={label}
            onChange={(e) => setLabel(e.target.value)}
            className="w-full rounded-pill border border-border-field bg-bg-field px-[11px] py-2 text-[13px] text-text-primary"
          />
        </label>
        {/* THE ADDRESS AND THE CHAIN ARE NOT EDITABLE and this is not an omission: `CryptoWalletUpdate`
          carries `label` and `is_active` only. A wallet IS its address — changing it would be a
          different wallet with the same history. It is shown, in full, because the open row is
          where you check it. */}
        <div className="space-y-1 sm:col-span-2">
          <p className="label-micro">{t("settings.crypto.addressPlaceholder")}</p>
          <p className="break-all font-mono text-[13px] text-text-secondary">{wallet.address}</p>
        </div>
        <div className="flex items-end justify-end gap-2 sm:col-span-4">
          <button type="button" onClick={closeWithoutSaving} className="btn-ghost text-xs">
            {t("settings.manualAccounts.cancel")}
          </button>
          <button
            type="button"
            onClick={saveRow}
            disabled={update.isPending}
            className={cn("btn-primary text-xs", update.isPending && "is-waiting")}
          >
            {t("common.save")}
          </button>
        </div>
      </div>

      {/* HER FULL MOMENT, in the row where you need it to decide whether to sync by hand. */}
      {wallet.last_synced_at ? (
        <p className="mt-[14px] text-[11.5px] text-text-subtle">
          {t("settings.crypto.lastSynced")}: {formatDateTime(syncedAt(wallet.last_synced_at))}
        </p>
      ) : null}
    </div>
  );
}

/**
 * WHEN BALANCE LAST LOOKED, written her way — relative up to and including yesterday, absolute
 * above it, and the time on both. It is a narrower ladder than R13's on purpose: R13 runs out to
 * seven days and prints the time only for today, which suits a row of dates. This sentence needs
 * the time in every case, because "yesterday" without it does not tell you whether to sync by hand.
 */
function momentOfLastLook(when: Date): string {
  // Days on the installation's calendar (#1799): both ends as its dates, counted at UTC noon.
  const noon = (iso: string) => Date.parse(`${iso}T12:00:00Z`);
  const days = Math.round((noon(todayIso()) - noon(instantIsoDate(when))) / 86_400_000);
  if (days < 0 || days > 1) return formatDateTime(when);
  return `${formatSmartDate(instantIsoDate(when))} ${formatTimeOfDay(when)}`;
}

/** A wallet's `last_synced_at`: naive UTC, like every stamp column (#1799). It was the local wall
 *  time until then; the wallet's next sync rewrites one from before. */
function syncedAt(stamp: string): Date {
  return new Date(utcStamp(stamp));
}

export function CryptoSection() {
  const t = useT();
  const { data: wallets } = useCryptoWallets();
  const { data: summary } = useDashboardSummary();
  const create = useCreateCryptoWallet();
  const syncAll = useSyncCryptoWallet();
  /* WHAT THE SYNC DID, said where the button is. The owner, 19 September 2026: "je ziet
     helemaal niks als je erop klikt". The request answers in under a second, so the shimmer on
     the button is gone before the eye reaches it, and a wallet that could not be reached keeps
     the same "Sync failed" caveat it had — nothing on the screen says the press was heard. The
     route answers 200 even when the chain did not, so the outcome is read off the wallet it
     returns (`last_error`), not off the status. */
  const [syncOutcome, setSyncOutcome] = useState<{ kind: "ok" | "error"; text: string } | null>(
    null,
  );
  async function syncEverything(list: CryptoWallet[]) {
    setSyncOutcome(null);
    const results = await Promise.allSettled(list.map((w) => syncAll.mutateAsync(w.id)));
    const failed = results.filter(
      (r) => r.status === "rejected" || (r.status === "fulfilled" && r.value.last_error),
    ).length;
    setSyncOutcome(
      failed === 0
        ? { kind: "ok", text: t("settings.crypto.syncedAll", { count: list.length }) }
        : {
            kind: "error",
            text: t("settings.crypto.syncedSome", { count: list.length - failed, failed }),
          },
    );
  }
  /* HER EMPTY SCREEN — answer 9 with panel 24: with nothing in the list the add form stands open,
     because on an empty topic the Add button is the only content the card has. It also puts the
     caveat about the address leaving the box in view without a click, which is where somebody
     decides whether to begin. The reader's own choice wins the moment it is made, and the Add
     button keeps toggling. `wallets` is undefined until the list has answered, so the form never
     flashes open on its way in. */
  const [formChoice, setFormChoice] = useState<boolean | null>(null);
  const showForm = formChoice ?? (wallets !== undefined && wallets.length === 0);
  const [form, setForm] = useState<{
    label: string;
    blockchain: CryptoBlockchain;
    address: string;
  }>({
    label: "",
    blockchain: "BTC",
    address: "",
  });
  const [formError, setFormError] = useState<string | null>(null);

  const submit = () => {
    const label = form.label.trim();
    const address = form.address.trim();
    if (!label || !address) return;
    setFormError(null);
    create.mutate(
      { label, blockchain: form.blockchain, address },
      {
        onSuccess: (created) => {
          // The wallet you just added stays at the top until you leave — see `useNewFirst`.
          rememberNewWallet(created?.id);
          setForm({ label: "", blockchain: "BTC", address: "" });
          // Closing after a save is the reader's choice from here on (answer 9).
          setFormChoice(false);
        },
        onError: (err) => {
          // The reader gets the translated sentence; the diagnostic stays for whoever has to
          // fix it. `err.message` is the backend's own English string (#646/#654).
          console.error("[crypto] add wallet failed", err);
          setFormError(t("settings.crypto.addError"));
        },
      },
    );
  };

  const { list, remember: rememberNewWallet } = useNewFirst(wallets ?? []);

  /* ONE ROW OPEN AT A TIME, and Escape closes it without saving — the two rules her step 6 carries
     over from panel 35. The open id lives here so that opening a second row closes the first by
     construction rather than by two components agreeing to. */
  const [openId, setOpenId] = useState<string | null>(null);
  useEffect(() => {
    if (openId == null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenId(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [openId]);
  const totalEur = list.some((w) => w.balance_base === null)
    ? null
    : list.reduce((sum, w) => sum + (w.balance_base ?? 0), 0);
  const stale = list.filter((w) => w.last_error).length;
  const staleOne = stale === 1 ? list.find((w) => w.last_error) : undefined;
  /* Naive UTC, like every stamp this screen reads — the same reader the quiet row uses. */
  const staleSince = staleOne?.last_synced_at
    ? momentOfLastLook(syncedAt(staleOne.last_synced_at))
    : null;
  const offCount = list.filter((w) => !w.is_active).length;

  /* HER SECOND BLOCK: "Balance kijkt niet meer" — one page-level notice, never a pill per row.
     Her reason: if the job falls over or the scheduler does not run, every wallet ages at the same
     moment, so it is ONE fact and belongs in one place. And the last sentence does the real work,
     because the confusing part is the absence: the error caveat covers "tried and failed", this
     covers "never tried". We measured the three ways that happens — the scheduled job failing
     before it reaches a wallet, an inactive wallet, and the scheduler not running at all — and
     only the first and third are a fault. A switched-off wallet is doing what it was asked.

     THE FIGURE IS THE OLDEST `last_synced_at` OF THE ACTIVE WALLETS, hers: an off wallet is not
     supposed to sync, so it cannot make the page look broken. `null` means it never synced at all,
     which is not the same statement and is left to the row. */
  const NOT_WATCHING_AFTER_HOURS = 36;
  const oldestActiveSync = (() => {
    const stamps = list
      .filter((w) => w.is_active && w.last_synced_at)
      .map((w) => syncedAt(w.last_synced_at as string).getTime())
      .filter((n) => !Number.isNaN(n));
    return stamps.length > 0 ? Math.min(...stamps) : null;
  })();
  /* READING THE CLOCK IS NOT A PURE THING TO DO WHILE RENDERING, and the lint is right twice over.
     `Date.now()` in the body makes the answer depend on WHEN React happened to re-render; and
     setting state synchronously inside an effect to work around that only trades one rule for
     another. So the clock is read ONCE, in a callback after mount, and everything below it is a
     plain derivation from that one number. `now` is null on the first paint, which is the honest
     state: nothing has been compared yet, so nothing is claimed. */
  const activeErrors = list.filter((w) => w.is_active && w.last_error).length;
  const [now, setNow] = useState<number | null>(null);
  useEffect(() => {
    const id = setTimeout(() => setNow(Date.now()), 0);
    return () => clearTimeout(id);
  }, []);
  const notWatching =
    now != null &&
    oldestActiveSync != null &&
    activeErrors === 0 &&
    now - oldestActiveSync > NOT_WATCHING_AFTER_HOURS * 60 * 60 * 1000;
  /* HER FIRST SENTENCE: what the wallets are as a share of everything owned. `net_worth` is
     `number | null` and the null means a rate for a held currency was WITHHELD — not zero — so a
     null or a non-positive total drops the sentence rather than printing a percentage that would
     be a guess. The division is on the displayed figure only; no amount is rounded. */
  const netWorth = summary?.net_worth ?? null;
  /* WHOLE PERCENT, her house rule D of 17 September: a share of your wealth moves with the
     exchange rate, and a digit after the comma promises a precision that is not there. Assets
     already rounded this way; this is the one that followed. */
  /* Net worth counts no switched-off wallet and the sum above keeps it (her ruling, below), so
     the share is of net worth WITH those coins (INV-3): over net worth alone a page of nothing but
     wallets read more than 100%. */
  const offValue = list
    .filter((w) => !w.is_active)
    .reduce((sum, w) => sum + (w.balance_base ?? 0), 0);
  const wealth = netWorth === null ? null : netWorth + offValue;
  const share =
    wealth !== null && wealth > 0 && totalEur !== null
      ? ((totalEur / wealth) * 100).toFixed(0)
      : null;

  /* HOW MANY WALLETS AND ON WHICH CHAINS — her panel 30, and NO "last updated" line, which is her
     own instruction and survives contact with the field: `last_synced_at` does exist per wallet,
     but a topic-level answer would have to pick the newest (which flatters a stale set) or the
     oldest (which is not when the topic was updated), and it is null on exactly the wallets a
     reader cares about — the ones that have never succeeded. The count and the chains are true
     whatever the rates are doing. */
  const chains = [...new Set(list.map((w) => w.blockchain))].sort().join(", ");

  /* HER 35b, STEP 4 — the same bar and the same rule as Investments, with the chain as the kind.
     Balances are in the base already (`balance_base`), and a wallet that is off still counts: the coins
     exist, Balance has only stopped looking at them — her ruling on the total, and the bar is the
     total divided. Groups only when they group: more wallets than chains, and two chains at least. */
  const otherLabel = useAllocationOtherLabel();
  const segments = allocationSegments(
    list.filter((w) => w.balance_base !== null),
    (w) => w.blockchain,
    (w) => w.balance_base ?? 0,
    (chain) => chain,
    otherLabel,
  );
  const chainKinds = [...new Set(list.map((w) => w.blockchain))];
  const grouped = chainKinds.length >= 2 && list.length > chainKinds.length;
  const groups = grouped
    ? chainKinds
        .map((chain) => {
          const rows = list.filter((w) => w.blockchain === chain);
          return {
            chain,
            rows,
            eur: rows.some((w) => w.balance_base === null)
              ? null
              : rows.reduce((sum, w) => sum + (w.balance_base ?? 0), 0),
            tone: segments.find((segment) => segment.key === chain)?.tone ?? ("neutral" as const),
          };
        })
        .sort((a, b) => (a.eur === null ? 1 : b.eur === null ? -1 : b.eur - a.eur))
    : [];
  useSettingsTopicState(
    list.length === 0
      ? null
      : {
          badge: stale > 0 ? t("settings.crypto.syncError") : undefined,
          tone: stale > 0 ? "error" : undefined,
          line: t("settings.crypto.stateWallets", { count: list.length, chains }),
        },
  );

  return (
    <SectionCard
      help={<SettingsHelp topic="crypto" />}
      bare
      icon={Database}
      title={t("settings.crypto.title")}
      description={t("settings.crypto.description")}
      /* Still the toggle it was — it now records the reader's choice, which is what overrides
        the empty topic's open form (answer 9). */
      action={
        <button onClick={() => setFormChoice(!showForm)} className="btn-ghost text-xs">
          {/* Her house rule B of 17 September: a settings button row carries words. */}
          {t("settings.crypto.add")}
        </button>
      }
    >
      <div className="space-y-4">
        {/* HER FIRST CARD: the wallets, one row each, hairlines between. It used to be one card
          holding the list, the add form and the total together, so the thing you own, the thing
          you are typing and the thing it adds up to were all the same object. */}
        {/* Soft inside the card — her house rule E of 17 September. */}
        <section className="card divide-y divide-border-soft overflow-hidden p-0">
          <SettingsIntroBand divided />
          {/* HER BAR — under the head band, above the list; the card's own hairline divides it. */}
          {segments.length > 0 ? (
            <div className="px-5 pb-4 pt-[18px]">
              <AllocationBar segments={segments} />
            </div>
          ) : null}
          {list.length === 0 ? (
            <p className="p-5 text-sm text-text-muted">{t("settings.crypto.empty")}</p>
          ) : grouped ? (
            groups.map((group) => (
              <div
                key={group.chain}
                data-holding-group={group.chain}
                className="divide-y divide-border-soft"
              >
                <div className="px-5">
                  <AllocationGroupHead
                    label={group.chain}
                    tone={group.tone}
                    amount={<span className="num">{formatEur(group.eur, "row")}</span>}
                  />
                </div>
                {group.rows.map((w) => (
                  <CryptoWalletRow
                    key={w.id}
                    wallet={w}
                    grouped
                    isOpen={openId === w.id}
                    onOpen={() => setOpenId(w.id)}
                    onClose={() => setOpenId(null)}
                  />
                ))}
              </div>
            ))
          ) : (
            list.map((w) => (
              <CryptoWalletRow
                key={w.id}
                wallet={w}
                isOpen={openId === w.id}
                onOpen={() => setOpenId(w.id)}
                onClose={() => setOpenId(null)}
              />
            ))
          )}
        </section>

        {showForm && (
          /* HER SECOND CARD, and it is a card rather than a tinted box inside the first one: it
            carries the same 27px mark every other head in the app has, its three fields sit on
            one row, and its two buttons are its own. */
          <section className="card">
            <RevealOnMount />
            <div className="flex items-center gap-[10px]">
              <CardTile icon={Plus} />
              <p className="font-serif text-[17px] leading-[1.2] text-text-primary">
                {t("settings.crypto.add")}
              </p>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-3">
              <input
                placeholder={t("settings.crypto.labelPlaceholder")}
                aria-label={t("settings.crypto.labelPlaceholder")}
                value={form.label}
                onChange={(e) => setForm({ ...form, label: e.target.value })}
                className="rounded-input border border-border bg-bg-surface px-3 py-2 text-sm focus:border-brand focus:outline-none"
              />
              <Select
                value={form.blockchain}
                onValueChange={(value) =>
                  setForm({ ...form, blockchain: value as CryptoBlockchain })
                }
              >
                <SelectTrigger
                  className="h-[38px] w-full bg-bg-surface text-sm"
                  aria-label={t("settings.crypto.title")}
                >
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="BTC">{t("settings.crypto.blockchainBtc")}</SelectItem>
                  <SelectItem value="ETH">{t("settings.crypto.blockchainEth")}</SelectItem>
                </SelectContent>
              </Select>
              <input
                placeholder={t("settings.crypto.addressPlaceholder")}
                aria-label={t("settings.crypto.addressPlaceholder")}
                value={form.address}
                onChange={(e) => setForm({ ...form, address: e.target.value })}
                className="rounded-input border border-border bg-bg-surface px-3 py-2 font-mono text-sm focus:border-brand focus:outline-none"
              />
            </div>

            {/* SAID AT THE MOMENT OF TYPING, before saving (#554). The address is what the price
              lookup is keyed on, so it goes out with the request — that is how the feature works
              and it is not a defect. But it is the one permanent identifier of the operator's that
              leaves the box, and a reader deciding whether to paste it in is the reader who needs
              to know. The manual said it and the screen did not, which is the pattern #550
              replaces. */}
            {/* HER BAND, not a muted line: she puts this on --c-warn-soft with the warn ink and
              an alert glyph, because it is the one permanent identifier of the operator's that
              leaves the box and the reader is deciding right now whether to paste it in. The
              sentence and its help link stay exactly as `CardCaveat` writes them — that component
              serves three other known limits and is not restyled for this one. */}
            <div className="mt-3 flex items-start gap-2.5 rounded-input border border-border bg-warn-soft p-3 text-warn">
              <AlertCircle size={13} aria-hidden="true" className="mt-px shrink-0" />
              <CardCaveat limit="walletAddressLeavesTheBox" />
            </div>
            {formError && <p className="mt-2 text-xs text-danger">{formError}</p>}

            <div className="mt-4 flex justify-end gap-2">
              {/* Records the choice, so it shuts the form an empty topic opened too (answer 9). */}
              <button
                onClick={() => {
                  setFormChoice(false);
                  setFormError(null);
                }}
                className="btn-ghost text-xs"
              >
                {t("settings.manualAccounts.cancel")}
              </button>
              <button
                onClick={submit}
                disabled={create.isPending}
                className={cn("btn-primary text-xs", create.isPending && "is-waiting")}
              >
                {/* Her 73 (house rule B): a settings button row carries no icon — the diskette
                    in her own panel 29 was a slip and is out of the drawing. */}
                {t("settings.crypto.create")}
              </button>
            </div>
          </section>
        )}

        {list.length > 0 && (
          /* HER THIRD CARD: what the wallets ADD UP TO, in the shape every other topic uses for
            its finding. It was a bold "Total value" row at the foot of the list, which reads as
            one more row rather than as the answer the rows produce. The stale note rides with it
            because the total is built out of a balance that did not update. */
          <SettingsWorking
            /* `num tabular` on the figure itself: `SettingsWorking`'s answer is set in the
              serif and has never carried an amount before — every other topic's answer is words
              ("4x a day", "The same list"). Instrument Sans has proportional digits, so an
              unprotected total really does shift as it changes. check-amount-tabular caught it. */
            answer={<span className="num tabular">{formatEur(totalEur, "sum")}</span>}
            control={
              <div className="flex items-center justify-between gap-4">
                <p className="label-micro">{t("settings.workingTitle")}</p>
                {/* HER PILL: sync every wallet, not one. The API has only a per-wallet route
                  (`lib/api.ts`), so this fires one per wallet rather than inventing a bulk
                  endpoint — that would be a backend change on a STOP path. */}
                <button
                  type="button"
                  onClick={() => void syncEverything(list.filter((w) => w.is_active))}
                  disabled={syncAll.isPending}
                  className={cn("btn-ghost shrink-0 text-xs", syncAll.isPending && "is-waiting")}
                >
                  {/* Rule B: no mark — the waiting is the shimmering ground. */}
                  {t("settings.crypto.sync")}
                </button>
              </div>
            }
          >
            {/* A SUM THAT INCLUDES A QUIET ROW HAS TO SAY SO — hers, and it is why the figure did
              not change when the off row arrived: *"Het bedrag weghalen zou je vermogen kleiner
              maken dan het is."* The coins still exist; Balance has only stopped looking at them. */}
            {share
              ? `${t(
                  offCount > 0
                    ? "settings.crypto.shareOfWealthWithOff"
                    : "settings.crypto.shareOfWealth",
                  { pct: share },
                )} `
              : null}
            {/* AND WHEN THAT WAS, her panel 8: "met het laatst bekende saldo en wanneer dat was
              (balance_eur + last_synced_at)". A balance that is standing still is a lasting
              reservation against your net worth, and how old it is decides how much of one. Only
              in the singular: with two stale wallets the dates differ and one of them would be a
              claim about the other. `last_synced_at` is written naive UTC, like every stamp on
              this screen, so it goes through the same reader. */}
            {stale === 1 && staleSince
              ? t("settings.crypto.staleNoteSince", { date: staleSince })
              : stale > 0
                ? t("settings.crypto.staleNote", { count: stale })
                : null}
          </SettingsWorking>
        )}

        {syncOutcome ? <Toast kind={syncOutcome.kind}>{syncOutcome.text}</Toast> : null}

        {notWatching ? (
          /* HER SECOND BLOCK, drawn 18 September. It is not a variant of the error caveat above —
            it is its opposite, and the last sentence is the whole point: the caveat covers "tried
            and failed", this covers "never tried". Without it the reader goes looking for an error
            that is not there.

            THE THRESHOLD IS OURS AND SHE HAS NOT SEEN IT. Her drawing says "gisteren 06:15" and
            gives no number, so this waits 36 hours — past a missed daily run, short of two. It is
            in the letter back to her as the one value in this block we chose. */
          <SettingsWorking
            tone="warn"
            answer={t("settings.crypto.notWatchingTitle")}
            control={
              <div className="flex items-center justify-between gap-4">
                <p className="label-micro">{t("settings.workingTitle")}</p>
                <button
                  type="button"
                  onClick={() => void syncEverything(list.filter((w) => w.is_active))}
                  disabled={syncAll.isPending}
                  className={cn("btn-ghost shrink-0 text-xs", syncAll.isPending && "is-waiting")}
                >
                  {t("settings.crypto.syncNow")}
                </button>
              </div>
            }
          >
            {t("settings.crypto.notWatchingBody", {
              /* HER RULE FOR THIS ONE SENTENCE, and it follows from our threshold rather than from
                R13. At 36 hours the oldest moment can be from before yesterday, and then "gisteren
                06:15" is simply false. So: relative up to and including yesterday, absolute above
                it — and the time on both, because the time is what makes the sentence useful.
                `formatSmartDate` carries R13's ladder out to seven days and prints the time only
                for today, so this narrows it here rather than moving a rung everything else
                stands on. */
              moment: momentOfLastLook(new Date(oldestActiveSync as number)),
            })}
          </SettingsWorking>
        ) : null}
      </div>
    </SectionCard>
  );
}
