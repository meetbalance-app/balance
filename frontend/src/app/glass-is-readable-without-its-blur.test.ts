/**
 * THE FLOATING LAYER'S MATERIAL, and the one number in it that can break quietly.
 *
 * Her answer of 11 September 2026 put the board's state capsule on glass and gave the two tokens
 * that carry it: `--c-glas` and `--glas-blur`. The colour holds its own opacity, deliberately, in
 * her words: *"de dekking van 0,86 hoort IN het token te zitten, niet als aparte opacity ernaast —
 * anders kan iemand hem los verzetten en zakt de leesbaarheid onder de vloer zonder dat de kleur
 * verandert."*
 *
 * THIS FILE USED TO ASSERT THE OPACITY AND THAT WAS NOT ENOUGH, which she said herself once she
 * saw a gate had been built on her number: *"Wat bewaakt moet worden is niet alleen de dekking,
 * maar dat er geen donker vlak onder de zwevende laag komt. Ziet jullie poort alleen de dekking,
 * dan mist hij dat geval."* So the floor is now COMPUTED rather than declared: the glass is
 * composited over the darkest ground its theme declares and the muted ink is measured on the
 * result. An opacity is a means; 4.5:1 is the thing that must be true.
 *
 * HER OWN NUMBERS WERE WRONG AND SHE CORRECTED THEM, which is why the worst case here is a
 * BACKGROUND and not the ink. She first wrote that the darkest thing under the glass is the ink
 * itself, reaching 6.0 at 0.86 — recomputed, that case is **4.40 at 0.86 and 3.85 at 0.80**, and
 * the second of those fails her own acceptance sentence. Her correction was that the premise, not
 * the arithmetic, was the error: *"Een haarlijn van 1,5px onder een teken van 15 is geen grond.
 * Contrast wordt beoordeeld tegen wat achter de glyf staat, en in de paginakoprij is dat het
 * behang — niet de inkt."*
 *
 * WHAT THIS THEREFORE DOES NOT SEE, and it is her open warning rather than an oversight: a dark
 * FILL arriving under the floating layer — a dark card, a filled field — is not a `--c-bg-*`
 * ground and no reading of these declarations will find it. Should one ever appear beneath glass,
 * the numbers above are the ones that apply and 0.80 is too low.
 *
 * ALSO OUT OF REACH: `backdrop-filter` does not exist in jsdom, so a rendered assertion here would
 * measure the absence of a feature rather than the presence of a rule. And measured on the running
 * board, the blur has nothing to do — the capsule is `position: static` inside a `main` that
 * scrolls, so nothing ever passes under it. That is a design question for her, not a defect.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

const css = readFileSync(resolve(__dirname, "globals.css"), "utf8");
/* DECLARATIONS ONLY. Half of this stylesheet is prose, and the prose says the names of the very
   properties these assertions forbid — the note explaining why the blur was removed contains the
   word `backdrop-filter`, and read against the raw file it failed a rule that was correctly
   applied. A gate that reads its own explanation is measuring the wrong document. */
const declarations = css.replace(/\/\*[\s\S]*?\*\//g, "");
const capsule = readFileSync(
  resolve(__dirname, "..", "components", "dashboard", "rest-mode-switch.tsx"),
  "utf8",
);

/**
 * THE CAPSULE IS OPAQUE SINCE 12 SEPTEMBER 2026 and the owner moved it, so the opacity half of
 * this file now guards a RETURN rather than the present: *"de achtergrondkleur van de pil waar de
 * zen switch en kaarten aanpassen in zitten, moet toch dezelfde kleur krijgen als die van een
 * kaart."* A translucent ground cannot be a card's colour — it is a mix of the token and whatever
 * is behind it — so `--c-glas` reads `rgb(var(--c-card-bg))` with no alpha at all.
 *
 * NOTHING BELOW IS WEAKENED FOR THAT, which is the whole reason it is written this way: a missing
 * alpha means 1, the composite over the darkest ground is then the token itself, and the second
 * reading at the 0.80 FLOOR still runs. So the day she puts the translucency back, the floor is
 * already measuring it.
 */
/** Her floor for the opacity, and her acceptance sentence for what it has to buy. */
const OPACITY_FLOOR = 0.8;
const CONTRAST_FLOOR = 4.5;
/** The palette tokens a capsule ground may stand on: her floating layer, or the owner's card. */
const GROUND_TOKENS = /^c-(bg-|card-bg$)/;

/** The two blocks that declare a whole palette. The report paper redefines ink but no glass. */
const THEMES = [":root", ".dark"] as const;

/** The body of the LAST top-level block with this exact selector. */
const blockOf = (selector: string) => {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const opens = [...css.matchAll(new RegExp(`(?:^|\\n)\\s*${escaped}\\s*\\{`, "g"))];
  const open = opens.at(-1);
  if (!open) return null;
  let depth = 1;
  let i = open.index! + open[0].length;
  const start = i;
  while (i < css.length && depth > 0) {
    if (css[i] === "{") depth += 1;
    else if (css[i] === "}") depth -= 1;
    i += 1;
  }
  return css.slice(start, i - 1);
};

const declaration = (body: string, name: string) =>
  body.match(new RegExp(`--${name}:\\s*([^;]+);`))?.[1]?.trim() ?? null;

/** `252 250 246` → [252, 250, 246]. Channel triples are how every colour token here is written. */
const channels = (value: string | null): readonly number[] | null => {
  const found = value?.match(/(\d+)\s+(\d+)\s+(\d+)/);
  return found ? [+found[1]!, +found[2]!, +found[3]!] : null;
};

/** WCAG 2.1 relative luminance, and the ratio built from two of them. */
const luminance = ([r, g, b]: readonly number[]) => {
  const lin = (v: number) => {
    const s = v! / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  return 0.2126 * lin(r!) + 0.7152 * lin(g!) + 0.0722 * lin(b!);
};
const contrast = (a: readonly number[], b: readonly number[]) => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (hi! + 0.05) / (lo! + 0.05);
};
/** What the eye actually receives: the glass at `alpha`, laid over `ground`. */
const composite = (glass: readonly number[], ground: readonly number[], alpha: number) =>
  glass.map((c, i) => Math.round(alpha * c! + (1 - alpha) * ground[i]!));

describe("glass keeps its ground", () => {
  for (const theme of THEMES) {
    describe(theme, () => {
      const body = blockOf(theme);
      const glassDecl = declaration(body ?? "", "c-glas");
      /** `rgb(var(--c-bg-overlay) / 0.86)` — the token it stands on, and the opacity inside it. */
      const base = glassDecl?.match(/var\(\s*--([a-z0-9-]+)\s*\)/)?.[1] ?? null;
      /* NO SLASH MEANS FULLY OPAQUE. Read as `Number(undefined)` this was NaN, and NaN fails
         every comparison silently — the opacity assertion would have gone red on a value that is
         not merely legal but the strongest one the floor can be handed. */
      const alpha = glassDecl?.includes("/")
        ? Number(glassDecl.match(/\/\s*([\d.]+)\s*\)/)?.[1])
        : 1;
      /** Every ground this theme declares. The DARKEST is the worst case for a light glass. */
      const grounds = [...(body ?? "").matchAll(/--(c-bg-[a-z-]+):\s*([^;]+);/g)]
        .map(([, name, value]) => ({ name: name!, rgb: channels(value!) }))
        .filter((g): g is { name: string; rgb: readonly number[] } => g.rgb !== null)
        .sort((a, b) => luminance(a.rgb) - luminance(b.rgb));

      it("declares its glass as a palette token, and any opacity it carries is inside the colour", () => {
        expect(glassDecl, `${theme} must declare --c-glas`).not.toBeNull();
        expect(
          base,
          `${theme}'s capsule must stand on a palette token — her --c-bg-* floating ground or the
          owner's --c-card-bg — and never on a raw colour`,
        ).toMatch(GROUND_TOKENS);
        expect(
          Number.isFinite(alpha),
          "an opacity, where there is one, lives inside the colour",
        ).toBe(true);
        expect(
          alpha,
          `${theme} declares ${alpha}, under the ${OPACITY_FLOOR} floor`,
        ).toBeGreaterThanOrEqual(OPACITY_FLOOR);
      });

      it("keeps the muted ink readable on its darkest ground, at the declared opacity AND at the floor", () => {
        const glass = channels(declaration(body ?? "", base ?? "nothing"));
        const muted = channels(declaration(body ?? "", "c-text-muted"));
        expect(glass, `${theme} must resolve --${base} to channels`).not.toBeNull();
        expect(muted, `${theme} must declare --c-text-muted`).not.toBeNull();
        expect(grounds.length, "a theme declares grounds for the glass to sit on").toBeGreaterThan(
          2,
        );

        const worst = grounds[0]!;
        for (const opacity of [alpha, OPACITY_FLOOR]) {
          const ratio = contrast(composite(glass!, worst.rgb, opacity), muted!);
          expect(
            ratio,
            `${theme}: --c-text-muted reads ${ratio.toFixed(2)}:1 on glass at ${opacity} over
            --${worst.name}, under the ${CONTRAST_FLOOR} her acceptance sentence sets. The floor is
            computed and not declared for exactly this reason — an opacity that still passes can
            sit on a ground that does not.`,
          ).toBeGreaterThanOrEqual(CONTRAST_FLOOR);
        }
      });
    });
  }

  it("keeps the opacity inside the colour, with no second dial beside it", () => {
    const rule = declarations.match(/\.glas\s*\{([^}]*)\}/)?.[1];
    expect(
      rule,
      "the .glas rule must exist — it is the only consumer of the two tokens",
    ).toBeDefined();
    expect(
      rule,
      "the background is the token, so the opacity cannot be moved on its own",
    ).toContain("var(--c-glas)");
    /* NO BLUR TO ASSERT ANY MORE. It went on 12 September 2026 with the translucency it depended
       on: an opaque capsule hides its own backdrop, so the filter had stopped painting, and it was
       costing a compositing layer over a `background-attachment: fixed` ground. What this line
       guards now is that it does not come back on its own — if the capsule returns to glass, the
       blur returns WITH a reason, not as a leftover. */
    expect(rule, "an opaque capsule has no backdrop to filter").not.toContain("backdrop-filter");
    expect(
      rule,
      "an `opacity` beside the colour is the second dial her ruling exists to prevent",
    ).not.toMatch(/(^|[^-])opacity\s*:/);
  });

  it("has no print rule left for a blur it no longer paints", () => {
    /* THIS TEST USED TO ASSERT `backdrop-filter: none` INSIDE `@media print`, which existed so the
       headless PDF renderer would not try to blur. With the blur gone from the capsule entirely
       there is nothing for that rule to switch off, and a rule that turns off something absent is
       the kind of leftover this file exists to catch. */
    expect(declarations, "a print rule for the blur outlived the blur").not.toMatch(
      /@media print[\s\S]*?\.glas\s*\{[^}]*backdrop-filter/,
    );
  });

  it("writes no -webkit- prefix by hand, because the build keeps only one of the pair", () => {
    /* MEASURED, not assumed. Written as two declarations the built chunk carried ONLY the
       prefixed one — autoprefixer normalises the pair and the minifier drops what it reads as a
       duplicate — and the capsule shipped with `backdrop-filter: none` while every other value
       was correct. Autoprefixer adds the prefix from the single line. */
    expect(
      declarations,
      "let autoprefixer add it; a hand-written pair loses the unprefixed half",
    ).not.toMatch(/-webkit-backdrop-filter/);
  });
});

describe("the board's state capsule is the glass's one caller", () => {
  it("wears the class and paints no opaque ground of its own", () => {
    const group = capsule.match(/className="([^"]*\brounded-full\b[^"]*p-\[3px\][^"]*)"/)?.[1];
    expect(
      group,
      "the capsule's own className must be findable to be asserted about",
    ).toBeDefined();
    expect(group, "the capsule is on glass").toContain("glas");
    expect(
      group,
      `the capsule painted "${group}" — an opaque background utility puts the white back and the
      glass becomes a shadow nobody can see through`,
    ).not.toMatch(/\bbg-(?!transparent\b)[a-z]/);
    expect(
      group,
      "the ring is inset and replaces the border; a border beside it grows the box past her 106x35",
    ).not.toMatch(/\bborder(\b|-)/);
  });
});
