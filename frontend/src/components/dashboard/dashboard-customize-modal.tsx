"use client";

import { ChevronsUpDown, RotateCcw, X } from "lucide-react";
import { DialogShell } from "@/components/ui/dialog-shell";
import { ToggleTrack } from "@/components/ui/toggle";
import { cn } from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { useCurrencyExposure } from "@/hooks/use-api";
import { useInvestments } from "@/hooks/queries/investments";
import type { CardId, DashboardConfig } from "@/hooks/use-dashboard-config";
import { ALL_CARDS, ALWAYS_FULL, MASONRY_CARDS } from "@/hooks/use-dashboard-config";
import { stroke16 } from "@/lib/icon-stroke";
import { useCardLabels } from "@/hooks/use-card-labels";

interface Props {
  open: boolean;
  config: DashboardConfig;
  onSetVisible: (id: CardId, visible: boolean) => void;
  onSetCompact: (id: CardId, compact: boolean) => void;
  /** The ground's curve, which is not a card and is the only other thing this dialog decides. */
  onSetGround: (on: boolean) => void;
  /** Whether the board still stands as it was delivered — K9 hangs the reset button on it. */
  isDefault: boolean;
  onReset: () => void;
  onClose: () => void;
}

const FIXED_CARDS = ALL_CARDS.filter((id) => !MASONRY_CARDS.includes(id));

/**
 * "Customise cards" — v3.5 componenten §4.
 *
 * The delivery measured this one against the dashboard it sits on and found five things out of
 * proportion, all in the same direction: too big. 1000px wide (77% of a 1300px canvas) with 14px
 * row labels, 34px icon buttons at radius 10, 24-viewBox icons at stroke 1.6, and a 44x24 switch
 * — against a dashboard whose UI text is 11–13.5px, whose icon buttons are 26–29px round, and
 * whose radii come from 14 / 9 / 3. It read as oversized before anyone had a number for it.
 *
 * What it is now: 720px (55%), a tinted head band with the title in the serif at 20px and one
 * reading line under it, two columns split by a 1px rule, 42px switch rows at radius --r3, and
 * 27px round icon buttons carrying 13px icons at stroke 1.4.
 *
 * The column used to be headed "Reorder cards" while the subtitle said the same words; the head
 * now says what the modal DOES and the column says what its cards are — **freely arrangeable**.
 */
export function DashboardCustomizeModal({
  open,
  config,
  onSetVisible,
  onSetCompact,
  onSetGround,
  isDefault,
  onReset,
  onClose,
}: Props) {
  const t = useT();
  /**
   * The currency card self-hides when every account is in the installation's base — and her spec
   * says this modal is exactly where that gets EXPLAINED: "the cards modal does show it, greyed
   * out, with one line: appears as soon as you have an account in a foreign currency — otherwise it
   * looks like a bug." Dropping the row entirely left the reader with a card that is simply missing
   * and no way to find out why.
   *
   * The card's own filter, word for word (#1849): this read `!== "EUR"` after the card stopped,
   * so a dollar household on a dollar base had no card and an active switch here with no reason.
   */
  const { data: exposure } = useCurrencyExposure();
  const hasForeign = (exposure ?? []).some((row) => row.currency !== row.base_currency);
  // Show the masonry cards in their current column reading order; arranging happens by dragging on
  // the dashboard itself, so this list reflects the layout but has no drag of its own.
  const masonryOrder = config.columns.flat();
  /* Beleggingen hides itself for the same reason and had no entry, so switching it ON in this
     modal did nothing and said nothing — which reads as a broken switch. Its own component says
     "one of two cards that hide themselves"; this map knew about one of the two. */
  const { data: investments } = useInvestments();
  const hasInvestments = (investments ?? []).length > 0;
  const dormant: Partial<Record<string, string>> = {
    ...(hasForeign ? {} : { currency: t("dashboard.customize.dormantCurrency") }),
    ...(hasInvestments ? {} : { investments: t("dashboard.customize.dormantInvestments") }),
  };

  const cardLabels = useCardLabels();

  const visibleCount = (ids: CardId[]) => ids.filter((id) => !config.hidden.includes(id)).length;

  if (!open) return null;

  /* Through the shell as of her v4.28: the scrim, the blur, --z-overlay, the ground, the shadow,
     Escape, the focus trap and the portal all come from there now, and this file kept its own
     copy of every one of them. The width is a NAMED variant -- `cards`, her 720 -- because 4b
     forbids a loose panelClassName and this is the first dialog that needs a size of its own. */
  return (
    <DialogShell onClose={onClose} ariaLabel={t("dashboard.customize.title")} size="cards">
      <div className="flex flex-shrink-0 items-start justify-between gap-5 border-b border-border-soft bg-bg-tint px-[26px] pb-[17px] pt-[20px]">
        <div className="flex flex-col gap-[3px]">
          {/* 20px, not 23. Her modal head sits one rung below the card answer — measured on her own
                    drawing, 20/600/-0.2, and the tracking follows the size because it is em-based. */}
          <h2 className="font-serif text-[19px] leading-[1.2] text-text-primary [font-weight:var(--num-weight)] [letter-spacing:var(--num-tracking)]">
            {t("dashboard.customize.title")}
          </h2>
          <p className="text-[11.5px] leading-[1.5] text-text-secondary">
            {t("dashboard.customize.subtitle")}
          </p>
        </div>
        <div className="flex flex-shrink-0 gap-[7px]">
          {/* K9 · only when there is something to restore. A button that does nothing is not a
            button, and this one sits beside Close where a stray press is cheap to make. */}
          {!isDefault && (
            <button
              type="button"
              onClick={onReset}
              title={t("dashboard.customize.reset")}
              aria-label={t("dashboard.customize.reset")}
              className="grid h-[27px] w-[27px] place-items-center rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
            >
              <RotateCcw size={13} strokeWidth={stroke16(1.3)} />
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            title={t("common.close")}
            aria-label={t("common.close")}
            className="grid h-[27px] w-[27px] place-items-center rounded-full border border-[color:var(--ctl-line)] bg-ctl-bg text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
          >
            <X size={13} strokeWidth={stroke16(1.3)} />
          </button>
        </div>
      </div>

      {/* Two columns and the 1px rule between them. On a phone the grid collapses to one
                column and the rule has nothing to separate, so it goes. */}
      <div className="grid min-h-0 flex-1 grid-cols-1 gap-[26px] overflow-y-auto px-[26px] pb-[24px] pt-[20px] sm:grid-cols-[1fr_1px_1fr]">
        <CardColumn
          label={t("dashboard.customize.fixedSection")}
          count={t("dashboard.customize.countOf", {
            shown: visibleCount(FIXED_CARDS),
            total: FIXED_CARDS.length,
          })}
          description={t("dashboard.customize.fixedHint")}
          ids={FIXED_CARDS}
          labels={cardLabels}
          hidden={config.hidden}
          onSetVisible={onSetVisible}
          labelHide={t("dashboard.customize.actionHide")}
          labelShow={t("dashboard.customize.actionShow")}
          compact={config.compact}
          onSetCompact={onSetCompact}
          labelFull={t("dashboard.customize.sizeFull")}
          labelCompact={t("dashboard.customize.sizeCompact")}
          labelAlwaysFull={t("dashboard.customize.alwaysFull")}
          labelSizeToFull={(name) => t("dashboard.customize.sizeToFull", { name })}
          labelSizeToCompact={(name) => t("dashboard.customize.sizeToCompact", { name })}
        />
        <div className="hidden bg-border-soft sm:block" />
        <CardColumn
          label={t("dashboard.customize.freeSection")}
          count={t("dashboard.customize.countOf", {
            shown: visibleCount(masonryOrder),
            total: masonryOrder.length,
          })}
          description={t("dashboard.customize.dragHint")}
          ids={masonryOrder}
          dormant={dormant}
          labels={cardLabels}
          hidden={config.hidden}
          onSetVisible={onSetVisible}
          labelHide={t("dashboard.customize.actionHide")}
          labelShow={t("dashboard.customize.actionShow")}
          compact={config.compact}
          onSetCompact={onSetCompact}
          labelFull={t("dashboard.customize.sizeFull")}
          labelCompact={t("dashboard.customize.sizeCompact")}
          labelAlwaysFull={t("dashboard.customize.alwaysFull")}
          labelSizeToFull={(name) => t("dashboard.customize.sizeToFull", { name })}
          labelSizeToCompact={(name) => t("dashboard.customize.sizeToCompact", { name })}
        />
      </div>

      {/* THE GROUND IS NOT A CARD, so it belongs in neither column — but it is the other thing
          this dialog decides, and the reader who wants a plainer board is the reader who wants a
          plainer page. It gets a band of its own under the rule, at the same 42px row height and
          with the same whole-row switch as every card above it. */}
      <div className="border-t border-border-soft px-[26px] py-[14px]">
        <button
          type="button"
          role="switch"
          aria-checked={config.ground}
          onClick={() => onSetGround(!config.ground)}
          className={cn(
            "flex min-h-[42px] w-full items-center gap-[11px] text-left transition-opacity",
            !config.ground && "opacity-50",
          )}
        >
          <span className="flex min-w-0 flex-col gap-[2px]">
            <span className="text-[13px] leading-[16px] text-text-primary">
              {t("dashboard.customize.ground")}
            </span>
            <span className="text-[10.5px] leading-[14px] text-text-secondary">
              {t("dashboard.customize.groundHint")}
            </span>
          </span>
          <span className="ml-auto flex-shrink-0 px-[2px] py-[4px]">
            <ToggleTrack checked={config.ground} />
          </span>
        </button>
      </div>
    </DialogShell>
  );
}

function CardColumn({
  label,
  count,
  description,
  ids,
  labels,
  hidden,
  onSetVisible,
  compact,
  onSetCompact,
  labelHide,
  labelShow,
  labelFull,
  labelCompact,
  labelAlwaysFull,
  labelSizeToFull,
  labelSizeToCompact,
  dormant,
}: {
  label: string;
  count: string;
  description: string;
  ids: CardId[];
  labels: Record<CardId, string>;
  hidden: CardId[];
  onSetVisible: (id: CardId, visible: boolean) => void;
  compact: CardId[];
  onSetCompact: (id: CardId, compact: boolean) => void;
  labelHide: string;
  labelShow: string;
  labelFull: string;
  labelCompact: string;
  labelAlwaysFull: string;
  labelSizeToFull: (name: string) => string;
  labelSizeToCompact: (name: string) => string;
  /** Cards that cannot appear yet, mapped to the one line saying why. */
  dormant?: Partial<Record<string, string>>;
}) {
  return (
    <section className="flex min-w-0 flex-col gap-[12px]">
      <div className="flex flex-col gap-[6px]">
        <div className="flex items-baseline justify-between gap-[10px]">
          <span className="label-micro">{label}</span>
          <span className="flex-shrink-0 text-[10.5px] tabular-nums text-text-secondary">
            {count}
          </span>
        </div>
        <p className="text-[11.5px] leading-[1.55] text-text-secondary">{description}</p>
      </div>
      <div className="flex flex-col">
        {ids.map((id) => {
          const visible = !hidden.includes(id);
          const sleeping = dormant?.[id];
          const canCompact = !ALWAYS_FULL.includes(id);
          const isCompact = compact.includes(id);
          return (
            // The whole ROW is the switch, as in her markup — a 36px pill at the end of a
            // 300px row is a needlessly small thing to have to hit.
            <div
              key={id}
              /* K5 · her row: 42 minimum, 11 between the three things in it, and an OFF row at
                half opacity as a whole — not a paler label. Off is the row's state, so the row
                carries it; recolouring only the text leaves the switch shouting from a row that
                is meant to have stepped back. */
              className={cn(
                "flex min-h-[42px] w-full items-center gap-[11px] border-b border-border-soft transition-opacity",
                !visible && "opacity-50",
              )}
            >
              {/* The row is still the visibility switch — a 36px pill at the end of a 300px row
                is a needlessly small thing to have to hit. */}
              <button
                type="button"
                aria-hidden
                tabIndex={-1}
                onClick={() => onSetVisible(id, !visible)}
                /* The NAME still switches the card — the 36px pill at the end of a 300px row is a
                  needlessly small thing to have to hit — but the row is no longer one control:
                  the size button sits inside it, and a button inside a button is not markup. So
                  the switch is its own element at the end, this one is a convenience for the
                  pointer, and the keyboard and a screen reader meet exactly one switch per row.
                  px-[4px] on the BUTTON and not on the row around it. Her row is one element
                   carrying padding 10px 4px, so the hover ground reaches the row's edge and the
                   label sits 4px inside it. With the inset on the wrapper the ground stopped
                   where the label starts and touched it on both sides -- the same geometry,
                   4px of air less. */
                className="flex min-w-0 flex-1 items-center justify-between gap-[11px] rounded-[3px] px-[4px] py-[9px] text-left transition-colors hover:bg-ctl-bg-hover"
              >
                <span
                  className={cn(
                    /* 12.5px, hers — the same step below the app's scale her account menu takes.
                       Both are dense lists of names in an overlay, and both sit at 12.5 in her
                       files. (Her modal's COLOURS are void: that file predates the warm switch
                       and she has disowned it — R22 puts colour in the tokens, always.) */
                    // 12.5, her K5 — and it overrides the G3 rounding that took these three names
                    // to 13: this row now carries a name, a size button and a switch in 42px, and
                    // she measured the label at that width against those two.
                    "min-w-0 truncate text-[13px]",
                    sleeping ? "text-text-muted" : "text-text-primary",
                  )}
                >
                  {labels[id]}
                  {/* A card that cannot appear yet says WHY, right here — greyed out with one
                    line, so its absence from the board reads as a condition rather than a fault. */}
                  {sleeping && (
                    <span className="ml-[8px] text-[11.5px] text-text-subtle">{sleeping}</span>
                  )}
                </span>
              </button>
              {/* K1/K2 · the size, between the name and the switch. ONE button that says the
                current size and swaps it — two pills per row would be eighteen controls in one
                dialog. A card that cannot be halved shows the words instead, in the same place:
                the place stays filled, so the column does not read as crooked and nobody hunts
                for a control that was never there. */}
              {canCompact ? (
                <button
                  type="button"
                  onClick={() => onSetCompact(id, !isCompact)}
                  aria-label={
                    isCompact ? labelSizeToFull(labels[id]) : labelSizeToCompact(labels[id])
                  }
                  className="flex flex-shrink-0 items-center gap-[5px] rounded-full border border-border bg-bg-surface px-[9px] py-[3px] text-[10.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover hover:text-text-primary"
                >
                  {isCompact ? labelCompact : labelFull}
                  <ChevronsUpDown
                    size={9}
                    strokeWidth={1.6}
                    aria-hidden
                    className="text-text-muted"
                  />
                </button>
              ) : (
                <span className="flex-shrink-0 whitespace-nowrap text-[10.5px] text-text-muted">
                  {labelAlwaysFull}
                </span>
              )}
              <button
                type="button"
                role="switch"
                aria-checked={visible}
                aria-label={`${labels[id]} ${visible ? labelHide : labelShow}`}
                onClick={() => onSetVisible(id, !visible)}
                className="flex-shrink-0 rounded-full px-[2px] py-[4px]"
              >
                <ToggleTrack checked={visible} />
              </button>
            </div>
          );
        })}
      </div>
    </section>
  );
}
