"use client";

import { useEffect, useId, useState } from "react";
import { AlertCircle, Landmark, Plus } from "lucide-react";
import {
  useCreateInvestment,
  useCreateManualAsset,
  useInvestments,
  useInvestmentSummary,
  useManualAssets,
  useManualAssetSummary,
} from "@/hooks/use-api";
import { useDashboardSummary } from "@/hooks/queries/dashboard";
import { CardCaveat, CardUnconverted } from "@/components/dashboard/card-states";
import { ErrorState } from "@/components/dashboard/error-state";
import { CardTile } from "@/components/ui/card-header";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";
import { MoneyInput } from "@/components/ui/money-input";
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { parseMoney } from "@/lib/money-input";
import { sumAmounts } from "@/lib/money";
import { getBaseCurrency } from "@/lib/installation-region";
import type { Investment, InvestmentKind, ManualAsset, ManualAssetKind } from "@/lib/types";
import { cn, formatDate, formatEur } from "@/lib/utils";
import {
  AllocationBar,
  AllocationGroupHead,
  allocationSegments,
  useAllocationOtherLabel,
} from "../allocation-bar";
import { RevealOnMount } from "../reveal-on-mount";
import { SectionCard, SettingsIntroBand } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingsHelp } from "../settings-help";
import { SettingsWorking } from "../settings-working";
import { useNewFirst } from "../use-new-first";
import {
  AGING_MONTHS,
  ASSET_KINDS,
  KindOptions,
  LIABILITY_KINDS,
  ManualAssetRow,
  ageLabel,
  wholeMonthsSince,
} from "./assets";
import { IncomeStep } from "./income-step";
import {
  INVESTMENT_KINDS,
  InvestmentRow,
  noticeAlreadyShown,
  rememberNotice,
  staleMonths,
} from "./investments";

/** The id the one list carries: the place an old `#investments` names (`placeForLegacyAnchor`). */
const INVESTMENTS_PLACE = "investments";

/** Every kind the asset namespace has a word for, so a kind can find its own label. */
const ASSET_SIDE: string[] = [...ASSET_KINDS, ...LIABILITY_KINDS];

/**
 * ONE ROW OF THE ONE LIST: a thing you own or owe, from whichever of the two lists the backend
 * keeps it in. The two resources stay two (a holding has units, a purchase price, snapshots and a
 * pension block; an asset has valuations and a debt side), so each row keeps its own detail form
 * and its own writes — only the page around them is one.
 *
 * THE ID IS PREFIXED because the two tables number their rows independently, and the open row,
 * the new-first hoist and React's keys all need one id space.
 */
type Item = { id: string; asset: ManualAsset } | { id: string; investment: Investment };

/** The record under a row: both carry a name, a value and the currency it is in. */
function heldOf(item: Item): ManualAsset | Investment {
  return "asset" in item ? item.asset : item.investment;
}

/** An item's value in the base, converted on the server (#1850); null when withheld. */
function baseOf(item: Item): number | null {
  return heldOf(item).value_base;
}

/** A debt is stored positive and subtracted; `is_liability` is the server's own flag. */
function isOwed(item: Item): boolean {
  return "asset" in item && item.asset.is_liability;
}

/** The same question asked of a kind, for the bar and the group heads. */
function isOwedKind(kind: string): boolean {
  return (LIABILITY_KINDS as string[]).includes(kind);
}

/**
 * THE KIND THE BAR AND THE GROUPS SORT UNDER, and real estate is one kind there (#1820): a holding
 * entered as real estate keeps its kind and its row names it, but on this page a house is
 * Property, so the flat stands under the Property head, not beside it as a second word for it.
 */
function pageKind(kind: string): string {
  return kind === "real_estate" ? "property" : kind;
}

function kindOf(item: Item): string {
  return "asset" in item ? item.asset.kind : pageKind(item.investment.kind);
}

/**
 * HOW FAR BEHIND A ROW'S VALUE IS, in whole months, or null while it is current — each list's own
 * rule, unchanged. An asset is judged by the date its newest valuation applies to, against her
 * threshold for its kind (panel 22); a holding by the day its value was last written, against six
 * months (her ruling of 16 September). Months, never money.
 *
 * `latest_as_of` is the date an asset's value applies to, which is the only figure that can say
 * how old it is — its `last_valued` is stamped with today on every write whatever the observation
 * says. It rides along with the list read model, so nothing here fetches. A holding has no dated
 * observation in its read model, and since #557 nobody but the reader writes its value, so its
 * `last_valued` IS the day the figure was typed.
 */
function monthsBehind(item: Item): number | null {
  if ("asset" in item) {
    const { latest_as_of: asOf, kind } = item.asset;
    const months = asOf ? wholeMonthsSince(asOf) : null;
    return months !== null && months >= AGING_MONTHS[kind] ? months : null;
  }
  return staleMonths(item.investment.last_valued);
}

type Kind = ManualAssetKind | InvestmentKind;

function isInvestmentKind(kind: Kind): kind is InvestmentKind {
  return (INVESTMENT_KINDS as Kind[]).includes(kind);
}

/**
 * ASSETS & LIABILITIES: ONE LIST FOR EVERYTHING YOU OWN AND OWE — the owner, 1 October 2026
 * (#1820, reopened). Investments left the menu on 30 September and its list came to this page,
 * but as a second section under the assets, each with its own band, Add, figure and bar — so the
 * page said two totals and neither was the whole. Now there is one band, one Add with the kind as
 * the choice, one figure and one bar, over the house, the car, the holdings and the mortgage alike.
 *
 * NO NEW SHAPE. Everything here is what the two lists already drew — the band, the bar, the read
 * rows and their open forms, the dotted box, the add card, the working blocks — put around one
 * list instead of two. Where the two differed at page level, the asset list's form is the one
 * kept, because it already held both directions of money in one column; each row keeps its own.
 */
export function AssetsTopicSection() {
  const t = useT();
  const { data: assets, isError: assetsFailed, refetch: refetchAssets } = useManualAssets();
  const {
    data: investments,
    isError: investmentsFailed,
    refetch: refetchInvestments,
  } = useInvestments();
  // Straight at the dashboard query and not through the `use-api` barrel, exactly as Crypto's
  // uitwerking reads it: the barrel is what the tests of this page replace wholesale, so the
  // share sentence would take those down with it for a figure it is allowed to do without.
  const { data: summary } = useDashboardSummary();
  const createAsset = useCreateManualAsset();
  const createInvestment = useCreateInvestment();
  /* HER EMPTY SCREEN — answer 9 with panel 24: with nothing in the list the add form stands open,
     because on an empty topic the Add button is the only content the card has. The kind picker is
     then also the explanation of the model, which is what that panel asked for. The reader's own
     choice wins the moment it is made, and the Add button keeps toggling exactly as it did.
     Both lists are undefined until they have answered, so the form never flashes open on its way
     in — and it waits for both, or an empty asset list would open it over a page of holdings. */
  const [formChoice, setFormChoice] = useState<boolean | null>(null);
  /* THE DEBT JUST SAVED, while its step may still ask about the money it brought in (#604). */
  const [stepFor, setStepFor] = useState<{ id: string; amount: number; currency: string } | null>(
    null,
  );
  /* EVERYTHING THAT SPEAKS FOR THE WHOLE LIST WAITS FOR BOTH TOO (#1820, the skeptics' finding).
     The figure, the counts, the shares, the bar, the groups, the empty sentence and both working
     blocks are statements about both lists, and drawn from whichever answered first they said a
     net without the holdings, or "nothing yet" over holdings still on their way, as if it were the
     whole. Until both are in, the rows that did arrive stand — each is true on its own — and the
     list says it is still loading; a read that FAILED says so, in the words a card uses for that,
     rather than leaving a figure that silently does without the list it could not read.
     A LIST ALREADY READ KEEPS ITS LAST ANSWER when a later read fails — the persisted query cache
     included — and says nothing: the figure then counts what that list last said rather than
     leaving it out, and that is the rule every settings read follows (`isError && !data`, as
     `enable-banking` and `simplefin` do), not the dashboard cards' stale fallback. */
  const listsIn = assets !== undefined && investments !== undefined;
  const assetsReadFailed = assets === undefined && assetsFailed;
  const investmentsReadFailed = investments === undefined && investmentsFailed;
  const showForm = formChoice ?? (listsIn && assets.length + investments.length === 0);
  const [firstValueNotice, setFirstValueNotice] = useState<string | null>(null);
  const [form, setForm] = useState<{ name: string; kind: Kind; current_value: string }>({
    name: "",
    kind: "property",
    current_value: "",
  });
  const [valueRefused, setValueRefused] = useState(false);
  const valueRefusalId = useId();

  const { list, remember } = useNewFirst<Item>([
    ...(assets ?? []).map((asset) => ({ id: `asset:${asset.id}`, asset })),
    ...(investments ?? []).map((investment) => ({ id: `investment:${investment.id}`, investment })),
  ]);
  const assetTotalsRead = useManualAssetSummary();
  const holdingTotalsRead = useInvestmentSummary();
  const { data: assetTotals } = assetTotalsRead;
  const { data: holdingTotals } = holdingTotalsRead;
  const base = assetTotals?.base_currency ?? holdingTotals?.base_currency ?? getBaseCurrency();
  const fxMissing = [
    ...new Set([
      ...(assetTotals?.unconvertible_currencies ?? []),
      ...(holdingTotals?.unconvertible_currencies ?? []),
    ]),
  ].sort();

  /* ONE FIGURE, AND IT IS WHAT NET WORTH SAYS FOR THESE ITEMS: the holdings and the assets add,
     the debts subtract (`net_worth.py`: `sum_investments`, `sum_manual_assets`,
     `subtract_manual_liabilities`). The server's totals in the base (#1850), each currency's
     converted once; one currency without a rate withholds them, and every figure below drops
     rather than printing a total that silently leaves that item out. */
  const totalOwned = sumAmounts([assetTotals?.total_assets, holdingTotals?.value], base);
  const totalOwed = assetTotals?.total_liabilities ?? null;
  const net = sumAmounts([totalOwned, totalOwed === null ? null : -totalOwed], base);

  /* WHAT THE BAR IS A SHARE OF — her answer of 18 September, with her reason: *"een aandeel van
     netto is niet te tekenen: bij netto nul deelt het door nul, bij netto negatief keren alle
     percentages om. De absolute som van beide kanten is de enige noemer die altijd bestaat en
     altijd hetzelfde betekent."* So the denominator is everything owned PLUS everything owed —
     both stored positive — and it is never printed: it is not a fact anyone reads, it is what
     makes the percentages add up. The sums that do belong on the screen are in the state band.

     AND NO BAR AT ALL WHILE A RATE IS MISSING, also hers: *"dan is er geen noemer in één munt — en
     dan is geen balkje het juiste antwoord, niet een balkje op de onomgerekende bedragen."* The
     row and the amount stay; the bar and the percentage wait. */
  const gross = sumAmounts([totalOwned, totalOwed], base);

  /* HER PANEL 35d — THE AGEING QUESTION ANSWERED ABOUT THE LIST. The pill in a row's own drawer
     stays where it is: that is where you act on one item. This block says THAT you should act,
     and on which — over the one list now, each row judged by its own list's rule (`monthsBehind`).

     THE SHARE DIVIDES BY THE SAME GROSS THE BARS DO, and drops for the same reasons: a missing
     rate leaves no denominator in one currency, and a non-positive one cannot be divided by. Whole
     percent, her house rule D. The division touches the DISPLAYED figure only — no stored amount
     is rounded and nothing here compares two amounts.

     ONLY THE SHARE DROPS; THE BLOCK STAYS. Its answer is a count, and a count is true whatever the
     rates are doing — the rule the holdings' own block kept before the two lists became one, where
     a missing rate took the sentence with the amounts and left "1 of 2 behind" standing. Gating the
     whole block on the share made one franc without a rate hide that a holding was a year old. */
  const behind = list
    .map((item) => ({ item, months: monthsBehind(item) }))
    .filter((r): r is { item: Item; months: number } => r.months !== null)
    .sort((x, y) => y.months - x.months);
  const whole = listsIn && fxMissing.length === 0 && gross !== null && gross > 0 ? gross : null;
  const behindTotal = sumAmounts(
    behind.map((r) => baseOf(r.item)),
    base,
  );
  const behindShare =
    whole !== null && behindTotal !== null ? Math.round((behindTotal / whole) * 100) : null;

  const shareOf = (item: Item): number | null => {
    const value = baseOf(item);
    return whole === null || value === null ? null : value / whole;
  };

  /* LARGEST FIRST, BY SIZE — hers: "Sortering: op bedrag aflopend, zodat het zwaartepunt bovenaan
     staat." — and THE DEBTS LAST, as in the bar, by size among themselves (her A12). It sorts on
     the CONVERTED amount, or an item in a weaker currency would outrank a bigger one purely by
     carrying a larger number. A withheld one comes last on its side: unknown is not zero (#2150). */
  const ordered = [...list].sort(
    (a, b) =>
      Number(isOwed(a)) - Number(isOwed(b)) ||
      Number(baseOf(a) === null) - Number(baseOf(b) === null) ||
      (baseOf(b) ?? 0) - (baseOf(a) ?? 0),
  );

  /* HER PANEL 35b, STEP 4 — the same bar and the same rule both lists had, with the row's kind as
     the kind and the gross as the whole; the debts stand at its right end in clay (her A12). Every
     amount is the server's in the base; a withheld one makes a NaN and the rule draws no bar
     rather than a wrong one.

     THE GROUPS ONLY EXIST WHEN THEY GROUP: more items than kinds. With as many kinds as items
     every head would carry one row and the grouping would cost more lines than it clears — her
     objection to 35b, and it stands; the list then stays flat with the kind word in the row. AND
     ONLY FROM TWO KINDS ON: one kind is one head over every row, which repeats the kind word the
     rows already dropped. A kind folded into the remainder on the bar keeps its own head in the
     list, on the neutral — the fold is the bar's economy, not the list's. */
  const labelOf = (kind: string) =>
    ASSET_SIDE.includes(kind)
      ? t(`settings.assets.kind.${kind}`)
      : t(`settings.investments.kind.${kind}`);
  const otherLabel = useAllocationOtherLabel();
  const segments = allocationSegments(
    list,
    kindOf,
    (item) => baseOf(item) ?? Number.NaN,
    labelOf,
    otherLabel,
    // One clay segment for every debt, named as the picker names the group (her A12).
    { isOwed: isOwedKind, label: t("settings.assets.groupSubtracts") },
  );
  const kinds = Array.from(new Set(list.map(kindOf)));
  /* A HEAD IS ITS KIND'S LINES IN BOTH SUMMARIES, each total spread over its kinds (V8, #1919), so
     they add up to the figure, and drop with it: one summary's half of a kind is not the kind. */
  const grouped = listsIn && kinds.length >= 2 && list.length > kinds.length;
  const summaryLines = [...(assetTotals?.kinds ?? []), ...(holdingTotals?.kinds ?? [])];
  const headOf = (kind: string) => {
    const own = summaryLines.filter((line) => pageKind(line.kind) === kind);
    return own.length === 0 || fxMissing.length > 0 || net === null
      ? null
      : sumAmounts(
          own.map((line) => line.value),
          base,
        );
  };
  const groups = grouped
    ? kinds
        .map((kind) => {
          const rows = ordered.filter((item) => kindOf(item) === kind);
          return {
            kind,
            rows,
            eur: headOf(kind),
            // A debt's head is clay whatever the bar draws: the tone is the kind's, not its rank.
            tone: isOwedKind(kind)
              ? ("owed" as const)
              : (segments.find((segment) => segment.key === kind)?.tone ?? ("neutral" as const)),
          };
        })
        .sort(
          (a, b) =>
            Number(isOwedKind(a.kind)) - Number(isOwedKind(b.kind)) ||
            (b.eur ?? -Number.MAX_VALUE) - (a.eur ?? -Number.MAX_VALUE),
        )
    : [];

  /* ONE ROW OPEN AT A TIME, and Escape closes it without saving — both hers. The open id lives
     here rather than in the row so that opening a second one closes the first by construction
     instead of by two components agreeing to. */
  const [openId, setOpenId] = useState<string | null>(null);
  useEffect(() => {
    if (openId == null) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") setOpenId(null);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [openId]);

  /* WHAT THIS IS AS A SHARE OF EVERYTHING — her uitwerking's first line, and the same reading
     Crypto takes. `net_worth` is `number | null`, and the null means a rate for a held currency was
     WITHHELD rather than zero, so a null or a non-positive total drops the percentage instead of
     printing one that would be a guess; a withheld `net` drops it too. Whole percent, hers. The
     division touches the DISPLAYED figure only. */
  const netWorth = summary?.net_worth ?? null;
  const share =
    net !== null && netWorth !== null && netWorth > 0 ? ((net / netWorth) * 100).toFixed(0) : null;

  /* WHERE THIS TOPIC STANDS — her panels 28c and 30, and there is one of it. The figure is the
     SAME `net` the working block below prints, never a second subtraction that could disagree.

     HER SECOND LINE, SHORTENED BY HER — "3 posten · 39% schuld". It began as the two terms spelled
     out ("7 posten · € 612K bezit, −€ 348K schuld"), and the measurement said they could not both
     hold: her panel 28c caps this column at 180px and the line does not wrap, while HER OWN example
     sentence measured 198px in our face at her size and ours 217 with real decimals. She answered
     by cutting the line rather than the cap, and what is left is the one thing the list itself
     cannot show — how much of it is owed.

     THE DENOMINATOR IS THE ONE THE BARS ALREADY USE: everything owned plus everything owed, both
     stored positive. Her own arithmetic on the panel-7 fixture: 268,4 / 680,4 = 39%. So this
     percentage and the bars beside the rows are the same statement, which is why they cannot
     disagree.

     ONE MISSING RATE DROPS THE FIGURE AND THE SHARE AND KEEPS THE COUNTS: a count is true whatever
     the rates are doing, an amount is not, and the line under the list names the currency. TWO
     KEYS JOINED, NOT ONE SENTENCE: the plural mechanism selects on a single `count`, so one string
     carrying two independently-inflecting nouns would read "1 bezitting, 1 schulden".

     AND NOTHING AT ALL UNTIL BOTH LISTS ARE IN: a count of one list is not the count of the page. */
  const ownedCount = list.filter((item) => !isOwed(item)).length;
  const owedCount = list.length - ownedCount;
  useSettingsTopicState(
    !listsIn || list.length === 0
      ? null
      : {
          value:
            fxMissing.length === 0 && net !== null
              ? t("settings.assets.stateNet", { amount: formatEur(net, "sum", base) })
              : undefined,
          line:
            whole !== null && totalOwed !== null
              ? t("settings.assets.stateTerms", {
                  count: list.length,
                  share: Math.round((totalOwed / whole) * 100),
                })
              : [
                  t("settings.assets.stateOwned", { count: ownedCount }),
                  t("settings.assets.stateOwed", { count: owedCount }),
                ].join(", "),
        },
  );

  /* A HOLDING'S VALUE IS REQUIRED (#565), an asset's is not. A holding with no value used to be
     valid all the way down, counted as €0 in net worth and carried `last_valued` stamped today, so
     the one signal that could have said "this has no figure yet" said the opposite — and since
     #557 nobody fills it in later. An asset left empty is €0, as it always was. Each kind keeps
     its own list's rule; the form is one. */
  const investing = isInvestmentKind(form.kind);
  const enteredValue = parseMoney(form.current_value, getActiveBcp47()) ?? Number.NaN;
  const holdingReady =
    Boolean(form.name.trim()) && Number.isFinite(enteredValue) && form.current_value.trim() !== "";
  const creating = createAsset.isPending || createInvestment.isPending;

  const submitHolding = (kind: InvestmentKind) => {
    if (!holdingReady) return;
    createInvestment.mutate(
      { name: form.name.trim(), kind, current_value: enteredValue },
      {
        onSuccess: (created) => {
          // The holding you just added stays at the top until you leave — see `useNewFirst`.
          if (created?.id) remember(`investment:${created.id}`);
          /* HER RULING, 2026-08-24 (#551): an ageing "last updated" column solves a MEMORY
             problem, and this is an EXPECTATION problem. At the moment of entering, nobody thinks
             there is anything to keep up — so the first value says, once, that keeping it current
             is the reader's, and quotes the date just written down. The list read here is the one
             BEFORE this save, which is what makes "first" answerable at all. */
          if ((investments ?? []).length === 0 && !noticeAlreadyShown()) {
            setFirstValueNotice(created?.last_valued ?? null);
            rememberNotice();
          }
          /* ONE BEHAVIOUR FOR EVERY KIND, her A12 of 5 October 2026: the form closes after a
             holding as it does after an asset, and opens again on Property. */
          setForm({ name: "", kind: "property", current_value: "" });
          setFormChoice(false);
        },
      },
    );
  };

  const submitAsset = (kind: ManualAssetKind) => {
    const name = form.name.trim();
    if (!name) return;
    /* Empty is €0, as before; a figure that cannot be read is refused rather than stored as €0
       (#1331: "250.000,00" became `Number("250.000.00")`, NaN, and then 0) — and refused out
       loud, under the field (her answer B1 of 24 September 2026), not by a button that does nothing. */
    const typed = form.current_value.trim();
    const currentValue = typed === "" ? 0 : parseMoney(typed, getActiveBcp47());
    if (currentValue === null) {
      setValueRefused(true);
      return;
    }
    createAsset.mutate(
      { name, kind, current_value: currentValue },
      {
        onSuccess: (created) => {
          // The asset you just added stays at the top until you leave — see `useNewFirst`.
          if (created?.id) remember(`asset:${created.id}`);
          if (created?.is_liability && created.current_value !== null) {
            setStepFor({
              id: created.id,
              amount: created.current_value,
              currency: created.currency,
            });
          }
          setForm({ name: "", kind: "property", current_value: "" });
          // Closing after a save is the reader's choice from here on (answer 9).
          setFormChoice(false);
        },
      },
    );
  };

  const submit = () => {
    if (isInvestmentKind(form.kind)) submitHolding(form.kind);
    else submitAsset(form.kind);
  };

  const renderRow = (item: Item, inGroup: boolean) =>
    "asset" in item ? (
      <ManualAssetRow
        key={item.id}
        asset={item.asset}
        share={shareOf(item)}
        grouped={inGroup}
        isOpen={openId === item.id}
        onOpen={() => setOpenId(item.id)}
        onClose={() => setOpenId(null)}
      />
    ) : (
      <InvestmentRow
        key={item.id}
        investment={item.investment}
        share={shareOf(item)}
        grouped={inGroup}
        isOpen={openId === item.id}
        onOpen={() => setOpenId(item.id)}
        onClose={() => setOpenId(null)}
      />
    );

  /* WHAT THE LIST SAYS WHILE IT IS NOT WHOLE — settings' loading line, or `ErrorState` whose retry
     reads again only what failed; a list with rows waits for its two summaries too (#1850). It
     stands where the empty sentence would, or under the rows that did arrive. */
  const totalsOut = list.length > 0 && (assetTotals === undefined || holdingTotals === undefined);
  const totalsFailed = [assetTotalsRead, holdingTotalsRead].filter(
    (read) => read.data === undefined && read.isError,
  );
  const readFailed =
    assetsReadFailed || investmentsReadFailed || (totalsOut && totalsFailed.length > 0);
  const allIn = listsIn && !totalsOut;
  const pending = allIn ? null : readFailed ? (
    <ErrorState
      onRetry={() => {
        if (assetsReadFailed) void refetchAssets();
        if (investmentsReadFailed) void refetchInvestments();
        for (const read of totalsFailed) void read.refetch();
      }}
    />
  ) : (
    <p className="text-sm text-text-muted">{t("settings.loading")}</p>
  );

  return (
    <SectionCard
      bare
      icon={Landmark}
      title={t("settings.assets.title")}
      description={t("settings.assets.description")}
      /* Still the toggle it was — it now records the reader's choice, which is what overrides
        the empty topic's open form (answer 9).

        A BLOCK COMMENT AND NOT A JSX ONE. A prop takes an EXPRESSION, and a JSX comment is an
        object literal there rather than a comment — the file then stops parsing on the line
        after it. That is exactly how this landed broken the first time. */
      action={
        <button onClick={() => setFormChoice(!showForm)} className="btn-ghost text-xs">
          {/* Her house rule B of 17 September: a settings button row carries words. */}
          {t("settings.assets.add")}
        </button>
      }
      /* ONE HELP MARK FOR THE ONE LIST, behind the sentence (her answer 124): the section of the
         help written for this topic, which names the holdings and points on to their own page. */
      help={<SettingsHelp topic="assets" />}
    >
      <div className="space-y-4">
        {firstValueNotice && (
          <p className="text-[11.5px] text-text-muted">
            {t("settings.investments.firstValueNotice", {
              date: formatDate(firstValueNotice.slice(0, 10)),
            })}
          </p>
        )}
        {/* HER FIRST CARD: the topic's band, then the list. A `bare` section OWES that band: it
          carries the topic's one sentence and it holds the host the page head's Add button portals
          into, and both vanish without a word when it is missing. That is what
          `bare-sections-draw-the-band` measures.

          THE PLACE AN OLD `#investments` NAMES IS THIS LIST, because the holdings are rows of it
          now; it is the page's first card, so arriving there is arriving at the top.
          `scroll-mt-24` is the margin the help's own headings keep below the sticky header. */}
        <section id={INVESTMENTS_PLACE} className="card scroll-mt-24 overflow-hidden p-0">
          <SettingsIntroBand />
          {/* HER BAR — under the head band, above the list, in a band of its own with a line under
            it. It tells the division and that is all: not clickable, no filter. */}
          {listsIn && segments.length > 0 ? (
            <div className="border-b border-border px-[var(--cp-x)] pb-4 pt-[18px]">
              <AllocationBar segments={segments} />
            </div>
          ) : null}
          <div className="p-[var(--cp)]">
            {list.length === 0 ? (
              (pending ?? <p className="text-sm text-text-muted">{t("settings.assets.empty")}</p>)
            ) : (
              <>
                <div>
                  {grouped
                    ? groups.map((group) => (
                        <div key={group.kind} data-holding-group={group.kind}>
                          {/* Groups largest first and the debts last, rows within a group largest
                            first — the same order as the segments. The head carries the amount
                            only; the percentage is in the legend already. A debt's head carries
                            the minus its rows carry (#2150): the line is stored positive. */}
                          <AllocationGroupHead
                            label={labelOf(group.kind)}
                            tone={group.tone}
                            amount={
                              group.eur !== null ? (
                                <span className="num">
                                  {formatEur(
                                    isOwedKind(group.kind) ? -group.eur : group.eur,
                                    "sum",
                                    base,
                                  )}
                                </span>
                              ) : null
                            }
                          />
                          {group.rows.map((item) => renderRow(item, true))}
                        </div>
                      ))
                    : ordered.map((item) => renderRow(item, false))}
                </div>
                {pending ? <div className="mt-[14px]">{pending}</div> : null}
                {/* THE READER'S ONLY NOTICE THAT A RATE WAS MISSING, and on this topic it says more
                  than elsewhere: it is why the figure, the shares and the bar are absent while the
                  row stands at its own value in its own currency. */}
                <CardUnconverted codes={fxMissing} />
                {/* HER DOTTED BOX, the last row of the list rather than a control beside it. It
                  says what it adds in words, where the band's button says only "Add", because down
                  here there is a list above it to be another OF. It opens the same form the band's
                  button opens, so there is one form and two ways in, never two forms. */}
                {!showForm ? (
                  <button
                    type="button"
                    onClick={() => setFormChoice(true)}
                    className="mt-[14px] w-full rounded-card border border-dashed border-border-strong px-[18px] py-[13px] text-left text-[13px] text-text-muted transition-colors hover:border-border-hover hover:text-text-secondary"
                  >
                    {t("settings.assets.addAnother")}
                  </button>
                ) : null}
              </>
            )}
          </div>
        </section>

        {stepFor && (
          <IncomeStep
            key={stepFor.id}
            assetId={stepFor.id}
            amount={stepFor.amount}
            currency={stepFor.currency}
            onClose={() => setStepFor(null)}
          />
        )}

        {showForm && (
          /* HER TOEVOEGEN CARD, a card of its own rather than a tinted box in the list: what you
            own and what you are typing are two things, and one box around them made the form read
            as the first item. LIST FIRST, ADD UNDER IT — her answer 10: what you have comes before
            what you are adding. THE HEAD IS THE TILE WITH THE SERIF TITLE — her answer 2: a card
            that comes and goes needs a visible title.

            ONE FORM FOR EVERY KIND: the name, the kind and the value are the three fields both
            lists' forms already asked for, so the kind is the choice and the form does not change
            shape with it. What a holding has beyond them (units, a purchase price, a pension) is
            in its own row once it exists, as it always was. */
          <section className="card">
            <RevealOnMount />
            <div className="flex items-center gap-[10px]">
              <CardTile icon={Plus} />
              <p className="font-serif text-[17px] leading-[1.2] text-text-primary">
                {t("settings.assets.add")}
              </p>
            </div>

            <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-3">
              <label className="flex flex-col gap-1">
                <span className="label-micro">{t("settings.assets.nameLabel")}</span>
                <input
                  placeholder={t("settings.assets.namePlaceholder")}
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  className="rounded-input border border-border bg-bg-surface px-3 py-2 text-sm text-text-primary focus:border-brand focus:outline-none"
                />
              </label>
              {/* A `div` and not a `label`: the trigger is a button, which a label cannot name, and
                the one thing that does name it is the `aria-label` it already carries. */}
              <div className="flex flex-col gap-1">
                <span className="label-micro">{t("settings.assets.kindLabel")}</span>
                <Select
                  value={form.kind}
                  onValueChange={(v) => {
                    setForm({ ...form, kind: v as Kind });
                    setValueRefused(false);
                  }}
                >
                  <SelectTrigger
                    className="h-[38px] w-full bg-bg-surface text-sm"
                    aria-label={t("settings.assets.kindLabel")}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {/* THE KINDS OF BOTH LISTS IN ONE PICKER, three groups each named for what it
                      holds (her A12): the assets, the holdings under their list's own name, the
                      debts. A holding gets a holding's form (units, a purchase price, a pension).
                      No real estate: a house is Property, once. */}
                    <KindOptions
                      t={t}
                      middle={
                        <SelectGroup>
                          <SelectLabel>{t("settings.investments.title")}</SelectLabel>
                          {INVESTMENT_KINDS.map((k) => (
                            <SelectItem key={k} value={k}>
                              {t(`settings.investments.kind.${k}`)}
                            </SelectItem>
                          ))}
                        </SelectGroup>
                      }
                    />
                  </SelectContent>
                </Select>
              </div>
              <div className="flex flex-col">
                <label className="flex flex-col gap-1">
                  <span className="label-micro">{t("settings.assets.valueLabel")}</span>
                  <MoneyInput
                    placeholder={t("settings.assets.valueLabel")}
                    value={form.current_value}
                    onValueChange={(raw) => {
                      setForm({ ...form, current_value: raw });
                      setValueRefused(false);
                    }}
                    aria-invalid={valueRefused || undefined}
                    aria-describedby={valueRefused ? valueRefusalId : undefined}
                    className={cn(
                      "rounded-input border border-border bg-bg-surface px-3 py-2 text-left text-sm sm:text-right",
                      valueRefused && REFUSED_RING,
                    )}
                  />
                </label>
                {valueRefused && (
                  <FieldRefusal id={valueRefusalId}>{t("common.amountUnreadable")}</FieldRefusal>
                )}
              </div>
            </div>

            {/* SAID WHILE THE CHOICE IS BEING MADE (#550). A purchase this size lands in the
              averages, the burn rate, the buffer runway and the forecast unless it is filed in an
              excluded category — and the app cannot recognise a house by its amount, nor should it
              try: a euro bound fires on every legitimate large expense, and a caveat that cries too
              often is one nobody reads. Choosing `property` IS the moment the operator says a house
              is in play, so that is the hook. */}
            {/* HER BAND, not a muted line under the fields: warn-soft with the warn ink and an alert
              glyph, because the reader is deciding right now what to type. The sentence and its
              help link stay exactly as `CardCaveat` writes them — that component serves three other
              known limits and is not restyled for this one. */}
            {form.kind === "property" && (
              <div className="mt-3 flex items-start gap-2.5 rounded-input border border-border bg-warn-soft p-3 text-warn">
                <AlertCircle size={13} aria-hidden="true" className="mt-px shrink-0" />
                <CardCaveat limit="largePurchaseIsAnExpense" />
              </div>
            )}

            {/* WHY THE BUTTON IS OFF for a holding, which is her rule of 13 August one step over: a
              control that refuses with no reason is a puzzle. It appears only while it is true,
              so it is never standing text on a form that is already fine. An asset's value is
              refused out loud under its field instead, because for an asset empty means €0. */}
            {investing && !holdingReady && (
              <p className="mt-3 text-[11.5px] leading-[1.5] text-text-muted">
                {t("settings.investments.needNameAndValue")}
              </p>
            )}

            <div className="mt-4 flex flex-wrap justify-end gap-2">
              {/* Records the choice, so it shuts the form an empty topic opened too (answer 9). */}
              <button onClick={() => setFormChoice(false)} className="btn-ghost text-xs">
                {t("settings.manualAccounts.cancel")}
              </button>
              <button
                onClick={submit}
                disabled={creating || (investing && !holdingReady)}
                className={cn("btn-primary text-xs", creating && "is-waiting")}
              >
                {/* Her 73 (house rule B): a settings button row carries no icon — the diskette
                    in her own panel 29 was a slip and is out of the drawing. */}
                {t("settings.assets.create")}
              </button>
            </div>
          </section>
        )}

        {listsIn && list.length > 0 && fxMissing.length === 0 && net !== null && (
          /* HER UITWERKING, AND BOTH HALVES OF IT ARE DROPPED RATHER THAN GUESSED. A missing rate
            withholds `net` on the server, so the whole block stands down and the unconverted line
            in the card above keeps the reason. A withheld `net_worth` drops only the percentage
            and leaves the sentence standing. */
          <SettingsWorking
            answer={share === null ? undefined : t("settings.assets.shareOfWealth", { pct: share })}
            control={<p className="label-micro">{t("settings.workingTitle")}</p>}
          >
            {t("settings.assets.workingNote", { amount: formatEur(net, "sum", base) })}
          </SettingsWorking>
        )}

        {listsIn && behind.length > 0 && (
          /* AT MOST THREE NAMED, THE OLDEST FIRST, and the answer line carries the real count —
             hers: *"Geen '+2 meer': dat zou een sleutel kosten om te zeggen wat de regel erboven
             al zegt, en wie alle vijf wil zien heeft de lijst eronder staan."* A name is whatever
             the reader typed, from "Auto" to a forty-character address, so it is a pill in a
             wrapping row and not a clause in a sentence: in a sentence it breaks the sentence, in
             a row it breaks nothing. The pill is the existing ageing one — warn ink on warn-soft —
             so this adds no colour and leaves no hole in dark. */
          <SettingsWorking
            className="mt-3"
            answer={t("settings.assets.agingAnswer", {
              count: behind.length,
              total: list.length,
            })}
            tone="warn"
            control={<p className="label-micro">{t("settings.workingTitle")}</p>}
            aside={
              <div className="flex flex-wrap justify-end gap-2">
                {behind.slice(0, 3).map(({ item, months }) => (
                  <span
                    key={item.id}
                    className="label-micro inline-flex items-baseline gap-1.5 rounded-full bg-warn-soft px-2.5 py-1 text-warn"
                  >
                    <span className="max-w-[180px] truncate normal-case tracking-normal">
                      {heldOf(item).name}
                    </span>
                    {ageLabel(months, t)}
                  </span>
                ))}
              </div>
            }
          >
            {behindShare === null ? null : t("settings.assets.agingBody", { share: behindShare })}
          </SettingsWorking>
        )}
      </div>
    </SectionCard>
  );
}
