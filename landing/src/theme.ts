import type { CSSProperties } from 'react';

/* ─── Palette (Linnen tokens) — shared by the home page and the founding page.
   Moved verbatim from App.tsx so both entries render from one source.

   ALIGNED TO THE PRODUCT'S OWN TOKENS, 7 September 2026. The landing had its own rendition of
   Linnen and it had drifted: measured against `frontend/src/app/globals.css`, the ink was dE 8.67
   away, the brand green dE 9.18, the body text dE 3.71 — one product speaking in two palettes on
   the page that sells it. It surfaced from the hero delivery, whose every colour turned out to be
   a live app token rather than a proposal: --c-bg-base, --c-bg-surface, --c-border,
   --c-border-strong, --c-text-primary, --c-text-secondary, --c-text-subtle and --c-chrome. So the
   seven her hero names move to the app's values; the accent hues below (GREEN/TEAL/CLAY/OCHRE/
   MAUVE) are the landing's own and were never hers to rule on, so they stand. */
export const INK = '#241e16', INK2 = '#574e42', MUTED = '#8c8175';
/* Between INK2 and MUTED on the ladder, and the app calls it --c-text-muted. Her revised caption
   block sets its two uppercase lines in it; MUTED above is the app's --c-text-subtle, which is
   decorative and does not carry a sentence. */
export const INK3 = '#6e6355';
/* FRISSER LICHT, her answer of 25 September 2026 (evening): the app's rule, C x 0.65 in OKLCH, so
   whoever goes from here into the app lands on the same floor. BG is the app's floor, TINT the
   card at rest; SURFACE follows the rule. */
export const BG = '#f3f0ec', SURFACE = '#fbfaf7', TINT = '#f6f4f1';
export const SAGE = '#556b57', GREEN = '#5f8068', TEAL = '#5f8f86', CLAY = '#b5786b';
export const OCHRE = '#ad8650', MAUVE = '#9c7690';
/* THE RULES FOLLOW TOO (the owner, 27 September 2026: "the same for the landing"). The floor moved
   with her answer of 25 September; the hairlines stayed on the warmer values the app left, so
   every card edge and rule on the page read a step yellower than the app beside it. These are the
   app's --c-border, --c-border-soft and --c-border-strong now. */
export const BORDER = '#e1ded6', SOFT = '#ece9e3';
/* The hero headline's second line and the gold in the sign. Hers, and not an app token: the app
   has no gold text role — its golds are the orb's needle (--orb-needle-top/foot), an object with
   its own light source. */
export const GOLD = '#8a6e38';
export const BORDER_STRONG = '#cfcbc1';   // --c-border-strong, the hero's secondary button

/* ─── The closing band, and it is the one place her bottom-of-page delivery leaves the product's
   tokens. Everything else in that delivery is one — the chips' `ja` tint is the app's
   --c-income-soft, the mark on the band is its ochre --c3, the scale chips sit on --c-bg-tint
   inside --c-border-soft. But a DARK PANEL INSIDE A LIGHT PAGE is not a surface the app has: its
   dark theme is a whole theme, not a plate, so there was nothing to reach for and these four are
   hers. Named here rather than inlined, so the next reader can see there was a decision. */
export const BAND = '#2f3b2e';        // the panel
export const BAND_INK = '#cbd3c7';    // its body text
export const BAND_GOLD = '#dcc48a';   // its italic — lighter than GOLD, which is unreadable on it
export const BAND_MARK = '#c2a76e';   // the two-circle mark on it (= the app's --c3 ochre)
/* Her foot inside the band (23 September 2026): the licence line and the other language codes in a
   muted light, the links a step brighter (`.band-lnk` in styles.css), the current language in the
   page's own linen. */
export const BAND_MUTED = '#b9bcae';

/* The soft rule between rows — the feature names and the price table. */
export const CHIP_SCALE_BD = '#ece9e3';  // = --c-border-soft
/* The body text inside the price cards — a step darker than INK2, which she uses for the page's
   own prose. Not an app token: the app has no card-body role. */
export const INK_BODY = '#3e372e';
/* THE LEGAL PAGES' PLACEHOLDERS (#487), in the ochre of her concept band on the same delivery: a
   detail the owner has not supplied yet is shown in these, so it cannot pass for a real one. Hers,
   not app tokens: the app has no draft state. */
export const DRAFT_BG = '#f7f1e4', DRAFT_BORDER = '#d8c9a6', DRAFT_INK = '#7a6030';
export const DOT = '#b1a07f';              // brand tan dot
export const HAIR = 'rgba(40,36,28,.07)';  // hairline border
export const SERIF = "'Instrument Serif', Georgia, serif";
/* Newsreader — the app's own serif, and since the hero delivery this page's display face too.
   SERIF above still sets the eight italic half-headings that sit under the fold. */
export const SERIF_DISPLAY = "'Newsreader', Georgia, serif";

export const CARD: CSSProperties = {
  background: SURFACE, borderRadius: 22,
  boxShadow: '0 20px 50px rgba(40,36,28,.10)', border: '1px solid rgba(40,36,28,.05)',
};
