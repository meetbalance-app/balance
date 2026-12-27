"use client";

import { useT } from "@/lib/i18n/context";
import { RowFeather, RowStack } from "@/components/ui/row-icons";
import { cn } from "@/lib/utils";
import { useRestMode } from "@/hooks/use-rest-mode";

/**
 * The Alles / Zen switch — R17, as her complete header of 9 September draws it.
 *
 * IT IS A PILL WITH TWO HALVES and it lives on the PAGE HEAD, not in the chrome row. Both of
 * those were got wrong first: her sentence "Zen staat nu bij het bord — rechts in de kop, achter
 * dezelfde haarlijn als naast de handleiding" was read as the brand bar, and the control was
 * moved INTO the chrome row as a single circle. Her drawing shows the opposite. The chrome row
 * ends at the language and the avatar, and the switch stands one band lower beside the board's
 * own notices — which is what makes her other line true: "de kopbalk zelf is nu op elk scherm
 * gelijk", because the one page-dependent thing has left it.
 *
 * WHAT THIS REVERSES, and it is worth restating rather than deleting. The owner ruled on 6 August
 * that this be ONE button: two 30px targets side by side ask the reader to hit the right half of
 * a 63px pill, where one target asks only for the pill. Her capsule answers that with size — two
 * 26px halves in a 62px group — and buys what a single toggle cannot: it draws BOTH states, so
 * the reader sees the one they are not in. A single toggle must show the state it is in and be
 * pressed to leave it, which is one glyph doing two jobs.
 *
 * AND IT RETIRES THE GOLD RING. `#C2A25E` / `#8A6D3A` and the glow were the app's only hardcoded
 * colour pair in a tsx source, built exactly as she delivered them on 25 August because the owner
 * chose to. A filled segment says "this one" without them, and they leave with the shape that
 * needed them. Recorded here because the measurement that accompanied them is still the reason
 * the next such pair should be a token: the ring sat at 2.14:1 in light, under the 3:1 this
 * design system sets for a control.
 *
 * No words in the control: "Alles · Zen" is twenty-two different widths in twenty-two languages,
 * and a control that changes size with the locale pushes the rest of the row around. The words
 * live in `aria-label` and `title`, which do not set the geometry.
 */
export function RestModeSwitch({
  action,
}: {
  /**
   * The one HANDLING that shares this capsule — the dashboard's cards button, and nothing else.
   *
   * THE CALLER HANDS OVER WHAT IT DOES, NEVER HOW BIG IT IS. Her execution note is explicit:
   * *"de drie knoppen komen uit één maatbron. Ze zijn altijd even groot. Er één van hardcoderen is
   * precies de fout die hier uit is gehaald."* A rendered `ReactNode` would let a caller pass a
   * 24px button and be wrong in a way nothing catches, so this takes the label, the glyph and the
   * handler and draws the button itself, on the same class as the two states.
   *
   * Optional because the capsule stands alone everywhere else; with no action there is no rule
   * either, and it is the two states in a capsule exactly as before.
   */
  action?: {
    label: string;
    onClick: () => void;
    icon: React.ComponentType<{ size?: number; strokeWidth?: number; "aria-hidden"?: boolean }>;
  };
}) {
  const t = useT();
  const { rest, setRest } = useRestMode();

  /* HER PILL, 9 September 2026, and it replaces a single round toggle.
     Geometry read off `Balance - kopbalk compleet` rather than chosen: the group is a 999px
     capsule on the card ground with a 1px line, 3px of padding and 2px between the halves; each
     half is 26 square, also 999px, and the one you are IN is filled with `--chrome` on
     `--on-chrome` while the other is transparent on the muted ink. Both glyphs are hers, drawn on
     a 16 grid, so both take the 1.3 straight — no `stroke16` anywhere in here now that lucide's
     `Layers` is gone.

     THE 26 AND THE 16 IN THIS PARAGRAPH ARE HISTORY — see the note on `segment` below, which
     carries the live numbers (29 and 15, her answer of 11 September). What still stands is the
     RULE her 9 September ruling set down, and it is the reason nothing here derives a glyph from
     its box: *"een doos die om een eigen reden groter is mag zijn glyph niet meetrekken"* — if the
     box decides, every control invents its own icon size and the system is gone. The glyphs are 15
     because she names 15 for these three, not because 29 minus something looked right.

     TWO SEGMENTS, WHICH REVERSES THE OWNER'S RULING OF 6 AUGUST. That ruling made it one button
     for a reason worth restating: two 30px targets side by side ask the reader to hit the right
     half of a 63px pill, where one target asks only for the pill. Her capsule answers that with
     size — 26 square each inside a 62-wide group — and it buys something a single toggle cannot
     do: it draws BOTH states at once, so the reader sees what they are not looking at as well as
     what they are. A single toggle has to show the state it is in and be pressed to leave it,
     which is one glyph doing two jobs.

     THE GOLD RING AND ITS GLOW ARE GONE WITH IT. `#C2A25E` / `#8A6D3A` were the app's only
     hardcoded colour pair in a tsx source, carried since her revision of 25 August because the
     owner chose to build them exactly as delivered. A filled segment says "this one" without
     them, so the literals leave with the shape that needed them.

     NO NEW STRINGS. The group takes the existing `switchLabel` and the halves take `all` and
     `zen` — the three keys that already carry these words in all 22 locales. Her drawing labels
     the group "Stand van het bord", which is what `switchLabel` already means. */
  /* ONE SIZE SOURCE FOR ALL THREE BUTTONS — her execution note of 11 September, in her own words:
     *"de drie knoppen komen uit één maatbron. Ze zijn altijd even groot. Er één van hardcoderen is
     precies de fout die hier uit is gehaald."* So the action shares this class with the two states
     and there is no second place to change a number.

     29 SQUARE, up from 26, and 15 for the glyph, down from 16. Both come off her drawing rather
     than her prose, which is the order this repo reads them in — measured on her export: capsule
     108x37, three children at 29x29, every glyph 15x15, the rule 1x21.

     THE 15 CONTRADICTS HER OWN RULING OF 9 SEPTEMBER and she says so herself: *"let op: het teken
     in deze drie knoppen blijft 15, niet de 18 uit de tabel hieronder."* That earlier ruling
     retired 15 in favour of 16 and forbade deriving a glyph from its box — and it was written for
     a glyph standing ALONE in a 24 box, which is the chrome row. These three stand in a 29 box
     inside a capsule, which is a different case; her later answer names it and gives it 15. Prose
     and drawing agree, and the later of two rulings wins. */
  const segment = (active: boolean) =>
    cn(
      "grid h-[29px] w-[29px] flex-none place-items-center rounded-full",
      /* NO TRANSITION on background-color or colour — R10b, and it has bitten this project twice:
         a transition holds the old RESOLVED colour across a theme switch. */
      active
        ? "bg-chrome text-on-chrome"
        : "bg-transparent text-text-muted hover:text-text-primary",
    );

  return (
    <span
      role="group"
      aria-label={t("dashboard.rest.switchLabel")}
      /* GLASS SINCE 11 SEPTEMBER 2026, and the border left with the white. Her reading of the
        screenshot: *"de pil is puur wit op een grond van #F1ECE3. Dat is de enige plek in de
        kopbalk met een kleur die nergens anders in het bord voorkomt, en daardoor trekt de pil
        meer aandacht dan 'september 2026' — terwijl dat de kop van de pagina is. De pil hangt
        over de pagina en hoort dus bij de zwevende laag, en die hebben we op glas afgesproken."*
        `.glas` in globals.css carries the two tokens, the ring and the shadow; the ring is inset,
        so it replaces the 1px border rather than sitting beside it and the capsule lands on the
        106x35 her drawing has. Everything else here is unchanged, as she asks. */
      className="glas flex flex-none items-center gap-[2px] rounded-full p-[3px]"
    >
      {/* THE ACTION LEADS THE CAPSULE — her §1, and it is inside the capsule rather than beside
        it. *"Het icoon met de twee panelen gaat uit de icoonrij en IN DE SCHAAL VAN DE
        standschakelaar."* It arrived beside the capsule first, as a 24px button with the page
        head's 14px air around it; her drawing puts it in, at the capsule's own 29. */}
      {action ? (
        <button
          type="button"
          onClick={action.onClick}
          title={action.label}
          aria-label={action.label}
          aria-haspopup="dialog"
          className={segment(false)}
        >
          <action.icon size={15} strokeWidth={1.3} aria-hidden />
        </button>
      ) : null}
      {/* THE RULE CARRIES THE DISTINCTION, and that is the whole reason it is here:
        *"wat ervoor staat doe je, wat erna staat is een stand die aan blijft. Zonder die lijn
        leest de rij als drie standen."*
        1px by 21 on `--c-border-strong` with 3px either side — hers, measured. NOT `--c-border`,
        which she rejects by number: *"die haalt 1,13 op de kaart en is daarmee onzichtbaar,
        terwijl hij hier het hele onderscheid moet dragen."* The capsule's own edge is that softer
        token; this line is not an edge. */}
      {action ? (
        <i aria-hidden="true" className="mx-[3px] block h-[21px] w-px flex-none bg-border-strong" />
      ) : null}
      <button
        type="button"
        aria-pressed={!rest}
        onClick={() => setRest(false)}
        title={t("dashboard.rest.all")}
        aria-label={t("dashboard.rest.all")}
        className={segment(!rest)}
      >
        <RowStack size={15} strokeWidth={1.3} aria-hidden />
      </button>
      <button
        type="button"
        aria-pressed={rest}
        onClick={() => setRest(true)}
        title={t("dashboard.rest.zen")}
        aria-label={t("dashboard.rest.zen")}
        className={segment(rest)}
      >
        <RowFeather size={15} strokeWidth={1.3} aria-hidden />
      </button>
    </span>
  );
}
